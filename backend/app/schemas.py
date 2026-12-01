"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None
    actor: str | None = None
    # 复核办理回执相关上下文：撤回信号、现场复看人、补证影像等
    signal_id: str | None = None
    reviewer: str | None = None
    reason: str | None = None
    result: str | None = None
    evidence_date: str | None = None
    evidence_image: str | None = None
    evidence_signer: str | None = None
    signer: str | None = None

    def context(self) -> dict[str, object]:
        return self.model_dump(
            exclude={"action", "remark", "actor"}, exclude_none=True
        )
