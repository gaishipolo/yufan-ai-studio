"""混剪出入参。第一期只有工作台状态，后续按工单补。"""

from pydantic import BaseModel


class MixcutStatusOut(BaseModel):
    ready: bool