"""模板发布闸的 seam：三档检查矩阵与顺序。

这些用例只穿过 `review_draft` / `review_publish`，不碰 HTTP；HTTP 接线由
`test_template_spec_api.py` 等端点用例覆盖。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

import modules.template_pack.spec_catalog as spec_catalog
import modules.template_pack.spec_gate as spec_gate
from core.ports.library_lookup import (
    LibraryAssetKind,
    LibraryAssetRef,
    LibraryAssetState,
    LibraryTextRef,
    LibraryVisibility,
)
from core.ports.model_generation import ModelSummary
from core.reference_limits import ReferenceDuration
from modules.template_pack.spec_gate import review_draft, review_publish
from modules.template_pack.spec_schema import TemplateSpecIn

MODEL = "fake/image"
ACTOR = SimpleNamespace(id="actor-1")


class FakeModels:
    def __init__(
        self,
        *,
        capability: str = "image",
        max_references: int = 5,
        reference_durations: dict[str, ReferenceDuration] | None = None,
        extra_models: tuple[ModelSummary, ...] = (),
    ) -> None:
        self._model = ModelSummary(
            id=MODEL,
            label="Fake Image",
            capability=capability,
            provider="fake",
            max_references=max_references,
            reference_durations=reference_durations or {},
        )
        self._extra = extra_models

    def models(self, capability: str = "") -> tuple[ModelSummary, ...]:
        items = (self._model, *self._extra)
        if not capability:
            return items
        return tuple(item for item in items if item.capability == capability)


class FakeLookup:
    def __init__(
        self,
        *,
        refs: dict[str, LibraryAssetRef] | None = None,
        texts: dict[str, LibraryTextRef] | None = None,
        readable: set[str] | None = None,
    ) -> None:
        self.refs = refs or {}
        self.texts = texts or {}
        self.readable = readable if readable is not None else set(self.refs) | set(self.texts)

    async def get_many(self, session, asset_ids):  # noqa: ANN001
        return {key: value for key, value in self.refs.items() if key in asset_ids}

    async def readable_ids(self, session, actor, asset_ids):  # noqa: ANN001
        return {item for item in asset_ids if item in self.readable}

    async def read_text_many(self, session, actor, asset_ids):  # noqa: ANN001
        return {
            key: value
            for key, value in self.texts.items()
            if key in asset_ids and key in self.readable
        }


def _payload(
    *,
    prompt: str = "主图 {{slot:hero}}",
    slots: list[dict] | None = None,
    model: str = MODEL,
    allowed_models: list[str] | None = None,
) -> TemplateSpecIn:
    data: dict = {
        "key": "gate-test",
        "name": "发布闸测试",
        "model": model,
        "params": {},
        "prompt": prompt,
        "slots": slots
        or [
            {
                "key": "hero",
                "type": "image",
                "binding": "user",
                "tagIds": ["tag-1"],
                "minCount": 1,
                "maxCount": 1,
                "position": 0,
                "label": "主图",
            }
        ],
    }
    if allowed_models is not None:
        data["allowedModels"] = allowed_models
    return TemplateSpecIn.model_validate(data)


def _fixed_video_payload(
    *,
    slots: list[dict] | None = None,
    prompt: str = "看 {{slot:clip}}",
    model: str = MODEL,
    allowed_models: list[str] | None = None,
) -> TemplateSpecIn:
    return _payload(
        prompt=prompt,
        slots=slots
        or [
            {
                "key": "clip",
                "type": "video",
                "binding": "fixed",
                "assetId": "v-1",
                "position": 0,
                "label": "参考视频",
            }
        ],
        model=model,
        allowed_models=allowed_models,
    )


def _video_ref(
    asset_id: str,
    *,
    duration_ms: int | None,
    name: str = "原片.mp4",
) -> LibraryAssetRef:
    return LibraryAssetRef(
        id=asset_id,
        owner_id="actor-1",
        kind=LibraryAssetKind.VIDEO,
        name=name,
        state=LibraryAssetState.ACTIVE,
        visibility=LibraryVisibility.TEAM,
        duration_ms=duration_ms,
    )


def _image_ref(
    asset_id: str,
    *,
    visibility: LibraryVisibility = LibraryVisibility.TEAM,
    purpose: str = "",
) -> LibraryAssetRef:
    return LibraryAssetRef(
        id=asset_id,
        owner_id="actor-1",
        kind=LibraryAssetKind.IMAGE,
        name="固定图",
        state=LibraryAssetState.ACTIVE,
        visibility=visibility,
        purpose=purpose,
    )


def _text_ref(asset_id: str, content: str) -> LibraryTextRef:
    return LibraryTextRef(
        id=asset_id,
        name="固定文案",
        version=1,
        sha256="sha",
        content=content,
        size_bytes=len(content.encode()),
    )


@pytest.fixture(autouse=True)
def _fake_ports(monkeypatch: pytest.MonkeyPatch) -> FakeLookup:
    lookup = FakeLookup()
    monkeypatch.setattr(spec_catalog, "get_model_generation", lambda: FakeModels())
    monkeypatch.setattr(spec_gate, "get_library_lookup", lambda: lookup)
    return lookup


def test_draft允许超长_发布拒绝() -> None:
    # image 能力上限 2000；草稿可以先把作者的长文存下来，发布前必须拦住。
    payload = _payload(prompt="长" * 2100 + " {{slot:hero}}")
    draft = asyncio.run(review_draft(None, ACTOR, payload))
    publish = asyncio.run(review_publish(None, ACTOR, payload))

    assert draft.ok
    assert not publish.ok
    assert publish.blockers[0].code == "not_executable"
    assert "超过执行层上限" in publish.blockers[0].message


def test_固定文本内联后超长_发布拒绝() -> None:
    # 原文只有一小段引用；固定文本内联后才超上限，顺序错了就会放行。
    payload = _payload(
        prompt="开头 {{slot:txt}}",
        slots=[
            {
                "key": "txt",
                "type": "text",
                "binding": "fixed",
                "refMode": "attachment",
                "assetId": "text-1",
                "position": 0,
                "label": "固定文案",
            }
        ],
    )
    spec_gate.get_library_lookup = lambda: FakeLookup(  # type: ignore[assignment]
        texts={"text-1": _text_ref("text-1", "长" * 2100)}
    )

    draft = asyncio.run(review_draft(None, ACTOR, payload))
    publish = asyncio.run(review_publish(None, ACTOR, payload))

    assert draft.ok
    assert not publish.ok
    assert publish.blockers[0].code == "not_executable"


def test_固定文案正文带占位符_发布拒绝() -> None:
    """固定文案的正文里带 `{{…}}` → 发布必须拒。

    固定文案在发布时被抄进提示词，正文里的 `{{slot:hero}}` 会被当成真引用：
    指向的槽位可能压根不存在 → 模板「能发布、谁都编译不了」——发布闸放行并冻结
    快照，之后每次编译都抛「引用了不存在的槽位」，而提示词里从来没有那个字样。
    """
    payload = _payload(
        prompt="开头 {{slot:txt}}",
        slots=[
            {
                "key": "txt",
                "type": "text",
                "binding": "fixed",
                "refMode": "attachment",
                "assetId": "text-1",
                "position": 0,
                "label": "固定文案",
            }
        ],
    )
    spec_gate.get_library_lookup = lambda: FakeLookup(  # type: ignore[assignment]
        texts={"text-1": _text_ref("text-1", "正文里带 {{slot:hero}} 字样")}
    )

    publish = asyncio.run(review_publish(None, ACTOR, payload))

    assert not publish.ok, "正文带占位符的固定文案被发布了"
    assert publish.blockers[0].code == "fixed_text_placeholder"
    assert "占位符" in publish.blockers[0].message


def test_发布要求固定素材全员可读_草稿只要求作者可读() -> None:
    payload = _payload(
        prompt="主图 {{slot:hero}}",
        slots=[
            {
                "key": "hero",
                "type": "image",
                "binding": "fixed",
                "assetId": "private-1",
                "position": 0,
                "label": "主图",
            }
        ],
    )
    lookup = FakeLookup(
        refs={
            "private-1": _image_ref(
                "private-1", visibility=LibraryVisibility.PERSONAL
            )
        }
    )
    spec_gate.get_library_lookup = lambda: lookup  # type: ignore[assignment]

    assert asyncio.run(review_draft(None, ACTOR, payload)).ok
    report = asyncio.run(review_publish(None, ACTOR, payload))
    assert not report.ok
    assert report.blockers[0].code == "fixed_asset_unreadable"
    assert "只有你自己能看到" in report.blockers[0].message


def test_发布阻塞保留结构化_details(monkeypatch: pytest.MonkeyPatch) -> None:
    """经 gate 转成 HTTP 400 后，`details` 不能只剩一句话。"""

    class LockedModels(FakeModels):
        def __init__(self) -> None:
            super().__init__()
            self._model = ModelSummary(
                id=MODEL,
                label="Fake Image",
                capability="image",
                provider="fake",
                max_references=5,
                param_schema={
                    "quality": {"label": "质量", "userSelectable": True}
                },
            )

    monkeypatch.setattr(spec_catalog, "get_model_generation", lambda: LockedModels())
    payload = _payload().model_copy(update={"params": {"quality": "hd"}})

    report = asyncio.run(review_draft(None, ACTOR, payload))

    assert not report.ok
    assert report.blockers[0].code == "model_invalid"
    assert report.blockers[0].details == {"userSelectableParams": ["quality"]}


def test_草稿也拦固定文本读不到() -> None:
    payload = _payload(
        prompt="开头 {{slot:txt}}",
        slots=[
            {
                "key": "txt",
                "type": "text",
                "binding": "fixed",
                "refMode": "attachment",
                "assetId": "text-1",
                "position": 0,
                "label": "固定文案",
            }
        ],
    )
    spec_gate.get_library_lookup = lambda: FakeLookup(texts={})  # type: ignore[assignment]

    report = asyncio.run(review_draft(None, ACTOR, payload))
    assert not report.ok
    assert report.blockers[0].code == "fixed_text_unreadable"


def test_text_optional_slot_does_not_require_fallback() -> None:
    """文本可选槽位不参与 Mixed 编号，发布闸不该要求「未选时文案」。"""
    from modules.template_pack.spec_gate import (
        _check_optional_slots_have_fallback,
        to_core,
    )

    payload = _payload(
        prompt="A {{slot:brief}} B {{slot:brief}}",
        slots=[
            {
                "key": "brief",
                "type": "text",
                "binding": "user",
                "minCount": 0,
                "maxCount": 1,
                "position": 0,
                "label": "文案",
            }
        ],
    )
    _check_optional_slots_have_fallback(to_core(payload))  # 不抛即通过


# --------------------------------------------------------------- T2.3 固定槽位时长


def test_固定视频超过模型参考时长_草稿与发布都拦(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        spec_catalog,
        "get_model_generation",
        lambda: FakeModels(
            capability="video",
            reference_durations={"video": ReferenceDuration(1.0, 30.0, 30.0)},
        ),
    )
    monkeypatch.setattr(
        spec_gate,
        "get_library_lookup",
        lambda: FakeLookup(refs={"v-1": _video_ref("v-1", duration_ms=31_000)}),
    )
    payload = _fixed_video_payload()

    draft = asyncio.run(review_draft(None, ACTOR, payload))
    publish = asyncio.run(review_publish(None, ACTOR, payload))

    for report in (draft, publish):
        assert not report.ok
        assert report.blockers[0].code == "fixed_asset_duration"
        message = report.blockers[0].message
        assert "模型 Fake Image 的槽位「参考视频」：" in message
        assert "时长超过 30 秒" in message
        assert "实测 31 秒" in message


def test_固定视频在模型参考时长内_发布通过(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        spec_catalog,
        "get_model_generation",
        lambda: FakeModels(
            capability="video",
            reference_durations={"video": ReferenceDuration(1.0, 30.0, 30.0)},
        ),
    )
    monkeypatch.setattr(
        spec_gate,
        "get_library_lookup",
        lambda: FakeLookup(refs={"v-1": _video_ref("v-1", duration_ms=21_550)}),
    )

    report = asyncio.run(review_publish(None, ACTOR, _fixed_video_payload()))

    assert report.ok, [blocker.message for blocker in report.blockers]


def test_未声明秒数的模型固定视频回退15秒(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        spec_catalog,
        "get_model_generation",
        lambda: FakeModels(capability="video"),
    )
    monkeypatch.setattr(
        spec_gate,
        "get_library_lookup",
        lambda: FakeLookup(refs={"v-1": _video_ref("v-1", duration_ms=21_550)}),
    )
    payload = _fixed_video_payload()
    report = asyncio.run(review_publish(None, ACTOR, payload))
    assert not report.ok
    assert report.blockers[0].code == "fixed_asset_duration"
    assert "时长超过 15 秒" in report.blockers[0].message

    monkeypatch.setattr(
        spec_gate,
        "get_library_lookup",
        lambda: FakeLookup(refs={"v-1": _video_ref("v-1", duration_ms=8_000)}),
    )
    assert asyncio.run(review_publish(None, ACTOR, payload)).ok


def test_允许模型清单取最严(monkeypatch: pytest.MonkeyPatch) -> None:
    loose_b = ModelSummary(
        id="fake-video-b",
        label="Fake Video B",
        capability="video",
        provider="fake",
        max_references=5,
    )
    monkeypatch.setattr(
        spec_catalog,
        "get_model_generation",
        lambda: FakeModels(
            capability="video",
            reference_durations={"video": ReferenceDuration(1.0, 30.0, 30.0)},
            extra_models=(loose_b,),
        ),
    )
    monkeypatch.setattr(
        spec_gate,
        "get_library_lookup",
        lambda: FakeLookup(refs={"v-1": _video_ref("v-1", duration_ms=21_550)}),
    )
    payload = _fixed_video_payload(allowed_models=["fake-video-b"])

    report = asyncio.run(review_publish(None, ACTOR, payload))
    assert not report.ok
    assert report.blockers[0].code == "fixed_asset_duration"
    assert "时长超过 15 秒" in report.blockers[0].message
    assert "Fake Video B" in report.blockers[0].message

    strict_b = ModelSummary(
        id="fake-video-b",
        label="Fake Video B",
        capability="video",
        provider="fake",
        max_references=5,
        reference_durations={"video": ReferenceDuration(1.0, 30.0, 30.0)},
    )
    monkeypatch.setattr(
        spec_catalog,
        "get_model_generation",
        lambda: FakeModels(
            capability="video",
            reference_durations={"video": ReferenceDuration(1.0, 30.0, 30.0)},
            extra_models=(strict_b,),
        ),
    )
    assert asyncio.run(review_publish(None, ACTOR, payload)).ok


def test_固定视频合计超过声明上限(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        spec_catalog,
        "get_model_generation",
        lambda: FakeModels(
            capability="video",
            reference_durations={"video": ReferenceDuration(1.0, 30.0, 30.0)},
        ),
    )
    slots = [
        {
            "key": "a",
            "type": "video",
            "binding": "fixed",
            "assetId": "v-a",
            "position": 0,
            "label": "参考视频A",
        },
        {
            "key": "b",
            "type": "video",
            "binding": "fixed",
            "assetId": "v-b",
            "position": 1,
            "label": "参考视频B",
        },
    ]
    payload = _fixed_video_payload(slots=slots, prompt="看 {{slot:a}} 与 {{slot:b}}")
    refs = {
        "v-a": _video_ref("v-a", duration_ms=16_000, name="a.mp4"),
        "v-b": _video_ref("v-b", duration_ms=16_000, name="b.mp4"),
    }
    monkeypatch.setattr(
        spec_gate, "get_library_lookup", lambda: FakeLookup(refs=refs)
    )

    report = asyncio.run(review_publish(None, ACTOR, payload))
    assert not report.ok
    assert report.blockers[0].code == "fixed_asset_duration"
    assert "总时长不能超过 30 秒（本次合计 32 秒）" in report.blockers[0].message

    refs_ok = {
        "v-a": _video_ref("v-a", duration_ms=10_000, name="a.mp4"),
        "v-b": _video_ref("v-b", duration_ms=10_000, name="b.mp4"),
    }
    monkeypatch.setattr(
        spec_gate, "get_library_lookup", lambda: FakeLookup(refs=refs_ok)
    )
    assert asyncio.run(review_publish(None, ACTOR, payload)).ok


def test_固定视频不足1秒被拦(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        spec_catalog,
        "get_model_generation",
        lambda: FakeModels(
            capability="video",
            reference_durations={"video": ReferenceDuration(1.0, 30.0, 30.0)},
        ),
    )
    monkeypatch.setattr(
        spec_gate,
        "get_library_lookup",
        lambda: FakeLookup(
            refs={"v-1": _video_ref("v-1", duration_ms=500, name="短.mp4")}
        ),
    )

    report = asyncio.run(review_publish(None, ACTOR, _fixed_video_payload()))
    assert not report.ok
    assert report.blockers[0].code == "fixed_asset_duration"
    assert "时长不足 1 秒（实测 0.5 秒）" in report.blockers[0].message


# ------------------------------------------------------------ 帧插槽（截帧换元素）


FRAME_IMAGE_MODEL = "fake-frame-image"


def _frame_image_model(max_references: int = 2) -> ModelSummary:
    return ModelSummary(
        id=FRAME_IMAGE_MODEL,
        label="Fake Frame Image",
        capability="image",
        provider="fake",
        max_references=max_references,
    )


def _frame_models(
    *,
    capability: str = "video",
    max_references: int = 5,
    frame_image_max_refs: int = 2,
) -> FakeModels:
    return FakeModels(
        capability=capability,
        max_references=max_references,
        extra_models=(_frame_image_model(frame_image_max_refs),),
    )


def _frame_payload(
    *,
    prompt: str = "原片 {{slot:clip}} 主图 {{slot:hero}} 帧 {{slot:frame_1}}",
    frame_image_model: str = FRAME_IMAGE_MODEL,
    frame_candidate_count: int = 3,
    model: str = MODEL,
    allowed_models: list[str] | None = None,
    time_sec: float = 2.5,
    target_min_count: int = 1,
    slots: list[dict] | None = None,
) -> TemplateSpecIn:
    if slots is None:
        hero: dict = {
            "key": "hero",
            "type": "image",
            "binding": "user",
            "tagIds": ["tag-1"],
            "minCount": target_min_count,
            "maxCount": 1,
            "position": 1,
            "label": "主图",
        }
        if target_min_count == 0:
            hero["emptyText"] = "没有主图"
            hero["emptyTextFromAnchor"] = True
        slots = [
            {
                "key": "clip",
                "type": "video",
                "binding": "fixed",
                "assetId": "v-1",
                "position": 0,
                "label": "参考视频",
            },
            hero,
            {
                "key": "frame_1",
                "type": "image",
                "binding": "user",
                "minCount": 1,
                "maxCount": 1,
                "position": 2,
                "label": "帧 1",
                "frame": {
                    "videoSlotKey": "clip",
                    "timeSec": time_sec,
                    "targetSlotKeys": ["hero"],
                    "prompt": "把背景换成海边",
                },
            },
        ]
    data: dict = {
        "key": "gate-frame",
        "name": "帧门禁测试",
        "model": model,
        "params": {},
        "prompt": prompt,
        "slots": slots,
        "frameCandidateCount": frame_candidate_count,
        "frameImageModel": frame_image_model,
    }
    if allowed_models is not None:
        data["allowedModels"] = allowed_models
    return TemplateSpecIn.model_validate(data)


def _patch_frame_ports(
    monkeypatch: pytest.MonkeyPatch,
    *,
    models: FakeModels | None = None,
    duration_ms: int | None = 10_000,
) -> None:
    monkeypatch.setattr(
        spec_catalog,
        "get_model_generation",
        lambda: models if models is not None else _frame_models(),
    )
    monkeypatch.setattr(
        spec_gate,
        "get_library_lookup",
        lambda: FakeLookup(refs={"v-1": _video_ref("v-1", duration_ms=duration_ms)}),
    )


def test_含帧模板_无标签帧槽可发布_快照冻结帧配置(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_frame_ports(monkeypatch)
    payload = _frame_payload()

    draft = asyncio.run(review_draft(None, ACTOR, payload))
    publish = asyncio.run(review_publish(None, ACTOR, payload))

    assert draft.ok, [blocker.message for blocker in draft.blockers]
    assert publish.ok, [blocker.message for blocker in publish.blockers]
    snapshot = publish.snapshot
    assert snapshot is not None
    assert snapshot.frame_candidate_count == 3
    assert snapshot.frame_image_model == FRAME_IMAGE_MODEL


def test_含帧模板_帧槽仍需被提示词正文引用(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_frame_ports(monkeypatch)
    payload = _frame_payload(prompt="原片 {{slot:clip}} 主图 {{slot:hero}}")

    draft = asyncio.run(review_draft(None, ACTOR, payload))
    publish = asyncio.run(review_publish(None, ACTOR, payload))

    for report in (draft, publish):
        assert not report.ok
        assert report.blockers[0].code == "required_slot_refs"
        assert "没有引用" in report.blockers[0].message


def test_含帧模板_帧生图模型未选或不可用_发布拦截(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_frame_ports(monkeypatch)
    for bad_model in ("", "fake-no-such-image"):
        payload = _frame_payload(frame_image_model=bad_model)
        report = asyncio.run(review_publish(None, ACTOR, payload))
        assert not report.ok, bad_model
        assert report.blockers[0].code == "frame_config"
        assert "帧生图模型未选择或不可用" in report.blockers[0].message


def test_含帧模板_帧生图模型参考图不足2张_发布拦截(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_frame_ports(
        monkeypatch,
        models=_frame_models(frame_image_max_refs=1),
    )
    payload = _frame_payload()

    report = asyncio.run(review_publish(None, ACTOR, payload))
    assert not report.ok
    assert report.blockers[0].code == "frame_config"
    assert "至少支持 2 张参考图" in report.blockers[0].message


def test_含帧模板_非视频模型_发布拦截(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_frame_ports(monkeypatch, models=_frame_models(capability="image"))
    payload = _frame_payload()

    report = asyncio.run(review_publish(None, ACTOR, payload))
    assert not report.ok
    assert report.blockers[0].code == "frame_config"
    assert "只能使用视频模型" in report.blockers[0].message


def test_含帧模板_帧时间超出固定视频时长_草稿与发布拦截(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_frame_ports(monkeypatch)
    payload = _frame_payload(time_sec=10.2)

    draft = asyncio.run(review_draft(None, ACTOR, payload))
    publish = asyncio.run(review_publish(None, ACTOR, payload))

    for report in (draft, publish):
        assert not report.ok
        assert report.blockers[0].code == "frame_times"
        message = report.blockers[0].message
        assert "帧插槽「帧 1」" in message
        assert "时间点 10.2 秒超出参考视频时长 10 秒" in message


def test_含帧模板_帧时间为时长边界及未知时长_不误拦(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_frame_ports(monkeypatch)
    assert asyncio.run(review_publish(None, ACTOR, _frame_payload(time_sec=10.0))).ok
    assert asyncio.run(review_publish(None, ACTOR, _frame_payload(time_sec=10.04))).ok

    _patch_frame_ports(monkeypatch, duration_ms=None)
    assert asyncio.run(review_publish(None, ACTOR, _frame_payload(time_sec=99.0))).ok


def test_含帧模板_目标参考图槽位必须必填(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_frame_ports(monkeypatch)
    payload = _frame_payload(target_min_count=0)

    draft = asyncio.run(review_draft(None, ACTOR, payload))
    publish = asyncio.run(review_publish(None, ACTOR, payload))

    for report in (draft, publish):
        assert not report.ok
        assert report.blockers[0].code == "spec_invalid"
        assert "被帧插槽引用，必须设为必填" in report.blockers[0].message


def test_含帧模板_容量把帧槽计入模型参考上限(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_frame_ports(monkeypatch, models=_frame_models(max_references=2))
    payload = _frame_payload()

    draft = asyncio.run(review_draft(None, ACTOR, payload))
    publish = asyncio.run(review_publish(None, ACTOR, payload))

    for report in (draft, publish):
        assert not report.ok
        assert report.blockers[0].code == "model_invalid"
        message = report.blockers[0].message
        assert "最多接 2 张参考素材" in message
        assert "要 3 张" in message
