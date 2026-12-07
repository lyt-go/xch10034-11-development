"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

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
    # 会签等跨实体动作需要结构化参数（会议、单位、代表、授权、纸件编号等）；
    # 同时允许把参数直接放在请求体顶层，由路由合并进 context，兼容不同调用方。
    model_config = ConfigDict(extra="allow")

    action: str
    remark: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
