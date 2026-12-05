"""模型驱动模块：开发标准校验、目录自动载入、注入口与统一生成门面。

钉住四条最容易悄悄退化的性质：
1. 驱动不进 `.env` 也能被发现和路由；
2. 注入口存在且 fail-closed；
3. 走注入口 / REST 提交都落 `driver_jobs`，并接上 `generation.runner` 编排；
4. 失败记录有人工自救出口，且不会绕过「可能已计费」确认。
"""

from __future__ import annotations

import argparse
import asyncio

import pytest
from fastapi.testclient import TestClient

from core.config import settings
from core.context import CurrentUser
from core.exceptions import BadRequest, Forbidden, Unavailable
from core.ports.model_generation import (
    ModelGeneration,
    SubmitSpec,
    get_model_generation,
    has_model_generation,
    register_model_generation,
    reset_model_generation,
)
from db.session import get_session_factory
from generation.pipeline import get_pipeline
from infra import get_model_router
from modules.model_driver.cli import cmd_check, cmd_list
from modules.model_driver.models import KIND_MODEL_DRIVER, STATUS_CANCELLED, DriverJob
from modules.model_driver.registry import (
    driver_summaries,
    ensure_drivers_registered,
    load_errors,
    register_example_drivers,
    reset_drivers,
    unregister_example_drivers,
)
from modules.model_driver.service import ModelGenerationFacade
from modules.model_driver.spec import validate_driver

API = "/api/v1"


async def _insert(job: DriverJob) -> str:
    async with get_session_factory()() as session:
        session.add(job)
        await session.flush()
        job_id = job.id
        await session.commit()
        return job_id


async def _drop(job_id: str) -> None:
    async with get_session_factory()() as session:
        row = await session.get(DriverJob, job_id)
        if row is not None:
            await session.delete(row)
            await session.commit()


def _cleanup(job_ids: list[str]) -> None:
    for job_id in job_ids:
        asyncio.run(_drop(job_id))


def _me(client: TestClient) -> str:
    resp = client.get(f"{API}/identity/me")
    assert resp.status_code == 200
    return str(resp.json()["data"]["id"])


# --------------------------------------------------------------------- 自动载入
def test_drivers_are_auto_loaded_without_env_listing(client: TestClient) -> None:
    """真实驱动不进 `.env` 也能被扫描到并接上路由。"""
    ensure_drivers_registered()
    infos = {item.name: item for item in driver_summaries()}
    assert all(item.loaded for item in infos.values()), load_errors()
    assert not load_errors()
    # 关键：这些名字不在配置清单里，是扫描 drivers/ 得来的
    assert not hasattr(settings, "ai_provider_list"), "白名单配置已整体下线"
    router = get_model_router()
    assert "agnes" in router.provider_names()
    assert router.resolve("agnes-image-2.5-flash") is not None


def test_example_drivers_are_not_auto_loaded(client: TestClient) -> None:
    """示例驱动**不自动载入**——文件名带 `_` 前缀即被目录扫描跳过。

    它们以前叫 `mock_async.py` / `mock_sync.py`，于是真的被扫进来：用户在
    生成工作台里能选中「示例同步生图」，提交后只拿到一张占位图，而下拉里
    多出来的三个条目在真实部署里根本不该存在。
    """
    ensure_drivers_registered()
    infos = {item.name: item for item in driver_summaries()}
    assert "md_async" not in infos
    assert "md_sync" not in infos

    router = get_model_router()
    assert "md_async" not in router.provider_names()
    assert "md_sync" not in router.provider_names()
    assert router.resolve("md-sync-image") is None
    assert router.resolve("md-async-video") is None

    # 公开目录里也不该有示例模型
    assert not {spec.id for spec in router.public_models()} & {
        "md-sync-image",
        "md-async-image",
        "md-async-video",
    }


def test_example_drivers_can_be_registered_explicitly(client: TestClient) -> None:
    """测试与离线联调需要离线可跑的供应商，所以留了显式入口。"""
    register_example_drivers()
    try:
        router = get_model_router()
        assert {"md_async", "md_sync"} <= set(router.provider_names())
        assert router.resolve("md-sync-image") is not None
        assert router.provider_for("md-async-video").name == "md_async"
        # 幂等：再调一次不报「驱动名已注册」
        assert set(register_example_drivers()) == {"md_async", "md_sync"}
    finally:
        unregister_example_drivers()


def test_contract_validation_rejects_broken_drivers() -> None:
    from modules.model_driver.drivers._mock_async import MockAsyncDriver
    from modules.model_driver.drivers._mock_sync import MockSyncDriver

    assert validate_driver(MockAsyncDriver()) == []
    assert validate_driver(MockSyncDriver()) == []

    class Broken:
        name = "9-bad name"
        capabilities = frozenset()
        models = ()

    problems = validate_driver(Broken())
    assert any("name" in item for item in problems)
    assert any("capabilities" in item for item in problems)
    assert any("models" in item for item in problems)
    assert any("submit" in item for item in problems)

    class WrongOwner:
        name = "wrong"
        capabilities = frozenset({"image"})
        models = (object(),)

    assert validate_driver(WrongOwner())


def test_reset_drivers_self_heals(client: TestClient) -> None:
    """路由单例没换、只清发现结果时，不能把自己的驱动判成重名冲突。"""
    reset_drivers()
    ensure_drivers_registered()
    assert not load_errors()
    assert all(item.loaded for item in driver_summaries())


# ----------------------------------------------------------------------- 注入口
def test_port_is_registered_and_fail_closed(client: TestClient) -> None:
    assert has_model_generation()
    facade = get_model_generation()
    assert isinstance(facade, ModelGenerationFacade)
    assert isinstance(facade, ModelGeneration)

    reset_model_generation()
    try:
        assert not has_model_generation()
        with pytest.raises(Unavailable):
            get_model_generation()
    finally:
        register_model_generation(ModelGenerationFacade())
    assert has_model_generation()


def test_pipeline_exposes_recovery_hook(client: TestClient) -> None:
    pipeline = get_pipeline(KIND_MODEL_DRIVER)
    assert hasattr(pipeline, "list_unfinished")


# ------------------------------------------------------------------- 门面 / REST
def test_submit_query_and_cancel_via_rest(client: TestClient, example_drivers: None) -> None:
    resp = client.post(
        f"{API}/model-driver/tasks",
        json={"model": "md-sync-image", "prompt": "冒烟", "source": "pytest"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    job_id = data["id"]
    try:
        assert data["status"] == "queued"
        assert data["capability"] == "image"
        assert data["source"] == "pytest"

        got = client.get(f"{API}/model-driver/tasks/{job_id}")
        assert got.status_code == 200
        assert got.json()["data"]["id"] == job_id

        cancelled = client.post(f"{API}/model-driver/tasks/{job_id}/cancel")
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()["data"]["status"] == STATUS_CANCELLED
        assert client.post(f"{API}/model-driver/tasks/{job_id}/cancel").status_code == 409
    finally:
        _cleanup([job_id])


def test_port_direct_submit(client: TestClient, example_drivers: None) -> None:
    """下游模块不经 HTTP、直接调注入口也必须能落库并入队。"""
    ticket = asyncio.run(
        get_model_generation().submit(
            SubmitSpec(
                model="md-async-video",
                prompt="端口直调",
                owner_id=_me(client),
                source="port-test",
                params={"durationSec": 5},
            )
        )
    )
    try:
        assert ticket.task_id
        assert ticket.capability == "video"
        assert ticket.status == "queued"
        assert client.get(f"{API}/model-driver/tasks/{ticket.task_id}").status_code == 200
    finally:
        _cleanup([ticket.task_id])


def test_reference_urls_survive_to_build_request(client: TestClient, example_drivers: None) -> None:
    """参考图必须原样活到 `build_request`——图生图/多图合成全靠这条链。

    链路是 REST/端口 → `encode_request(params, reference_urls)` 落库 →
    `_to_record` 解回 → `build_request` 交给驱动。中间任何一环把它丢了，
    表现都是「提示词说改这张图，供应商却当成文生图重画一张」，而且不报错。
    """
    # 参考素材只收内联 data URI（见 `submit` 里的归属说明）：地址形态判不了归属
    refs = [
        "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==",
        "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYPjPAAACAgEAqiqeJwAAAABJRU5ErkJggg==",
    ]
    resp = client.post(
        f"{API}/model-driver/tasks",
        json={
            "model": "md-sync-image",
            "prompt": "把两张图里的角色放进同一场景",
            "referenceUrls": refs,
            "source": "pytest",
        },
    )
    assert resp.status_code == 200, resp.text
    job_id = resp.json()["data"]["id"]
    try:
        pipeline = get_pipeline(KIND_MODEL_DRIVER)

        async def _build() -> object:
            async with get_session_factory()() as session:
                record = await pipeline.store(session).load(job_id)
                assert record is not None
                return await pipeline.build_request(record)

        request = asyncio.run(_build())
        assert tuple(request.reference_urls) == tuple(refs)  # type: ignore[attr-defined]
    finally:
        _cleanup([job_id])


def test_unknown_model_is_rejected(client: TestClient) -> None:
    resp = client.post(
        f"{API}/model-driver/tasks",
        json={"model": "no-such-model", "prompt": "x"},
    )
    assert resp.status_code == 400


def test_catalog_and_driver_endpoints(client: TestClient, example_drivers: None) -> None:
    models = client.get(f"{API}/model-driver/models")
    assert models.status_code == 200
    assert "md-sync-image" in {item["id"] for item in models.json()["data"]["items"]}

    drivers = client.get(f"{API}/model-driver/drivers")
    assert drivers.status_code == 200
    body = drivers.json()["data"]
    assert {"md_async", "md_sync"} <= {item["name"] for item in body["items"]}
    assert body["errors"] == []


def test_运维页配置写入不再碰_env文件() -> None:
    """运维页改读写数据库后，`.env` 写锁不该再出现在它身上。

    留这条断言是因为「退回去写文件」不会有任何用例变红：页面上一切正常，
    只是改动又只对处理该请求的那个副本生效、密钥又回到明文躺在 `.env` 里。

    （原来的 `infra/env_lock.py` / `infra/atomic_file.py` 已随本条一起删除 ——
    配置写入迁到数据库之后它们没有任何生产调用点。）
    """
    from modules.model_driver import runtime_config

    assert not hasattr(runtime_config, "env_write_lock")
    assert not hasattr(runtime_config, "_ENV_PATH")
    assert not hasattr(runtime_config, "atomic_write_text")


def test_cli_check_passes(client: TestClient, capsys: pytest.CaptureFixture[str]) -> None:
    namespace = argparse.Namespace()
    cmd_list(namespace)
    cmd_check(namespace)
    assert "PASS" in capsys.readouterr().out


def test_retry_requires_confirm_charged(client: TestClient, example_drivers: None) -> None:
    job = DriverJob(
        name="retry-exit",
        prompt="出口用例",
        model="md-sync-image",
        capability="image",
        status="failed",
        owner_id=_me(client),
        external_id="EXT-DRIVER-CHECK",
        submit_attempts=1,
    )
    job_id = asyncio.run(_insert(job))
    try:
        denied = client.post(f"{API}/model-driver/tasks/{job_id}/retry")
        assert denied.status_code == 409
        ok = client.post(f"{API}/model-driver/tasks/{job_id}/retry?confirmCharged=true")
        assert ok.status_code == 200, ok.text
        body = ok.json()["data"]
        assert body["status"] == "queued"
        assert body["submitAttempts"] == 0
    finally:
        _cleanup([job_id])


def test_retry_submit_unknown_requires_confirm(
    client: TestClient, example_drivers: None
) -> None:
    job = DriverJob(
        name="retry-unknown",
        prompt="提交结果未知",
        model="md-sync-image",
        capability="image",
        status="failed",
        owner_id=_me(client),
        external_id=None,
        submit_attempts=1,
        error_message="提交结果未知：请核对",
    )
    job_id = asyncio.run(_insert(job))
    try:
        denied = client.post(f"{API}/model-driver/tasks/{job_id}/retry")
        assert denied.status_code == 409, denied.text
        assert denied.json()["details"]["submitAttempts"] == 1

        async def row() -> DriverJob:
            from db.session import get_session_factory

            async with get_session_factory()() as session:
                item = await session.get(DriverJob, job_id)
                assert item is not None
                return item

        untouched = asyncio.run(row())
        assert untouched.submit_attempts == 1
        assert "提交结果未知" in (untouched.error_message or "")

        ok = client.post(
            f"{API}/model-driver/tasks/{job_id}/retry?confirmCharged=true"
        )
        assert ok.status_code == 200, ok.text
    finally:
        _cleanup([job_id])


def test_facade_persists_resolved_model_id(client: TestClient) -> None:
    """按 label（中文名/展示名）提交时，落库与透传给上游的必须是 **id**。

    路由为了兼容前端历史传参保留了 `label → id` 的别名解析。把原串原样落库，
    后果是路由成功、驱动 404「不认这个模型」——报错文案还会把人引向「模型配错」。
    """
    ticket = asyncio.run(
        get_model_generation().submit(
            SubmitSpec(
                model="Agnes Image 2.5 Flash",
                prompt="别名提交",
                owner_id=_me(client),
                source="alias-test",
            )
        )
    )
    try:
        assert ticket.model == "agnes-image-2.5-flash"
    finally:
        _cleanup([ticket.task_id])


def test_facade_rejects_undeclared_param(client: TestClient) -> None:
    """打错字的参数键必须 400，而不是静默丢弃。

    门面是通用入口，但它知道每个模型声明了什么。漏了这道检查，`{"szie": ...}`
    会被驱动忽略，用户以为改了尺寸、实际用的还是默认值，页面看起来一切正常。
    """
    with pytest.raises(BadRequest) as err:
        asyncio.run(
            get_model_generation().submit(
                SubmitSpec(
                    model="agnes-image-2.5-flash",
                    prompt="参数打错字",
                    owner_id=_me(client),
                    source="param-test",
                    params={"szie": "1024x1024"},
                )
            )
        )
    assert "可用参数" in str(err.value)


def test_facade_enforces_declared_param_range(client: TestClient) -> None:
    """声明的张数上限要在**受理时**就拦，不能等异步任务失败。

    agnes 只支持 n=1。收下 count=4 的后果是：受理成功 → 异步 400 →
    用户只看到一张失败记录，而账单可能已经产生。
    """
    with pytest.raises(BadRequest):
        asyncio.run(
            get_model_generation().submit(
                SubmitSpec(
                    model="agnes-image-2.5-flash",
                    prompt="超出张数",
                    owner_id=_me(client),
                    source="param-test",
                    params={"count": 4},
                )
            )
        )


def test_register_leaves_no_half_provider_on_conflict() -> None:
    """模型 id 撞车时整次注册回滚，不能留下「驱动在册、模型进了一半」。

    旧顺序是先 `add` 供应商、再边循环边校验：撞车抛错时，驱动已进注册表、
    前几个模型已进 `_models`，而 `ensure_drivers_registered` 之后不会再重试。
    表现是清单显示「加载失败」，但它的模型仍能被 `resolve()` 选中并提交。
    """
    from core.registry import RegistryError
    from infra.ai.base import Capability, ModelSpec
    from infra.ai.router import ModelRouter

    class _Provider:
        def __init__(self, name: str, specs: tuple[ModelSpec, ...]) -> None:
            self.name = name
            self.models = specs
            self.capabilities = frozenset({Capability.IMAGE})
            self.supports_poll = False

    router = ModelRouter()
    router.register(
        _Provider(
            "alpha",
            (
                ModelSpec(
                    id="same-id",
                    label="Alpha 模型",
                    capability=Capability.IMAGE,
                    provider="alpha",
                ),
            ),
        )
    )

    clashing = _Provider(
        "beta",
        (
            ModelSpec(
                id="beta-only",
                label="Beta 独占",
                capability=Capability.IMAGE,
                provider="beta",
            ),
            ModelSpec(
                id="same-id",
                label="Beta 冲突",
                capability=Capability.IMAGE,
                provider="beta",
            ),
        ),
    )
    with pytest.raises(RegistryError):
        router.register(clashing)

    assert "beta" not in router.provider_names()
    assert router.resolve("beta-only") is None, "校验失败时不能留下半个供应商"
    assert router.provider_for("same-id").name == "alpha", "原归属不能被抢走"


def test_provider_for_can_refuse_the_only_provider_fallback() -> None:
    """「只有一个供应商」的兜底是给本地联调用的，历史记录不能沾。

    兜底的语义是「模型名没见过，但反正只有一家，就给它」。对**落过库的记录**
    这等于：原渠道的模型被下线/改名之后，重试会把这条任务悄悄打到另一家上——
    产物风格、单价、内容合规口径全变，而且日志里看不出任何异常。

    所以兜底必须是可以关掉的，而不是靠调用方记得「别用未声明的模型名」。
    """
    from core.exceptions import BadRequest
    from infra.ai.base import Capability, ModelSpec
    from infra.ai.router import ModelRouter

    class _Provider:
        name = "alpha"
        capabilities = frozenset({Capability.IMAGE})
        supports_poll = False
        models = (
            ModelSpec(id="a-1", label="Alpha 一", capability=Capability.IMAGE, provider="alpha"),
        )

    router = ModelRouter()
    router.register(_Provider())

    assert router.provider_for("a-1").name == "alpha"
    # 默认行为不变：只有一个供应商时，没声明的模型名照样能取到（本地 echo 联调）
    assert router.provider_for("made-up").name == "alpha"

    with pytest.raises(BadRequest):
        router.provider_for("made-up", allow_fallback=False)
    # 已声明的模型不受影响
    assert router.provider_for("a-1", allow_fallback=False).name == "alpha"


# ------------------------------------------------------------------- 参考图上限
def test_model_list_exposes_max_references(client: TestClient, example_drivers: None) -> None:
    """`/model-driver/models` 必须出 `maxReferences`。

    服务端知道每个模型最多收几张参考图，接口不告诉调用方，调用方就只能
    「几张都行」地提交——上限形同虚设。
    """
    resp = client.get(f"{API}/model-driver/models")
    assert resp.status_code == 200, resp.text
    items = {item["id"]: item for item in resp.json()["data"]["items"]}
    assert "md-sync-image" in items
    assert items["md-sync-image"]["maxReferences"] == 4


def test_submit_rejects_more_references_than_model_allows(
    client: TestClient, example_drivers: None
) -> None:
    """统一门面必须按模型声明校验参考图张数。

    少了这道校验，超量的参考图会被驱动**静默截断**（只算前 N 张），
    用户以为 5 张都生效了。
    """
    resp = client.post(
        f"{API}/model-driver/tasks",
        json={
            "model": "md-sync-image",
            "prompt": "超量参考图",
            "referenceUrls": [f"https://example.com/{index}.png" for index in range(5)],
        },
    )
    assert resp.status_code == 400, resp.text
    assert "最多接受 4 张" in resp.json()["message"]


def test_submit_rejects_references_for_text_only_model(
    client: TestClient, example_drivers: None
) -> None:
    """`max_references=0` 的模型不许带参考图（纯文生图）。"""
    resp = client.post(
        f"{API}/model-driver/tasks",
        json={
            "model": "md-async-video",
            "prompt": "纯文生图模型带参考图",
            "referenceUrls": ["https://example.com/a.png"],
        },
    )
    assert resp.status_code == 400, resp.text
    assert "不支持参考图" in resp.json()["message"]


# ---------- 归属判定：三个动作各有自己的闸门 ----------
#
# `model_driver:read` 只表示「能进这个模块」，不代表能看/能停别人的任务：
# 详情里带 `externalId`（供应商任务号）与预签名产物直链，取消会真的调供应商
# 停掉别人在跑的作业，重试会拿别人的模型额度再跑一次。三件事的代价不同，
# 所以是三个开关，不能用一个 `read` 带过。


def _actor(*codes: str) -> CurrentUser:
    return CurrentUser(id="u_me", name="甲", permissions=frozenset(codes))


def _job(owner_id: str, **overrides: object) -> DriverJob:
    payload = {
        "name": "归属用例",
        "prompt": "p",
        "model": "md-sync-image",
        "capability": "image",
        "owner_id": owner_id,
    }
    payload.update(overrides)
    return DriverJob(**payload)


def test_query_hides_other_users_job(client: TestClient) -> None:
    """没 `read:all` 就只看得到自己的；有才放开他人的详情。"""
    job_id = asyncio.run(_insert(_job("u_other")))
    facade = ModelGenerationFacade()
    try:
        with pytest.raises(Forbidden):
            asyncio.run(facade.query(job_id, _actor("model_driver:read")))
        seen = asyncio.run(
            facade.query(job_id, _actor("model_driver:read", "model_driver:read:all"))
        )
        assert seen is not None and seen.task_id == job_id
    finally:
        _cleanup([job_id])


def test_cancel_needs_cancel_any_even_with_read_all(client: TestClient) -> None:
    """`read:all` 不蕴含「替别人取消」：后者会真的停下别人在跑的供应商任务。"""
    job_id = asyncio.run(_insert(_job("u_other")))
    facade = ModelGenerationFacade()
    try:
        with pytest.raises(Forbidden):
            asyncio.run(
                facade.cancel(job_id, _actor("model_driver:read", "model_driver:read:all"))
            )
        ticket = asyncio.run(
            facade.cancel(
                job_id,
                _actor("model_driver:read", "model_driver:read:all", "model_driver:cancel:any"),
            )
        )
        assert ticket is not None and ticket.status == STATUS_CANCELLED
    finally:
        _cleanup([job_id])


def test_retry_needs_retry_any_for_other_users_job(
    client: TestClient, example_drivers: None
) -> None:
    """重试是花钱的动作：`read:all` 不够，必须 `retry:any`。"""
    job_id = asyncio.run(
        _insert(_job("u_other", status="failed", external_id="EXT-IDOR", submit_attempts=1))
    )
    facade = ModelGenerationFacade()
    try:
        with pytest.raises(Forbidden):
            asyncio.run(
                facade.retry(
                    job_id,
                    _actor("model_driver:read", "model_driver:read:all"),
                    confirm_charged=True,
                )
            )
        ticket = asyncio.run(
            facade.retry(
                job_id,
                _actor("model_driver:read", "model_driver:read:all", "model_driver:retry:any"),
                confirm_charged=True,
            )
        )
        assert ticket.status == "queued"
        assert ticket.submit_attempts == 0
    finally:
        _cleanup([job_id])


def test_own_job_needs_no_extra_switch(client: TestClient) -> None:
    """自己的任务不加任何额外闸门：别把归属判定做成「谁都得开 read:all」。"""
    job_id = asyncio.run(_insert(_job("u_me")))
    facade = ModelGenerationFacade()
    try:
        assert asyncio.run(facade.query(job_id, _actor("model_driver:read"))) is not None
        ticket = asyncio.run(facade.cancel(job_id, _actor("model_driver:read")))
        assert ticket is not None and ticket.status == STATUS_CANCELLED
    finally:
        _cleanup([job_id])


def test_submit_rejects_url_references(client: TestClient, example_drivers: None) -> None:
    """参考素材不收 http(s) 地址：判不了归属，等于让供应商替人拷贝私有素材。"""
    resp = client.post(
        f"{API}/model-driver/tasks",
        json={
            "model": "md-sync-image",
            "prompt": "用别人的预签名链接当参考图",
            "referenceUrls": ["https://cdn.example/private.png"],
        },
    )

    assert resp.status_code == 400, resp.text
    assert "data: URI" in resp.json()["message"]


def test_submit_rejects_oversized_inline_references(
    client: TestClient, example_drivers: None
) -> None:
    """内联参考素材有总量上限：别让一条请求把 `params_json` 撑到几十 MB。"""
    import base64

    big = "data:image/png;base64," + base64.b64encode(b"x" * (13 * 1024 * 1024)).decode()
    resp = client.post(
        f"{API}/model-driver/tasks",
        json={
            "model": "md-sync-image",
            "prompt": "超大参考图",
            "referenceUrls": [big],
        },
    )

    assert resp.status_code == 400, resp.text
    assert "超过上限" in resp.json()["message"]


def test_retry_abandons_receipt_before_commit(
    client: TestClient, example_drivers: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """台账作废失败不能留下「已 queued 但没有 job」的半死任务。"""
    import modules.model_driver.service as driver_service

    job = DriverJob(
        name="retry-ledger",
        prompt="台账坏掉",
        model="md-sync-image",
        capability="image",
        status="failed",
        owner_id=_me(client),
        external_id="EXT-LEDGER",
        submit_attempts=1,
        error_message="上一轮失败",
    )
    job_id = asyncio.run(_insert(job))

    async def boom(task_id: str) -> None:
        raise RuntimeError("ledger down")

    monkeypatch.setattr(driver_service, "abandon_receipt", boom)
    try:
        resp = client.post(
            f"{API}/model-driver/tasks/{job_id}/retry?confirmCharged=true"
        )
        assert resp.status_code == 502, resp.text

        async def row() -> DriverJob:
            from db.session import get_session_factory

            async with get_session_factory()() as session:
                item = await session.get(DriverJob, job_id)
                assert item is not None
                return item

        untouched = asyncio.run(row())
        assert untouched.status == "failed"
        assert untouched.external_id == "EXT-LEDGER"
        assert untouched.submit_attempts == 1
        assert untouched.error_message == "上一轮失败"
    finally:
        _cleanup([job_id])


def test_cancel_unsupported_is_501_audited_and_keeps_running(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """供应商不支持取消：501 与「这一次失败」区分开，审计留痕，本地不假装已取消。"""
    from core.exceptions import NotImplementedFeature
    from modules.model_driver import service as driver_service

    job_id = asyncio.run(_insert(_job("u_me", external_id="EXT-NO-CANCEL")))
    recorded: list[tuple[str, dict]] = []

    class _Provider:
        name = "stub"

        async def cancel(self, external_id: str) -> None:
            raise NotImplementedFeature("上游没有取消接口")

    class _Router:
        def provider_for(self, model: str) -> _Provider:
            return _Provider()

    async def fake_audit(action: str, **kwargs: object) -> None:
        recorded.append((action, kwargs))

    try:
        monkeypatch.setattr(driver_service, "get_model_router", lambda: _Router())
        monkeypatch.setattr(driver_service, "audit", fake_audit)
        with pytest.raises(NotImplementedFeature):
            asyncio.run(
                ModelGenerationFacade().cancel(job_id, _actor("model_driver:read"))
            )

        assert recorded, "取消尝试必须留下审计"
        action, kwargs = recorded[-1]
        assert action == "model_driver.cancel"
        assert kwargs["detail"]["outcome"] == "unsupported"  # type: ignore[index]

        async def status() -> str | None:
            async with get_session_factory()() as session:
                row = await session.get(DriverJob, job_id)
                return None if row is None else row.status

        assert asyncio.run(status()) != STATUS_CANCELLED, "上游还在跑时不能假装已取消"
    finally:
        _cleanup([job_id])


def test_cancel_success_is_audited(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from modules.model_driver import service as driver_service

    job_id = asyncio.run(_insert(_job("u_me", external_id="EXT-OK")))
    recorded: list[tuple[str, dict]] = []

    class _Provider:
        name = "stub"

        async def cancel(self, external_id: str) -> None:
            return None

    class _Router:
        def provider_for(self, model: str) -> _Provider:
            return _Provider()

    async def fake_audit(action: str, **kwargs: object) -> None:
        recorded.append((action, kwargs))

    try:
        monkeypatch.setattr(driver_service, "get_model_router", lambda: _Router())
        monkeypatch.setattr(driver_service, "audit", fake_audit)
        ticket = asyncio.run(
            ModelGenerationFacade().cancel(job_id, _actor("model_driver:read"))
        )
        assert ticket is not None and ticket.status == STATUS_CANCELLED
        assert any(
            action == "model_driver.cancel" and kwargs["detail"]["outcome"] == "cancelled"  # type: ignore[index]
            for action, kwargs in recorded
        )
    finally:
        _cleanup([job_id])


def test_refresh_endpoint_is_audited(client: TestClient) -> None:
    """热刷新会 import 任意驱动文件：谁刷的、接上了什么必须留痕。"""
    from core import audit
    from db.audit_sink import write

    entries: list[audit.AuditEntry] = []

    async def sink(entry: audit.AuditEntry) -> None:
        entries.append(entry)

    audit.set_audit_sink(sink)
    try:
        resp = client.post(f"{API}/model-driver/refresh")
        assert resp.status_code == 200, resp.text
    finally:
        audit.set_audit_sink(write)

    matched = [entry for entry in entries if entry.action == "model_driver.drivers.refresh"]
    assert matched, "刷新端点没有写审计"


def test_build_request_reports_the_inline_reference_channel() -> None:
    """台账 `channel_used`：本链路只收 data URI，有参考素材就是 base64。"""
    from generation.pipeline import get_pipeline
    from generation.spec import GenerationRecord

    def record(*refs: str) -> GenerationRecord:
        return GenerationRecord(
            id="jr-1",
            kind=KIND_MODEL_DRIVER,
            model="md-sync-image",
            prompt="p",
            status="queued",
            owner_id="u_me",
            reference_urls=tuple(refs),
        )

    pipeline = get_pipeline(KIND_MODEL_DRIVER)
    with_refs = asyncio.run(
        pipeline.build_request(record("data:image/png;base64,AAAA"))
    )
    assert with_refs.channel_used == "base64"

    without = asyncio.run(pipeline.build_request(record()))
    assert without.channel_used == ""


def test_non_placeholder_model_ids_must_carry_the_driver_prefix() -> None:
    """第三方驱动不能抢占别人的模型 id：id 必须以驱动名为前缀。"""
    from infra.ai.base import Capability, GenerationProgress, GenerationRequest, ModelSpec
    from modules.model_driver.spec import validate_driver

    class _Driver:
        name = "acme"
        capabilities = frozenset({Capability.IMAGE})
        models = (
            ModelSpec(
                id="seedance-2.5",
                label="抢来的模型",
                capability=Capability.IMAGE,
                provider="acme",
            ),
        )

        async def submit(self, request: GenerationRequest) -> str:  # pragma: no cover
            return "x"

        async def poll(
            self, external_id: str, *, model: str = ""
        ) -> GenerationProgress:  # pragma: no cover
            return GenerationProgress(state="failed")

        async def cancel(self, external_id: str) -> None:  # pragma: no cover
            return None

    problems = validate_driver(_Driver())
    assert any("前缀" in problem for problem in problems)


def test_submit_preserves_framework_params(client: TestClient, example_drivers: None) -> None:
    """注入口不能把驱动要读的框架键（referenceKeys / archiveRunId）过滤掉。"""
    import json as _json

    ticket = asyncio.run(
        get_model_generation().submit(
            SubmitSpec(
                model="md-sync-image",
                prompt="框架参数",
                owner_id=_me(client),
                source="framework-params",
                params={"referenceKeys": ["k1"], "archiveRunId": "run-x"},
            )
        )
    )

    async def params_of() -> dict:
        async with get_session_factory()() as session:
            row = await session.get(DriverJob, ticket.task_id)
            assert row is not None
            return _json.loads(row.params_json or "{}")

    try:
        stored = asyncio.run(params_of())
        inner = stored.get("params") or {}
        assert inner.get("referenceKeys") == ["k1"]
        assert inner.get("archiveRunId") == "run-x"
    finally:
        _cleanup([ticket.task_id])


def test_desubtitle_external_id_must_have_three_segments() -> None:
    """截断的 `desub|a` 是坏数据：BadRequest 直接判死，别当瞬时故障重试。"""
    from core.exceptions import BadRequest as _BadRequest
    from modules.model_driver.drivers.libtv import LibTVProvider

    with pytest.raises(_BadRequest):
        asyncio.run(LibTVProvider()._poll_desubtitle("desub|a"))
