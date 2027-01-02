"""卡审台（V9.2 10）：规则库 K / 文案预检 / 送审单 Q 闭环与权限。"""

from __future__ import annotations

import asyncio
import io
from collections.abc import Iterator
from urllib.parse import quote

import pytest
from auth_support import admin_headers, login, suffix
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import delete, select

from db.session import get_session_factory
from modules.teardown.models import (
    TeardownCardSubmission,
    TeardownComplianceCheck,
    TeardownComplianceHit,
    TeardownComplianceRule,
    TeardownContentScript,
    TeardownContentScriptVersion,
)

RULES = "/api/v1/teardown/compliance/rules"
CHECKS = "/api/v1/teardown/compliance/checks"
SUBMISSIONS = "/api/v1/teardown/card-submissions"
SCRIPTS = "/api/v1/teardown/content-scripts"
TITLE_PREFIX = "ctest-"
TYPE_PREFIX = "ctest-"
IMPORT_FILE = "卡审规则.csv"


def _segment(key: str = "A", *, content: str = "", subtitle: str = "", visual: str = "") -> dict:
    return {
        "key": key,
        "benchmark": [],
        "content": content,
        "visual": visual,
        "subtitle": subtitle,
        "assign": {"mode": "", "assigneeId": None},
    }


@pytest.fixture()
def clean_compliance() -> Iterator[None]:
    async def wipe() -> None:
        async with get_session_factory()() as session:
            script_ids = list(
                await session.scalars(
                    select(TeardownContentScript.id).where(
                        TeardownContentScript.title.like(TITLE_PREFIX + "%")
                    )
                )
            )
            if script_ids:
                check_ids = list(
                    await session.scalars(
                        select(TeardownComplianceCheck.id).where(
                            TeardownComplianceCheck.script_id.in_(script_ids)
                        )
                    )
                )
                if check_ids:
                    await session.execute(
                        delete(TeardownComplianceHit).where(
                            TeardownComplianceHit.check_id.in_(check_ids)
                        )
                    )
                await session.execute(
                    delete(TeardownComplianceCheck).where(
                        TeardownComplianceCheck.script_id.in_(script_ids)
                    )
                )
                await session.execute(
                    delete(TeardownCardSubmission).where(
                        TeardownCardSubmission.script_id.in_(script_ids)
                    )
                )
                await session.execute(
                    delete(TeardownContentScriptVersion).where(
                        TeardownContentScriptVersion.script_id.in_(script_ids)
                    )
                )
                await session.execute(
                    delete(TeardownContentScript).where(TeardownContentScript.id.in_(script_ids))
                )
            await session.execute(
                delete(TeardownComplianceRule).where(
                    TeardownComplianceRule.violation_type.like(TYPE_PREFIX + "%")
                )
            )
            await session.commit()

    asyncio.run(wipe())
    try:
        yield
    finally:
        asyncio.run(wipe())


def _user_headers(client: TestClient, admin: dict[str, str], perms: list[str]) -> dict[str, str]:
    code = "cmrole" + suffix()
    role = client.post(
        "/api/v1/identity/roles",
        json={"code": code, "name": code, "permissions": perms},
        headers=admin,
    )
    assert role.status_code == 201, role.text
    role_id = role.json()["data"]["id"]
    created = client.post(
        "/api/v1/identity/users",
        json={
            "username": code,
            "password": "pass-12345",
            "displayName": code,
            "roleIds": [role_id],
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    return login(client, code, "pass-12345")


def _rule(
    client: TestClient,
    headers: dict[str, str],
    *,
    violation_type: str,
    risk_level: str = "high",
    match_type: str = "literal",
    terms: list[str] | None = None,
    field_scope: list[str] | None = None,
    status: str = "active",
    safe_replacement: str = "安全替代",
    effective_from: str | None = None,
    effective_to: str | None = None,
) -> dict:
    body = {
        "violationType": TYPE_PREFIX + violation_type,
        "riskLevel": risk_level,
        "matchType": match_type,
        "terms": terms or ["全网最低价"],
        "fieldScope": field_scope or ["voiceover", "subtitle", "title"],
        "safeReplacement": safe_replacement,
        "status": status,
        "sourceChannel": "manual",
    }
    if effective_from:
        body["effectiveFrom"] = effective_from
    if effective_to:
        body["effectiveTo"] = effective_to
    resp = client.post(RULES, json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


def _script(
    client: TestClient,
    headers: dict[str, str],
    title: str,
    segments: list[dict],
) -> dict:
    resp = client.post(
        SCRIPTS,
        json={"title": TITLE_PREFIX + title, "segments": segments},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


def test_compliance_rules_precheck_and_card_submission_flow(
    client: TestClient, clean_compliance: None
) -> None:
    admin = admin_headers(client)

    # 规则新建：K 编号自动生成；覆盖高/中/低风险、画面类（不参与本批）、停用与过期
    high = _rule(
        client,
        admin,
        violation_type="极限词违规",
        risk_level="high",
        terms=["全网最低价"],
        safe_replacement="本次活动价",
    )
    assert high["code"].startswith("K-")
    assert len(high["code"]) == 6
    assert high["status"] == "active"
    assert high["historyHits"] == 0

    medium = _rule(
        client,
        admin,
        violation_type="功效承诺",
        risk_level="medium",
        match_type="regex",
        terms=[r"三天见效|立刻变瘦"],
        field_scope=["voiceover", "subtitle"],
        safe_replacement="坚持使用，状态更稳",
    )
    low = _rule(client, admin, violation_type="诱导点击", risk_level="low", terms=["点击领取"])
    _rule(
        client,
        admin,
        violation_type="画面类",
        risk_level="high",
        terms=["真人模特"],
        field_scope=["visual_prompt"],
    )
    _rule(client, admin, violation_type="已停用", terms=["今天天气"], status="inactive")
    _rule(client, admin, violation_type="未生效", terms=["明年活动"], effective_from="2099-01-01")
    _rule(client, admin, violation_type="已过期", terms=["以前活动"], effective_to="2000-01-01")

    # 编辑规则：改安全替代、下架
    patched = client.patch(
        f"{RULES}/{high['id']}",
        json={"safeReplacement": "到手价更划算"},
        headers=admin,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["safeReplacement"] == "到手价更划算"
    bad_regex = client.patch(
        f"{RULES}/{high['id']}",
        json={"matchType": "regex", "terms": ["("]},
        headers=admin,
    )
    assert bad_regex.status_code == 400, bad_regex.text
    bad_dates = client.patch(
        f"{RULES}/{high['id']}",
        json={"effectiveFrom": "2027-02-01", "effectiveTo": "2027-01-01"},
        headers=admin,
    )
    assert bad_dates.status_code == 400, bad_dates.text
    # 把刚才下架的规则恢复为生效（其 safe_replacement 已更新）
    restored = client.patch(f"{RULES}/{high['id']}", json={"status": "active"}, headers=admin)
    assert restored.status_code == 200, restored.text

    # 规则列表：搜索/筛选/汇总计数
    listed = client.get(RULES, params={"q": TYPE_PREFIX}, headers=admin)
    assert listed.status_code == 200, listed.text
    page = listed.json()["data"]
    assert page["total"] == 7
    assert {item["code"] for item in page["items"]} >= {high["code"], medium["code"], low["code"]}
    visual_only = client.get(
        RULES, params={"q": TYPE_PREFIX, "visual": "true"}, headers=admin
    )
    assert visual_only.status_code == 200, visual_only.text
    assert [item["violationType"] for item in visual_only.json()["data"]["items"]] == [
        TYPE_PREFIX + "画面类"
    ]

    # 实时预检：标题 + 按段正文命中；画面类 / 停用 / 未生效 / 过期规则都不命中
    realtime = client.post(
        CHECKS,
        json={
            "title": "ctest-全网最低价外套",
            "segments": [
                {
                    "key": "A",
                    "content": "今天全网最低价，三天见效，点击领取，活动明年活动，今天天气",
                    "subtitle": "三天见效",
                    "visual": "真人模特展示",
                }
            ],
            "persist": False,
        },
        headers=admin,
    )
    assert realtime.status_code == 200, realtime.text
    rt = realtime.json()["data"]
    assert rt["id"] == ""
    assert rt["trigger"] == "realtime"
    assert rt["passed"] is False
    assert rt["high"] >= 2 and rt["medium"] >= 2 and rt["low"] == 1
    hit_keys = {(hit["ruleCode"], hit["segmentKey"], hit["field"]) for hit in rt["hits"]}
    assert (high["code"], "", "title") in hit_keys
    assert (high["code"], "A", "voiceover") in hit_keys
    assert (medium["code"], "A", "voiceover") in hit_keys
    assert (medium["code"], "A", "subtitle") in hit_keys
    assert (low["code"], "A", "voiceover") in hit_keys
    assert all(hit["ruleCode"] != TYPE_PREFIX for hit in rt["hits"])
    assert all(hit["violationType"] != TYPE_PREFIX + "画面类" for hit in rt["hits"])
    first_hit = rt["hits"][0]
    assert first_hit["riskLevel"] == "high"
    assert first_hit["suggestion"]
    assert first_hit["quote"]
    assert first_hit["matchedText"]

    # 临时粘贴文本试跑（不落库）
    manual = client.post(CHECKS, json={"text": "全网最低价", "persist": False}, headers=admin)
    assert manual.status_code == 200, manual.text
    manual_data = manual.json()["data"]
    assert manual_data["passed"] is False
    assert manual_data["hits"][0]["field"] == "voiceover"
    assert manual_data["hits"][0]["segmentKey"] == ""

    # 正式预检（按版本快照）
    script = _script(
        client,
        admin,
        "通勤外套卡审闭环",
        [
            _segment(
                "A",
                content="今天全网最低价，三天见效，点击领取",
                subtitle="三天见效",
                visual="真人模特展示",
            )
        ],
    )
    script_id = script["id"]
    v1_id = script["currentVersion"]["id"]
    formal = client.post(
        CHECKS, json={"versionId": v1_id, "persist": True}, headers=admin
    )
    assert formal.status_code == 200, formal.text
    formal_data = formal.json()["data"]
    assert formal_data["id"]
    assert formal_data["trigger"] == "formal"
    assert formal_data["scriptId"] == script_id
    assert formal_data["versionId"] == v1_id
    assert formal_data["passed"] is False
    assert formal_data["high"] == 1
    assert formal_data["medium"] == 2
    assert formal_data["low"] == 1
    check_id = formal_data["id"]

    check_detail = client.get(f"{CHECKS}/{check_id}", headers=admin)
    assert check_detail.status_code == 200, check_detail.text
    assert len(check_detail.json()["data"]["hits"]) == 4
    check_list = client.get(CHECKS, params={"versionId": v1_id}, headers=admin)
    assert check_list.status_code == 200, check_list.text
    assert check_list.json()["data"]["items"][0]["id"] == check_id
    assert client.get(f"{CHECKS}/missing", headers=admin).status_code == 404

    # 高/中风险未清零：提交送审单被后端拒绝，且不产生 Q
    blocked = client.post(
        SUBMISSIONS,
        json={"versionId": v1_id, "platform": "抖音", "account": "小店账号"},
        headers=admin,
    )
    assert blocked.status_code == 409, blocked.text
    assert "预检未通过" in blocked.json()["message"]
    assert blocked.json()["details"]["high"] == 1
    none_yet = client.get(SUBMISSIONS, params={"scriptId": script_id}, headers=admin)
    assert none_yet.json()["data"]["total"] == 0

    # 改稿保存新版本 v2（干净文案），正式预检通过才可提交 Q
    saved = client.post(
        f"{SCRIPTS}/{script_id}/versions",
        json={
            "segments": [
                _segment(
                    "A",
                    content="通勤外套一件搞定，版型利落。",
                    subtitle="通勤外套一件搞定",
                    visual="真人模特展示",
                )
            ]
        },
        headers=admin,
    )
    assert saved.status_code == 201, saved.text
    v2_id = saved.json()["data"]["currentVersion"]["id"]
    passed = client.post(CHECKS, json={"versionId": v2_id, "persist": True}, headers=admin)
    assert passed.status_code == 200, passed.text
    assert passed.json()["data"]["passed"] is True
    assert passed.json()["data"]["hits"] == []

    created_q = client.post(
        SUBMISSIONS,
        json={"versionId": v2_id, "platform": "抖音", "account": "小店账号"},
        headers=admin,
    )
    assert created_q.status_code == 201, created_q.text
    q = created_q.json()["data"]
    assert q["code"].startswith("Q")
    assert len(q["code"]) == 5
    assert q["status"] == "submitted"
    assert q["precheckId"]
    bound = client.get(f"{CHECKS}/{q['precheckId']}", headers=admin)
    assert bound.status_code == 200, bound.text
    assert bound.json()["data"]["passed"] is True
    assert q["scriptTitle"] == TITLE_PREFIX + "通勤外套卡审闭环"
    assert q["versionNo"] == 2
    assert q["submittedByName"]
    q_id = q["id"]

    q_list = client.get(SUBMISSIONS, params={"scriptId": script_id}, headers=admin)
    assert q_list.status_code == 200, q_list.text
    q_page = q_list.json()["data"]
    assert q_page["total"] == 1
    assert q_page["counts"]["submitted"] == 1
    assert q_page["items"][0]["id"] == q_id
    assert client.get(f"{SUBMISSIONS}/{q_id}", headers=admin).status_code == 200
    assert client.get(f"{SUBMISSIONS}/missing", headers=admin).status_code == 404

    # 录入结果需要卡审管理权限：只有读权限的普通账号不行
    reader = _user_headers(
        client,
        admin,
        ["teardown:read", "page:teardown-scripts", "page:teardown-compliance"],
    )
    assert client.get(RULES, headers=reader).status_code == 200
    assert client.post(CHECKS, json={"text": "全网最低价"}, headers=reader).status_code == 200
    assert (
        client.post(
            RULES,
            json={"violationType": TYPE_PREFIX + "越权", "riskLevel": "low", "terms": ["x"]},
            headers=reader,
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"{RULES}/{high['id']}", json={"status": "inactive"}, headers=reader
        ).status_code
        == 403
    )
    assert (
        client.post(
            SUBMISSIONS,
            json={"versionId": v2_id, "platform": "抖音"},
            headers=reader,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{SUBMISSIONS}/{q_id}/result", json={"result": "approved"}, headers=reader
        ).status_code
        == 403
    )

    # 驳回必须填原文；带截图链接可正常驳回
    assert (
        client.post(
            f"{SUBMISSIONS}/{q_id}/result", json={"result": "rejected"}, headers=admin
        ).status_code
        == 400
    )
    rejected = client.post(
        f"{SUBMISSIONS}/{q_id}/result",
        json={
            "result": "rejected",
            "rejectText": "第 1 段口播“最划算”表述违规",
            "rejectAttachments": ["https://example.com/reject-1.png"],
        },
        headers=admin,
    )
    assert rejected.status_code == 200, rejected.text
    rej = rejected.json()["data"]
    assert rej["status"] == "rejected"
    assert rej["rejectText"].startswith("第 1 段")
    assert rej["rejectAttachments"] == ["https://example.com/reject-1.png"]
    assert rej["resultByName"]
    # 已出结果的送审单不能再改结果
    assert (
        client.post(
            f"{SUBMISSIONS}/{q_id}/result", json={"result": "approved"}, headers=admin
        ).status_code
        == 409
    )

    # 同一干净版本可再送审并审核通过；通过后清空驳回字段
    second = client.post(
        SUBMISSIONS,
        json={"versionId": v2_id, "platform": "小红书", "account": "种草号"},
        headers=admin,
    )
    assert second.status_code == 201, second.text
    second_q = second.json()["data"]
    assert int(second_q["code"][1:]) > int(q["code"][1:])
    approved = client.post(
        f"{SUBMISSIONS}/{second_q['id']}/result",
        json={"result": "approved"},
        headers=admin,
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["data"]["status"] == "approved"
    assert approved.json()["data"]["rejectText"] == ""
    by_status = client.get(
        SUBMISSIONS, params={"scriptId": script_id, "status": "approved"}, headers=admin
    )
    assert by_status.status_code == 200, by_status.text
    assert [item["id"] for item in by_status.json()["data"]["items"]] == [second_q["id"]]
    assert by_status.json()["data"]["counts"]["rejected"] == 1
    assert by_status.json()["data"]["counts"]["approved"] == 1


def test_compliance_rule_import_and_permissions(
    client: TestClient, clean_compliance: None
) -> None:
    admin = admin_headers(client)
    reader = _user_headers(
        client, admin, ["teardown:read", "page:teardown-compliance"]
    )

    # 无管理权限不能导入
    csv_text = (
        "违规类型,风险等级,匹配方式,词条,作用字段,平台,行业,依据案例,安全替代,生效开始,生效结束,状态\n"
        "ctest-导入文案,中,原文,绝对第一;全网第一,口播;标题,抖音,服饰,广告法,换成客观描述,2027-01-01,2027-12-31,生效\n"
    )
    denied = client.post(
        RULES + "/import",
        content=csv_text.encode("utf-8"),
        headers={**reader, "X-File-Name": quote("规则.csv")},
    )
    assert denied.status_code == 403, denied.text

    # CSV 导入：分号分隔多词条，正则里的 | 不被拆分，空字段使用默认值
    csv_text = (
        "违规类型,风险等级,匹配方式,词条,作用字段,平台,行业,依据案例,安全替代,生效开始,生效结束,状态\n"
        "ctest-导入文案,中,原文,绝对第一;全网第一,口播;标题,抖音,服饰,广告法,换成客观描述,2027-01-01,2027-12-31,生效\n"
        "ctest-导入正则,高,正则,最低价|全网最低,字幕,,,广告法,,,,\n"
        "ctest-导入画面,低,原文,二维码,画面;口播,小红书,,平台规则,删除二维码,2027-01-01,2027-12-31,下架\n"
    )
    imported = client.post(
        RULES + "/import",
        content=csv_text.encode("utf-8"),
        headers={**admin, "X-File-Name": quote(IMPORT_FILE)},
    )
    assert imported.status_code == 200, imported.text
    data = imported.json()["data"]
    assert data["created"] == 3
    assert [code[:2] for code in data["codes"]] == ["K-", "K-", "K-"]

    listed = client.get(RULES, params={"q": "ctest-导入", "pageSize": 50}, headers=admin)
    assert listed.status_code == 200, listed.text
    items = {item["violationType"]: item for item in listed.json()["data"]["items"]}
    assert set(items) == {
        TYPE_PREFIX + "导入文案",
        TYPE_PREFIX + "导入正则",
        TYPE_PREFIX + "导入画面",
    }
    literal_rule = items[TYPE_PREFIX + "导入文案"]
    assert literal_rule["riskLevel"] == "medium"
    assert literal_rule["matchType"] == "literal"
    assert literal_rule["terms"] == ["绝对第一", "全网第一"]
    assert literal_rule["fieldScope"] == ["voiceover", "title"]
    assert literal_rule["platforms"] == ["抖音"]
    assert literal_rule["effectiveFrom"] == "2027-01-01"
    assert literal_rule["effectiveTo"] == "2027-12-31"
    assert literal_rule["sourceChannel"] == "import"
    regex_rule = items[TYPE_PREFIX + "导入正则"]
    assert regex_rule["terms"] == ["最低价|全网最低"]
    assert regex_rule["fieldScope"] == ["subtitle"]
    assert regex_rule["status"] == "active"
    visual_rule = items[TYPE_PREFIX + "导入画面"]
    assert visual_rule["fieldScope"] == ["visual_prompt", "voiceover"]
    assert visual_rule["status"] == "inactive"

    # 中文词条 / 依据也能搜到（JSON 里词条是转义存储，不能只靠 SQL LIKE）
    by_term = client.get(RULES, params={"q": "全网第一"}, headers=admin)
    assert by_term.status_code == 200, by_term.text
    assert [item["violationType"] for item in by_term.json()["data"]["items"]] == [
        TYPE_PREFIX + "导入文案"
    ]
    by_basis = client.get(RULES, params={"q": "广告法"}, headers=admin)
    assert by_basis.status_code == 200, by_basis.text
    assert by_basis.json()["data"]["total"] >= 1

    # 缺必需列整批拒绝
    missing = client.post(
        RULES + "/import",
        content="风险等级,词条\n高,最低价\n".encode(),
        headers={**admin, "X-File-Name": quote("bad.csv")},
    )
    assert missing.status_code == 400, missing.text
    assert "缺少必需列" in missing.json()["message"]
    # 非法正则整批拒绝（不留半批）
    invalid = client.post(
        RULES + "/import",
        content="违规类型,风险等级,匹配方式,词条\nctest-坏正则,高,正则,(\nctest-好行,高,原文,最低价\n".encode(),
        headers={**admin, "X-File-Name": quote("bad.csv")},
    )
    assert invalid.status_code == 400, invalid.text
    bad_rows = client.get(RULES, params={"q": "ctest-坏正则"}, headers=admin)
    assert bad_rows.json()["data"]["total"] == 0
    assert client.get(RULES, params={"q": "ctest-好行"}, headers=admin).json()["data"]["total"] == 0

    # xlsx 导入（openpyxl 生成内存文件）
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["违规类型", "风险等级", "匹配方式", "词条", "作用字段", "安全替代"])
    sheet.append(["ctest-导入表格", "高", "原文", "第一;最好", "口播", "换客观说法"])
    buffer = io.BytesIO()
    workbook.save(buffer)
    xlsx = client.post(
        RULES + "/import",
        content=buffer.getvalue(),
        headers={**admin, "X-File-Name": quote("规则.xlsx")},
    )
    assert xlsx.status_code == 200, xlsx.text
    assert xlsx.json()["data"]["created"] == 1
    from_xlsx = client.get(RULES, params={"q": "ctest-导入表格"}, headers=admin)
    assert from_xlsx.json()["data"]["items"][0]["terms"] == ["第一", "最好"]

    # 预检命中导入的原文规则（仅作用字段；标题命中、字幕不命中）
    check = client.post(
        CHECKS,
        json={
            "title": "ctest-绝对第一",
            "segments": [{"key": "A", "content": "绝对第一", "subtitle": "绝对第一"}],
        },
        headers=admin,
    )
    assert check.status_code == 200, check.text
    hits = check.json()["data"]["hits"]
    assert {(hit["ruleCode"], hit["field"]) for hit in hits} >= {
        (literal_rule["code"], "title"),
        (literal_rule["code"], "voiceover"),
    }
    assert all(
        hit["field"] != "subtitle" for hit in hits if hit["ruleCode"] == literal_rule["code"]
    )


def test_submission_result_stale_concurrent_writes_are_rejected(
    client: TestClient, clean_compliance: None
) -> None:
    """并发录入同一 Q 的结果：旧快照请求被条件 UPDATE 拒绝，Q 状态与 P 数量一致。"""
    from core.context import CurrentUser
    from core.exceptions import InvalidState
    from db.session import get_session_factory
    from modules.teardown import card_submission_service
    from modules.teardown.compliance_schema import CardSubmissionResultIn
    from modules.teardown.models import TeardownCardSubmission

    admin = admin_headers(client)
    me = client.get("/api/v1/identity/me", headers=admin)
    assert me.status_code == 200, me.text
    me_data = me.json()["data"]
    actor = CurrentUser(
        id=me_data["id"],
        name=me_data.get("displayName") or me_data.get("username") or "admin",
        permissions=frozenset({"*"}),
    )

    def make_submission(title: str) -> tuple[str, str]:
        script = _script(client, admin, title, [_segment("A", content="普通口播文案")])
        version_id = script["currentVersion"]["id"]
        resp = client.post(
            SUBMISSIONS,
            json={"versionId": version_id, "platform": "抖音"},
            headers=admin,
        )
        assert resp.status_code == 201, resp.text
        return version_id, resp.json()["data"]["id"]

    # 场景 A：先通过，后到的旧快照驳回必须失败，最终 Q=approved 且仅 1 张 P
    v_a, q_a = make_submission("结果并发通过")

    async def approve_then_stale_reject() -> None:
        sf = get_session_factory()
        async with sf() as s1, sf() as s2:
            stale = await s2.get(TeardownCardSubmission, q_a)
            assert stale is not None and stale.status == "submitted"
            await s2.commit()  # 释放只读事务，但身份映射仍保留旧快照
            await card_submission_service.record_submission_result(
                s1, actor, q_a, CardSubmissionResultIn(result="approved")
            )
            with pytest.raises(InvalidState):
                await card_submission_service.record_submission_result(
                    s2,
                    actor,
                    q_a,
                    CardSubmissionResultIn(result="rejected", reject_text="驳回"),
                )

    asyncio.run(approve_then_stale_reject())
    q_a_row = client.get(f"{SUBMISSIONS}/{q_a}", headers=admin).json()["data"]
    assert q_a_row["status"] == "approved"
    p_a = client.get(
        "/api/v1/teardown/review-orders", params={"versionId": v_a}, headers=admin
    )
    assert p_a.json()["data"]["total"] == 1

    # 场景 B：先驳回，后到的旧快照通过必须失败，最终 Q=rejected 且 0 张 P
    v_b, q_b = make_submission("结果并发驳回")

    async def reject_then_stale_approve() -> None:
        sf = get_session_factory()
        async with sf() as s1, sf() as s2:
            stale = await s2.get(TeardownCardSubmission, q_b)
            assert stale is not None and stale.status == "submitted"
            await s2.commit()
            await card_submission_service.record_submission_result(
                s1,
                actor,
                q_b,
                CardSubmissionResultIn(result="rejected", reject_text="原文违规"),
            )
            with pytest.raises(InvalidState):
                await card_submission_service.record_submission_result(
                    s2, actor, q_b, CardSubmissionResultIn(result="approved")
                )

    asyncio.run(reject_then_stale_approve())
    q_b_row = client.get(f"{SUBMISSIONS}/{q_b}", headers=admin).json()["data"]
    assert q_b_row["status"] == "rejected"
    p_b = client.get(
        "/api/v1/teardown/review-orders", params={"versionId": v_b}, headers=admin
    )
    assert p_b.json()["data"]["total"] == 0
