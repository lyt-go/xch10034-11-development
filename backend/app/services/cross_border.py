"""跨境联防领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

除通用状态流转外，本服务把联防会签页的专用动作桥接到
``app.services.countersign`` 会签域（凭据签发、授权/交接、签领请求、签认、
回包对账），使通用动作接口 ``POST /api/cross_border/{id}/actions`` 也能
驱动完整会签链路。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.countersign import (
    CB_CALLBACK_ACTIONS,
    CB_ISSUE_ACTIONS,
    CB_REGISTER_HANDOVER_ACTIONS,
    CB_REGISTER_PRIMARY_ACTIONS,
    CB_SEND_REQUEST_ACTIONS,
    CB_SIGN_ACTIONS,
    Reject,
    countersign_service,
)
from app.store import store


class CrossBorderService(BaseModuleService):
    MODULE = "cross_border"
    ENTITY = "联防档案"
    OPERATION_TERM = "发起协调"
    ACTION_HOLD = None
    LIST_FIELDS = ["联防区域", "参与单位", "联防措施", "信息共享", "联合行动", "负责人", "登记日期", "备注说明"]
    REQUIRED_FIELDS = ["联防区域", "参与单位", "联防措施"]
    STATUS_ORDER = ["待协调", "已协调", "联动中", "已结束"]
    ACTION_RULES = {"发起协调": "已协调", "达成协议": "联动中", "联动实施": "已结束", "结束联动": "待协调"}
    NEGATIVE_ACTIONS = []

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = super().get_entry(entry_id)
        if entry is not None:
            bundle = countersign_service.bundle_for_cross_border(entry_id)
            if bundle is not None:
                entry["countersign"] = bundle
        return entry

    def run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        ctx = dict(context or {})
        countersign_actions = (
            CB_ISSUE_ACTIONS | CB_REGISTER_PRIMARY_ACTIONS | CB_REGISTER_HANDOVER_ACTIONS
            | CB_SEND_REQUEST_ACTIONS | CB_SIGN_ACTIONS | CB_CALLBACK_ACTIONS
        )
        if action in countersign_actions:
            # 通用动作以联防档案 id 为锚点：确保该档案已有本轮会签会议，再把 meeting_id 注入上下文。
            try:
                bundle = countersign_service.ensure_meeting_for_cross_border(entry_id, ctx)
                ctx.setdefault("meeting_id", bundle["id"])
            except Reject as exc:
                return None, exc.message
            return self._run_countersign_action(entry_id, action, ctx)
        return super().run_action(entry_id, action, ctx)

    def _run_countersign_action(
        self,
        entry_id: int,
        action: str,
        ctx: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        # 联防档案 id 即本轮会签会议的 cross_border_id 关联键；未显式给 meeting_id 时按此解析。
        ctx.setdefault("cross_border_id", entry_id)
        try:
            if action in CB_ISSUE_ACTIONS:
                result = countersign_service.issue_credential(ctx)
            elif action in CB_REGISTER_PRIMARY_ACTIONS:
                ctx.setdefault("kind", "primary")
                result = countersign_service.register_authorization(ctx)
            elif action in CB_REGISTER_HANDOVER_ACTIONS:
                ctx.setdefault("kind", "handover")
                result = countersign_service.switch_agent(ctx)
            elif action in CB_SEND_REQUEST_ACTIONS:
                result = countersign_service.send_sign_request(ctx)
            elif action in CB_CALLBACK_ACTIONS:
                result = countersign_service.callback(ctx, request_ref=ctx.get("request_id"))
            elif action in CB_SIGN_ACTIONS:
                if "补签" in action or "交接" in action:
                    ctx.setdefault("mode", "handover")
                result = countersign_service.sign(ctx)
            else:  # pragma: no cover - 集合已覆盖
                return None, f"动作「{action}」不属于跨境联防可执行范围"
        except Reject as exc:
            return None, exc.message
        except Exception as exc:  # 防御：未知异常也不击穿统一动作接口
            return None, f"会签办理失败：{exc}"

        if not result.get("ok"):
            return None, result.get("message", "会签办理未通过")

        host = store.find(self.MODULE, entry_id)
        if host is not None:
            host = dict(host)
            bundle = countersign_service.bundle_for_cross_border(entry_id)
            if bundle is not None:
                host["countersign"] = bundle
            host["countersign_action"] = {
                "action": action,
                "code": result.get("code"),
                "receipt": result.get("receipt"),
                "request": result.get("request"),
                "authorization": result.get("authorization"),
                "credential": result.get("credential"),
            }
        return host, str(result.get("message", f"{self.ENTITY}会签动作已办理"))
