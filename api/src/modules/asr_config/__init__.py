"""语音识别配置模块：通用 HTTP ASR 供应商与降级链的运维页。

只管**配置**（加密落库的 `ASR_<NAME>_*` 键与 `ASR_PROVIDER_CHAIN`）；调用协议
在 `infra.asr`，两者边界清楚。
"""

from api.module import ModuleSpec, PageSpec
from modules.asr_config.permissions import SPECS
from modules.asr_config.router import router

module = ModuleSpec(
    name="asr_config",
    router=router,
    tags=["语音识别配置"],
    description="语音识别供应商、通用 HTTP 调用配置与降级链",
    permissions=SPECS,
    pages=(PageSpec(code="page:asr", name="语音识别配置", route="/asr"),),
)
