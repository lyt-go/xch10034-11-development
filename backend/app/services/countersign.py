"""跨境联防会签域：面向指定联防会议与参与单位的代表签认能力。

业务背景
--------
跨境联防档案的「参与单位」过去只是一段文字说明，缺少凭联防会签授权提交单位代表
确认的手续。本服务把「联防会议（本轮）→ 会签凭据 → 单位签收席 → 代表授权 →
电子签领请求 → 会签回执」做成一条可核验的链路，并落实以下不变量：

1. 授权严格限定 ``(meeting_id, unit_name)``：只能用于选中的联防会议和单位，
   另一单位的代理不能代签，跨会议授权同样无效。
2. 每个 ``(会议, 单位)`` 本轮至多保留一份**有效电子确认**（会签回执）；
   重复签认（含乙单位早已签过、甲单位新旧代理重复办理）一律拒绝并回传原回执。
3. 已办结回执的实际签认人、授权资格与签认时间一经生成不可变；单位换代理后，
   原代表已办完的线上签认仍归原人，乙单位原签的单位与时间不变。
4. 单位登记的交接授权允许接任者携原签纸件交接，并补签尚未电子受理的同轮材料；
   交接登记即切换当前代理，但不回写历史回执。
5. 甲原代理的电子签领请求从联防会签页发出后可能遇到迟到回包：
   - 旧请求**已落库**：迟到回包按原请求关联的原代理授权结算，签认归原人；
   - 旧请求**未落库**：没有原请求可关联，回包不得凭空生成确认，由接任者凭
     交接授权办理尚未结清的材料。

所有数据仍落在统一的 SQLite JSON 仓库中，集合键为 ``countersign``，
记录以 ``kind`` 区分实体类型，避免引入新的表结构迁移。
"""
from __future__ import annotations

import copy
from datetime import datetime
from typing import Any

from app.seed import SEED_ROWS
from app.store import store

KEY = "countersign"

# ── 动作别名（兼容通用动作接口与不同前端措辞）──────────────────────────────
CB_ISSUE_ACTIONS = {
    "签发会签凭据", "报送会签凭据", "签发报送会签凭据", "会签凭据签发", "签发凭据",
}
CB_REGISTER_PRIMARY_ACTIONS = {
    "登记会签授权", "会签授权登记", "提交代表确认", "代表授权登记", "登记代表授权",
}
CB_REGISTER_HANDOVER_ACTIONS = {
    "登记交接授权", "交接授权登记", "切换代理", "代理切换", "更换代表", "办理交接",
}
CB_SEND_REQUEST_ACTIONS = {
    "发出签领请求", "发送签领请求", "发出电子签领请求", "发送电子签领请求", "发出签领",
}
CB_SIGN_ACTIONS = {
    "签认", "代表签认", "会签确认", "单位会签", "电子签认", "确认会签",
    "补签", "交接补签", "接任补签",
}
CB_CALLBACK_ACTIONS = {
    "签领回包", "迟到回包", "回包结算", "签领回调", "接收回包",
}
DR_RECEIVE_ACTIONS = {
    "会签收件确认", "收件确认办理", "凭据收件确认", "会签收件", "办理会签收件",
}

HANDOVER_SCOPES = ["paper_handover", "supplement_unsigned"]


class Reject(Exception):
    """业务规则拒绝：路由层统一转成 ``{ok: False, ...}`` 信封（HTTP 200）。"""

    def __init__(
        self,
        message: str,
        code: str = "RULE_REJECTED",
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.extra = extra or {}

    def envelope(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"ok": False, "code": self.code, "message": self.message}
        payload.update(self.extra)
        return payload


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _norm(value: Any) -> str:
    return str(value or "").strip().replace("　", "")


def unit_matches(query: Any, unit_name: Any, alias: Any = "") -> bool:
    """单位匹配：支持规范名称、登记别名（如「甲单位」）与包含式简称。"""
    q = _norm(query)
    if not q:
        return False
    candidates = [_norm(unit_name), _norm(alias)]
    for candidate in candidates:
        if not candidate:
            continue
        if q == candidate:
            return True
        # 短简称（如「A县」「甲」）可命中完整单位名/别名。
        if len(q) >= 1 and (q in candidate or candidate in q):
            return True
    return False


class CountersignService:
    """会签凭据、授权、签领请求、回执与材料的领域服务。"""

    # ── 存储骨架 ──────────────────────────────────────────────────────────
    def _rows(self) -> list[dict[str, Any]]:
        return store.rows(KEY)

    def _mutate(self, fn) -> dict[str, Any]:
        with store.edit(KEY):
            rows = store.rows(KEY)
            return fn(rows)

    @staticmethod
    def _next_id(rows: list[dict[str, Any]]) -> int:
        return max((int(row.get("id", 0)) for row in rows), default=0) + 1

    @staticmethod
    def _find_by_ref(
        rows: list[dict[str, Any]],
        kind: str,
        ref: Any,
    ) -> dict[str, Any] | None:
        if ref is None:
            return None
        text = str(ref).strip()
        if text.isdigit():
            target = int(text)
            for row in rows:
                if row.get("kind") == kind and int(row.get("id", -1)) == target:
                    return row
        for row in rows:
            if row.get("kind") == kind and str(row.get("code", "")) == text:
                return row
        return None

    def _require(self, rows, kind: str, ref: Any, label: str) -> dict[str, Any]:
        entity = self._find_by_ref(rows, kind, ref)
        if entity is None:
            raise Reject(f"{label}不存在：{ref}", code=f"{kind.upper()}_NOT_FOUND")
        return entity

    # ── 解析辅助 ──────────────────────────────────────────────────────────
    def _meeting(self, rows, ref: Any = None) -> dict[str, Any]:
        if ref in (None, "", 0, "0"):
            meetings = [r for r in rows if r.get("kind") == "meeting"]
            if not meetings:
                raise Reject("尚未创建任何联防会议（本轮会签）", code="MEETING_NOT_FOUND")
            open_meetings = [m for m in meetings if m.get("status") != "已归档"]
            return sorted(open_meetings or meetings, key=lambda m: int(m["id"]))[-1]
        meeting = self._find_by_ref(rows, "meeting", ref)
        if meeting is None:
            raise Reject(f"联防会议不存在：{ref}", code="MEETING_NOT_FOUND")
        return meeting

    @staticmethod
    def _seats(rows, meeting_id: int) -> list[dict[str, Any]]:
        return [
            r for r in rows
            if r.get("kind") == "unit_seat" and int(r.get("meeting_id", 0)) == int(meeting_id)
        ]

    def _seat(self, rows, meeting_id: int, unit: Any) -> dict[str, Any]:
        seats = self._seats(rows, meeting_id)
        for seat in seats:
            if unit_matches(unit, seat.get("unit_name"), seat.get("alias")):
                return seat
        available = "、".join(
            f"{s.get('unit_name')}（{s.get('alias') or '无别名'}）" for s in seats
        )
        raise Reject(
            f"单位「{_norm(unit)}」不在本联防会议的指定参与单位内；本会议待签单位：{available or '空'}",
            code="UNIT_NOT_IN_MEETING",
            extra={"available_units": [s.get("unit_name") for s in seats]},
        )

    def _credential(
        self,
        rows,
        meeting: dict[str, Any],
        credential_ref: Any = None,
        unit: Any = None,
    ) -> dict[str, Any] | None:
        if credential_ref not in (None, ""):
            cred = self._find_by_ref(rows, "credential", credential_ref)
            if cred is None:
                raise Reject(f"会签凭据不存在：{credential_ref}", code="CREDENTIAL_NOT_FOUND")
            if int(cred.get("meeting_id", -1)) != int(meeting["id"]):
                raise Reject(
                    "会签凭据不属于所选联防会议，授权与签认不得跨会议使用",
                    code="CREDENTIAL_SCOPE_MISMATCH",
                )
            return cred
        creds = [
            r for r in rows
            if r.get("kind") == "credential" and int(r.get("meeting_id", 0)) == int(meeting["id"])
            and r.get("status") != "已作废"
        ]
        if not creds:
            return None
        if unit is not None:
            for cred in reversed(creds):
                if any(unit_matches(unit, u.get("unit_name"), u.get("alias")) for u in cred.get("units", [])):
                    return cred
        return sorted(creds, key=lambda c: int(c["id"]))[-1]

    def _auths_for_unit(self, rows, meeting_id: int, seat: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            a for a in rows
            if a.get("kind") == "authorization"
            and int(a.get("meeting_id", 0)) == int(meeting_id)
            and unit_matches(seat.get("unit_name"), a.get("unit_name"), a.get("alias"))
        ]

    def _authorization(
        self,
        rows,
        meeting: dict[str, Any],
        seat: dict[str, Any],
        values: dict[str, Any],
        *,
        require_active: bool = True,
    ) -> dict[str, Any]:
        """按显式授权 id / 代表姓名 / 席位当前授权解析，并强制会议+单位范围。"""
        auth_ref = values.get("authorization_id") or values.get("auth_id")
        if auth_ref not in (None, ""):
            auth = self._find_by_ref(rows, "authorization", auth_ref)
            if auth is None:
                raise Reject(f"会签授权不存在：{auth_ref}", code="AUTHORIZATION_NOT_FOUND")
            if int(auth.get("meeting_id", -1)) != int(meeting["id"]) or not unit_matches(
                seat.get("unit_name"), auth.get("unit_name"), auth.get("alias")
            ):
                raise Reject(
                    f"授权「{auth.get('code')}」仅适用于会议 {meeting.get('code')} 的单位"
                    f"「{auth.get('unit_name')}」，不能代签「{seat.get('unit_name')}」",
                    code="AUTH_SCOPE_MISMATCH",
                    extra={
                        "authorization_unit": auth.get("unit_name"),
                        "target_unit": seat.get("unit_name"),
                        "authorization_meeting_id": auth.get("meeting_id"),
                        "target_meeting_id": meeting["id"],
                    },
                )
            if require_active and auth.get("status") != "active":
                raise Reject(
                    f"代表「{auth.get('agent_name')}」的{auth.get('auth_kind')}授权已"
                    f"{'被交接授权取代' if auth.get('status') == 'superseded' else '停用'}，"
                    "不能再以该资格办理新签认；其历史签认仍归本人且保持原时间",
                    code="AUTH_NOT_ACTIVE",
                    extra={"authorization": auth},
                )
            return auth

        agent = _norm(values.get("agent_name") or values.get("representative") or values.get("agent"))
        auths = self._auths_for_unit(rows, meeting["id"], seat)
        if agent:
            matched = [
                a for a in auths
                if agent in (_norm(a.get("agent_name")), _norm(a.get("agent_label")))
                or _norm(a.get("agent_name")) == agent
                or agent in _norm(a.get("agent_name"))
            ]
            if not matched:
                raise Reject(
                    f"单位「{seat.get('unit_name')}」没有代表「{agent}」的会签授权，"
                    "请先由单位登记会签授权或交接授权",
                    code="AGENT_NOT_AUTHORIZED",
                )
            active = [a for a in matched if a.get("status") == "active"]
            chosen = (active or matched)[-1]
            if require_active and chosen.get("status") != "active":
                raise Reject(
                    f"代表「{chosen.get('agent_name')}」的授权已随代理切换失效，"
                    "请改用接任者的交接授权办理",
                    code="AUTH_NOT_ACTIVE",
                    extra={"authorization": chosen},
                )
            return chosen

        current_id = seat.get("current_authorization_id")
        current = self._find_by_ref(rows, "authorization", current_id) if current_id else None
        if current is None:
            active = [a for a in auths if a.get("status") == "active"]
            current = sorted(active or auths, key=lambda a: int(a["id"]))[-1] if (active or auths) else None
        if current is None:
            raise Reject(
                f"单位「{seat.get('unit_name')}」尚未登记任何代表会签授权，不能签认",
                code="NO_AUTHORIZATION",
            )
        if require_active and current.get("status") != "active":
            raise Reject(
                f"当前代理「{current.get('agent_name')}」的授权状态为 {current.get('status')}，"
                "请先登记有效的交接授权",
                code="AUTH_NOT_ACTIVE",
                extra={"authorization": current},
            )
        return current

    @staticmethod
    def _valid_receipt(rows, meeting_id: int, seat: dict[str, Any]) -> dict[str, Any] | None:
        for receipt in rows:
            if receipt.get("kind") != "receipt":
                continue
            if int(receipt.get("meeting_id", 0)) != int(meeting_id):
                continue
            if not receipt.get("valid", True):
                continue
            if unit_matches(seat.get("unit_name"), receipt.get("unit_name"), receipt.get("alias")):
                return receipt
        return None

    def _add_event(self, rows, event_type: str, actor: str, **detail: Any) -> dict[str, Any]:
        event = {
            "id": self._next_id(rows),
            "kind": "event",
            "at": detail.pop("at", None) or now_text(),
            "type": event_type,
            "actor": actor or "",
            "detail": detail,
        }
        rows.append(event)
        return event

    # ── 聚合视图 ──────────────────────────────────────────────────────────
    def permission_view(self, rows, meeting: dict[str, Any], seat: dict[str, Any]) -> dict[str, Any]:
        auths = self._auths_for_unit(rows, meeting["id"], seat)
        auths_sorted = sorted(auths, key=lambda a: int(a["id"]))
        current = (
            self._find_by_ref(rows, "authorization", seat.get("current_authorization_id"))
            if seat.get("current_authorization_id") else None
        )
        if current is None:
            active = [a for a in auths_sorted if a.get("status") == "active"]
            current = active[-1] if active else (auths_sorted[-1] if auths_sorted else None)
        receipt = self._valid_receipt(rows, meeting["id"], seat)
        materials = [
            m for m in rows
            if m.get("kind") == "material"
            and int(m.get("meeting_id", 0)) == int(meeting["id"])
            and unit_matches(seat.get("unit_name"), m.get("unit_name"), m.get("alias"))
        ]
        pending_materials = [m for m in materials if m.get("status") in ("待交接", "待电子受理")]
        can_sign = receipt is None and current is not None and current.get("status") == "active"
        return {
            "unit_name": seat.get("unit_name"),
            "alias": seat.get("alias") or "",
            "seat_name": seat.get("seat_name"),
            "unit_role": seat.get("unit_role") or "",
            "seat_status": seat.get("status", "待签"),
            "paper_signed": bool(seat.get("paper_signed")),
            "paper_ref": seat.get("paper_ref") or "",
            "paper_holder": seat.get("paper_holder") or "",
            "current_authorization_id": current.get("id") if current else seat.get("current_authorization_id"),
            "current_agent_name": current.get("agent_name") if current else None,
            "current_agent_label": current.get("agent_label") if current else None,
            "current_auth_kind": current.get("auth_kind") if current else None,
            "current_auth_status": current.get("status") if current else None,
            "authorizations": auths_sorted,
            "receipt": receipt,
            "actual_signer": receipt.get("signer_name") if receipt else None,
            "signer_qualification": receipt.get("qualification") if receipt else None,
            "signed_at": receipt.get("signed_at") if receipt else None,
            "receipt_code": receipt.get("code") if receipt else None,
            "can_sign": can_sign,
            "can_handle": can_sign or bool(pending_materials),
            "materials": sorted(materials, key=lambda m: int(m["id"])),
            "pending_materials": pending_materials,
        }

    def meeting_bundle(self, rows, meeting: dict[str, Any]) -> dict[str, Any]:
        seats = self._seats(rows, meeting["id"])
        units = [self.permission_view(rows, meeting, seat) for seat in seats]
        creds = [c for c in rows if c.get("kind") == "credential" and int(c.get("meeting_id", 0)) == int(meeting["id"])]
        requests = [q for q in rows if q.get("kind") == "sign_request" and int(q.get("meeting_id", 0)) == int(meeting["id"])]
        receipts = [r for r in rows if r.get("kind") == "receipt" and int(r.get("meeting_id", 0)) == int(meeting["id"])]
        return {
            **meeting,
            "units": units,
            "credentials": sorted(creds, key=lambda c: int(c["id"])),
            "sign_requests": sorted(requests, key=lambda q: int(q["id"])),
            "receipts": sorted(receipts, key=lambda r: int(r["id"])),
            "signed_unit_count": sum(1 for u in units if u["receipt"] is not None),
            "pending_unit_count": sum(1 for u in units if u["receipt"] is None),
        }

    def state(self) -> dict[str, Any]:
        rows = self._rows()
        meetings = [self.meeting_bundle(rows, m) for m in rows if m.get("kind") == "meeting"]
        return {
            "ok": True,
            "meetings": sorted(meetings, key=lambda m: int(m["id"])),
            "credentials": sorted(
                [r for r in rows if r.get("kind") == "credential"], key=lambda r: int(r["id"])
            ),
            "authorizations": sorted(
                [r for r in rows if r.get("kind") == "authorization"], key=lambda r: int(r["id"])
            ),
            "sign_requests": sorted(
                [r for r in rows if r.get("kind") == "sign_request"], key=lambda r: int(r["id"])
            ),
            "receipts": sorted(
                [r for r in rows if r.get("kind") == "receipt"], key=lambda r: int(r["id"])
            ),
            "materials": sorted(
                [r for r in rows if r.get("kind") == "material"], key=lambda r: int(r["id"])
            ),
            "events": sorted(
                [r for r in rows if r.get("kind") == "event"], key=lambda r: int(r["id"])
            ),
        }

    def list_meetings(self) -> list[dict[str, Any]]:
        rows = self._rows()
        return [self.meeting_bundle(rows, m) for m in sorted(
            (r for r in rows if r.get("kind") == "meeting"), key=lambda m: int(m["id"])
        )]

    def ensure_meeting_for_cross_border(
        self,
        cross_border_id: int,
        values: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """通用动作桥接用：为联防档案确保存在一个本轮会签会议（已存在则复用）。"""
        rows = self._rows()
        existing = [
            m for m in rows
            if m.get("kind") == "meeting" and m.get("cross_border_id") == int(cross_border_id)
        ]
        if existing:
            meeting = sorted(existing, key=lambda m: int(m["id"]))[-1]
            return self.meeting_bundle(rows, meeting)
        payload = dict(values or {})
        payload["cross_border_id"] = cross_border_id
        created = self.create_meeting(payload)
        return created["meeting"]

    def get_meeting(self, ref: Any) -> dict[str, Any]:
        rows = self._rows()
        return self.meeting_bundle(rows, self._meeting(rows, ref))

    def bundle_for_reporting(self, reporting_id: Any) -> dict[str, Any]:
        """收件详情页聚合：报送档案 + 关联凭据 + 本轮代理权限 + 会签回执。"""
        try:
            rid = int(reporting_id)
        except (TypeError, ValueError):
            rid = reporting_id  # type: ignore[assignment]
        reporting = store.find("data_reporting", rid) if isinstance(rid, int) else None
        rows = self._rows()
        cred = next(
            (c for c in rows if c.get("kind") == "credential" and c.get("reporting_id") == rid),
            None,
        )
        if cred is None and isinstance(rid, int):
            # 也允许凭据通过备注/上下文字段间接关联时按最近签发兜底（仅展示，不臆造）。
            cred = None
        meeting = self._meeting(rows, cred.get("meeting_id") if cred else None)
        bundle = self.meeting_bundle(rows, meeting) if meeting else {"units": [], "credentials": [], "sign_requests": [], "receipts": []}
        return {
            "ok": True,
            "reporting_id": rid,
            "reporting": reporting,
            "credential": cred,
            "meeting": {k: v for k, v in bundle.items() if k not in ("units", "credentials", "sign_requests", "receipts")},
            "units": bundle.get("units", []),
            "credentials": bundle.get("credentials", []),
            "sign_requests": bundle.get("sign_requests", []),
            "receipts": bundle.get("receipts", []),
            "materials": bundle.get("materials")
            if "materials" in bundle else [m for m in rows if m.get("kind") == "material"],
        }

    def bundle_for_cross_border(self, cross_border_id: int) -> dict[str, Any] | None:
        rows = self._rows()
        meetings = [m for m in rows if m.get("kind") == "meeting" and m.get("cross_border_id") == cross_border_id]
        if not meetings:
            return None
        return self.meeting_bundle(rows, sorted(meetings, key=lambda m: int(m["id"]))[-1])

    # ── 命令：创建会议 ───────────────────────────────────────────────────
    def create_meeting(self, values: dict[str, Any]) -> dict[str, Any]:
        return self._mutate(lambda rows: self._create_meeting(rows, values))

    def _create_meeting(self, rows, values: dict[str, Any]) -> dict[str, Any]:
        cb_id = values.get("cross_border_id") or values.get("cross_border_entry_id")
        cb_row = store.find("cross_border", int(cb_id)) if cb_id not in (None, "") else None
        title = _norm(values.get("title") or values.get("meeting_name"))
        if not title and cb_row:
            title = f"{cb_row.get('联防区域', '跨境联防区')}本轮会签会议"
        if not title:
            raise Reject("缺少会议名称（title），或提供有效的 cross_border_id 以从联防档案生成",
                         code="MISSING_MEETING_TITLE")
        leader = _norm(values.get("leader") or values.get("issued_by") or (cb_row or {}).get("负责人") or "联防负责人")
        region = _norm(values.get("region") or (cb_row or {}).get("联防区域") or "")
        meeting_id = self._next_id(rows)
        code = _norm(values.get("code")) or f"MTG-{meeting_id:04d}"
        meeting = {
            "id": meeting_id,
            "kind": "meeting",
            "code": code,
            "cross_border_id": int(cb_id) if cb_id not in (None, "") else (int(cb_row["id"]) if cb_row else None),
            "title": title,
            "region": region,
            "leader": leader,
            "round_label": _norm(values.get("round_label") or values.get("round") or "本轮"),
            "meeting_date": _norm(values.get("meeting_date") or values.get("date") or datetime.now().strftime("%Y-%m-%d")),
            "status": "会签中",
            "created_at": now_text(),
            "note": _norm(values.get("note")),
        }
        rows.append(meeting)

        raw_units = values.get("units")
        unit_specs: list[dict[str, Any]] = []
        if isinstance(raw_units, list) and raw_units:
            for item in raw_units:
                if isinstance(item, str):
                    unit_specs.append({"unit_name": item})
                elif isinstance(item, dict):
                    unit_specs.append(item)
        elif cb_row and cb_row.get("参与单位"):
            for name in str(cb_row["参与单位"]).replace("，", "+").replace("、", "+").split("+"):
                name = name.strip()
                if name:
                    unit_specs.append({"unit_name": name})
        if not unit_specs:
            raise Reject("会议至少需要一个指定参与单位（units 或关联联防档案的参与单位）",
                         code="MISSING_UNITS")

        for spec in unit_specs:
            unit_name = _norm(spec.get("unit_name") or spec.get("name"))
            if not unit_name:
                continue
            seat_id = self._next_id(rows)
            alias = _norm(spec.get("alias"))
            seat_name = _norm(spec.get("seat_name") or spec.get("seat") or f"{unit_name}签收席")
            rows.append({
                "id": seat_id,
                "kind": "unit_seat",
                "meeting_id": meeting_id,
                "unit_name": unit_name,
                "alias": alias,
                "seat_name": seat_name,
                "unit_role": _norm(spec.get("unit_role") or spec.get("role") or "参与单位"),
                "paper_signed": bool(spec.get("paper_signed", False)),
                "paper_ref": _norm(spec.get("paper_ref")),
                "paper_holder": _norm(spec.get("paper_holder")),
                "status": "待签",
                "current_authorization_id": None,
                "receipt_id": None,
                "created_at": now_text(),
            })
        self._add_event(rows, "meeting_created", leader, meeting_id=meeting_id, title=title,
                        unit_count=len(self._seats(rows, meeting_id)))
        bundle = self.meeting_bundle(rows, meeting)
        return {"ok": True, "message": f"联防会议「{title}」已建立，登记 {len(bundle['units'])} 个待签单位与签收席",
                "meeting": bundle}

    # ── 命令：联防负责人签发会签凭据 ─────────────────────────────────────
    def issue_credential(self, values: dict[str, Any]) -> dict[str, Any]:
        return self._mutate(lambda rows: self._issue_credential(rows, values))

    def _issue_credential(self, rows, values: dict[str, Any]) -> dict[str, Any]:
        meeting = self._meeting(rows, values.get("meeting_id") or values.get("meeting_ref"))
        seats = self._seats(rows, int(meeting["id"]))
        if not seats:
            raise Reject("会议尚未登记单位签收席，无法签发会签凭据", code="NO_SEATS")

        # 凭据只能选中本会议内的单位；未显式选择时覆盖全部已登记单位。
        selected = values.get("units") or values.get("unit_names") or values.get("selected_units")
        chosen_seats: list[dict[str, Any]] = []
        if isinstance(selected, list) and selected:
            for item in selected:
                if isinstance(item, dict):
                    unit_ref = item.get("unit_name") or item.get("name") or item.get("unit")
                    seat = self._seat(rows, int(meeting["id"]), unit_ref)
                    chosen_seats.append(seat)
                else:
                    chosen_seats.append(self._seat(rows, int(meeting["id"]), item))
            # 去重（按单位名）
            seen: set[str] = set()
            deduped = []
            for seat in chosen_seats:
                if seat["unit_name"] not in seen:
                    seen.add(seat["unit_name"])
                    deduped.append(seat)
            chosen_seats = deduped
        else:
            chosen_seats = list(seats)

        reporting_id = values.get("reporting_id") or values.get("reporting_ref")
        if reporting_id not in (None, ""):
            try:
                reporting_id = int(reporting_id)
            except (TypeError, ValueError):
                raise Reject(f"关联信息报送档案 id 无效：{reporting_id}", code="BAD_REPORTING_ID")
            if store.find("data_reporting", reporting_id) is None:
                raise Reject(f"信息报送档案 {reporting_id} 不存在，无法以该凭据办理收件",
                             code="REPORTING_NOT_FOUND")
        else:
            reporting_id = None

        cred_id = self._next_id(rows)
        issued_by = _norm(values.get("issued_by") or values.get("leader") or meeting.get("leader"))
        cred = {
            "id": cred_id,
            "kind": "credential",
            "code": _norm(values.get("code")) or f"HSJ-{cred_id:04d}",
            "meeting_id": int(meeting["id"]),
            "title": _norm(values.get("title") or "跨境联防本轮报送会签凭据"),
            "issued_by": issued_by,
            "issued_at": _norm(values.get("issued_at") or values.get("at")) or now_text(),
            "reporting_id": reporting_id,
            "clerk": _norm(values.get("clerk") or values.get("receiver") or values.get("receiving_clerk")),
            "status": "已签发",
            "units": [
                {
                    "unit_name": s["unit_name"],
                    "alias": s.get("alias", ""),
                    "seat_name": s["seat_name"],
                    "unit_role": s.get("unit_role", ""),
                }
                for s in chosen_seats
            ],
            "receiving": None,
            "note": _norm(values.get("note")),
        }
        rows.append(cred)
        self._add_event(rows, "credential_issued", issued_by,
                        credential_id=cred_id, code=cred["code"], meeting_id=meeting["id"],
                        units=[u["unit_name"] for u in cred["units"]], reporting_id=reporting_id)
        bundle = self.meeting_bundle(rows, meeting)
        cred_view = next(c for c in bundle["credentials"] if c["id"] == cred_id)
        return {
            "ok": True,
            "message": f"联防负责人{issued_by}已签发会签凭据 {cred['code']}，"
                       f"指定会议「{meeting['title']}」的 {len(cred['units'])} 个单位与签收席，"
                       "请交收件员在信息报送收件确认时核验",
            "credential": cred_view,
            "meeting": {k: v for k, v in bundle.items() if k in ("id", "code", "title", "leader", "status")},
            "units": [self.permission_view(rows, meeting, s) for s in chosen_seats],
        }

    # ── 命令：单位登记授权 / 交接授权（切换代理）──────────────────────────
    def register_authorization(self, values: dict[str, Any]) -> dict[str, Any]:
        return self._mutate(lambda rows: self._register_authorization(rows, values))

    def _register_authorization(self, rows, values: dict[str, Any]) -> dict[str, Any]:
        meeting = self._meeting(rows, values.get("meeting_id") or values.get("meeting_ref"))
        seat = self._seat(rows, int(meeting["id"]), values.get("unit_name") or values.get("unit"))

        agent_name = _norm(
            values.get("agent_name") or values.get("representative")
            or values.get("successor_name") or values.get("new_agent") or values.get("name")
        )
        if not agent_name:
            raise Reject("缺少代表姓名（agent_name / successor_name）", code="MISSING_AGENT_NAME")

        raw_kind = str(values.get("kind") or values.get("auth_kind") or values.get("type") or "primary")
        if raw_kind in ("handover", "交接", "交接授权", "handover_authorization", "successor"):
            kind = "handover"
        else:
            kind = "primary"

        predecessor = _norm(values.get("predecessor_name") or values.get("old_agent") or values.get("old_representative"))
        if kind == "handover" and not predecessor:
            current = self._find_by_ref(rows, "authorization", seat.get("current_authorization_id"))
            if current:
                predecessor = current.get("agent_name", "")
            else:
                primary = [a for a in self._auths_for_unit(rows, meeting["id"], seat) if a.get("auth_kind") == "primary"]
                predecessor = sorted(primary, key=lambda a: int(a["id"]))[-1]["agent_name"] if primary else ""

        paper_ref = _norm(values.get("paper_ref") or values.get("paper_no") or seat.get("paper_ref"))
        if kind == "handover" and not paper_ref and seat.get("paper_signed"):
            paper_ref = seat.get("paper_ref") or ""

        auth_id = self._next_id(rows)
        label = _norm(values.get("agent_label") or values.get("label"))
        if not label:
            label = (f"接任代表（交接授权）" if kind == "handover"
                     else f"{seat.get('alias') or seat['unit_name']}会签代表")
        scopes = values.get("scopes")
        if not isinstance(scopes, list) or not scopes:
            scopes = HANDOVER_SCOPES if kind == "handover" else ["countersign"]
        auth = {
            "id": auth_id,
            "kind": "authorization",
            "code": _norm(values.get("code")) or f"AUTH-{auth_id:04d}",
            "meeting_id": int(meeting["id"]),
            "unit_name": seat["unit_name"],
            "alias": seat.get("alias", ""),
            "agent_name": agent_name,
            "agent_label": label,
            "auth_kind": kind,
            "status": "active",
            "granted_by": _norm(values.get("granted_by") or values.get("registered_by") or seat["unit_name"]),
            "registered_at": _norm(values.get("registered_at") or values.get("at")) or now_text(),
            "predecessor_name": predecessor if kind == "handover" else _norm(values.get("predecessor_name")),
            "successor_name": agent_name if kind == "handover" else None,
            "paper_ref": paper_ref,
            "paper_held_by": _norm(values.get("paper_held_by") or predecessor) if kind == "handover" else "",
            "paper_carried": bool(kind == "handover" and (paper_ref or values.get("paper_carried", True))),
            "scopes": scopes,
            "note": _norm(values.get("note")),
        }
        rows.append(auth)

        switched = False
        if kind == "handover":
            # 交接授权登记即切换当前代理：原授权置为被取代，但历史回执不动。
            for old in self._auths_for_unit(rows, meeting["id"], seat):
                if int(old["id"]) != auth_id and old.get("status") == "active":
                    old["status"] = "superseded"
            seat["current_authorization_id"] = auth_id
            switched = True
            if paper_ref:
                seat["paper_ref"] = paper_ref
                seat["paper_signed"] = True
        elif not seat.get("current_authorization_id"):
            seat["current_authorization_id"] = auth_id

        self._add_event(
            rows,
            "agent_switched" if switched else "authorization_registered",
            auth["granted_by"],
            authorization_id=auth_id,
            meeting_id=meeting["id"],
            unit_name=seat["unit_name"],
            auth_kind=kind,
            agent_name=agent_name,
            predecessor_name=predecessor if switched else None,
            paper_ref=paper_ref if switched else None,
        )
        view = self.permission_view(rows, meeting, seat)
        message = (
            f"单位「{seat['unit_name']}」已登记交接授权：{predecessor or '原代表'} → {agent_name}，"
            f"接任者可携原签纸件（{paper_ref or '纸件编号待补'}）交接并补签尚未电子受理的同轮材料；"
            "原代表已办结的线上签认仍归原人，签认时间与资格不变"
            if switched else
            f"单位「{seat['unit_name']}」代表「{agent_name}」的会签授权已登记，"
            f"仅限会议「{meeting['title']}」与本单位使用"
        )
        return {"ok": True, "message": message, "authorization": auth, "unit": view,
                "switched": switched, "meeting_id": meeting["id"]}

    def switch_agent(self, values: dict[str, Any]) -> dict[str, Any]:
        """切换代理的便捷入口：等价于登记 handover 交接授权。"""
        payload = dict(values)
        payload.setdefault("kind", "handover")
        if not payload.get("agent_name") and payload.get("successor_name"):
            payload["agent_name"] = payload["successor_name"]
        return self.register_authorization(payload)

    # ── 命令：发出电子签领请求 ───────────────────────────────────────────
    def send_sign_request(self, values: dict[str, Any]) -> dict[str, Any]:
        return self._mutate(lambda rows: self._send_sign_request(rows, values))

    def _send_sign_request(self, rows, values: dict[str, Any]) -> dict[str, Any]:
        meeting = self._meeting(rows, values.get("meeting_id") or values.get("meeting_ref"))
        seat = self._seat(rows, int(meeting["id"]), values.get("unit_name") or values.get("unit"))
        cred = self._credential(rows, meeting, values.get("credential_id"), seat["unit_name"])
        if cred is None and values.get("credential_id") not in (None, ""):
            cred = self._find_by_ref(rows, "credential", values.get("credential_id"))
        auth = self._authorization(rows, meeting, seat, values, require_active=False)

        material_ref = _norm(values.get("material_ref") or values.get("material_id") or values.get("item_ref"))
        request_key = _norm(values.get("request_key")) or f"{meeting['id']}|{seat['unit_name']}|{auth['id']}|{material_ref}"
        existing = next(
            (q for q in rows if q.get("kind") == "sign_request" and q.get("request_key") == request_key
             and q.get("status") not in ("cancelled",)),
            None,
        )
        if existing is not None and not values.get("force_new"):
            return {
                "ok": True, "duplicate": True,
                "message": f"电子签领请求 {existing['code']} 已落库，重复发送返回原请求（不重复生成签认）",
                "request": existing,
            }

        qid = self._next_id(rows)
        req = {
            "id": qid,
            "kind": "sign_request",
            "code": _norm(values.get("code")) or f"SQ-{qid:04d}",
            "meeting_id": int(meeting["id"]),
            "credential_id": cred["id"] if cred else None,
            "reporting_id": cred.get("reporting_id") if cred else values.get("reporting_id"),
            "unit_name": seat["unit_name"],
            "alias": seat.get("alias", ""),
            "authorization_id": auth["id"],
            "agent_name": auth.get("agent_name"),
            "agent_label": auth.get("agent_label"),
            "auth_kind": auth.get("auth_kind"),
            "channel": "online",
            "status": "sent",
            "request_key": request_key,
            "material_ref": material_ref,
            "persisted": True,
            "created_at": now_text(),
            "sent_at": _norm(values.get("sent_at") or values.get("at")) or now_text(),
            "callback_at": None,
            "callback_signer": None,
            "receipt_id": None,
            "note": _norm(values.get("note") or "联防会签页发出的代表电子签领请求"),
        }
        rows.append(req)
        self._add_event(rows, "sign_request_sent", values.get("operator") or "联防会签页",
                        request_id=qid, code=req["code"], meeting_id=meeting["id"],
                        unit_name=seat["unit_name"], agent_name=auth.get("agent_name"),
                        authorization_id=auth["id"], persisted=True)
        return {
            "ok": True, "duplicate": False,
            "message": f"已从联防会签页向「{seat['unit_name']}」原代理「{auth.get('agent_name')}」"
                       f"发出电子签领请求 {req['code']}（请求已落库）；若回包迟到，将按原请求对账",
            "request": req,
        }

    # ── 核心：单位签认（生成唯一有效回执）────────────────────────────────
    def _apply_receipt(
        self,
        rows,
        *,
        meeting: dict[str, Any],
        seat: dict[str, Any],
        auth: dict[str, Any],
        signer_name: str,
        via: str,
        paper_ref: str,
        signed_at: str | None,
        request: dict[str, Any] | None,
        note: str = "",
    ) -> dict[str, Any]:
        rid = self._next_id(rows)
        if auth.get("auth_kind") == "handover":
            qualification = (
                f"单位登记交接授权（{auth.get('predecessor_name') or '原代表'}→{auth.get('agent_name')}）："
                "携原签纸件交接并补签尚未电子受理的同轮材料"
            )
            via = via or "paper_handover"
            paper_ref = paper_ref or auth.get("paper_ref") or seat.get("paper_ref") or ""
        else:
            qualification = f"联防会签授权（{auth.get('agent_label') or '指定单位代表'}）：仅限本会议本单位"
            via = via or "online"
            paper_ref = paper_ref or auth.get("paper_ref") or ""

        receipt = {
            "id": rid,
            "kind": "receipt",
            "code": f"HZ-{rid:04d}",
            "meeting_id": int(meeting["id"]),
            "credential_id": request.get("credential_id") if request else None,
            "unit_name": seat["unit_name"],
            "alias": seat.get("alias", ""),
            "seat_name": seat.get("seat_name", ""),
            "signer_name": signer_name,
            "signer_label": auth.get("agent_label", ""),
            "authorization_id": auth["id"],
            "auth_kind": auth.get("auth_kind", "primary"),
            "qualification": qualification,
            "via": via,
            "paper_ref": paper_ref,
            "signed_at": signed_at or now_text(),
            "valid": True,
            "status": "已签认",
            "request_id": request["id"] if request else None,
            "settled_after_switch": bool(
                request is not None and auth.get("status") != "active"
            ),
            "created_at": now_text(),
            "note": note,
        }
        rows.append(receipt)
        seat["status"] = "已签"
        seat["receipt_id"] = rid
        if paper_ref and not seat.get("paper_ref"):
            seat["paper_ref"] = paper_ref
        if request is not None:
            request["status"] = "signed"
            request["callback_at"] = receipt["signed_at"]
            request["callback_signer"] = signer_name
            request["receipt_id"] = rid
        self._add_event(
            rows, "unit_countersigned", signer_name,
            receipt_id=rid, code=receipt["code"], meeting_id=meeting["id"],
            unit_name=seat["unit_name"], signer=signer_name,
            authorization_id=auth["id"], auth_kind=receipt["auth_kind"],
            signed_at=receipt["signed_at"], via=via, paper_ref=paper_ref,
            request_id=request["id"] if request else None,
        )
        return receipt

    def _sign(self, rows, values: dict[str, Any]) -> dict[str, Any]:
        meeting = self._meeting(rows, values.get("meeting_id") or values.get("meeting_ref"))
        seat = self._seat(rows, int(meeting["id"]), values.get("unit_name") or values.get("unit"))
        cred = self._credential(rows, meeting, values.get("credential_id"), seat["unit_name"])
        auth = self._authorization(rows, meeting, seat, values, require_active=True)

        existing = self._valid_receipt(rows, int(meeting["id"]), seat)
        if existing is not None:
            raise Reject(
                f"单位「{seat['unit_name']}」在本轮会议已存在唯一有效电子确认"
                f"（回执 {existing['code']}，实际签认人 {existing['signer_name']}，"
                f"签认时间 {existing['signed_at']}），不得重复签认；"
                "已完成会签在换代理后维持原资格与签认时间",
                code="UNIT_ALREADY_SIGNED",
                extra={"receipt": existing, "unit": self.permission_view(rows, meeting, seat)},
            )

        # 交接补签显式走 handover 授权解析（若传入的是旧授权 id 且已被取代，上面已拒绝）。
        force_handover = str(values.get("mode") or values.get("sign_mode") or "") in (
            "handover", "paper_handover", "交接补签"
        ) or ("补签" in str(values.get("action") or ""))
        if force_handover and auth.get("auth_kind") != "handover":
            handovers = [
                a for a in self._auths_for_unit(rows, meeting["id"], seat)
                if a.get("auth_kind") == "handover" and a.get("status") == "active"
            ]
            if handovers:
                auth = sorted(handovers, key=lambda a: int(a["id"]))[-1]

        receipt = self._apply_receipt(
            rows,
            meeting=meeting, seat=seat, auth=auth,
            signer_name=_norm(values.get("signer_name") or auth.get("agent_name")),
            via=_norm(values.get("via") or values.get("channel")),
            paper_ref=_norm(values.get("paper_ref")),
            signed_at=_norm(values.get("signed_at") or values.get("sign_time") or values.get("at")) or None,
            request=None,
            note=_norm(values.get("note")),
        )
        unit_view = self.permission_view(rows, meeting, seat)
        return {
            "ok": True,
            "message": f"会签完成：{seat['unit_name']}（{seat.get('alias') or '本单位'}）由"
                       f"「{receipt['signer_name']}」凭{receipt['qualification'].split('：')[0]}"
                       f"于 {receipt['signed_at']} 签认，回执 {receipt['code']} 已关联本轮代理权限",
            "receipt": receipt,
            "unit": unit_view,
            "credential": cred,
            "meeting_id": meeting["id"],
        }

    def sign(self, values: dict[str, Any]) -> dict[str, Any]:
        """代表签认 / 交接补签的公开入口（业务规则见 ``_sign``）。"""
        return self._mutate(lambda rows: self._sign(rows, values))

    # ── 命令：签领回包（迟到回调，区分请求落库与否）────────────────────────
    def callback(self, values: dict[str, Any], request_ref: Any = None) -> dict[str, Any]:
        payload = dict(values or {})
        if request_ref not in (None, ""):
            payload.setdefault("request_id", request_ref)
        return self._mutate(lambda rows: self._callback(rows, payload))

    def _callback(self, rows, values: dict[str, Any]) -> dict[str, Any]:
        ref = values.get("request_id") or values.get("request_ref") or values.get("request_key")
        req = None
        if ref not in (None, ""):
            req = self._find_by_ref(rows, "sign_request", ref)
            if req is None and not str(ref).replace("-", "").isdigit():
                req = next((q for q in rows if q.get("kind") == "sign_request" and q.get("request_key") == ref), None)

        if req is None:
            # 旧请求未落库：迟到回包没有原请求可关联，不得凭空生成电子确认。
            meeting_ref = values.get("meeting_id")
            meeting = None
            if meeting_ref not in (None, ""):
                meeting = self._find_by_ref(rows, "meeting", meeting_ref)
            self._add_event(
                rows, "orphan_callback_rejected", values.get("operator") or "签领回包",
                request_ref=ref, meeting_id=meeting["id"] if meeting else None,
                unit_name=values.get("unit_name"),
                reason="旧电子签领请求未落库，回包不予受理、不生成回执",
            )
            return {
                "ok": False,
                "code": "SIGN_REQUEST_NOT_PERSISTED",
                "message": "旧代表的电子签领请求未落库，迟到回包找不到原请求关联；"
                           "不得据此生成甲单位电子确认，请由接任者凭交接授权办理尚未结清的材料",
                "request": None,
            }

        meeting = self._meeting(rows, req.get("meeting_id"))
        seat = self._seat(rows, int(meeting["id"]), req.get("unit_name"))

        if req.get("receipt_id"):
            existing = self._find_by_ref(rows, "receipt", req["receipt_id"])
            return {
                "ok": True, "duplicate": True,
                "message": f"签领请求 {req['code']} 的回包已结算，回执 {existing.get('code') if existing else req['receipt_id']} 保持不变",
                "request": req, "receipt": existing,
            }

        existing = self._valid_receipt(rows, int(meeting["id"]), seat)
        if existing is not None:
            req["status"] = "stale"
            req["callback_at"] = now_text()
            self._add_event(rows, "stale_callback_rejected", req.get("agent_name") or "签领回包",
                            request_id=req["id"], unit_name=seat["unit_name"],
                            existing_receipt_id=existing["id"],
                            reason="回包迟到时本单位已有唯一有效电子确认，旧请求回包不再生成确认")
            return {
                "ok": False,
                "code": "UNIT_ALREADY_SIGNED",
                "message": f"旧请求 {req['code']} 的迟到回包到达，但「{seat['unit_name']}」已有有效确认"
                           f"（{existing['code']}，签认人 {existing['signer_name']}，{existing['signed_at']}）；"
                           "该旧回包标记为过期，不产生第二份电子确认",
                "request": req, "receipt": existing,
            }

        auth = self._find_by_ref(rows, "authorization", req.get("authorization_id"))
        if auth is None:
            raise Reject(f"签领请求 {req['code']} 关联的授权已缺失，无法结算回包",
                         code="AUTHORIZATION_MISSING")
        signed_at = _norm(values.get("signed_at") or values.get("sign_time") or req.get("sent_at")) or None
        receipt = self._apply_receipt(
            rows,
            meeting=meeting, seat=seat, auth=auth,
            signer_name=_norm(values.get("signer_name") or req.get("agent_name") or auth.get("agent_name")),
            via="online",
            paper_ref=_norm(values.get("paper_ref")),
            signed_at=signed_at,
            request=req,
            note="由已落库旧签领请求的迟到回包结算，签认归原代理",
        )
        return {
            "ok": True,
            "message": f"已落库旧请求 {req['code']} 的迟到回包完成对账："
                       f"「{seat['unit_name']}」本轮唯一电子确认归原代理「{receipt['signer_name']}」，"
                       f"签认时间 {receipt['signed_at']}，资格为 {receipt['qualification'].split('：')[0]}",
            "request": req, "receipt": receipt,
            "unit": self.permission_view(rows, meeting, seat),
        }

    # ── 命令：同轮材料登记与补签（电子受理）──────────────────────────────
    def register_material(self, values: dict[str, Any]) -> dict[str, Any]:
        return self._mutate(lambda rows: self._register_material(rows, values))

    def _register_material(self, rows, values: dict[str, Any]) -> dict[str, Any]:
        meeting = self._meeting(rows, values.get("meeting_id"))
        seat = self._seat(rows, int(meeting["id"]), values.get("unit_name") or values.get("unit"))
        mid = self._next_id(rows)
        material = {
            "id": mid,
            "kind": "material",
            "code": _norm(values.get("code")) or f"MAT-{mid:04d}",
            "meeting_id": int(meeting["id"]),
            "credential_id": values.get("credential_id"),
            "reporting_id": values.get("reporting_id"),
            "unit_name": seat["unit_name"],
            "alias": seat.get("alias", ""),
            "title": _norm(values.get("title") or values.get("material_name") or "同轮联防材料"),
            "ref_code": _norm(values.get("ref_code") or values.get("paper_ref")),
            "material_kind": _norm(values.get("material_kind") or values.get("kind_material") or "electronic"),
            "status": _norm(values.get("status") or "待电子受理"),
            "holder": _norm(values.get("holder") or seat.get("paper_holder")),
            "accepted_by": None,
            "accepted_at": None,
            "receipt_id": None,
            "created_at": now_text(),
            "note": _norm(values.get("note")),
        }
        rows.append(material)
        return {"ok": True, "message": f"材料「{material['title']}」已登记到 {seat['unit_name']} 本轮名下",
                "material": material}

    def accept_material(self, material_ref: Any, values: dict[str, Any]) -> dict[str, Any]:
        payload = dict(values or {})
        payload["material_ref"] = material_ref
        return self._mutate(lambda rows: self._accept_material(rows, payload))

    def _accept_material(self, rows, values: dict[str, Any]) -> dict[str, Any]:
        material = self._find_by_ref(rows, "material", values.get("material_ref"))
        if material is None:
            raise Reject(f"材料不存在：{values.get('material_ref')}", code="MATERIAL_NOT_FOUND")
        meeting = self._meeting(rows, material.get("meeting_id"))
        seat = self._seat(rows, int(meeting["id"]), material.get("unit_name"))
        if material.get("status") == "已受理":
            return {"ok": True, "duplicate": True,
                    "message": f"材料 {material['code']} 已由「{material.get('accepted_by')}」于 "
                               f"{material.get('accepted_at')} 电子受理，不重复办理",
                    "material": material}
        auth = self._authorization(rows, meeting, seat, values, require_active=True)
        # 交接授权可以补签尚未电子受理的同轮材料；普通在任授权同样可以。
        material["status"] = "已受理"
        material["accepted_by"] = auth.get("agent_name")
        material["accepted_at"] = _norm(values.get("accepted_at") or values.get("at")) or now_text()
        material["accept_authorization_id"] = auth["id"]
        material["accept_auth_kind"] = auth.get("auth_kind")
        self._add_event(rows, "material_accepted", auth.get("agent_name"),
                        material_id=material["id"], meeting_id=meeting["id"],
                        unit_name=seat["unit_name"], auth_kind=auth.get("auth_kind"),
                        title=material.get("title"))
        return {
            "ok": True,
            "message": f"材料「{material['title']}」已由「{auth.get('agent_name')}」"
                       f"（{auth.get('auth_kind')} 授权）补签并电子受理",
            "material": material,
            "unit": self.permission_view(rows, meeting, seat),
        }

    # ── 命令：收件员按凭据办理信息报送收件确认 ────────────────────────────
    def receive_reporting(self, reporting_id: Any, values: dict[str, Any]) -> dict[str, Any]:
        payload = dict(values or {})
        payload["reporting_id"] = reporting_id
        return self._mutate(lambda rows: self._receive_reporting(rows, payload))

    def _receive_reporting(self, rows, values: dict[str, Any]) -> dict[str, Any]:
        try:
            rid = int(values.get("reporting_id"))
        except (TypeError, ValueError):
            raise Reject(f"信息报送档案 id 无效：{values.get('reporting_id')}", code="BAD_REPORTING_ID")
        reporting = store.find("data_reporting", rid)
        if reporting is None:
            raise Reject(f"信息报送档案 {rid} 不存在", code="REPORTING_NOT_FOUND")

        cred = None
        if values.get("credential_id") not in (None, ""):
            cred = self._find_by_ref(rows, "credential", values.get("credential_id"))
            if cred is None:
                raise Reject(f"会签凭据不存在：{values.get('credential_id')}", code="CREDENTIAL_NOT_FOUND")
        else:
            cred = next((c for c in rows if c.get("kind") == "credential" and c.get("reporting_id") == rid), None)
            if cred is None:
                creds = [c for c in rows if c.get("kind") == "credential"]
                cred = sorted(creds, key=lambda c: int(c["id"]))[-1] if creds else None
                if cred is not None and not cred.get("reporting_id"):
                    cred["reporting_id"] = rid

        if cred is None:
            raise Reject("尚未找到联防负责人签发的会签凭据，收件确认无法识别待签单位与签收席",
                         code="NO_CREDENTIAL")
        if cred.get("status") == "已作废":
            raise Reject(f"会签凭据 {cred['code']} 已作废，不能据此办理收件", code="CREDENTIAL_VOID")

        meeting = self._meeting(rows, cred.get("meeting_id"))
        clerk = _norm(values.get("clerk") or values.get("operator") or values.get("receiver")
                      or cred.get("clerk") or "收件员")
        identified = []
        for spec in cred.get("units", []):
            seat = self._seat(rows, int(meeting["id"]), spec.get("unit_name"))
            view = self.permission_view(rows, meeting, seat)
            identified.append({
                "unit_name": seat["unit_name"],
                "alias": seat.get("alias", ""),
                "seat_name": seat["seat_name"],
                "seat_status": seat.get("status"),
                "actual_signer": view["actual_signer"],
                "signed_at": view["signed_at"],
                "can_sign": view["can_sign"],
                "current_agent_name": view["current_agent_name"],
            })
        receiving = {
            "clerk": clerk,
            "received_at": _norm(values.get("received_at") or values.get("at")) or now_text(),
            "credential_code": cred["code"],
            "identified_units": identified,
            "note": _norm(values.get("note")),
        }
        cred["receiving"] = receiving
        if cred.get("status") == "已签发":
            cred["status"] = "收件已核"
        self._add_event(rows, "receiving_confirmed", clerk,
                        reporting_id=rid, credential_id=cred["id"], credential_code=cred["code"],
                        meeting_id=meeting["id"],
                        pending_units=[u["unit_name"] for u in identified if not u["actual_signer"]])
        bundle = self.bundle_for_reporting(rid)
        return {
            "ok": True,
            "message": f"收件员「{clerk}」已按会签凭据 {cred['code']} 办理信息报送 {rid} 的收件确认，"
                       f"识别待签单位/签收席 {len(identified)} 个，其中 "
                       f"{sum(1 for u in identified if u['actual_signer'])} 个已完成会签",
            "reporting": reporting,
            "credential": cred,
            "receiving": receiving,
            "bundle": bundle,
        }

    # ── 演示数据重置 ──────────────────────────────────────────────────────
    def reset_demo(self) -> dict[str, Any]:
        def _reset(rows):
            rows.clear()
            rows.extend(copy.deepcopy(SEED_ROWS.get(KEY, [])))
            return {"ok": True, "message": f"跨境会签演示数据已重置（{len(rows)} 条实体）",
                    "state": self.state()}
        return self._mutate(_reset)


countersign_service = CountersignService()
