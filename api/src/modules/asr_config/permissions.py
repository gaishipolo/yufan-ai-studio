"""语音识别配置页权限点（前缀与模块目录名一致）。

页面码 `page:asr` 与接口码分开：关掉页面时接口也跟着关。
写权限不挂在读上：能看供应商列表（含密钥掩码/指纹）的人未必该能改配置与密钥。
"""

from core.permissions import PermissionSpec

PERM_READ = "asr_config:read"
PERM_WRITE = "asr_config:write"
PAGE = "page:asr"

SPECS = (
    PermissionSpec(
        PERM_READ,
        "查看语音识别供应商配置与降级链",
        group="运维",
        pages=(PAGE,),
    ),
    PermissionSpec(
        PERM_WRITE,
        "修改语音识别供应商、密钥、降级链并发起真实转写（写权限可用已存密钥出网，只授予运维）",
        group="运维",
        pages=(PAGE,),
    ),
)

__all__ = ["PAGE", "PERM_READ", "PERM_WRITE", "SPECS"]
