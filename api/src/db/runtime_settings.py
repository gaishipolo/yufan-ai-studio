"""运行时配置的加密键值表（框架层表，不属于任何业务模块）。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from db.base import Base, utcnow


class RuntimeSetting(Base):
    __tablename__ = "runtime_settings"

    #: 与现有环境变量键完全同名，例如 AGNES_API_KEY、LLM_PRIMARY_BASE_URL
    #: （键名一律大写、精确匹配：`LLM_primary_BASE_URL` 是另一个键，读不到）
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    #: 非密钥为明文；密钥为 v1:<nonce>:<ciphertext>
    value: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_secret: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_by: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<RuntimeSetting {self.key}{' secret' if self.is_secret else ''}>"
