"""跨境联防会签能力的端到端规则检验。

覆盖任务书要求的两条对账分支（旧签领请求已落库 / 未落库）以及：
- 授权严格限定指定会议与单位，跨单位代理不能代签；
- 每（会议,单位）本轮仅一份有效电子确认，乙单位早已签过不得再签；
- 换代理后历史回执的实际签认人、资格与签认时间不变；
- 交接授权允许接任者携原签纸件交接并补签未电子受理材料；
- 收件详情聚合本轮代理权限、实际签认人与仍可办理方；
- 通用动作接口（/api/{module}/{id}/actions）桥接可用。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def jpost(path: str, body: dict | None = None) -> dict:
    response = client.post(path, json=body or {})
    assert response.status_code == 200, f"POST {path} -> {response.status_code}: {response.text}"
    return response.json()


def jget(path: str) -> dict:
    response = client.get(path)
    assert response.status_code == 200, f"GET {path} -> {response.status_code}: {response.text}"
    return response.json()


@pytest.fixture(autouse=True)
def reset_countersign_seed():
    """每个用例前把会签域恢复到任务叙事的种子状态（其它模块数据保持仓库现状）。"""
    jpost("/api/countersign/reset-demo")
    yield


# ── 种子叙事形态 ──────────────────────────────────────────────────────────

def test_seed_narrative_shape() -> None:
    state = jget("/api/countersign/state")
    meeting = next(m for m in state["meetings"] if m["code"] == "MTG-2026Q4-A-B")
    assert meeting["cross_border_id"] == 1
    units = {u["alias"]: u for u in meeting["units"]}

    a, b, c = units["甲单位"], units["乙单位"], units["市疫控"]
    assert a["unit_name"] == "A县畜牧兽医局"
    assert a["seat_name"] == "A县-01签收席"
    assert a["paper_ref"] == "PAPER-A-2026Q4-01"
    assert a["paper_holder"] == "周守正"
    assert a["actual_signer"] is None
    assert a["can_sign"] is True
    assert a["current_agent_name"] == "周守正"

    assert b["actual_signer"] == "林敬之"
    assert b["signed_at"] == "2026-12-05 15:20:00"
    assert b["receipt"]["unit_name"] == "B县畜牧兽医局"
    assert b["receipt"]["authorization_id"] == 7
    assert b["can_sign"] is False

    assert c["current_agent_name"] == "高防控"
    assert c["can_sign"] is True

    request = next(q for q in state["sign_requests"] if q["code"] == "SQ-2026Q4-A01")
    assert request["persisted"] is True
    assert request["status"] == "sent"
    assert request["agent_name"] == "周守正"
    assert request["authorization_id"] == 6

    bundle = jget("/api/data_reporting/4/countersign")
    assert bundle["credential"]["code"] == "HSJ-2026Q4-001"
    assert bundle["reporting"]["id"] == 4
    assert "跨境联防办公室" in bundle["reporting"]["报送单位"]


# ── 授权范围：跨会议 / 跨单位不得代签 ─────────────────────────────────────

def test_cross_unit_agent_cannot_sign_for_other_unit() -> None:
    # 乙单位的授权（id=7）拿去签甲单位
    env = jpost("/api/countersign/sign", {
        "meeting_id": 1, "unit_name": "甲单位", "authorization_id": 7,
    })
    assert env["ok"] is False
    assert env["code"] == "AUTH_SCOPE_MISMATCH"
    assert env["authorization_unit"] == "B县畜牧兽医局"
    assert env["target_unit"] == "A县畜牧兽医局"

    # 甲原代理的授权（id=6）拿去签乙单位
    env = jpost("/api/countersign/sign", {
        "meeting_id": 1, "unit_name": "乙单位", "authorization_id": 6,
    })
    assert env["ok"] is False
    assert env["code"] == "AUTH_SCOPE_MISMATCH"

    # 甲授权拿到另一个会议（不存在的会议引用）也必须被拒
    env = jpost("/api/countersign/sign", {
        "meeting_id": 999, "unit_name": "甲单位", "authorization_id": 6,
    })
    assert env["ok"] is False
    assert env["code"] == "MEETING_NOT_FOUND"


# ── 乙单位早已签过：不得再签，单位与时间不变 ─────────────────────────────

def test_b_already_signed_cannot_resign_and_keeps_unit_time() -> None:
    before = jget("/api/countersign/receipts?unit=乙单位")["items"]
    receipt_b = next(r for r in before if r["code"] == "HZ-2026Q4-B01")

    env = jpost("/api/countersign/sign", {
        "meeting_id": 1, "unit_name": "乙单位", "agent_name": "林敬之",
    })
    assert env["ok"] is False
    assert env["code"] == "UNIT_ALREADY_SIGNED"
    assert env["receipt"]["code"] == "HZ-2026Q4-B01"

    after = jget("/api/countersign/receipts?unit=乙单位")["items"]
    assert len(after) == 1
    unchanged = after[0]
    assert unchanged["id"] == receipt_b["id"]
    assert unchanged["unit_name"] == "B县畜牧兽医局"
    assert unchanged["signer_name"] == "林敬之"
    assert unchanged["signed_at"] == "2026-12-05 15:20:00"
    assert unchanged["qualification"].startswith("联防会签授权")


# ── 分支一：旧请求已落库 → 迟到回包归原人；接任者凭交接授权处理材料 ────────

def test_branch_persisted_old_request_reconciles_to_original_agent() -> None:
    # 1) 发出甲原代理请求后切换代理：单位登记交接授权给接任者李接任
    switched = jpost("/api/countersign/agent-switch", {
        "meeting_id": 1,
        "unit_name": "甲单位",
        "agent_name": "李接任",
        "agent_label": "甲单位接任代表（交接授权）",
        "predecessor_name": "周守正",
        "paper_ref": "PAPER-A-2026Q4-01",
    })
    assert switched["ok"] is True, switched
    assert switched["switched"] is True
    handover_auth = switched["authorization"]
    assert handover_auth["auth_kind"] == "handover"
    assert handover_auth["status"] == "active"
    assert handover_auth["predecessor_name"] == "周守正"

    auths = jget("/api/countersign/authorizations?unit=甲单位")["items"]
    old_auth = next(a for a in auths if a["code"] == "AUTH-A-OLD")
    assert old_auth["status"] == "superseded"

    # 2) 旧代表不能再以原资格办理新签认
    env = jpost("/api/countersign/sign", {
        "meeting_id": 1, "unit_name": "甲单位", "agent_name": "周守正",
    })
    assert env["ok"] is False
    assert env["code"] == "AUTH_NOT_ACTIVE"

    # 3) 已落库旧请求 SQ-2026Q4-A01 的迟到回包到达，按原请求/原授权结算
    callback = jpost(
        "/api/countersign/sign-requests/SQ-2026Q4-A01/callback",
        {"signed_at": "2026-12-07 09:35:00"},
    )
    assert callback["ok"] is True, callback
    receipt_a = callback["receipt"]
    assert receipt_a["signer_name"] == "周守正"
    assert receipt_a["authorization_id"] == 6
    assert receipt_a["auth_kind"] == "primary"
    assert receipt_a["request_id"] == 10
    assert receipt_a["signed_at"] == "2026-12-07 09:35:00"
    assert receipt_a["settled_after_switch"] is True

    a_receipts = jget("/api/countersign/receipts?unit=甲单位")["items"]
    assert len(a_receipts) == 1  # 甲在该轮只留一份有效电子确认
    assert a_receipts[0]["id"] == receipt_a["id"]

    # 4) 接任者再签单位回执被唯一性规则拒绝，原回执（归原人）原样保留
    resign = jpost("/api/countersign/sign", {
        "meeting_id": 1, "unit_name": "甲单位", "agent_name": "李接任",
    })
    assert resign["ok"] is False
    assert resign["code"] == "UNIT_ALREADY_SIGNED"
    assert resign["receipt"]["signer_name"] == "周守正"
    assert resign["receipt"]["signed_at"] == "2026-12-07 09:35:00"

    # 重复回包幂等
    duplicate = jpost("/api/countersign/sign-requests/10/callback", {})
    assert duplicate["ok"] is True
    assert duplicate.get("duplicate") is True
    assert duplicate["receipt"]["id"] == receipt_a["id"]

    # 5) 接任者用交接授权处理尚未结清的原材料：电子材料补签受理 + 原纸件交接
    material_data = jpost("/api/countersign/materials/12/accept", {
        "agent_name": "李接任",
    })
    assert material_data["ok"] is True, material_data
    assert material_data["material"]["status"] == "已受理"
    assert material_data["material"]["accepted_by"] == "李接任"
    assert material_data["material"]["accept_auth_kind"] == "handover"

    material_paper = jpost("/api/countersign/materials/11/accept", {
        "authorization_id": handover_auth["id"],
    })
    assert material_paper["ok"] is True
    assert material_paper["material"]["status"] == "已受理"
    assert material_paper["material"]["accepted_by"] == "李接任"

    # 6) 乙单位原签的单位和时间不变
    b_receipt = jget("/api/countersign/receipts?unit=乙单位")["items"][0]
    assert b_receipt["unit_name"] == "B县畜牧兽医局"
    assert b_receipt["signer_name"] == "林敬之"
    assert b_receipt["signed_at"] == "2026-12-05 15:20:00"

    # 7) 收件详情：回执关联本轮代理权限，可核对实际签认人与谁还能办理
    bundle = jget("/api/data_reporting/4/countersign")
    units = {u["alias"]: u for u in bundle["units"]}
    ua = units["甲单位"]
    assert ua["actual_signer"] == "周守正"
    assert ua["signed_at"] == "2026-12-07 09:35:00"
    assert ua["current_agent_name"] == "李接任"
    assert ua["current_auth_kind"] == "handover"
    assert ua["can_sign"] is False  # 单位回执已唯一办结
    assert any(a["agent_name"] == "周守正" and a["status"] == "superseded" for a in ua["authorizations"])

    ub = units["乙单位"]
    assert ub["actual_signer"] == "林敬之"
    assert ub["signed_at"] == "2026-12-05 15:20:00"

    uc = units["市疫控"]
    assert uc["can_sign"] is True
    assert uc["current_agent_name"] == "高防控"  # 仍可办理的单位/代理


# ── 分支二：旧请求未落库 → 回包不凭空生成；接任者凭交接授权签唯一确认 ──────

def test_branch_not_persisted_callback_rejected_then_successor_signs() -> None:
    # 信息报送档案（收件详情页载体）
    reporting = jpost("/api/data_reporting", {
        "values": {
            "报送单位": "北疆联防办公室",
            "报送内容": "未落库分支：本轮会签材料报送",
            "报送时间": "2026-12-07",
            "接收单位": "省信息报送收件席",
            "报送人": "韩联防",
        },
    })
    assert reporting["ok"] is True, reporting
    reporting_id = reporting["entry"]["id"]

    # 全新会议与甲/乙两个指定单位
    meeting = jpost("/api/countersign/meetings", {
        "title": "未落库分支演练会议",
        "units": [
            {"unit_name": "北疆甲县畜牧兽医局", "alias": "甲单位", "seat_name": "北疆甲-01席"},
            {"unit_name": "北疆乙县畜牧兽医局", "alias": "乙单位", "seat_name": "北疆乙-01席"},
        ],
    })
    assert meeting["ok"] is True, meeting
    mid = meeting["meeting"]["id"]

    credential = jpost("/api/countersign/credentials", {
        "meeting_id": mid,
        "reporting_id": reporting_id,
        "issued_by": "韩联防",
        "clerk": "宁签收",
    })
    assert credential["ok"] is True, credential
    credential_id = credential["credential"]["id"]

    # 甲原代理、乙代表授权；乙早已签过（固定时间）
    a_old = jpost("/api/countersign/authorizations", {
        "meeting_id": mid, "unit_name": "甲单位",
        "agent_name": "周旧甲", "agent_label": "甲单位原代理", "kind": "primary",
    })
    b_auth = jpost("/api/countersign/authorizations", {
        "meeting_id": mid, "unit_name": "乙单位",
        "agent_name": "林乙签", "kind": "primary",
    })
    b_sign = jpost("/api/countersign/sign", {
        "meeting_id": mid, "unit_name": "乙单位",
        "authorization_id": b_auth["authorization"]["id"],
        "signed_at": "2026-12-01 10:00:00",
    })
    assert b_sign["ok"] is True, b_sign

    # 甲的旧签领请求**未落库**：两种迟到回包引用都必须被拒且不产生回执
    missing_key = jpost("/api/countersign/sign-requests/callback", {
        "meeting_id": mid, "unit_name": "甲单位", "request_key": "NEVER-PERSISTED-KEY",
    })
    assert missing_key["ok"] is False
    assert missing_key["code"] == "SIGN_REQUEST_NOT_PERSISTED"

    missing_id = jpost("/api/countersign/sign-requests/999999/callback", {})
    assert missing_id["ok"] is False
    assert missing_id["code"] == "SIGN_REQUEST_NOT_PERSISTED"

    a_list = jget(f"/api/countersign/receipts?meeting_id={mid}&unit=甲单位")
    assert a_list["total"] == 0

    # 切换代理：单位登记交接授权，接任者手持原签纸件
    switched = jpost("/api/countersign/agent-switch", {
        "meeting_id": mid, "unit_name": "甲单位",
        "agent_name": "李新甲", "predecessor_name": "周旧甲",
        "paper_ref": "PAPER-N-A-001",
    })
    assert switched["ok"] is True, switched

    # 接任者从信息报送侧接手签认（不显式给授权，解析席位当前交接授权）
    sign = jpost("/api/countersign/sign", {
        "meeting_id": mid, "unit_name": "甲单位", "signed_at": "2026-12-07 11:00:00",
    })
    assert sign["ok"] is True, sign
    receipt_a = sign["receipt"]
    assert receipt_a["signer_name"] == "李新甲"
    assert receipt_a["auth_kind"] == "handover"
    assert receipt_a["paper_ref"] == "PAPER-N-A-001"
    assert receipt_a["signed_at"] == "2026-12-07 11:00:00"
    assert "交接授权" in receipt_a["qualification"]

    a_receipts = jget(f"/api/countersign/receipts?meeting_id={mid}&unit=甲单位")["items"]
    assert len(a_receipts) == 1

    # 又一个无着落的迟到回包仍不得制造第二份确认
    stray = jpost("/api/countersign/sign-requests/callback", {
        "meeting_id": mid, "unit_name": "甲单位",
    })
    assert stray["ok"] is False
    assert stray["code"] == "SIGN_REQUEST_NOT_PERSISTED"
    assert jget(f"/api/countersign/receipts?meeting_id={mid}&unit=甲单位")["total"] == 1

    # 乙不得再签，原单位与时间不变
    b_resign = jpost("/api/countersign/sign", {
        "meeting_id": mid, "unit_name": "乙单位", "agent_name": "林乙签",
    })
    assert b_resign["ok"] is False
    assert b_resign["code"] == "UNIT_ALREADY_SIGNED"
    b_now = jget(f"/api/countersign/receipts?meeting_id={mid}&unit=乙单位")["items"][0]
    assert b_now["unit_name"] == "北疆乙县畜牧兽医局"
    assert b_now["signer_name"] == "林乙签"
    assert b_now["signed_at"] == "2026-12-01 10:00:00"

    # 甲的交接授权同样不能代签乙
    cross = jpost("/api/countersign/sign", {
        "meeting_id": mid, "unit_name": "乙单位",
        "authorization_id": switched["authorization"]["id"],
    })
    assert cross["code"] == "AUTH_SCOPE_MISMATCH"

    # 收件员按凭据办理收件确认：识别到两个待签/已签单位与签收席
    receive = jpost(f"/api/data_reporting/{reporting_id}/countersign/receive", {
        "clerk": "收件员测试", "credential_id": credential_id,
    })
    assert receive["ok"] is True, receive
    identified = receive["receiving"]["identified_units"]
    assert [u["seat_name"] for u in identified] == ["北疆甲-01席", "北疆乙-01席"]
    assert identified[1]["actual_signer"] == "林乙签"
    assert receive["credential"]["receiving"]["clerk"] == "收件员测试"


# ── 凭据只面向选中的会议和单位 ───────────────────────────────────────────

def test_credential_selection_and_receive_identify_only_selected_units() -> None:
    reporting = jpost("/api/data_reporting", {
        "values": {
            "报送单位": "范围测试办公室", "报送内容": "凭据范围测试",
            "报送时间": "2026-12-07", "报送人": "测试员",
        },
    })
    rid = reporting["entry"]["id"]
    meeting = jpost("/api/countersign/meetings", {
        "title": "凭据范围测试会议",
        "units": [
            {"unit_name": "范围甲局", "alias": "范围甲"},
            {"unit_name": "范围乙局", "alias": "范围乙"},
            {"unit_name": "范围丙局", "alias": "范围丙"},
        ],
    })
    mid = meeting["meeting"]["id"]
    assert len(meeting["meeting"]["units"]) == 3

    credential = jpost("/api/countersign/credentials", {
        "meeting_id": mid,
        "reporting_id": rid,
        "units": ["范围甲", "范围乙局"],
        "issued_by": "韩联防",
    })
    assert credential["ok"] is True
    assert [u["unit_name"] for u in credential["credential"]["units"]] == ["范围甲局", "范围乙局"]

    receive = jpost(f"/api/data_reporting/{rid}/countersign/receive", {"clerk": "范围收件员"})
    assert receive["ok"] is True
    identified_names = {u["unit_name"] for u in receive["receiving"]["identified_units"]}
    assert identified_names == {"范围甲局", "范围乙局"}

    # 凭据属于别的会议时，拿去给本会议签认必须被拒（凭据范围不可跨会议）
    other = jpost("/api/countersign/meetings", {"title": "另一个会议", "units": [
        {"unit_name": "范围丁局", "alias": "范围丁"},
    ]})
    cross_cred = jpost("/api/countersign/credentials", {
        "meeting_id": other["meeting"]["id"], "units": ["范围丁局"],
    })
    sign_cross = jpost("/api/countersign/sign", {
        "meeting_id": mid,
        "unit_name": "范围甲局",
        "credential_id": cross_cred["credential"]["id"],
    })
    assert sign_cross["ok"] is False
    assert sign_cross["code"] == "CREDENTIAL_SCOPE_MISMATCH"

    # 凭据只能选中本会议已登记的单位
    bad_unit = jpost(f"/api/countersign/meetings/{mid}/credentials", {"units": ["幽灵单位局"]})
    assert bad_unit["ok"] is False
    assert bad_unit["code"] == "UNIT_NOT_IN_MEETING"


def test_unknown_resources_return_404() -> None:
    assert client.get("/api/countersign/meetings/999999").status_code == 404
    assert client.get("/api/countersign/credentials/999999").status_code == 404
    assert client.get("/api/data_reporting/999999/countersign").json()["reporting"] is None


# ── 通用动作接口桥接（沿用仓库既有 /api/{module}/{id}/actions 约定）───────

def test_generic_action_bridge_for_both_modules() -> None:
    # 跨境联防档案 id=1（种子 M1 关联）：通用动作登记甲的交接授权
    cb_action = client.post("/api/cross_border/1/actions", json={
        "action": "登记交接授权",
        "data": {
            "unit_name": "甲单位",
            "agent_name": "桥接接任",
            "predecessor_name": "周守正",
            "paper_ref": "PAPER-BRIDGE-1",
        },
    })
    body = cb_action.json()
    assert body["ok"] is True, body["message"]
    assert body["entry"]["id"] == 1
    assert body["entry"]["countersign"]["id"] == 1
    ua = next(u for u in body["entry"]["countersign"]["units"] if u["alias"] == "甲单位")
    assert ua["current_agent_name"] == "桥接接任"
    assert ua["current_auth_kind"] == "handover"

    # 信息报送档案 id=4：通用动作办理会签收件确认
    dr_action = client.post("/api/data_reporting/4/actions", json={
        "action": "会签收件确认",
        "data": {"clerk": "桥接收件员"},
    })
    dr_body = dr_action.json()
    assert dr_body["ok"] is True, dr_body["message"]
    assert dr_body["entry"]["countersign"]["credential"]["receiving"]["clerk"] == "桥接收件员"

    # 既有状态机动作不受影响
    legacy = client.post("/api/cross_border/3/actions", json={"action": "发起协调"})
    legacy_body = legacy.json()
    assert legacy_body["ok"] is True
    assert legacy_body["entry"]["status"] == "已协调"

    # 不支持的动作仍返回 ok=False
    bad = client.post("/api/cross_border/1/actions", json={"action": "不存在的会签动作"})
    assert bad.json()["ok"] is False


def test_generic_bridge_creates_meeting_for_new_cross_border_record() -> None:
    created = jpost("/api/cross_border", {
        "values": {
            "联防区域": "桥接新联防区",
            "参与单位": "桥接甲局+桥接乙局",
            "联防措施": "联合监测",
        },
    })
    assert created["ok"] is True, created
    cb_id = created["entry"]["id"]

    issued = client.post(f"/api/cross_border/{cb_id}/actions", json={
        "action": "签发会签凭据",
    }).json()
    assert issued["ok"] is True, issued["message"]
    bundle = issued["entry"]["countersign"]
    assert bundle["cross_border_id"] == cb_id
    assert {u["unit_name"] for u in bundle["units"]} == {"桥接甲局", "桥接乙局"}
    assert issued["entry"]["countersign_action"]["credential"]["code"]
