"""跨境联防会签接口：会议、会签凭据、代表授权、签领请求、回执与收件聚合。

路由全部使用显式路径并在 ``routers/__init__.py`` 中先于通用 ``/{module}``
路由注册，避免 ``/api/countersign/...`` 被动态资源路由吞掉。
业务规则全部在 ``app.services.countersign`` 中，路由层只做参数收口。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.services.countersign import Reject, countersign_service as cs

router = APIRouter(tags=["跨境联防会签"])


def _ok(payload: dict[str, Any]) -> dict[str, Any]:
    """服务层业务拒绝以 ``ok=False`` 信封返回（与通用动作接口约定一致，HTTP 200）。"""
    return payload


# ── 聚合查询 ──────────────────────────────────────────────────────────────

@router.get("/api/countersign/state")
def countersign_state() -> dict[str, Any]:
    return cs.state()


@router.get("/api/countersign/meetings")
def list_meetings() -> dict[str, Any]:
    return {"ok": True, "items": cs.list_meetings(), "total": len(cs.list_meetings())}


@router.get("/api/countersign/meetings/{meeting_ref}")
def get_meeting(meeting_ref: str) -> dict[str, Any]:
    try:
        return {"ok": True, "meeting": cs.get_meeting(meeting_ref)}
    except Reject as exc:
        raise HTTPException(status_code=404, detail=exc.message) from exc


@router.get("/api/countersign/credentials")
def list_credentials(meeting_id: str | None = Query(default=None)) -> dict[str, Any]:
    state = cs.state()
    items = state["credentials"]
    if meeting_id is not None:
        ref = int(meeting_id) if str(meeting_id).isdigit() else meeting_id
        meeting = cs.get_meeting(ref)
        items = [c for c in items if c.get("meeting_id") == meeting["id"]]
    return {"ok": True, "items": items, "total": len(items)}


@router.get("/api/countersign/credentials/{credential_ref}")
def get_credential(credential_ref: str) -> dict[str, Any]:
    rows = cs._rows()  # noqa: SLF001 - 只读聚合
    cred = cs._find_by_ref(rows, "credential", credential_ref)  # noqa: SLF001
    if cred is None:
        raise HTTPException(status_code=404, detail=f"会签凭据不存在：{credential_ref}")
    meeting = cs.meeting_bundle(rows, cs._meeting(rows, cred.get("meeting_id")))  # noqa: SLF001
    units = [u for u in meeting["units"] if any(
        u["unit_name"] == spec.get("unit_name") for spec in cred.get("units", [])
    )]
    return {"ok": True, "credential": cred, "units": units, "meeting": {
        k: v for k, v in meeting.items() if k in ("id", "code", "title", "leader", "status")
    }}


@router.get("/api/countersign/authorizations")
def list_authorizations(
    meeting_id: str | None = Query(default=None),
    unit: str | None = Query(default=None),
) -> dict[str, Any]:
    items = cs.state()["authorizations"]
    if meeting_id is not None:
        items = [a for a in items if str(a.get("meeting_id")) == str(meeting_id)]
    if unit:
        from app.services.countersign import unit_matches

        items = [a for a in items if unit_matches(unit, a.get("unit_name"), a.get("alias"))]
    return {"ok": True, "items": items, "total": len(items)}


@router.get("/api/countersign/sign-requests")
def list_sign_requests(
    meeting_id: str | None = Query(default=None),
    unit: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> dict[str, Any]:
    items = cs.state()["sign_requests"]
    if meeting_id is not None:
        items = [q for q in items if str(q.get("meeting_id")) == str(meeting_id)]
    if unit:
        from app.services.countersign import unit_matches

        items = [q for q in items if unit_matches(unit, q.get("unit_name"), q.get("alias"))]
    if status:
        items = [q for q in items if q.get("status") == status]
    return {"ok": True, "items": items, "total": len(items)}


@router.get("/api/countersign/receipts")
def list_receipts(
    meeting_id: str | None = Query(default=None),
    unit: str | None = Query(default=None),
) -> dict[str, Any]:
    items = cs.state()["receipts"]
    if meeting_id is not None:
        items = [r for r in items if str(r.get("meeting_id")) == str(meeting_id)]
    if unit:
        from app.services.countersign import unit_matches

        items = [r for r in items if unit_matches(unit, r.get("unit_name"), r.get("alias"))]
    return {"ok": True, "items": items, "total": len(items)}


@router.get("/api/countersign/materials")
def list_materials(meeting_id: str | None = Query(default=None)) -> dict[str, Any]:
    items = cs.state()["materials"]
    if meeting_id is not None:
        items = [m for m in items if str(m.get("meeting_id")) == str(meeting_id)]
    return {"ok": True, "items": items, "total": len(items)}


@router.get("/api/countersign/events")
def list_events() -> dict[str, Any]:
    items = cs.state()["events"]
    return {"ok": True, "items": items, "total": len(items)}


# ── 信息报送收件详情聚合（下划线与连字符两种模块名均可）─────────────────────

@router.get("/api/data_reporting/{reporting_id}/countersign")
def reporting_countersign_bundle(reporting_id: int) -> dict[str, Any]:
    return cs.bundle_for_reporting(reporting_id)


@router.get("/api/data-reporting/{reporting_id}/countersign")
def reporting_countersign_bundle_alias(reporting_id: int) -> dict[str, Any]:
    return cs.bundle_for_reporting(reporting_id)


# ── 命令：会议与凭据 ──────────────────────────────────────────────────────

@router.post("/api/countersign/meetings")
def create_meeting(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return _ok(cs.create_meeting(payload or {}))
    except Reject as exc:
        return exc.envelope()


@router.post("/api/countersign/credentials")
def issue_credential(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return _ok(cs.issue_credential(payload or {}))
    except Reject as exc:
        return exc.envelope()


@router.post("/api/countersign/meetings/{meeting_ref}/credentials")
def issue_credential_for_meeting(meeting_ref: str, payload: dict[str, Any]) -> dict[str, Any]:
    body = dict(payload or {})
    body.setdefault("meeting_id", meeting_ref)
    try:
        return _ok(cs.issue_credential(body))
    except Reject as exc:
        return exc.envelope()


# ── 命令：授权与代理切换 ────────────────────────────────────────────────

@router.post("/api/countersign/authorizations")
def register_authorization(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return _ok(cs.register_authorization(payload or {}))
    except Reject as exc:
        return exc.envelope()


@router.post("/api/countersign/agent-switch")
def switch_agent(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return _ok(cs.switch_agent(payload or {}))
    except Reject as exc:
        return exc.envelope()


# ── 命令：签领请求与回包 ─────────────────────────────────────────────────

@router.post("/api/countersign/sign-requests")
def send_sign_request(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return _ok(cs.send_sign_request(payload or {}))
    except Reject as exc:
        return exc.envelope()


@router.post("/api/countersign/sign-requests/callback")
def sign_request_callback_body(payload: dict[str, Any]) -> dict[str, Any]:
    return cs.callback(payload or {})


@router.post("/api/countersign/sign-requests/{request_ref}/callback")
def sign_request_callback(request_ref: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    return cs.callback(payload or {}, request_ref=request_ref)


# ── 命令：代表签认 / 交接补签 ────────────────────────────────────────────

@router.post("/api/countersign/sign")
def sign(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return _ok(cs.sign(payload or {}))
    except Reject as exc:
        return exc.envelope()


@router.post("/api/countersign/sign-confirm")
def sign_confirm_alias(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return _ok(cs.sign(payload or {}))
    except Reject as exc:
        return exc.envelope()


@router.post("/api/countersign/handover-sign")
def handover_sign(payload: dict[str, Any]) -> dict[str, Any]:
    body = dict(payload or {})
    body.setdefault("mode", "handover")
    try:
        return _ok(cs.sign(body))
    except Reject as exc:
        return exc.envelope()


# ── 命令：同轮材料补签受理 ───────────────────────────────────────────────

@router.post("/api/countersign/materials")
def register_material(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return _ok(cs.register_material(payload or {}))
    except Reject as exc:
        return exc.envelope()


@router.post("/api/countersign/materials/{material_ref}/accept")
def accept_material(material_ref: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        return _ok(cs.accept_material(material_ref, payload or {}))
    except Reject as exc:
        return exc.envelope()


# ── 命令：信息报送收件确认 ────────────────────────────────────────────────

@router.post("/api/data_reporting/{reporting_id}/countersign/receive")
def receive_reporting(reporting_id: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        return _ok(cs.receive_reporting(reporting_id, payload or {}))
    except Reject as exc:
        return exc.envelope()


@router.post("/api/data-reporting/{reporting_id}/countersign/receive")
def receive_reporting_alias(reporting_id: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        return _ok(cs.receive_reporting(reporting_id, payload or {}))
    except Reject as exc:
        return exc.envelope()


# ── 跨境联防档案命名空间下的兼容别名 ─────────────────────────────────────

@router.get("/api/cross_border/{cross_border_id}/countersign")
def cross_border_countersign(cross_border_id: int) -> dict[str, Any]:
    bundle = cs.bundle_for_cross_border(cross_border_id)
    if bundle is None:
        raise HTTPException(status_code=404, detail=f"联防档案 {cross_border_id} 尚未建立会签会议")
    return {"ok": True, "meeting": bundle}


@router.post("/api/cross_border/{cross_border_id}/countersign/credentials")
def cb_issue_credential(cross_border_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    body = dict(payload or {})
    body.setdefault("cross_border_id", cross_border_id)
    try:
        meeting = cs._meeting(cs._rows(), body.get("meeting_id"))  # noqa: SLF001
        if meeting.get("cross_border_id") != cross_border_id and not body.get("meeting_id"):
            body["meeting_id"] = meeting["id"]
        return _ok(cs.issue_credential(body))
    except Reject as exc:
        return exc.envelope()


@router.post("/api/cross_border/{cross_border_id}/countersign/sign-requests")
def cb_send_request(cross_border_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    body = dict(payload or {})
    body.setdefault("cross_border_id", cross_border_id)
    try:
        rows = cs._rows()  # noqa: SLF001
        meetings = [m for m in rows if m.get("kind") == "meeting" and m.get("cross_border_id") == cross_border_id]
        if meetings and not body.get("meeting_id"):
            body["meeting_id"] = sorted(meetings, key=lambda m: int(m["id"]))[-1]["id"]
        return _ok(cs.send_sign_request(body))
    except Reject as exc:
        return exc.envelope()


@router.post("/api/cross_border/{cross_border_id}/countersign/sign")
def cb_sign(cross_border_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    body = dict(payload or {})
    body.setdefault("cross_border_id", cross_border_id)
    try:
        rows = cs._rows()  # noqa: SLF001
        meetings = [m for m in rows if m.get("kind") == "meeting" and m.get("cross_border_id") == cross_border_id]
        if meetings and not body.get("meeting_id"):
            body["meeting_id"] = sorted(meetings, key=lambda m: int(m["id"]))[-1]["id"]
        return _ok(cs.sign(body))
    except Reject as exc:
        return exc.envelope()


# ── 演示数据重置（演练与自检用）──────────────────────────────────────────

@router.post("/api/countersign/reset-demo")
def reset_demo() -> dict[str, Any]:
    return cs.reset_demo()
