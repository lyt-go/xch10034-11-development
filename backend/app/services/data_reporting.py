"""信息报送领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

新增跨境联防会签的「收件确认办理」桥接：收件员在信息报送收件详情中按联防负责人
签发的会签凭据识别待签单位与签收席，并聚合本轮代理权限与会签回执。
原有状态机动作（编制信息/确认报送/接收确认/退回修正）保持不变。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.countersign import DR_RECEIVE_ACTIONS, Reject, countersign_service
from app.store import store


class DataReportingService(BaseModuleService):
    MODULE = "data_reporting"
    ENTITY = "报送档案"
    OPERATION_TERM = "编制信息"
    ACTION_HOLD = None
    LIST_FIELDS = ["报送单位", "报送内容", "报送时间", "接收单位", "是否及时", "报送人", "报送日期", "备注说明"]
    REQUIRED_FIELDS = ["报送单位", "报送内容", "报送时间"]
    STATUS_ORDER = ["待报送", "已报送", "已接收", "退回重报"]
    ACTION_RULES = {"编制信息": "已报送", "确认报送": "已接收", "接收确认": "退回重报", "退回修正": "待报送"}
    NEGATIVE_ACTIONS = []

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = super().get_entry(entry_id)
        if entry is not None:
            entry["countersign"] = countersign_service.bundle_for_reporting(entry_id)
        return entry

    def run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        ctx = dict(context or {})
        if action in DR_RECEIVE_ACTIONS:
            return self._run_countersign_receive(entry_id, action, ctx)
        return super().run_action(entry_id, action, ctx)

    def _run_countersign_receive(
        self,
        entry_id: int,
        action: str,
        ctx: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        try:
            result = countersign_service.receive_reporting(entry_id, ctx)
        except Reject as exc:
            return None, exc.message
        except Exception as exc:  # 兜底，保持动作接口的 (entry, message) 契约
            return None, f"会签收件办理失败：{exc}"
        if not result.get("ok"):
            return None, result.get("message", "会签收件办理未通过")

        host = store.find(self.MODULE, entry_id)
        if host is not None:
            host = dict(host)
            host["countersign"] = result.get("bundle")
            host["countersign_receiving"] = result.get("receiving")
            host["countersign_credential"] = result.get("credential")
        return host, str(result.get("message", f"{self.ENTITY}会签收件已办理"))
