"""生产环境配置守卫：不安全配置必须在启动期炸掉。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
from pydantic import AliasChoices
from pydantic.fields import FieldInfo
from pydantic_settings import BaseSettings

from core.config import Settings

_SAFE_PROD = {
    "app_env": "prod",
    "debug": False,
    "allow_anonymous": False,
    "jwt_secret": "9f" * 32,
    "cors_origins": ["https://studio.example.com"],
}


def _prod(**overrides: object) -> Settings:
    return Settings(**(_SAFE_PROD | overrides))  # type: ignore[arg-type]


def test_safe_prod_boots() -> None:
    settings = _prod()
    assert settings.app_env == "prod"
    assert settings.anonymous_allowed is False


def test_prod_rejects_anonymous() -> None:
    with pytest.raises(ValueError, match="ALLOW_ANONYMOUS"):
        _prod(allow_anonymous=True)


def test_prod_rejects_sample_secret() -> None:
    with pytest.raises(ValueError, match="JWT_SECRET"):
        _prod(jwt_secret="change-me-in-production-please-use-openssl-rand-hex-32")


def test_prod_rejects_short_secret() -> None:
    with pytest.raises(ValueError, match="长度不足"):
        _prod(jwt_secret="short")


def test_prod_rejects_weak_config_secret_key() -> None:
    """主密钥弱 = 拿到库备份就能离线暴力破解全部供应商密钥。

    派生用的 HKDF 没有盐也没有拉伸，口令强度就是全部安全性。
    `JWT_SECRET` 早就有同样的守卫，主密钥却没有 —— 而它护着的正是供应商 API key。
    """
    with pytest.raises(ValueError, match="CONFIG_SECRET_KEY"):
        _prod(config_secret_key="short")


def test_prod_rejects_sample_config_secret_key() -> None:
    """样例值也要挡：`.env.example` 里的占位值最容易被原样抄走。"""
    with pytest.raises(ValueError, match="CONFIG_SECRET_KEY"):
        _prod(config_secret_key="change-me-in-production")


def test_prod_accepts_a_strong_config_secret_key() -> None:
    """够长的主密钥不该被误伤（`app config gen-key` 生成的就是 32 字节 base64）。

    取值必须与 `_SAFE_PROD` 里的 `jwt_secret` 不同 —— 主密钥与 JWT 密钥
    相同是另一条红线（一个泄露同时废掉两样）。
    """
    strong = "a1" * 32
    assert _prod(config_secret_key=strong).config_secret_key == strong


def test_dev_allows_a_short_config_secret_key() -> None:
    """非生产不拦：开发环境用短主密钥是常见做法，不该挡在启动期。"""
    assert Settings(config_secret_key="short").config_secret_key == "short"


def test_prod_rejects_config_secret_key_equal_to_jwt_secret() -> None:
    """主密钥与 JWT 密钥相同 = 一个泄露同时废掉两样。"""
    shared = "9f" * 32
    with pytest.raises(ValueError, match="CONFIG_SECRET_KEY"):
        _prod(jwt_secret=shared, config_secret_key=shared)


def test_prod_error_says_that_changing_the_key_locks_the_old_rows() -> None:
    """换主密钥 = 库里已加密的配置全部解不开 —— 报错必须说这件事。

    HKDF 从口令派生、没有「换密钥再包装」的机制，所以这不是「补一个配置项」，
    是「要把密钥类的配置重新导入一遍」。不说清楚，运维会当成前者。
    """
    with pytest.raises(ValueError, match="解不开"):
        _prod(config_secret_key="short")


def test_prod_rejects_wildcard_cors() -> None:
    with pytest.raises(ValueError, match="CORS_ORIGINS"):
        _prod(cors_origins=["*"])


def test_prod_rejects_debug() -> None:
    with pytest.raises(ValueError, match="DEBUG"):
        _prod(debug=True)


def test_dev_stays_lenient() -> None:
    """dev 不做生产校验，否则本地开发会被卡死。"""
    settings = Settings(app_env="dev", debug=True, allow_anonymous=True)
    assert settings.anonymous_allowed is True


def test_jwt_algorithm_whitelist_rejects_none() -> None:
    """`JWT_ALGORITHM=none` 等于关掉签名校验，必须在启动期炸掉。

    它失效时没有任何症状：登录、刷新、鉴权全部照常工作，只是令牌不再被校验——
    任何人都能用任意 `sub` 自签一张票。这类「配置一改就等于没有鉴权」的开关
    和 `TRUSTED_PROXIES`、`ALLOW_ANONYMOUS` 同一类，不能等到线上才发现。
    """
    assert Settings(jwt_algorithm=" HS256 ").jwt_algorithm == "HS256"  # 容忍空格
    with pytest.raises(ValueError, match="不签名"):
        Settings(jwt_algorithm="none")
    # 拼错的名字同样当场失败，而不是等第一次登录报 Algorithm not supported
    with pytest.raises(ValueError, match="不在允许的算法列表"):
        Settings(jwt_algorithm="HS25G")


def test_prod_guard_imports_active_driver_before_checking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """守卫不能只查「已经 import 过」的驱动配置。

    登记表是按 import 触发的，而 `infra.storage.s3` 平时没人 import——它是
    `load_driver` 在第一次用到时才加载的。于是 `STORAGE_DRIVER=s3` 漏配密钥时：
    服务正常启动、健康检查 200、第一张素材上传才 502。这类「配置错在启动后才暴露」
    是最难排查的一种，必须在启动期炸掉。
    """
    from core.config import settings
    from infra import driver_config as dc

    # 模拟「进程刚起来、S3 驱动还没被 import 过」：登记表清空 + 模块踢出缓存。
    # 不动原列表对象，teardown 时 monkeypatch 会还原属性，其它测试看到的登记表不变。
    monkeypatch.setattr(dc, "_REGISTRY", [])
    monkeypatch.delitem(sys.modules, "infra.storage.s3", raising=False)
    for key in ("S3_ENDPOINT", "S3_BUCKET", "S3_ACCESS_KEY", "S3_SECRET_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(settings, "storage_driver", "s3")

    with pytest.raises(RuntimeError, match="S3Settings"):
        dc.ensure_prod_driver_settings("prod")

    assert "infra.storage.s3" in sys.modules, "守卫没有主动 import 启用的驱动"


def test_default_runtime_paths_do_not_depend_on_cwd() -> None:
    """默认 sqlite / 存储路径必须是绝对路径（锚定 api/）。

    相对路径 `./var/app.db` 会随 cwd 变化：在 api/ 下启动读到的是正式开发库，
    在 api/src 下启动则新建一个空库——登录 401、列表为空，但数据其实还在。
    """
    from pathlib import Path

    db_default = str(Settings.model_fields["db_url"].default)
    storage_default = str(Settings.model_fields["storage_local_root"].default)

    db_needle = db_default.replace("\\", "/")
    assert "var/app.db" in db_needle
    db_path = Path(db_default.split("///", 1)[1]) if "///" in db_default else Path(db_default)
    assert db_path.is_absolute(), f"db_url 默认值不是绝对路径: {db_default}"

    assert "var/storage" in storage_default.replace("\\", "/")
    assert Path(storage_default).is_absolute(), f"storage 默认值不是绝对路径: {storage_default}"


# --------------------------------------------------------------------------- #
# 配置卫生：三条机械守卫
#
# 这三条不是洁癖，各自对应一次真实故障或一次真实的「加了配置项但没人读」：
# - 字段没人读 → `GENERATION_TIMEOUT_SEC` 写进配置半年，其实零处引用，
#   真实超时是 max_polls×interval（300 秒），配置里写着 1800 秒；
# - 默认值指向盘符 → `Z:/yufan_ai_studio` 换台机器就报「归档盘不可用」；
# - `.env.example` 漂移 → 部署时不知道要配什么，配了拼错的键也不报错（extra="ignore"）。
# --------------------------------------------------------------------------- #
_SRC = Path(__file__).resolve().parents[1] / "src"
_ENV_EXAMPLE = Path(__file__).resolve().parents[1] / ".env.example"
_API_ROOT = Path(__file__).resolve().parents[1]
# 产品拆分后配置读取点也在 apps/<product>/api/src（公共底层之外的产品模块）。
_SRC_ROOTS = [
    _SRC,
    *sorted(p for p in (_API_ROOT.parent / "apps").glob("*/api/src") if p.is_dir()),
]

# 只认「仓库内的绝对路径」以外的机器路径：盘符、Linux 家目录、挂载点
_FOREIGN_PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|/(?:home|mnt|Users|opt|srv|var|tmp)/)")


def _driver_settings() -> tuple[type[BaseSettings], ...]:
    """驱动私有配置类：自动发现，不再维护手写清单。

    以前这里是一份元组，新增驱动必须记得加进来——`ArchiveS3Settings` 就是这么
    漏了半年：`S3_ARCHIVE_*` 写进 `.env.example` 反而被判「无法识别的键」。
    现在靠 `DriverSettings.__init_subclass__` 自动登记，本函数只负责把模块
    import 进来（登记是 import 副作用）。

    `extra_modules` 是业务模块自带的驱动配置：`ImageAssetSettings` 在
    `modules/image/pipeline.py`，其余在 `modules/model_driver/drivers/*.py`
    ——都不在 `infra/` 扫描范围，所以按目录自动发现（见 `_driver_modules`）。
    """
    from infra.driver_config import import_all_driver_settings

    return import_all_driver_settings(
        extra_modules=(
            "modules.image.pipeline",
            # 入库下载的白名单（`LIBRARY_INGEST_*`）：与成图落盘同一个模式，
            # 也是业务模块自带的驱动配置，不在 infra/ 扫描范围。
            "modules.library.ingest",
            # 成片下载的白名单（`TASK_ASSET_*`）：同上。
            "modules.task.pipeline",
            *_driver_modules(),
        )
    )


def _driver_modules() -> tuple[str, ...]:
    """`drivers/` 下的单文件驱动模块名，自动发现。

    以前这里是手写的 `("modules.model_driver.drivers.agnes",)`：`BailianSettings`
    跟着驱动从 `infra/ai/bailian.py` 迁进 `drivers/bailian.py` 后，`BAILIAN_*`
    整组配置立刻被判成「无法识别的键」——这就是上面那段注释抱怨过的同一类问题。
    以 `_` 开头的（`_template.py`）不是真驱动，跳过。
    """
    import importlib
    import pkgutil

    package = importlib.import_module("modules.model_driver.drivers")
    return tuple(
        f"{package.__name__}.{name}"
        for _, name, _ in pkgutil.iter_modules(package.__path__)
        if not name.startswith("_")
    )


def _env_aliases(field: FieldInfo) -> tuple[str, ...]:
    """字段声明的环境变量别名（`validation_alias`）。

    别名是**同一个配置项的另一个名字**：例如 `LibTvSettings.node` 的别名是
    `NODE_BINARY`（旧名）与 `LIBTV_NODE`（新名）。巡检默认只按「前缀 + 字段名」
    生成键名，认不出别名 —— 于是别名会被当成「无法被任何 Settings 识别的键」，
    `.env.example` 里一个合法键反而被判成拼写错误。

    显式声明 `validation_alias` 时 pydantic 不再套 `env_prefix`，所以别名就是
    环境变量名本身（`NODE_BINARY` 没有 `LIBTV_` 前缀）。
    """
    alias = field.validation_alias
    if isinstance(alias, str):
        return (alias,)
    if isinstance(alias, AliasChoices):
        return tuple(choice for choice in alias.choices if isinstance(choice, str))
    return ()


def _all_yaml_fields() -> list[tuple[str, str, object]]:
    """(环境变量键名, 字段名, 默认值) —— 全局与驱动私有配置合并。

    键名不止「前缀 + 字段名」一种形态：字段可以声明**别名**（同一配置项的
    另一个环境变量名），别名同样是能生效的键，必须一并登记，否则巡检会把
    合法的键判成「无法识别」。
    """
    items: list[tuple[str, str, object]] = []
    for name, field in Settings.model_fields.items():
        items.append((name.upper(), name, field.default))
        items.extend((alias, name, field.default) for alias in _env_aliases(field))
    for cls in _driver_settings():
        prefix = str(cls.model_config.get("env_prefix") or "")
        for name, field in cls.model_fields.items():
            items.append((f"{prefix}{name.upper()}", name, field.default))
            items.extend((alias, name, field.default) for alias in _env_aliases(field))
    # 同一个键可能从两条路登记（别名前缀与「前缀+字段名」撞车，如 LIBTV_NODE）。
    # 去重，保留首次出现。
    seen: set[str] = set()
    unique: list[tuple[str, str, object]] = []
    for key, name, default in items:
        if key in seen:
            continue
        seen.add(key)
        unique.append((key, name, default))
    return unique


def test_every_setting_is_referenced() -> None:
    """每个配置项都必须至少被读一次。

    「加了字段、写了注释、没人读」是最难发现的一类错：配置看上去生效了，
    实际是另一套逻辑在跑（`GENERATION_TIMEOUT_SEC` 就是这么躺了半年）。
    两类配置的读法不同，分开查：

    - 全局：`settings.x` / `get_settings().x`（属性内部还会用 `self.x`）；
    - 驱动私有：`get_xxx_settings().x` 或局部别名 `config.x`，都在驱动自己的文件里。
    """
    if not _SRC.is_dir():  # pragma: no cover - 只在非标准布局下跳过
        pytest.skip("src 目录不存在")

    source = "\n".join(
        p.read_text(encoding="utf-8", errors="ignore")
        for root in _SRC_ROOTS
        for p in root.rglob("*.py")
    )
    unused = [
        name
        for key, name, _default in _all_yaml_fields()
        if key in {f.upper() for f in Settings.model_fields}  # 全局配置
        and not re.search(rf"(?:settings|get_settings\(\))\.{name}\b", source)
        and not re.search(rf"self\.{name}\b", source)
    ]

    # 驱动私有配置只在自己的驱动文件里读，逐个文件核对
    for cls in _driver_settings():
        module = sys.modules[cls.__module__]
        driver_source = Path(str(module.__file__)).read_text(encoding="utf-8")
        unused.extend(
            name
            for name in cls.model_fields
            if not re.search(rf"\.{name}\b", driver_source)
        )

    assert not unused, (
        f"这些配置项没有任何代码读取（写了等于没写）：{unused}。"
        "要么接上使用点，要么删掉字段"
    )


def test_env_example_lists_every_key() -> None:
    """.env.example 必须列全每个配置项（含驱动私有配置）。

    允许写成注释（`# DB_URL=...`），意思是「有默认值，通常不用配」。
    """
    text = _ENV_EXAMPLE.read_text(encoding="utf-8")
    missing = [
        key
        for key, _name, _default in _all_yaml_fields()
        if not re.search(rf"^\s*#?\s*{re.escape(key)}=", text, flags=re.MULTILINE)
    ]
    assert not missing, f".env.example 缺少这些配置项：{missing}"


def test_env_example_has_no_unknown_key() -> None:
    """反向：示例里出现的（未注释的）键必须真能被某个 Settings 解析。

    `extra="ignore"` 让拼错的键静默失效 —— 部署时写了 `AGNES_KEY=xxx`
    不会报错，只会在第一次生图时提示「未配置 AGNES_API_KEY」。
    """
    known = {key for key, _name, _default in _all_yaml_fields()}
    text = _ENV_EXAMPLE.read_text(encoding="utf-8")
    unknown = [
        match.group(1)
        for match in re.finditer(r"^([A-Z][A-Z0-9_]*)=(.*)$", text, flags=re.MULTILINE)
        if match.group(1) not in known
    ]
    assert not unknown, f".env.example 里有无法被任何 Settings 识别的键：{unknown}"


def test_defaults_are_not_machine_paths() -> None:
    """默认值只能锚定**仓库内**的路径，不能指向某台机器的盘符或家目录。

    归档根目录曾经默认 `Z:/yufan_ai_studio`、外部运行时目录曾默认
    `E:/yufan-ai`：在作者那台机器上一切正常，换一台就报「归档盘不可用」，
    而且设计上明确不回退本地保存 —— 于是整个归档功能不可用。
    绝对路径本身不是错（`api/var/...` 就该是绝对的，避免随 cwd 变化），
    错的是它指向了**仓库之外**。
    """
    bad: list[str] = []
    for key, _name, default in _all_yaml_fields():
        if not isinstance(default, str) or not default:
            continue
        # sqlite URL 里嵌了一条路径，去掉 scheme 再判
        value = re.sub(r"^[a-z+]+:///+", "", default)
        if not _FOREIGN_PATH.match(value):
            continue
        if not Path(value).is_absolute() or not Path(value).resolve().is_relative_to(
            _API_ROOT
        ):
            bad.append(f"{key}={default}")
    assert not bad, (
        f"这些默认值指向了仓库外的机器路径，换台机器就会失败：{bad}。"
        "留空并在使用处报错（带配置项名），或锚定到 api/var 下"
    )


# --------------------------------------------------------------------------- #
# D2：忽略规则不能吞掉源码
#
# 真实事故：新模块把运行时资产目录写进 `.gitignore` 的宽泛规则里（比如 `var/`、
# `assets/`），本地一切正常、CI 也绿，但那个目录在别人机器上不存在——直到线上报
# 「文件找不到」。这类规则看不见摸不着，只能靠机器比对。
# --------------------------------------------------------------------------- #
def test_gitignore_does_not_swallow_sources() -> None:
    from pathlib import PurePosixPath

    root = _API_ROOT.parent
    ignore_file = root / ".gitignore"
    if not ignore_file.exists():  # pragma: no cover - 非仓库环境
        pytest.skip("没有 .gitignore")

    patterns = [
        line.strip()
        for line in ignore_file.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]

    def ignored(rel: str) -> str | None:
        for pattern in patterns:
            if pattern.startswith("!"):
                continue
            needle = pattern.rstrip("/")
            if "/" not in needle:
                # 不含斜杠的规则在 git 里匹配任意层级的同名文件/目录
                if any(PurePosixPath(part).match(needle) for part in rel.split("/")):
                    return pattern
                continue
            if PurePosixPath(rel).match(needle) or rel.startswith(needle + "/"):
                return pattern
        return None

    py_roots = [root / "api" / "src", *(root / "apps").glob("*/api/src")]
    ts_roots = [root / "studio" / "src", *(root / "apps").glob("*/studio/src")]
    sources = [
        p for r in py_roots if r.is_dir() for p in r.rglob("*.py") if "__pycache__" not in p.parts
    ]
    sources += [
        p
        for r in ts_roots
        if r.is_dir()
        for p in r.rglob("*")
        if p.is_file() and p.suffix in {".ts", ".tsx"}
    ]
    offenders = [
        f"{p.relative_to(root).as_posix()} ← {pattern}"
        for p in sources
        if (pattern := ignored(p.relative_to(root).as_posix()))
    ]
    assert not offenders, (
        "这些源码被 .gitignore 吃了（换台机器就不存在）：\n  " + "\n  ".join(offenders)
    )


def test_trusted_proxies_rejects_catch_all_networks() -> None:
    """`0.0.0.0/0` / `::/0` 必须启动失败，而不是「语法合法就放行」。

    配置器只校验「是不是合法网段」的话，这个值会通过——而它的语义是
    「信任任何来源」。一旦配上，客户端伪造一个 `X-Forwarded-For` 就能
    每请求换一个限流桶，审计里的来源 IP 也全是假的。校验器的存在意义
    就是拦住这类「看起来生效了」的错误。
    """
    for value in ("0.0.0.0/0", "::/0", "10.0.0.1,0.0.0.0/0"):
        with pytest.raises(ValueError, match="覆盖全部地址"):
            Settings(trusted_proxies=value)  # type: ignore[call-arg]


def test_trusted_proxies_accepts_concrete_networks() -> None:
    """具体网段仍要能配（校验只拒绝 /0）。"""
    settings = Settings(trusted_proxies="127.0.0.1,10.0.0.0/8")  # type: ignore[call-arg]
    assert settings.trusted_proxies == "127.0.0.1,10.0.0.0/8"


def test_leader_elector_whitelist_rejects_typos() -> None:
    """`LEADER_ELECTOR` 拼错必须**在配置加载期**炸掉，而不是启动到一半。

    以前这里没有校验：取值在 `app.py` 里被拼成 `redis` 时，`get_leader_elector()`
    才抛 RuntimeError —— 而那一步在 `worker.start()` 之后、`try/finally` 之外，
    于是启动失败时 worker 的消费协程与数据库引擎都不会被回收（进程退不干净、
    端口占着，下一轮启动直接撞端口占用）。
    """
    assert Settings(leader_elector=" BACKEND ").leader_elector == "backend"  # 容忍空格与大小写
    with pytest.raises(ValueError, match="LEADER_ELECTOR"):
        Settings(leader_elector="redis")


def test_runs_root_accepts_the_old_env_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """`REPLACEMENT_RUNS_ROOT` 仍然认：改名不该让已有部署的 `.env` 静默失效。

    静默才可怕——留空时工作区会退到「本地驱动沿用归档根」，多实例部署里第二台机器
    就会看不到工作区，而日志里一句错都没有。
    """
    monkeypatch.delenv("TASK_RUNS_ROOT", raising=False)
    monkeypatch.setenv("REPLACEMENT_RUNS_ROOT", "/mnt/shared/runs")
    assert Settings().task_runs_root == "/mnt/shared/runs"

    monkeypatch.setenv("TASK_RUNS_ROOT", "/mnt/new/runs")
    assert Settings().task_runs_root == "/mnt/new/runs"


def test_reload_settings_invalidates_parsed_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    """`parsed_overrides()` 是**从配置值派生的纯函数**，必须跟着 reload 刷新。

    它是 `@lru_cache` 的，而 `reload_settings()` 的 docstring 原本只承诺
    「配置值刷新」、不重建派生单例 —— 那条规则对「对象持有旧配置」成立
    （storage 实例指着旧目录），但对纯函数不成立：

    改完 `RATE_LIMIT_OVERRIDES` 再 reload，`settings.rate_limit_overrides` 是新值，
    而限流仍按旧覆盖跑（`resolve_budget` 每次读这个缓存）。
    """
    import json

    from core.config import reload_settings
    from core.ratelimit import parsed_overrides

    monkeypatch.setenv("RATE_LIMIT_OVERRIDES", json.dumps({"task.create": 111}))
    reload_settings()
    assert dict(parsed_overrides())["task.create"] == 111

    monkeypatch.setenv("RATE_LIMIT_OVERRIDES", json.dumps({"task.create": 222}))
    reload_settings()
    assert dict(parsed_overrides())["task.create"] == 222, "reload 之后覆盖值仍是旧的"


def test_prod_rejects_the_in_memory_queue() -> None:
    """生产不许用进程内队列。

    `QUEUE_DRIVER` 的默认值就是 `memory`，而它在共享部署里三个性质全是错的：
    重启即丢、只在创建它的进程里执行、与共享数据库/运行目录冲突（别的实例的
    启动恢复会把 running 记录当成自己的活，失败后写库把真任务判死）。
    2026-11-19 的「反反复复超时」就查在这个组合上，所以在启动期炸掉。
    """

    from infra.driver_config import ensure_prod_queue_driver

    with pytest.raises(RuntimeError):
        ensure_prod_queue_driver("prod", "memory")

    # dev 不炸（本地单实例很常见）；显式配 db 永远合法
    ensure_prod_queue_driver("dev", "memory")
    ensure_prod_queue_driver("prod", "db")
