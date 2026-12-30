"""模板规格接口：预检 / 保存幂等 / 发布冻结 / 编译派生编号。

这些用例全部走 HTTP，不直接调 service —— 要验的正是"路由 + 权限 + 序列化"这一层，
而纯规则已经由 `test_template_spec_compile.py` 覆盖。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest
from auth_support import admin_headers, suffix
from fastapi.testclient import TestClient
from library_support import make_user, set_visibility
from tests_template_helpers import PERMS, png_bytes, upload, upload_shared, video_bytes
from tests_template_helpers import spec_draft as _draft
from tests_template_helpers import spec_headers as _headers
from tests_template_helpers import spec_media as _media
from tests_template_helpers import spec_save as _save

from core.template_spec import EXECUTION_PROMPT_LIMIT, MAX_PROMPT

API = "/api/v1/template-specs"
#: 真实驱动目录里的模型（`_check_model` 会查目录，不能用假 id）。
MODEL = "libtv-wan3-replacement"

#: 用户填的图片槽位必须圈标签（发布前校验），这些用例不关心标签本身，
#: 用同一个占位 id —— 发布只检查"有没有给"，不检查"标签还在不在"（那个失败
#: 在填表页表现为"这个标签下没有素材"，不拦发布）。
_TAG = "tag-spec-tests"


def test_limits_are_served_from_the_backend(client: TestClient) -> None:
    """编辑页显示的上限**从后端取**，前端不再各抄一份常量。

    两个数说的是不同的事：`promptMax` 是存草稿的上限（草稿允许很长），
    `promptExecutionLimit` 是**能不能发布**的上限（按原文字数比）。

    顺带钉住路由顺序：这条能通说明 `/limits` 没被 `/{key}` 当成一个规格 key
    （被吞掉的话这里是 404「配置不存在：limits」）。
    """
    headers = _headers(client)
    body = client.get(f"{API}/limits", headers=headers)

    assert body.status_code == 200, body.text
    data = body.json()["data"]
    assert data["promptMax"] == MAX_PROMPT
    assert data["promptExecutionLimit"] == EXECUTION_PROMPT_LIMIT


def test_validate_returns_fingerprint(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    body = client.post(f"{API}/validate", json=_draft(video, first, second), headers=headers)
    assert body.status_code == 200, body.text
    data = body.json()["data"]
    assert data["valid"] is True
    assert len(data["fingerprint"]) == 64


def test_mixed_refs_are_the_author_facing_syntax(client: TestClient) -> None:
    """`{{Mixed N}}` 现在是**作者写的**写法：N = 第 N 个图片/成片槽位。

    以前它被当成「写死编号」拒掉（编号看起来该由编译器派生）。统一之后
    作者写的与模型看到的是同一种东西，编译器负责展开成**本次实际**的编号。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)

    draft = _draft(video, first, second, editable="{{Mixed 2}} 替换成 {{Mixed 1}}")
    body = client.post(f"{API}/validate", json=draft, headers=headers)
    assert body.status_code == 200, body.text

    # 存下来的就是作者写的形态，不偷偷换成内部 key
    saved = _save(client, headers, draft)
    assert saved["draft"]["prompt"].endswith("{{Mixed 2}} 替换成 {{Mixed 1}}")


def test_mixed_ref_out_of_range_is_rejected(client: TestClient) -> None:
    """写 `{{Mixed 9}}` 而只有 3 个视觉槽位：当场拒，且说清有几个。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second, editable="{{Mixed 9}}")
    body = client.post(f"{API}/validate", json=draft, headers=headers)
    assert body.status_code == 400
    assert "找不到对应槽位" in body.json()["message"]


def test_validate_rejects_unknown_model_param(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second, params={"不存在的参数": 1})
    body = client.post(f"{API}/validate", json=draft, headers=headers)
    assert body.status_code == 400
    assert "不支持参数" in body.json()["message"]


def test_save_is_idempotent_and_guards_revision(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)

    saved = _save(client, headers, draft)
    assert saved["revision"] == 1
    assert saved["status"] == "draft"
    assert saved["draft"]["key"] == draft["key"]

    # 同内容重发：不加修订号（否则每次自动保存都会把 revision 顶上去）。
    again = _save(client, headers, draft)
    assert again["revision"] == 1

    # 改了内容但带着过期 revision：409，提示刷新。
    stale = dict(draft, name="改名", revision=0)
    conflict = client.post(API, json=stale, headers=headers)
    assert conflict.status_code == 409
    assert "请刷新" in conflict.json()["message"]


def test_publish_freezes_versions_and_repeats_idempotently(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)

    first_publish = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert first_publish.status_code == 200, first_publish.text
    assert first_publish.json()["data"]["version"] == 1

    # 同一份草稿再发：版本号不动（回执要能重复调）。
    repeat = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert repeat.json()["data"]["version"] == 1

    # 改草稿再发：新版本，旧版本内容必须保持发布那一刻。
    changed = dict(draft, prompt="8 秒 · 9:16 竖屏\n\n{{slot:hero}} 换掉")
    _save(client, headers, changed)
    second_publish = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert second_publish.json()["data"]["version"] == 2

    detail = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]
    assert detail["currentVersion"] == 2
    assert detail["latest"]["version"] == 2
    assert detail["latest"]["prompt"] == "8 秒 · 9:16 竖屏\n\n{{slot:hero}} 换掉"
    assert len(detail["latest"]["slots"]) == 3


def test_compile_derives_numbers_and_reference_order(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)
    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    body = client.post(
        f"{API}/{draft['key']}/compile",
        json={"slotValues": {"hero": [first], "note": [second]}},
        headers=headers,
    )
    assert body.status_code == 200, body.text
    data = body.json()["data"]
    # 固定原片是 1 号；user 槽位按 position 依次拿号。
    assert data["prompt"].startswith("8 秒 · 9:16 竖屏")
    assert "{{Mixed 2}} 与 {{Mixed 3}}；原片 {{Mixed 1}}" in data["prompt"]
    assert data["referenceLibraryIds"] == [video, first, second]
    assert [item["key"] for item in data["slots"]] == ["source", "hero", "note"]


def test_compile_without_required_slot_is_rejected(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)
    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    body = client.post(f"{API}/{draft['key']}/compile", json={"slotValues": {}}, headers=headers)
    assert body.status_code == 400
    assert "至少需要" in body.json()["message"]


def test_text_slot_goes_to_text_ids(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    text = upload(client, f"brief-{suffix()}.md", "text", b"# brief\nhello", headers=headers)
    draft = _draft(video, first, second)
    draft["slots"].append(
        {
            "key": "brief",
            "type": "text",
            "binding": "user",
            "refMode": "attachment",
            "minCount": 0,
            "position": 3,
            "label": "文案",
        }
    )
    _save(client, headers, draft)
    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    body = client.post(
        f"{API}/{draft['key']}/compile",
        json={"slotValues": {"hero": [first], "brief": [str(text["id"])]}},
        headers=headers,
    )
    assert body.status_code == 200, body.text
    data = body.json()["data"]
    assert data["textLibraryIds"] == [str(text["id"])]
    assert str(text["id"]) not in data["referenceLibraryIds"]


def test_disabled_spec_cannot_compile(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)
    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    off = client.post(f"{API}/{draft['key']}/disable", headers=headers)
    assert off.status_code == 200, off.text
    assert off.json()["data"]["status"] == "disabled"

    body = client.post(f"{API}/{draft['key']}/compile", json={"slotValues": {}}, headers=headers)
    assert body.status_code == 409
    assert "已停用" in body.json()["message"]


def test_publish_after_disable_brings_the_spec_back(client: TestClient) -> None:
    """停用后重新发布 = 重新上线。

    回归：草稿一个字都没改就重新发布，会命中原有的**幂等分支**
    （同一份草稿重发 → 版本号不动、不新增快照行）。那个分支以前只 return、
    不动 status，于是接口给 200 而记录仍是 disabled —— 界面拿到成功、
    模板却还挂在下架状态。

    这条用例的判别力全在「草稿没改」上：先发布一次，停用，再原样发布。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)

    first_publish = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert first_publish.status_code == 200, first_publish.text
    version = first_publish.json()["data"]["version"]
    published_at = first_publish.json()["data"]["spec"]["publishedAt"]

    off = client.post(f"{API}/{draft['key']}/disable", headers=headers)
    assert off.json()["data"]["status"] == "disabled"
    assert off.json()["data"]["disabledAt"] is not None

    back = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert back.status_code == 200, back.text
    spec = back.json()["data"]["spec"]
    assert spec["status"] == "published"
    assert spec["disabledAt"] is None
    # 没有新版本：幂等分支不该凭空造一个版本号
    assert back.json()["data"]["version"] == version
    # 也没有新发布：publishedAt 说的是「这个版本首次发布的时间」。
    assert spec["publishedAt"] == published_at

    # 真的能用了 —— 状态恢复不是只写在出参里
    body = client.post(f"{API}/{draft['key']}/compile", json={"slotValues": {}}, headers=headers)
    assert body.status_code == 400  # 缺必填素材，但不再是 409「已停用」


def test_disabled_spec_can_be_republished_with_a_changed_draft(client: TestClient) -> None:
    """改过草稿再发布走的是另一条分支（新增版本），状态同样要恢复。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)
    first_publish = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    version = first_publish.json()["data"]["version"]

    client.post(f"{API}/{draft['key']}/disable", headers=headers)

    draft["prompt"] = f"{draft['prompt']}\n停用后改过的句子。"
    _save(client, headers, draft)
    back = client.post(f"{API}/{draft['key']}/publish", headers=headers)

    assert back.status_code == 200, back.text
    assert back.json()["data"]["version"] == version + 1
    assert back.json()["data"]["spec"]["status"] == "published"
    assert back.json()["data"]["spec"]["disabledAt"] is None


def test_published_list_only_shows_published(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)

    before = client.get(f"{API}/published", headers=headers).json()["data"]
    keys = {item["key"] for item in before["items"]}
    assert draft["key"] not in keys

    client.post(f"{API}/{draft['key']}/publish", headers=headers)
    after = client.get(f"{API}/published", headers=headers).json()["data"]
    item = next(item for item in after["items"] if item["key"] == draft["key"])
    assert item["ownerName"], "模板库要能显示封装人"
    assert item["ownerName"] != item["ownerId"]


def test_published_mine_filters_to_the_actor(client: TestClient) -> None:
    """模板库「只看自己的」：mine=true 只返回当前账号自己的模板。

    列表一次最多 100 条，线上模板数可能顶到上限；只在前端过滤会漏掉排在后面的
    本人模板，所以过滤必须落在 SQL 里，total 与 items 走同一口径。
    """
    author = _headers(client)
    stranger = _headers(client)
    video, first, second = _media(client, author)
    draft = _draft(video, first, second)
    _save(client, author, draft)
    assert client.post(f"{API}/{draft['key']}/publish", headers=author).status_code == 200

    other_video, other_first, other_second = _media(client, stranger)
    other = _draft(other_video, other_first, other_second)
    _save(client, stranger, other)
    assert client.post(f"{API}/{other['key']}/publish", headers=stranger).status_code == 200

    testing = _draft(other_video, other_first, other_second)
    _save(client, stranger, testing)
    assert client.post(f"{API}/{testing['key']}/publish-test", headers=stranger).status_code == 200

    everything = client.get(
        f"{API}/published", params={"pageSize": 100, "status": "published"}, headers=author
    ).json()["data"]
    assert {draft["key"], other["key"]} <= {item["key"] for item in everything["items"]}

    mine = client.get(
        f"{API}/published",
        params={"pageSize": 100, "status": "published", "mine": "true"},
        headers=author,
    ).json()["data"]
    assert {item["key"] for item in mine["items"]} == {draft["key"]}
    assert mine["total"] == 1

    mine_testing = client.get(
        f"{API}/published",
        params={"pageSize": 100, "status": "testing", "mine": "true"},
        headers=author,
    ).json()["data"]
    assert all(item["key"] != testing["key"] for item in mine_testing["items"])
    assert mine_testing["total"] == len(mine_testing["items"])


def test_published_owner_keyword_filters_on_the_server(client: TestClient) -> None:
    """模板库「按封装人筛选」：按显示名或账号 id 过滤都在服务端做，total 同口径。"""
    author = _headers(client)
    stranger = _headers(client)
    video, first, second = _media(client, author)
    draft = _draft(video, first, second)
    _save(client, author, draft)
    assert client.post(f"{API}/{draft['key']}/publish", headers=author).status_code == 200
    other_video, other_first, other_second = _media(client, stranger)
    other = _draft(other_video, other_first, other_second)
    _save(client, stranger, other)
    assert client.post(f"{API}/{other['key']}/publish", headers=stranger).status_code == 200

    everything = client.get(
        f"{API}/published", params={"pageSize": 100}, headers=author
    ).json()["data"]
    mine_item = next(i for i in everything["items"] if i["key"] == draft["key"])
    other_item = next(i for i in everything["items"] if i["key"] == other["key"])

    by_name = client.get(
        f"{API}/published",
        params={"pageSize": 100, "ownerKeyword": mine_item["ownerName"]},
        headers=author,
    ).json()["data"]
    assert {i["key"] for i in by_name["items"]} == {draft["key"]}
    assert by_name["total"] == 1

    by_id = client.get(
        f"{API}/published",
        params={"pageSize": 100, "ownerKeyword": other_item["ownerId"]},
        headers=author,
    ).json()["data"]
    assert {i["key"] for i in by_id["items"]} == {other["key"]}
    assert by_id["total"] == 1

    # 不存在的封装人：空集合，total=0（首屏不会退化成全部模板）
    none = client.get(
        f"{API}/published",
        params={"pageSize": 100, "ownerKeyword": "查无此人-zzz"},
        headers=author,
    ).json()["data"]
    assert none["items"] == [] and none["total"] == 0


def test_published_pagination_uses_total_of_the_whole_set(client: TestClient) -> None:
    """模板库服务端分页：page/pageSize 只切页，total 是过滤后的全集。"""
    author = _headers(client)
    video, first, second = _media(client, author)
    for _ in range(2):
        draft = _draft(video, first, second)
        _save(client, author, draft)
        assert client.post(f"{API}/{draft['key']}/publish", headers=author).status_code == 200

    full = client.get(
        f"{API}/published", params={"pageSize": 100, "mine": "true"}, headers=author
    ).json()["data"]
    assert full["total"] >= 2
    page1 = client.get(
        f"{API}/published", params={"page": 1, "pageSize": 1, "mine": "true"}, headers=author
    ).json()["data"]
    page2 = client.get(
        f"{API}/published", params={"page": 2, "pageSize": 1, "mine": "true"}, headers=author
    ).json()["data"]
    assert page1["total"] == page2["total"] == full["total"]
    assert len(page1["items"]) == 1 and len(page2["items"]) == 1
    assert page1["items"][0]["key"] != page2["items"][0]["key"]

    owner_name = page1["items"][0]["ownerName"]
    combo = client.get(
        f"{API}/published",
        params={"page": 1, "pageSize": 1, "mine": "true", "ownerKeyword": owner_name},
        headers=author,
    ).json()["data"]
    assert combo["total"] == full["total"]
    assert len(combo["items"]) == 1


def test_author_list_resolves_owner_name_for_unpublished_specs(
    client: TestClient,
) -> None:
    """草稿页没有任何发布版本时，列表也不能退化成裸 ownerId。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)

    listing = client.get(
        f"{API}", params={"keyword": draft["key"]}, headers=headers
    ).json()["data"]
    item = next(item for item in listing["items"] if item["key"] == draft["key"])
    assert item["ownerName"]
    assert item["ownerName"] != item["ownerId"]


def test_delete_moves_spec_to_trash_and_restore_brings_it_back(
    client: TestClient,
) -> None:
    """删除是软删：列表与模板库都看不见，回收站能捞回来，key 还能继续用。

    硬删会让 `template_spec_versions` 里那份「当时的提示词原文」跟着消失，
    历史任务的溯源就断了 —— 所以这条守的是「删了还在」。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)
    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    assert client.delete(f"{API}/{draft['key']}", headers=headers).status_code == 200

    alive = client.get(API, params={"pageSize": 100}, headers=headers).json()["data"]
    assert draft["key"] not in {item["key"] for item in alive["items"]}
    published = client.get(f"{API}/published", params={"pageSize": 100}, headers=headers)
    assert draft["key"] not in {item["key"] for item in published.json()["data"]["items"]}
    # 已删的 key 不能再当活模板用
    assert client.get(f"{API}/{draft['key']}", headers=headers).status_code == 404

    trash = client.get(f"{API}/trash", headers=headers).json()["data"]
    assert draft["key"] in {item["key"] for item in trash["items"]}

    back = client.post(f"{API}/{draft['key']}/restore", headers=headers)
    assert back.status_code == 200, back.text
    assert back.json()["data"]["deletedAt"] is None
    assert client.get(f"{API}/{draft['key']}", headers=headers).status_code == 200
    # 恢复后发布版本还在，模板库照常能看到
    published = client.get(f"{API}/published", params={"pageSize": 100}, headers=headers)
    assert draft["key"] in {item["key"] for item in published.json()["data"]["items"]}

    # 清理：别给别的用例留下这份模板
    client.delete(f"{API}/{draft['key']}", headers=headers)


def test_restore_rejects_a_spec_that_is_not_in_trash(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)
    response = client.post(f"{API}/{draft['key']}/restore", headers=headers)
    assert response.status_code == 409
    assert "不在回收站" in response.json()["message"]


def test_text_literal_is_rejected_like_mixed(client: TestClient) -> None:
    """`{{Text N}}` 与 `{{Mixed N}}` 一样是派生编号，手写就错位。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second, editable="把 {{Text 1}} 念出来")
    response = client.post(f"{API}/validate", json=draft, headers=headers)
    assert response.status_code == 400
    assert "不要直接写" in response.json()["message"]


@pytest.mark.parametrize(
    "bad",
    [
        "主图 {{Mixed 1}}，再加一张 {{slot:Hero}}",  # key 大写
        "主图 {{Mixed 2 *}}",  # 修饰符前有空格
        "主图 {{Mixed2}}",  # 少空格
        "主图 {{Mixed}}",  # 没有编号
    ],
)
def test_unparseable_placeholders_are_rejected_at_validate(
    client: TestClient, bad: str
) -> None:
    """坏占位符不能等到别人点生成才 400。

    `validate_spec` 过去只摘 `{{slot:` 残留：大写 key、畸形 Mixed 一个都
    认不出，发布绿、编译期才报「无法解析」。这条把发布闸钉在 `validate`。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second, editable=bad)
    response = client.post(f"{API}/validate", json=draft, headers=headers)
    assert response.status_code == 400, response.text
    assert "无法解析的占位符" in response.json()["message"]


def test_demo_asset_change_takes_effect_on_republish_without_bumping_version(
    client: TestClient,
) -> None:
    """改草稿案例不换版本；重新发布后已发布模板的展示案例要生效，但版本号不虚增。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    draft["demoAssetId"] = first
    saved = _save(client, headers, draft)
    assert saved["demoAssetId"] == first

    client.post(f"{API}/{draft['key']}/publish", headers=headers)
    detail = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]
    assert detail["demoAssetId"] == first
    assert detail["latest"]["demoAssetId"] == first

    # 换一张案例：只改草稿，版本号不动，已发布快照仍是旧图
    again = dict(draft, demoAssetId=second)
    updated = _save(client, headers, again)
    assert updated["demoAssetId"] == second
    assert updated["currentVersion"] == 1
    latest = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]["latest"]
    assert latest["demoAssetId"] == first, "草稿换案例不该改已发布版本的封面"

    # 只改展示字段后再发布：内容没变，不该冻结出「第 2 版」；但展示案例要更新
    republished = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert republished.status_code == 200, republished.text
    detail = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]
    assert detail["currentVersion"] == 1, "展示字段不该让发布版本虚增"
    assert detail["latest"]["demoAssetId"] == second, "重新发布后展示案例应更新为新图"

    listing = client.get(
        f"{API}/published", headers=headers, params={"pageSize": 100}
    ).json()["data"]
    item = next(row for row in listing["items"] if row["key"] == draft["key"])
    assert item["latest"]["demoAssetId"] == second


def test_user_filled_media_slot_must_declare_a_tag(
    client: TestClient,
) -> None:
    """要让用户填的图片/视频槽位，发布前必须圈至少一个标签。

    模板库的填表区按「标签 · 槽位名」分组，标签当分档；没有标签时那一段
    只能退化成"全部素材"，素材一多就没法挑。所以这是**发布闸门**，而不是填表时
    才提醒 —— 发布时作者还在，能立刻补；等用户填到一半才发现，他补不了。

    固定槽位不要求：内容作者已经选死，模板使用者根本不挑。草稿也不拦（存得下才谈得上补）。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    for slot in draft["slots"]:
        slot.pop("tagIds", None)

    # 草稿能存
    _save(client, headers, draft)

    # 预检与发布都拦，并指名是哪几个槽位
    checked = client.post(f"{API}/validate", json=draft, headers=headers)
    assert checked.status_code == 400, checked.text
    assert "标签" in checked.json()["message"]
    assert "主图" in checked.json()["message"]

    blocked = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert blocked.status_code == 400, blocked.text
    assert "标签" in blocked.json()["message"]

    # 只给一个不够：两个都要
    draft["slots"][1]["tagIds"] = [_TAG]
    still = client.post(f"{API}/validate", json=draft, headers=headers)
    assert still.status_code == 400, still.text
    assert "细节" in still.json()["message"]

    draft["slots"][2]["tagIds"] = [_TAG]
    ok = client.post(f"{API}/validate", json=draft, headers=headers)
    assert ok.status_code == 200, ok.text


def test_fixed_slot_does_not_need_a_tag(client: TestClient) -> None:
    """固定槽位不参与"按标签分组挑素材"，所以不要求标签。

    `原片` 是 `binding=fixed` 的 video 槽位：作者选死了，模板使用者只读。
    要求它也给标签只是多一步，改不出任何效果。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    for slot in draft["slots"]:
        slot.pop("tagIds", None)
    draft["slots"] = [draft["slots"][0]]  # 只剩那个固定的 video 槽位
    draft["prompt"] = "{{slot:source}} 里的画面"

    body = client.post(f"{API}/validate", json=draft, headers=headers)
    assert body.status_code == 200, body.text


def test_slot_source_field_is_gone_and_rejected(client: TestClient) -> None:
    """旧的 `source` 轴必须**当场被拒**（422）。

    静默忽略更糟：客户端以为字段被收下了，实际提交的是另一个意思的槽位，
    直到编译才发现少了东西。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    draft["slots"][1]["source"] = "asset"

    response = client.post(f"{API}/validate", json=draft, headers=headers)
    assert response.status_code == 422, response.text
    assert "source" in response.text


def test_slot_tag_limits_the_candidate_set_but_not_the_compile(
    client: TestClient,
) -> None:
    """标签只是**候选集范围**：存得住、回得来，但编译不看它。

    封装页用它把「封装时固定」与「模板库填写」两处选择器收窄到同一批标签下；
    而提示词编号、参考素材顺序与它无关 —— 标签被删、被改名，已发布的版本照旧能编译。

    槽位现在圈的是**一组**标签（任意级别）：候选集是这几个标签各自子树的并集。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    tag = client.post(
        "/api/v1/library/tags", json={"name": f"产品-{suffix()}"}, headers=headers
    )
    assert tag.status_code == 201, tag.text
    tag_id = tag.json()["data"]["id"]
    other = client.post(
        "/api/v1/library/tags", json={"name": f"角色-{suffix()}"}, headers=headers
    )
    assert other.status_code == 201, other.text
    other_id = other.json()["data"]["id"]

    draft = _draft(video, first, second)
    draft["slots"][1]["tagIds"] = [tag_id, other_id]
    saved = _save(client, headers, draft)
    assert saved["draft"]["slots"][1]["tagIds"] == [tag_id, other_id]

    client.post(f"{API}/{draft['key']}/publish", headers=headers)
    detail = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]
    assert detail["latest"]["slots"][1]["tagIds"] == [tag_id, other_id]

    body = client.post(
        f"{API}/{draft['key']}/compile",
        json={"slotValues": {"hero": [first]}},
        headers=headers,
    )
    assert body.status_code == 200, body.text
    # 编号与参考序完全不受标签影响（「细节」没填素材 → 用它的未选时文案）
    assert (
        body.json()["data"]["prompt"]
        == "8 秒 · 9:16 竖屏\n\n{{Mixed 2}} 与 细节图；原片 {{Mixed 1}}"
    )


def test_legacy_single_tag_slot_is_still_readable(client: TestClient) -> None:
    """老槽位只有 `tagId`（一个）—— 读回来时当成 `tagIds` 的第一项。

    为什么要有这条：契约从 `tagId` 换成了 `tagIds`，而 `extra="forbid"` 会把
    老草稿里的 `tagId` 判成"未知键"，那份草稿**一打开就 422** —— 模板还在，
    只是没人能再编辑它。老模板要能继续用、也能继续改。

    这里走的是**契约层**的回退（草稿 JSON 里的旧键）；已发布槽位行那一侧的回退
    在 `spec_service._slot_tag_ids`（新列 `tag_ids` 为空就退回旧的 `tag_id`），
    由 `test_template_spec_models.py` 与迁移用例守着。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    for slot in draft["slots"]:
        slot.pop("tagIds", None)
    draft["slots"][1]["tagId"] = _TAG
    draft["slots"][2]["tagId"] = _TAG

    saved = _save(client, headers, draft)
    assert saved["draft"]["slots"][1]["tagIds"] == [_TAG]

    published = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert published.status_code == 200, published.text
    detail = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]
    assert detail["latest"]["slots"][1]["tagIds"] == [_TAG]
    assert detail["latest"]["slots"][2]["tagIds"] == [_TAG]


def test_legacy_slot_usage_is_dropped_instead_of_rejected(client: TestClient) -> None:
    """老槽位里还带着 `usage`（「进提示词的用途说明」）—— 读回来时丢掉，不要 422。

    为什么要有这条：`usage` **从来没有进过提示词**（编译器完全不看它），
    所以它被删掉了（迁移 `d7f2a91c48b3` 删列）。但 `extra="forbid"` 会把
    老草稿里的 `usage` 判成「未知键」—— 那份草稿**一打开就 422**，
    模板还在，只是没人能再编辑它。老模板要能继续用、也能继续改。

    与老 `tagId` → `tagIds`、`packId` 丢弃是同一套处理：旧键在契约层
    被翻译掉，而不是逼人去改库。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    for slot in draft["slots"]:
        slot["usage"] = "确定同款同色外观"

    saved = _save(client, headers, draft)
    # 存得进去（没被 422 打回），且读回来时这个键已经不在了
    assert "usage" not in saved["draft"]["slots"][0]

    published = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert published.status_code == 200, published.text
    detail = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]
    assert "usage" not in detail["latest"]["slots"][0]


def test_slot_contract_no_longer_exposes_usage(client: TestClient) -> None:
    """`usage` 从契约里彻底消失：出参里也没有它。

    判据不能只盯入参（`extra="forbid"` 会拒），出参里还留着它的话，
    前端就会继续读那个字段、继续把它显示出来 —— 删了等于没删。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)

    published = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert published.status_code == 200, published.text
    detail = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]
    assert "usage" not in detail["draft"]["slots"][0]
    assert "usage" not in detail["latest"]["slots"][0]


def test_compile_no_longer_accepts_prompt_override(client: TestClient) -> None:
    """提示词不再分固定段 / 可编辑段，`promptOverride` 这个入口一并取消。

    要可变内容就放一个 `text` 槽位：填表时选哪份文案，`compile` 就把它排在
    `{{Text N}}` 的第 N 位。字段本身被 `extra="forbid"` 拒掉，不是静默忽略 ——
    旧前端若还传它，会当场 422 而不是"看着成功、内容没改"。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)
    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    body = client.post(
        f"{API}/{draft['key']}/compile",
        json={"slotValues": {"hero": [first]}, "promptOverride": "我自己的描述"},
        headers=headers,
    )
    assert body.status_code == 422, body.text


def test_text_slot_is_the_only_way_to_make_prompt_variable(client: TestClient) -> None:
    """文本槽位 → `{{Text N}}` + `textLibraryIds`：模板库换文案不改模板。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    note = upload(client, f"文案-{suffix()}.md", "text", "# 标题\n正文".encode(), headers=headers)
    draft = _draft(video, first, second)
    draft["prompt"] = "{{slot:hero}}；口播文案：{{slot:brief}}"
    draft["slots"] = [
        draft["slots"][0],
        draft["slots"][1],
        {
            "key": "brief",
            "type": "text",
            "binding": "user",
            "refMode": "attachment",
            "position": 2,
            "label": "口播文案",
        },
    ]
    _save(client, headers, draft)
    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    body = client.post(
        f"{API}/{draft['key']}/compile",
        json={"slotValues": {"hero": [first], "brief": [note["id"]]}},
        headers=headers,
    )
    assert body.status_code == 200, body.text
    data = body.json()["data"]
    assert data["prompt"] == "{{Mixed 2}}；口播文案：{{Text 1}}"
    assert data["textLibraryIds"] == [note["id"]]


def test_execution_prompt_limit_matches_task_schema() -> None:
    """提示词上限是**执行端点**的属性：每个能力的 schema 都要和声明表一致。

    只钉视频端点会漏掉生图端点：图片模板能发布、填表能编译、点生成才 422，
    用户已经把素材填完了，错却出在别处。这里遍历全部执行端点，两个方向都判：
    表里多一个能力（没有端点）或端点用了别的数字，都会先红。
    """
    from annotated_types import MaxLen

    from core.template_spec import PROMPT_LIMITS_BY_CAPABILITY
    from modules.image.schema import GenerateImageIn
    from modules.task.schema import CreateTaskIn

    endpoints = {
        "video": CreateTaskIn,
        "image": GenerateImageIn,
    }
    assert set(endpoints) == set(PROMPT_LIMITS_BY_CAPABILITY)
    for capability, schema in endpoints.items():
        limits = [
            item.max_length
            for item in schema.model_fields["prompt"].metadata
            if isinstance(item, MaxLen)
        ]
        assert limits == [PROMPT_LIMITS_BY_CAPABILITY[capability]], capability


def test_draft_can_be_long_but_publish_checks_execution_limit(client: TestClient) -> None:
    """草稿允许 20000 字（编写上限），发布要求能跑（执行上限远小于它）。"""
    from core.template_spec import EXECUTION_PROMPT_LIMIT

    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    # 正文里也要引用那个必填的图片槽位：素材会无条件传出去，提示词里不点名它
    # 就是白传（预检/保存会拦）。
    refs = " ".join(
        f'{{{{slot:{slot["key"]}}}}}'
        for slot in draft["slots"]
        if slot.get("minCount", 1) >= 1 and slot.get("binding") == "user"
    )
    draft["prompt"] = (
        "固定画面 " + refs + " " + "长" * (EXECUTION_PROMPT_LIMIT + 50)
    )
    # 保存草稿不挡：作者可能只是先存着，或者这段是给别的执行端点准备的。
    assert client.post(API, json=draft, headers=headers).status_code == 200

    publish = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert publish.status_code == 400
    assert "执行层上限" in publish.json()["message"]


def test_image_template_publishes_against_image_prompt_limit(client: TestClient) -> None:
    """图片模板按生图端点 2000 字判，而不是视频任务的 7000。

    只要发布闸放过，使用者就一定会在「生成图片」时被 422 —— 那时素材已经
    填完，错却落在提示词长度上。这里直接钉住发布这一道。
    """
    from core.template_spec import PROMPT_LIMITS_BY_CAPABILITY

    headers = _headers(client)
    video, first, second = _media(client, headers)
    image_limit = PROMPT_LIMITS_BY_CAPABILITY["image"]
    draft = _draft(
        video,
        first,
        second,
        model="agnes-image-2.5-flash",
        slots=[],
        prompt="长" * (image_limit + 1),
    )
    assert client.post(API, json=draft, headers=headers).status_code == 200

    publish = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert publish.status_code == 400
    assert "执行层上限" in publish.json()["message"]
    assert str(image_limit) in publish.json()["message"]

    # 视频模板用同一段字不受影响：上限是按能力取的，不是一刀切。
    video_draft = _draft(
        video,
        first,
        second,
        slots=[],
        prompt="长" * (image_limit + 1),
    )
    assert client.post(API, json=video_draft, headers=headers).status_code == 200
    assert (
        client.post(f"{API}/{video_draft['key']}/publish", headers=headers).status_code
        == 200
    )


def test_models_expose_replacement_declaration(client: TestClient) -> None:
    """能否跑替换链由**模型**声明，目录必须出参。

    调用方不许从槽位组合推断（"有 fixed video 槽 + 有 pack 槽就是替换模板"）：
    普通多图模板会被误判，然后在替换链路里以「没有绑定档案」失败。
    """
    body = client.get("/api/v1/models", headers=_headers(client))
    assert body.status_code == 200, body.text
    items = {item["id"]: item for item in body.json()["data"]["items"]}
    for model in (
        "libtv-wan3.0",
        "libtv-seedance-2.5",
        "libtv-seedance-2.5-flash",
        "libtv-seedance-2.0",
        "bailian-wan3-replacement",
    ):
        assert items[model]["replacement"] is True, model
    assert items["agnes-video-2.5-flash"]["replacement"] is False


def test_spec_without_slots_compiles_to_a_plain_prompt(client: TestClient) -> None:
    """槽位数量**下不封底**：纯提示词模板一个槽位都没有，也能发布、能编译。

    守卫的是"至少一个槽位"这个常见的过度约束 —— 它在服务端并不存在
    （`slots` 默认空列表），却在封装页被硬编码成"只有一个槽位时不给删"。
    那种限制会让用户为了发一份纯提示词模板，被迫留下一个永远填不满的槽位。
    """
    headers = _headers(client)
    draft = {
        "key": f"plain-{suffix()}",
        "name": "纯提示词",
        "model": "agnes-video-2.5-flash",
        "params": {"aspectRatio": "9:16", "durationSec": 5},
        "prompt": "一只猫在窗台上打哈欠",
        "slots": [],
    }
    _save(client, headers, draft)
    assert client.post(f"{API}/{draft['key']}/publish", headers=headers).status_code == 200

    body = client.post(
        f"{API}/{draft['key']}/compile", json={"slotValues": {}}, headers=headers
    )
    assert body.status_code == 200, body.text
    data = body.json()["data"]
    assert data["prompt"] == "一只猫在窗台上打哈欠"
    assert data["referenceLibraryIds"] == []
    assert data["textLibraryIds"] == []
    assert data["slots"] == []


def test_published_filters_by_model_replacement(client: TestClient) -> None:
    """`?target=` 按模型声明筛，不按槽位形状猜。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)

    replace_spec = _draft(video, first, second)
    _save(client, headers, replace_spec)
    assert client.post(f"{API}/{replace_spec['key']}/publish", headers=headers).status_code == 200

    plain = {
        "key": f"plain-{suffix()}",
        "name": "纯提示词",
        "model": "agnes-video-2.5-flash",
        "params": {"aspectRatio": "9:16", "durationSec": 5},
        "prompt": "一段描述",
        "slots": [],
    }
    _save(client, headers, plain)
    assert client.post(f"{API}/{plain['key']}/publish", headers=headers).status_code == 200

    def keys(target: str) -> set[str]:
        query = client.get(
            f"{API}/published",
            params={"target": target, "pageSize": 100},
            headers=headers,
        )
        assert query.status_code == 200, query.text
        return {item["key"] for item in query.json()["data"]["items"]}

    assert replace_spec["key"] in keys("replacement")
    assert plain["key"] not in keys("replacement")
    assert plain["key"] in keys("generation")
    assert replace_spec["key"] not in keys("generation")


def test_demo_asset_must_be_readable_by_the_author(client: TestClient) -> None:
    """`demoAssetId` 不能指向自己读不到的资产。

    它是**删除保护**的依据（`SpecDemoCases`）：写一个别人的私有 id 进去，
    那条资产从此永远 purge 不掉（409 说「仍被引用」），而作者根本不知道自己
    占了别人的东西；写个随手编的 id 更糟 —— 引用检查永远查无此人，卡在
    回收站里没有任何线索能定位。

    所以这里 fail-closed：读不到就拒绝保存。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)

    # 别人的私有素材：作者自己读不到
    from library_support import insert_asset

    someone_elses = insert_asset(
        owner_id="u_001",
        name="别人的私有封面.png",
        kind="image",
        state="active",
        visibility="personal",
    )
    denied = client.post(API, json=dict(draft, demoAssetId=someone_elses), headers=headers)
    assert denied.status_code == 400, denied.text
    assert "展示案例" in denied.json()["message"]

    # 不存在的 id：同样要挡住
    missing = client.post(API, json=dict(draft, demoAssetId="0" * 32), headers=headers)
    assert missing.status_code == 400, missing.text
    assert "展示案例" in missing.json()["message"]


def test_a_draft_may_reference_a_private_fixed_asset(client: TestClient) -> None:
    """草稿阶段**不**要求素材对外可见：那是作者自己的工作区。

    收紧的是**发布**那一刻。草稿里引用自己的私有素材完全正常，把它一起
    拦掉就等于逼作者在还没写完模板时就先处理素材的可见范围。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    set_visibility(video, "personal")
    draft = _draft(video, first, second)

    saved = client.post(API, json=draft, headers=headers)
    assert saved.status_code == 200, saved.text


def test_validate_is_a_publish_dry_run_for_visibility(client: TestClient) -> None:
    """预检与发布同一把尺：预检通过就必须能发布，不能只查作者可读。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    set_visibility(video, "personal")
    draft = _draft(video, first, second)

    validated = client.post(f"{API}/validate", json=draft, headers=headers)
    assert validated.status_code == 400, validated.text
    assert "只有你自己能看到" in validated.json()["message"]


def test_validate_checks_the_inlined_prompt_limit(client: TestClient) -> None:
    """预检也要按内联后的长度判，否则 validate 绿、publish 才红。"""
    headers = _headers(client)
    text_id = _text_asset(client, headers, "长" * (EXECUTION_PROMPT_LIMIT + 100))
    draft = _text_draft(text_id)

    validated = client.post(f"{API}/validate", json=draft, headers=headers)
    assert validated.status_code == 400, validated.text
    assert "执行层上限" in validated.json()["message"]


def test_publish_rejects_a_fixed_asset_only_the_author_can_see(
    client: TestClient,
) -> None:
    """固定槽位的素材只有作者能看到 → **发布**被拒。

    复用者填表时是用**复用者的身份**再判一次可见性的（`_fills`），而固定
    槽位在编译期必须等于作者钉的那一条（core 的 `_assets_of`），复用者
    没法自己换一张。所以作者自己的私有素材一发布，模板对所有人就是坏的 ——
    错误还要延迟到别人点「生成」才炸出来。

    发布是唯一能拦住的那一刻。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    set_visibility(video, "personal")
    draft = _draft(video, first, second)
    _save(client, headers, draft)

    published = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert published.status_code == 400, published.text
    assert "只有你自己能看到" in published.json()["message"]


def test_publish_rejects_a_demo_only_the_author_can_see(client: TestClient) -> None:
    """展示案例只有作者能看到 → **发布**被拒。

    展示案例是模板库卡片上的那一帧：别人打开模板库看到的封面就是它。
    素材只有作者可见时，别人那里安静退化成「暂无案例」，卡片看着像没加载
    出来 —— 比明确报错更难查。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    set_visibility(first, "personal")
    draft = _draft(video, first, second, demoAssetId=first)
    _save(client, headers, draft)

    published = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert published.status_code == 400, published.text
    assert "只有你自己能看到" in published.json()["message"]


def test_other_users_cannot_read_a_draft_spec(client: TestClient) -> None:
    """草稿是作者私有的：提示词原文与固定素材 id 不是给别人看的。

    已发布是公开的（模板库要给所有人用），但**未发布**的只有作者能读 ——
    路由摘要写的就是「本人可见的规格列表」，实现漏了这层过滤。
    """
    author = _headers(client)
    stranger = _headers(client)
    video, first, second = _media(client, author)
    draft = _draft(video, first, second)
    _save(client, author, draft)

    # 别人的草稿详情：404 而不是 403（403 会确认「这个 key 存在」）
    detail = client.get(f"{API}/{draft['key']}", headers=stranger)
    assert detail.status_code == 404, detail.text

    # 别人的列表里也不该出现
    listed = client.get(API, headers=stranger).json()["data"]
    assert all(item["key"] != draft["key"] for item in listed["items"])

    # 发布之后就是公开的
    assert client.post(f"{API}/{draft['key']}/publish", headers=author).status_code == 200
    public = client.get(f"{API}/{draft['key']}", headers=stranger)
    assert public.status_code == 200, public.text
    published = client.get(f"{API}/published", headers=stranger).json()["data"]
    assert any(item["key"] == draft["key"] for item in published["items"])


# --------------------------------------------------------------------------- #
# 可选槽位：选中时文案 / 未选时文案
# --------------------------------------------------------------------------- #
def _optional_draft(
    video: str,
    first: str,
    *,
    key: str | None = None,
    prompt: str = "把 {{slot:source}} 里的内衣替换为 {{slot:hero}} 的同款产品",
    **slot_over: Any,
) -> dict[str, Any]:
    """一个**可选**素材槽位（`minCount=0`）的草稿。

    默认提示词用**单张引用** `{{slot:hero}}` —— 那种写法在没填素材时需要
    兜底文案，所以它是发布闸门要拦的那一种。
    """
    draft = _draft(video, first, first, key=key, editable=prompt)
    draft["slots"] = [
        {
            "key": "source",
            "type": "video",
            "binding": "fixed",
            "assetId": video,
            "position": 0,
            "label": "原片",
        },
        {
            "key": "hero",
            "type": "image",
            "binding": "user",
            "tagIds": [_TAG],
            "minCount": 0,
            "maxCount": 1,
            "position": 1,
            "label": "主图",
            # 有「未选时文案」就意味着它来自正文里的框选段（2026-11-27 的新规则）。
            # 不标这一位 → 预检要求作者重新框选一次（老数据就是缺这个标记的）。
            "emptyTextFromAnchor": True,
            **slot_over,
        },
    ]
    return draft


def test_optional_slot_publish_requires_the_fallback_text(client: TestClient) -> None:
    """可选槽位被**单张引用**却没有「未选时文案」→ 发布被拦。

    发布 = 别人会拿去用。不写兜底文案的话，使用者在模板库不填素材就会
    在点生成时被 400 打回，而那句话与「我刚才没选素材」看不出关系。
    """
    headers = _headers(client)
    video, first, _ = _media(client, headers)
    draft = _optional_draft(video, first)
    _save(client, headers, draft)

    body = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert body.status_code == 400, body.text
    assert "未选时文案" in body.json()["message"]


def test_optional_slot_publish_is_allowed_with_the_fallback_text(
    client: TestClient,
) -> None:
    """写了「未选时文案」→ 发布通过。"""
    headers = _headers(client)
    video, first, _ = _media(client, headers)
    draft = _optional_draft(video, first, emptyText="主角是穿红裙的年轻女性")
    _save(client, headers, draft)

    body = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert body.status_code == 200, body.text


def test_group_reference_is_rejected(client: TestClient) -> None:
    """整组引用（`{{slot:x*}}`）不再支持 —— 一个槽位只有一张素材。

    多值槽位时代它有意义（「列出这组的编号」）；现在留着只会绕过「选中时文案」
    （填了素材时直接插编号，作者写的那句措辞被无视）。
    """
    headers = _headers(client)
    video, first, _ = _media(client, headers)
    draft = _optional_draft(
        video,
        first,
        prompt="把 {{slot:source}} 里的内衣替换为 {{slot:hero*}} 的同款产品",
    )
    body = client.post(API, json=draft, headers=headers)
    assert body.status_code == 400, body.text
    assert "整组引用" in body.json()["message"]


def test_required_slot_with_slot_texts_is_rejected(client: TestClient) -> None:
    """**必填**槽位带「选中时文案 / 未选时文案」→ 400。

    **必填 = 素材一定在 = 直接插编号** —— 没有「没填」这个状态，两段文案
    对它没有意义。留着的话作者会以为那句文案管用，而界面上根本没这个框。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    # hero 是必填（minCount=1）
    draft["slots"][1]["filledText"] = "人物参考 {{slot:hero}}"

    body = client.post(API, json=draft, headers=headers)
    assert body.status_code == 400, body.text
    message = body.json()["message"]
    assert "必填" in message
    # 报错要说清要做什么：改成「可选」才能用这两段文案
    assert "可选" in message


def test_required_slot_with_empty_text_is_rejected(client: TestClient) -> None:
    """必填槽位带「未选时文案」同样被拒（它永远用不上）。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    draft["slots"][1]["emptyText"] = "主角是穿红裙的年轻女性"

    body = client.post(API, json=draft, headers=headers)
    assert body.status_code == 400, body.text
    assert "必填" in body.json()["message"]


def test_compile_uses_the_fallback_text_when_the_optional_slot_is_empty(
    client: TestClient,
) -> None:
    """使用者没填素材 → 提示词里用「未选时文案」，且不占编号。"""
    headers = _headers(client)
    video, first, _ = _media(client, headers)
    draft = _optional_draft(video, first, emptyText="主角是穿红裙的年轻女性")
    _save(client, headers, draft)
    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    body = client.post(
        f"{API}/{draft['key']}/compile", json={"slotValues": {}}, headers=headers
    )
    assert body.status_code == 200, body.text
    data = body.json()["data"]
    assert "主角是穿红裙的年轻女性" in data["prompt"]
    # 没填 → 不进参考素材列表
    assert data["referenceLibraryIds"] == [video]


def test_compile_uses_the_filled_text_when_the_optional_slot_is_filled(
    client: TestClient,
) -> None:
    """使用者填了素材 → 用「选中时文案」，其中的自引用派生成编号。"""
    headers = _headers(client)
    video, first, _ = _media(client, headers)
    draft = _optional_draft(
        video,
        first,
        filledText="人物参考 {{slot:hero}}",
        emptyText="主角是穿红裙的年轻女性",
    )
    _save(client, headers, draft)
    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    body = client.post(
        f"{API}/{draft['key']}/compile",
        json={"slotValues": {"hero": [first]}},
        headers=headers,
    )
    assert body.status_code == 200, body.text
    data = body.json()["data"]
    assert "人物参考 {{Mixed 2}}" in data["prompt"]
    assert data["referenceLibraryIds"] == [video, first]


def test_compile_uses_the_overridden_text_instead_of_the_authors(
    client: TestClient,
) -> None:
    """使用者改的「未选时文案」替换作者的，作者那句不再出现在提示词里。

    验的是**替换**而不是追加：两句话都在提示词里，等于用户改的那句是白加的
    旁白，而模型会同时收到两种场景描述。
    """
    headers = _headers(client)
    video, first, _ = _media(client, headers)
    draft = _optional_draft(video, first, emptyText="主角是穿红裙的年轻女性")
    _save(client, headers, draft)
    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    body = client.post(
        f"{API}/{draft['key']}/compile",
        json={
            "slotValues": {},
            "slotTextOverrides": {"hero": "主角是裹着灰色风衣的中年男人"},
        },
        headers=headers,
    )
    assert body.status_code == 200, body.text
    prompt = body.json()["data"]["prompt"]
    assert "主角是裹着灰色风衣的中年男人" in prompt
    assert "主角是穿红裙的年轻女性" not in prompt
    # 没填素材 → 不占编号、不进参考素材
    assert body.json()["data"]["referenceLibraryIds"] == [video]


def test_compile_override_on_a_group_reference_is_rejected(
    client: TestClient,
) -> None:
    """整组引用连保存都过不去 —— 改写更是无从谈起。

    以前整组引用是「合法但语义不同」的一档（没填时降级为空），所以改文案
    也认它。现在这种写法直接不存在了（结构校验就拒）。
    """
    headers = _headers(client)
    video, first, _ = _media(client, headers)
    draft = _optional_draft(
        video, first, prompt="原片 {{slot:source}}；产品参考 {{slot:hero*}}"
    )
    body = client.post(API, json=draft, headers=headers)
    assert body.status_code == 400, body.text
    assert "整组引用" in body.json()["message"]


def test_compile_override_recognises_the_mixed_token_form(
    client: TestClient,
) -> None:
    """作者写 `{{Mixed 2}}`（页面上的默认写法）也要认成插入点。

    现存模板清一色是这种写法，它在 `compile_spec` 内部才换算成 `{{slot:key}}`。
    改文案的判断如果只看 `{{slot:key}}`，**所有真实模板**都会被误判成
    「没有插入点」而 400 —— 这个坑正是真机验证踩出来的。
    """
    headers = _headers(client)
    video, first, _ = _media(client, headers)
    draft = _optional_draft(
        video,
        first,
        prompt="原片 {{Mixed 1}}，人物参考 {{Mixed 2}}",
        emptyText="主角是穿红裙的年轻女性",
    )
    _save(client, headers, draft)
    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    body = client.post(
        f"{API}/{draft['key']}/compile",
        json={"slotTextOverrides": {"hero": "主角换成戴墨镜的男人"}},
        headers=headers,
    )
    assert body.status_code == 200, body.text
    prompt = body.json()["data"]["prompt"]
    assert "主角换成戴墨镜的男人" in prompt
    assert "主角是穿红裙的年轻女性" not in prompt


def test_compile_override_without_an_insertion_point_is_rejected(
    client: TestClient,
) -> None:
    """提示词里根本没引用这一格 → 改文案不生效，所以 400。

    静默收下的话，用户改的话没进提示词，而页面一切正常。
    """
    headers = _headers(client)
    video, first, _ = _media(client, headers)
    draft = _optional_draft(video, first, prompt="原片 {{slot:source}}")
    _save(client, headers, draft)
    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    body = client.post(
        f"{API}/{draft['key']}/compile",
        json={"slotTextOverrides": {"hero": "换成海边的场景"}},
        headers=headers,
    )
    assert body.status_code == 400, body.text
    assert "插入点" in body.json()["message"]


def test_random_rejects_overrides_while_balanced_checks_insertion_point(
    client: TestClient,
) -> None:
    """均衡档改文案仍按主提示词判插入点；随机档不接受改写文案（模型自己写）。

    随机档的冲突检查在前：两套说法同时出现时，不该先跑到插入点判断，
    更不该调到模型。
    """
    headers = _headers(client)
    video, first, _ = _media(client, headers)
    draft = _optional_draft(
        video,
        first,
        prompt="原片 {{slot:source}}",
        emptyText="红裙女性",
    )
    _save(client, headers, draft)
    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    balanced = client.post(
        f"{API}/{draft['key']}/compile",
        json={"slotTextOverrides": {"hero": "换成海边的场景"}},
        headers=headers,
    )
    assert balanced.status_code == 400, balanced.text

    random = client.post(
        f"{API}/{draft['key']}/compile",
        json={"useRandomPrompt": True, "slotTextOverrides": {"hero": "换成海边的场景"}},
        headers=headers,
    )
    assert random.status_code == 400, random.text
    assert "不能同时提交改写" in random.json()["message"]


def test_compile_override_on_a_required_slot_is_rejected(client: TestClient) -> None:
    """必填槽位没有「未选」这个状态，改兜底文案对它没有意义 → 400。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)  # hero 是必填（minCount=1）
    _save(client, headers, draft)
    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    body = client.post(
        f"{API}/{draft['key']}/compile",
        json={"slotTextOverrides": {"hero": "随便写点什么"}},
        headers=headers,
    )
    assert body.status_code == 400, body.text
    assert "必填" in body.json()["message"]


def test_compile_override_without_assets_for_the_same_slot_is_rejected(
    client: TestClient,
) -> None:
    """同一格既挑了素材又改了文案 → 400（两者都在回答「这一格是什么」）。

    而且改的文案在有素材时根本不会被用（那时用「选中时文案」），静默取素材
    等于把用户写的字吞掉。
    """
    headers = _headers(client)
    video, first, _ = _media(client, headers)
    draft = _optional_draft(
        video, first, filledText="人物参考 {{slot:hero}}", emptyText="红裙女性"
    )
    _save(client, headers, draft)
    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    body = client.post(
        f"{API}/{draft['key']}/compile",
        json={
            "slotValues": {"hero": [first]},
            "slotTextOverrides": {"hero": "不要素材，只要一句描述"},
        },
        headers=headers,
    )
    assert body.status_code == 400, body.text
    assert "二选一" in body.json()["message"]


def test_compile_override_rejects_empty_and_placeholder_text(
    client: TestClient,
) -> None:
    """空文案被拒，含**不合法**引用的文案也被拒，且报错点明是哪一格。

    空的话编译期会报「请在封装里写未选时文案」—— 与实际情形（用户刚清空了
    输入框）对不上；引用可选槽位的话会在编译期炸成一句看不懂的残留引用错误
    （引用必填 / 固定槽位是合法的，见下面那条用例）。
    """
    headers = _headers(client)
    video, first, _ = _media(client, headers)
    draft = _optional_draft(video, first, emptyText="红裙女性")
    _save(client, headers, draft)
    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    empty = client.post(
        f"{API}/{draft['key']}/compile",
        json={"slotTextOverrides": {"hero": "   "}},
        headers=headers,
    )
    assert empty.status_code == 400, empty.text
    assert "不能为空" in empty.json()["message"]

    # 引用**固定**槽位是合法的：它的素材一定在、编号一定存在。
    fixed_ref = client.post(
        f"{API}/{draft['key']}/compile",
        json={"slotTextOverrides": {"hero": "参考 {{slot:source}}"}},
        headers=headers,
    )
    assert fixed_ref.status_code == 200, fixed_ref.text
    assert "参考 {{Mixed 1}}" in fixed_ref.json()["data"]["prompt"]

    # 引用**可选**槽位仍不行：它可能没人填，那时没有编号可指。
    optional_draft = _optional_draft(video, first, emptyText="红裙女性")
    optional_draft["slots"].append(
        {
            "key": "scene",
            "type": "image",
            "binding": "user",
            "tagIds": [_TAG],
            "minCount": 0,
            "maxCount": 1,
            "position": 2,
            "label": "场景",
        }
    )
    _save(client, headers, optional_draft)
    client.post(f"{API}/{optional_draft['key']}/publish", headers=headers)
    placeholder = client.post(
        f"{API}/{optional_draft['key']}/compile",
        json={"slotTextOverrides": {"hero": "参考 {{slot:scene}}"}},
        headers=headers,
    )
    assert placeholder.status_code == 400, placeholder.text
    assert "必定有素材" in placeholder.json()["message"]

    unknown = client.post(
        f"{API}/{draft['key']}/compile",
        json={"slotTextOverrides": {"nope": "改写"}},
        headers=headers,
    )
    assert unknown.status_code == 400, unknown.text
    assert "不存在" in unknown.json()["message"]


def test_slot_texts_round_trip_through_the_contract(client: TestClient) -> None:
    """两个文案要能存进草稿、读回来（契约与持久化两侧都要通）。

    存的时候字段名是 camelCase（`filledText` / `emptyText`），读回来的
    快照里也是 —— 中间任何一侧漏了，作者写的东西就静默丢了。
    """
    headers = _headers(client)
    video, first, _ = _media(client, headers)
    draft = _optional_draft(
        video, first, filledText="人物参考 {{slot:hero}}", emptyText="红裙女性"
    )
    saved = _save(client, headers, draft)

    slot = next(item for item in saved["draft"]["slots"] if item["key"] == "hero")
    assert slot["filledText"] == "人物参考 {{slot:hero}}"
    assert slot["emptyText"] == "红裙女性"

    client.post(f"{API}/{draft['key']}/publish", headers=headers)
    detail = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]
    published = next(
        item for item in detail["latest"]["slots"] if item["key"] == "hero"
    )
    assert published["filledText"] == "人物参考 {{slot:hero}}"
    assert published["emptyText"] == "红裙女性"


def test_all_timestamps_come_back_with_the_same_shape(client: TestClient) -> None:
    """时间字段统一带 `Z`，不管这个值是从内存里来的还是从库重读的。

    **这条只在测试环境能复现** —— 用例跑的是 SQLite（不存时区）：同一条记录，
    刚 `utcnow()` 赋值时是 tz-aware、从库读回时是 naive，而出参若用裸
    `datetime`，pydantic 会按各自的样子序列化 —— 同一个字段在「创建」
    「再查详情」两个响应里长得不一样（`2026-11-19T01:00:00Z` vs
    `2026-11-19T01:00:00`）。

    生产用的是 PostgreSQL 的 `timestamp with time zone`，读回本来就是
    tz-aware，所以线上没出过这个症状。但「出参形状取决于当前挂的是哪种库」
    这件事本身就是隐患（换驱动、换库、换环境都会翻出来），
    `UtcDateTime` 把两条路的输出钉死成一种形状。

    前端 `new Date()` 两种写法都认，所以它不会崩；严格解析的客户端会偏 8 小时。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    saved = _save(client, headers, draft)

    # 刚保存、还没发布：这时候只有 createdAt / updatedAt 有值
    for field in ("createdAt", "updatedAt"):
        assert saved[field].endswith("Z"), f"{field}={saved[field]}"
    assert saved["publishedAt"] is None
    assert saved["firstPublishedAt"] is None

    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    listed = client.get(API, headers=headers).json()["data"]["items"]
    row = next(item for item in listed if item["key"] == draft["key"])
    detail = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]

    for payload in (row, detail):
        for field in ("createdAt", "updatedAt", "publishedAt", "firstPublishedAt"):
            assert payload[field].endswith("Z"), f"{field}={payload[field]}"
    assert detail["latest"]["publishedAt"].endswith("Z")


def test_pick_mode_is_gone_from_the_contract(client: TestClient) -> None:
    """「来源」已经不是槽位的字段：带上它要当场 422。

    来源由 `group` 决定（在容器里 = 只能从包取，否则 = 从素材挑）。**静默忽略
    更糟**：老的调用方（脚本、旧前端）以为自己设了「只从包取」，实际那一格仍然
    列散图，而界面上没有任何地方能看出这件事。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    draft["slots"][1]["pickMode"] = "pack"

    response = client.post(f"{API}/validate", json=draft, headers=headers)
    assert response.status_code == 422, response.text
    assert "pickMode" in response.text


def test_pack_group_rejects_a_fixed_slot(client: TestClient) -> None:
    """固定槽位钉的是一张具体素材，放进容器等于把那句话静默删掉。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    draft["slots"][0]["group"] = "g1"  # source：binding=fixed

    response = client.post(f"{API}/validate", json=draft, headers=headers)
    assert response.status_code == 400, response.text
    assert "只能是「用户填」" in response.json()["message"]


def test_pack_group_rejects_text_and_audio_slots(client: TestClient) -> None:
    """文本/音频不参与编号分发，包里没有它们的位置 —— 当场说清。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    draft["slots"].append(
        {
            "key": "voice",
            "type": "audio",
            "binding": "user",
            "refMode": "attachment",
            "minCount": 0,
            "maxCount": 1,
            "position": 3,
            "label": "人声",
            "group": "g1",
        }
    )

    response = client.post(f"{API}/validate", json=draft, headers=headers)
    assert response.status_code == 400, response.text
    assert "不能放进封装容器" in response.json()["message"]


def test_pack_group_round_trips_and_keeps_members_adjacent(client: TestClient) -> None:
    """封装容器：几个槽位一个 group，进发布快照。

    使用者在模板库里只会看到一个「选包」入口 —— 点一次包，按标签把这些槽位
    一起填好。容器不是一条独立记录，就是槽位上的一列 `group`。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    for slot in draft["slots"][1:]:
        slot["group"] = "g1"

    saved = _save(client, headers, draft)
    assert [slot.get("group") for slot in saved["draft"]["slots"]] == ["", "g1", "g1"]

    published = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert published.status_code == 200, published.text

    detail = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]
    assert [slot.get("group") for slot in detail["latest"]["slots"]] == ["", "g1", "g1"]


def test_pack_group_members_must_be_adjacent(client: TestClient) -> None:
    """中间隔着别的槽位就不行：容器在界面上会断开，而编号仍连着。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    draft["slots"][1]["group"] = "g1"
    draft["slots"][2]["group"] = "g1"
    # 在两者之间插一个独立槽位
    draft["slots"].insert(
        2,
        {
            "key": "loose",
            "type": "image",
            "binding": "user",
            "tagIds": [_TAG],
            "minCount": 0,
            "maxCount": 1,
            "position": 2,
            "label": "夹在中间",
        },
    )
    for index, slot in enumerate(draft["slots"]):
        slot["position"] = index

    response = client.post(f"{API}/validate", json=draft, headers=headers)
    assert response.status_code == 400, response.text
    assert "必须挨在一起" in response.json()["message"]


# --------------------------------------------------------------- 封装容器名
#
# 容器不是一条记录（就是槽位上相同的 `group`），它的**名字**单独存在
# `groups` 里：草稿整份进 JSON，发布时落到每一条成员行的 `group_label`。
# 这里钉四件事：名字能存能读、老版本不炸、改名算新版本、重复 key 直接 422。

_GROUP = "g1"
_GROUP_LABEL = "三视图套图"


def _grouped_draft(
    video: str,
    first: str,
    second: str,
    *,
    label: str | None = _GROUP_LABEL,
    key: str | None = None,
) -> dict[str, Any]:
    """把 `hero` 与 `note` 放进同一个容器（两者本来就相邻）。

    容器内只能放图片/视频且必须是「用户填」，这两个槽位正好符合。
    `key` 用于「同一份草稿再存一次」—— 不传就会生成一个新 spec。
    """
    draft = _draft(video, first, second, key=key)
    for slot in draft["slots"]:
        if slot["key"] in {"hero", "note"}:
            slot["group"] = _GROUP
    if label is not None:
        draft["groups"] = [{"key": _GROUP, "label": label}]
    return draft


def test_group_label_survives_publish_and_reads_back(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _grouped_draft(video, first, second)
    saved = _save(client, headers, draft)
    assert saved["draft"]["groups"] == [{"key": _GROUP, "label": _GROUP_LABEL}]

    published = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert published.status_code == 200, published.text

    detail = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]
    # 快照里只有槽位行，名字是从成员行的 `group_label` 提炼出来的
    assert detail["latest"]["groups"] == [{"key": _GROUP, "label": _GROUP_LABEL}]


def test_group_without_a_label_reads_back_as_empty_not_missing(
    client: TestClient,
) -> None:
    """老版本没有 `group_label`（列是后加的，不回填）。

    读出来必须是**一条空名字**，不是整个 `groups` 消失 —— 前端靠「有这个 key、
    名字为空」回退成「封装槽位1」；`groups` 整段消失会让它连容器都认不出来。
    """
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _grouped_draft(video, first, second, label=None)
    _save(client, headers, draft)
    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    detail = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]
    assert detail["latest"]["groups"] == [{"key": _GROUP, "label": ""}]


def test_renaming_a_group_is_a_new_version(client: TestClient) -> None:
    """只改容器名也是内容变化：不算新版本的话，改名永远发不出去。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _grouped_draft(video, first, second)
    _save(client, headers, draft)
    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    renamed = _grouped_draft(
        video, first, second, label="正面 + 三视图", key=draft["key"]
    )
    _save(client, headers, renamed)
    second_publish = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert second_publish.json()["data"]["version"] == 2

    detail = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]
    assert detail["latest"]["groups"] == [{"key": _GROUP, "label": "正面 + 三视图"}]


def test_duplicate_group_keys_are_rejected(client: TestClient) -> None:
    """同一个容器 key 两条名字：哪个算数说不清，静默取第一条等于改名没生效。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _grouped_draft(video, first, second)
    draft["groups"] = [
        {"key": _GROUP, "label": "甲"},
        {"key": _GROUP, "label": "乙"},
    ]

    response = client.post(API, json=draft, headers=headers)

    assert response.status_code == 422, response.text


# --------------------------------------------- 固定文本：发布时把正文抄进提示词
#
# 图 / 视频只能传引用，所以固定素材必须全员可读；**文本可以把正文写进字符串**。
# 发布时把 `{{slot:brief}}` 换成正文、并从快照里摘掉这个槽位：模板里再没有
# assetId，复用者根本不会去读那条素材，可见性闸口对文本自然不适用。
#
# 这里钉三件事：私有文本能发、正文（含正则元字符）原样进两段提示词、
# 正文改了必须发新版本（草稿没动，光比指纹会把旧文案发出去）。

LIB = "/api/v1"


def _text_asset(client: TestClient, headers: dict[str, str], content: str) -> str:
    created = client.post(
        f"{LIB}/library/text-assets",
        json={"name": f"文案-{suffix()}", "content": content, "extension": "md"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    return str(created.json()["data"]["id"])


def _text_draft(
    asset_id: str,
    *,
    key: str | None = None,
    prompt: str = "开头 {{slot:brief}} 结尾",
) -> dict[str, Any]:
    draft: dict[str, Any] = {
        "key": key or f"spec-text-{suffix()}",
        "name": "文案模板",
        "model": MODEL,
        "params": {},
        "prompt": prompt,
        "slots": [
            {
                "key": "brief",
                "type": "text",
                "binding": "fixed",
                "refMode": "attachment",
                "assetId": asset_id,
                "position": 0,
                "label": "文案",
            }
        ],
    }
    return draft


def _publish(client: TestClient, headers: dict[str, str], key: str) -> Any:
    return client.post(f"{API}/{key}/publish", headers=headers)


def test_private_fixed_text_is_inlined_and_publishes(client: TestClient) -> None:
    """私有文本不必「设为案例」：正文抄进提示词后就不存在可见性问题。"""
    headers = _headers(client)
    # 反斜杠与 `\g<0>` 都是正则替换的坑：用替换函数而不是字符串模板才不会被解释。
    content = "口播：C:\\temp 的 \\g<0> 不要被解释"
    text_id = _text_asset(client, headers, content)
    draft = _text_draft(text_id)
    _save(client, headers, draft)

    published = _publish(client, headers, draft["key"])

    assert published.status_code == 200, published.text
    latest = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]["latest"]
    assert content in latest["prompt"]
    assert "{{slot:brief}}" not in latest["prompt"]
    # 内联后模板里不再引用这条素材，槽位行也一并摘掉
    assert [slot["key"] for slot in latest["slots"]] == []


def test_editing_inlined_text_publishes_a_new_version(client: TestClient) -> None:
    headers = _headers(client)
    text_id = _text_asset(client, headers, "口播：今天下雨")
    draft = _text_draft(text_id)
    _save(client, headers, draft)
    assert _publish(client, headers, draft["key"]).status_code == 200

    edited = client.put(
        f"{LIB}/library/assets/{text_id}/text",
        json={"content": "口播：明天放晴", "expectedVersion": 1},
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    # 草稿一个字没动：指纹一样，但内联后的正文变了 —— 必须发新版本
    second = _publish(client, headers, draft["key"])

    assert second.status_code == 200, second.text
    assert second.json()["data"]["version"] == 2
    latest = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]["latest"]
    assert "口播：明天放晴" in latest["prompt"]
    assert "口播：今天下雨" not in latest["prompt"]

    # 同一份正文重复发布仍幂等
    again = _publish(client, headers, draft["key"])
    assert again.json()["data"]["version"] == 2


def test_published_draft_is_private_to_owner(client: TestClient) -> None:
    admin = admin_headers(client)
    _, owner_headers = make_user(client, admin, PERMS)
    _, reader_headers = make_user(client, admin, PERMS)
    video, first, second = _media(client, owner_headers)
    draft = _draft(video, first, second)
    _save(client, owner_headers, draft)
    published = client.post(f"{API}/{draft['key']}/publish", headers=owner_headers)
    assert published.status_code == 200, published.text

    changed = dict(draft, prompt="8 秒 · 9:16 竖屏\n\n{{slot:hero}} 私有草稿")
    _save(client, owner_headers, changed)

    listing = client.get(
        f"{API}/published", headers=reader_headers, params={"pageSize": 100}
    )
    assert listing.status_code == 200, listing.text
    item = next(row for row in listing.json()["data"]["items"] if row["key"] == draft["key"])
    assert item["draft"] is None
    assert item["latest"]["prompt"] != changed["prompt"]

    detail = client.get(f"{API}/{draft['key']}", headers=reader_headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["draft"] is None

    own = client.get(f"{API}/{draft['key']}", headers=owner_headers)
    assert own.status_code == 200, own.text
    assert own.json()["data"]["draft"]["prompt"] == changed["prompt"]


def test_saving_a_key_that_is_in_trash_explains_the_conflict(
    client: TestClient,
) -> None:
    """软删后同 key 再保存：要点明回收站，而不是泛化的「数据冲突」。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)
    assert client.delete(f"{API}/{draft['key']}", headers=headers).status_code == 200

    resp = client.post(API, json=draft, headers=headers)
    assert resp.status_code == 409, resp.text
    assert "回收站" in resp.json()["message"]


def test_compile_rejects_unknown_slot_keys(client: TestClient) -> None:
    """拼错槽位 key 必须 400：静默忽略会让用户挑的素材完全不生效。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)
    client.post(f"{API}/{draft['key']}/publish", headers=headers)

    resp = client.post(
        f"{API}/{draft['key']}/compile",
        json={"slotValues": {"hero": [first], "heor": [second]}},
        headers=headers,
    )
    assert resp.status_code == 400, resp.text
    assert "heor" in resp.json()["message"]


def test_publish_rejects_out_of_range_declared_param(client: TestClient) -> None:
    """作者写死的参数值也要在发布前校验：否则每次生成才失败。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second, params={"durationSec": 0})

    # 保存与发布共用同一份闸门：草稿阶段就该拦下，别等发布或生成时才发现。
    saved = client.post(API, json=draft, headers=headers)
    assert saved.status_code == 400, saved.text
    assert "模板参数" in saved.json()["message"]


def test_publish_can_require_the_revision_it_validated(client: TestClient) -> None:
    """带 expectedRevision 发布：草稿在预检后被改过就 409，不发没看过的版本。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    saved = _save(client, headers, draft)
    revision = saved["revision"]

    first_publish = client.post(
        f"{API}/{draft['key']}/publish",
        params={"expectedRevision": revision},
        headers=headers,
    )
    assert first_publish.status_code == 200, first_publish.text

    _save(client, headers, dict(draft, name="预检之后改过的名字"))
    stale = client.post(
        f"{API}/{draft['key']}/publish",
        params={"expectedRevision": revision},
        headers=headers,
    )
    assert stale.status_code == 409, stale.text



def test_limits_expose_the_image_capability_ceiling(client: TestClient) -> None:
    """图片模板按 2000 字判上限，不能只看视频的 7000。"""
    headers = _headers(client)
    limits = client.get(f"{API}/limits", headers=headers).json()["data"]
    assert limits["imagePromptExecutionLimit"] < limits["promptExecutionLimit"]


def test_legacy_draft_with_retired_random_prompt_is_still_readable(
    client: TestClient,
) -> None:
    """老草稿里存着 randomPrompt：读路径不能 500，写路径才拒绝。"""
    import asyncio

    from db.session import get_session_factory
    from modules.template_pack.models import TemplateSpec as SpecRow

    key = "legacy-random-prompt"

    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add(
                SpecRow(
                    spec_key=key,
                    name="老草稿",
                    owner_id="u_001",
                    status="draft",
                    draft={
                        "key": key,
                        "name": "老草稿",
                        "model": "libtv-wan3-replacement",
                        "prompt": "x {{Mixed 1}}",
                        "randomPrompt": "旧随机文案",
                        "slots": [],
                    },
                )
            )
            await session.commit()

    async def drop() -> None:
        from sqlalchemy import delete

        async with get_session_factory()() as session:
            await session.execute(delete(SpecRow).where(SpecRow.spec_key == key))
            await session.commit()

    asyncio.run(seed())
    try:
        listed = client.get(API)
        assert listed.status_code == 200, listed.text
        assert any(item["key"] == key for item in listed.json()["data"]["items"])
    finally:
        asyncio.run(drop())


def test_publish_test_creates_testing_version_without_public_time(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)

    response = client.post(f"{API}/{draft['key']}/publish-test", headers=headers)
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["version"] == 1
    assert payload["spec"]["status"] == "testing"
    assert payload["spec"]["currentVersion"] == 1
    assert payload["spec"]["publishedAt"] is None

    own = client.get(f"{API}/{draft['key']}", headers=headers)
    assert own.status_code == 200, own.text
    assert own.json()["data"]["status"] == "testing"


def test_publish_test_allows_private_fixed_asset_but_public_publish_rejects(
    client: TestClient,
) -> None:
    headers = _headers(client)
    _, first, second = _media(client, headers)
    private_video = upload(
        client,
        f"private-{suffix()}.mp4",
        "source",
        video_bytes(2, audio=True),
        headers=headers,
    )
    draft = _draft(str(private_video["id"]), first, second)
    _save(client, headers, draft)

    tested = client.post(f"{API}/{draft['key']}/publish-test", headers=headers)
    assert tested.status_code == 200, tested.text

    public = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert public.status_code == 400, public.text


def test_public_publish_from_testing_reuses_version_when_draft_unchanged(
    client: TestClient,
) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)

    test_receipt = client.post(f"{API}/{draft['key']}/publish-test", headers=headers)
    assert test_receipt.status_code == 200, test_receipt.text
    version = test_receipt.json()["data"]["version"]

    public = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert public.status_code == 200, public.text
    payload = public.json()["data"]
    assert payload["version"] == version
    assert payload["spec"]["status"] == "published"
    assert payload["spec"]["publishedAt"] is not None


def test_withdraw_published_template_keeps_version_and_status(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)
    published = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert published.status_code == 200, published.text
    version = published.json()["data"]["version"]

    withdrawn = client.post(f"{API}/{draft['key']}/withdraw", headers=headers)
    assert withdrawn.status_code == 200, withdrawn.text
    payload = withdrawn.json()["data"]
    assert payload["status"] == "testing"
    assert payload["currentVersion"] == version


def test_default_library_filter_excludes_testing(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    _, owner = make_user(client, admin, PERMS)
    _, reader = make_user(client, admin, PERMS)
    video, first, second = _media(client, owner)
    draft = _draft(video, first, second)
    _save(client, owner, draft)
    tested = client.post(f"{API}/{draft['key']}/publish-test", headers=owner)
    assert tested.status_code == 200, tested.text

    default = client.get(
        f"{API}/published", headers=reader, params={"pageSize": 100}
    )
    assert default.status_code == 200, default.text
    assert draft["key"] not in {item["key"] for item in default.json()["data"]["items"]}

    testing = client.get(
        f"{API}/published",
        headers=reader,
        params={"status": "testing", "pageSize": 100},
    )
    assert testing.status_code == 200, testing.text
    assert draft["key"] in {item["key"] for item in testing.json()["data"]["items"]}


def test_testing_card_is_summary_only_for_non_owner(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    _, owner = make_user(client, admin, PERMS)
    _, reader = make_user(client, admin, PERMS)
    video, first, second = _media(client, owner)
    private_cover = upload(
        client,
        f"cover-{suffix()}.png",
        "image",
        png_bytes(),
        headers=owner,
    )
    draft = _draft(
        video,
        first,
        second,
        demoAssetId=str(private_cover["id"]),
    )
    _save(client, owner, draft)
    tested = client.post(f"{API}/{draft['key']}/publish-test", headers=owner)
    assert tested.status_code == 200, tested.text

    listing = client.get(
        f"{API}/published",
        headers=reader,
        params={"status": "testing", "pageSize": 100},
    )
    item = next(
        row for row in listing.json()["data"]["items"] if row["key"] == draft["key"]
    )
    assert item["status"] == "testing"
    assert item["name"] == draft["name"]
    assert item["demoAssetId"] is None
    assert item["latest"]["prompt"] == ""
    assert item["latest"]["slots"] == []
    assert item["latest"]["params"] == {}
    assert item["latest"]["demoAssetId"] is None

    own = client.get(
        f"{API}/published",
        headers=owner,
        params={"status": "testing", "pageSize": 100},
    )
    own_item = next(
        row for row in own.json()["data"]["items"] if row["key"] == draft["key"]
    )
    assert "8 秒" in own_item["latest"]["prompt"]
    assert len(own_item["latest"]["slots"]) == 3
    assert own_item["latest"]["demoAssetId"] == str(private_cover["id"])


def test_testing_compile_and_detail_are_owner_only(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    _, owner = make_user(client, admin, PERMS)
    _, reader = make_user(client, admin, PERMS)
    video, first, second = _media(client, owner)
    draft = _draft(video, first, second)
    _save(client, owner, draft)
    tested = client.post(f"{API}/{draft['key']}/publish-test", headers=owner)
    assert tested.status_code == 200, tested.text

    compile_payload = {"slotValues": {"hero": [first], "note": [second]}}
    owner_compile = client.post(
        f"{API}/{draft['key']}/compile",
        json=compile_payload,
        headers=owner,
    )
    assert owner_compile.status_code == 200, owner_compile.text

    reader_compile = client.post(
        f"{API}/{draft['key']}/compile",
        json=compile_payload,
        headers=reader,
    )
    assert reader_compile.status_code == 404, reader_compile.text

    reader_detail = client.get(f"{API}/{draft['key']}", headers=reader)
    assert reader_detail.status_code == 404, reader_detail.text


def test_withdraw_hides_from_default_library_and_keeps_owner_testing(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    _, owner = make_user(client, admin, PERMS)
    _, reader = make_user(client, admin, PERMS)
    video, first, second = _media(client, owner)
    draft = _draft(video, first, second)
    _save(client, owner, draft)
    published = client.post(f"{API}/{draft['key']}/publish", headers=owner)
    assert published.status_code == 200, published.text
    version = published.json()["data"]["version"]

    withdrawn = client.post(f"{API}/{draft['key']}/withdraw", headers=owner)
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["data"]["currentVersion"] == version

    default = client.get(
        f"{API}/published", headers=reader, params={"pageSize": 100}
    )
    assert draft["key"] not in {item["key"] for item in default.json()["data"]["items"]}

    testing = client.get(
        f"{API}/published",
        headers=reader,
        params={"status": "testing", "pageSize": 100},
    )
    assert draft["key"] in {item["key"] for item in testing.json()["data"]["items"]}

    compile_payload = {"slotValues": {"hero": [first], "note": [second]}}
    assert client.post(
        f"{API}/{draft['key']}/compile",
        json=compile_payload,
        headers=owner,
    ).status_code == 200
    assert client.post(
        f"{API}/{draft['key']}/compile",
        json=compile_payload,
        headers=reader,
    ).status_code == 404


def test_publish_test_and_withdraw_are_owner_only(client: TestClient) -> None:
    admin = admin_headers(client)
    _, owner = make_user(client, admin, PERMS)
    _, stranger = make_user(client, admin, PERMS)
    video, first, second = _media(client, owner)
    draft = _draft(video, first, second)
    _save(client, owner, draft)

    denied_test = client.post(f"{API}/{draft['key']}/publish-test", headers=stranger)
    assert denied_test.status_code == 409, denied_test.text

    published = client.post(f"{API}/{draft['key']}/publish", headers=owner)
    assert published.status_code == 200, published.text

    denied_withdraw = client.post(f"{API}/{draft['key']}/withdraw", headers=stranger)
    assert denied_withdraw.status_code == 409, denied_withdraw.text


def test_withdraw_requires_published_status(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)

    draft_withdraw = client.post(f"{API}/{draft['key']}/withdraw", headers=headers)
    assert draft_withdraw.status_code == 409, draft_withdraw.text

    tested = client.post(f"{API}/{draft['key']}/publish-test", headers=headers)
    assert tested.status_code == 200, tested.text
    disabled = client.post(f"{API}/{draft['key']}/disable", headers=headers)
    assert disabled.status_code == 200, disabled.text
    disabled_withdraw = client.post(f"{API}/{draft['key']}/withdraw", headers=headers)
    assert disabled_withdraw.status_code == 409, disabled_withdraw.text


def test_testing_card_keeps_readable_cover_for_non_owner(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    _, owner = make_user(client, admin, PERMS)
    _, reader = make_user(client, admin, PERMS)
    video, first, second = _media(client, owner)
    public_cover = upload_shared(
        client,
        f"public-cover-{suffix()}.png",
        "image",
        png_bytes(),
        headers=owner,
    )
    draft = _draft(
        video,
        first,
        second,
        demoAssetId=str(public_cover["id"]),
    )
    _save(client, owner, draft)
    tested = client.post(f"{API}/{draft['key']}/publish-test", headers=owner)
    assert tested.status_code == 200, tested.text

    listing = client.get(
        f"{API}/published",
        headers=reader,
        params={"status": "testing", "pageSize": 100},
    )
    item = next(
        row for row in listing.json()["data"]["items"] if row["key"] == draft["key"]
    )
    assert item["latest"]["demoAssetId"] == str(public_cover["id"])
    assert item["latest"]["prompt"] == ""
    assert item["latest"]["slots"] == []


# --------------------------------------------------------------- T2.4 槽位素材时长


FLASH = "libtv-seedance-2.5-flash"


def _upload_video(client: TestClient, headers: dict[str, str], seconds: float) -> str:
    body = upload_shared(
        client,
        f"ref-{suffix()}.mp4",
        "source",
        video_bytes(seconds, audio=True),
        headers=headers,
    )
    return str(body["id"])


def test_固定视频21_55秒_Flash模板可校验并发布(client: TestClient) -> None:
    headers = _headers(client)
    _, first, second = _media(client, headers)
    long_video = _upload_video(client, headers, 21.55)
    draft = _draft(long_video, first, second, model=FLASH)

    validate = client.post(f"{API}/validate", json=draft, headers=headers)
    assert validate.status_code == 200, validate.text
    _save(client, headers, draft)
    publish = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert publish.status_code == 200, publish.text


def test_固定视频30秒_Flash模板边界通过(client: TestClient) -> None:
    headers = _headers(client)
    _, first, second = _media(client, headers)
    long_video = _upload_video(client, headers, 30.0)
    draft = _draft(long_video, first, second, model=FLASH)

    validate = client.post(f"{API}/validate", json=draft, headers=headers)
    assert validate.status_code == 200, validate.text
    _save(client, headers, draft)
    publish = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert publish.status_code == 200, publish.text


def test_固定视频超30秒_Flash模板校验发布被拒(client: TestClient) -> None:
    headers = _headers(client)
    _, first, second = _media(client, headers)
    long_video = _upload_video(client, headers, 31.0)
    draft = _draft(long_video, first, second, model=FLASH)

    validate = client.post(f"{API}/validate", json=draft, headers=headers)
    assert validate.status_code == 400, validate.text
    message = validate.json()["message"]
    assert "模型 LibTV · Seedance 2.5 Flash 的槽位「原片」：" in message
    assert "时长超过 30 秒" in message
    assert "实测 31" in message

    saved = client.post(API, json=draft, headers=headers)
    assert saved.status_code == 400, saved.text
    assert "时长超过 30 秒" in saved.json()["message"]


def test_固定视频不足1秒_Flash模板校验被拒(client: TestClient) -> None:
    headers = _headers(client)
    _, first, second = _media(client, headers)
    short_video = _upload_video(client, headers, 0.5)
    draft = _draft(short_video, first, second, model=FLASH)

    validate = client.post(f"{API}/validate", json=draft, headers=headers)
    assert validate.status_code == 400, validate.text
    assert "时长不足 1 秒" in validate.json()["message"]


def test_固定视频21_55秒_默认模型模板仍按15秒拒(client: TestClient) -> None:
    headers = _headers(client)
    _, first, second = _media(client, headers)
    long_video = _upload_video(client, headers, 21.55)
    draft = _draft(long_video, first, second)

    validate = client.post(f"{API}/validate", json=draft, headers=headers)
    assert validate.status_code == 400, validate.text
    assert "时长超过 15 秒" in validate.json()["message"]


def _user_video_draft(
    client: TestClient,
    headers: dict[str, str],
    video: str,
    first: str,
    second: str,
) -> dict[str, Any]:
    draft = _draft(video, first, second, model=FLASH)
    draft["slots"].append(
        {
            "key": "clip",
            "type": "video",
            "binding": "user",
            "tagIds": [_TAG],
            "minCount": 1,
            "maxCount": 1,
            "position": 3,
            "label": "参考视频",
        }
    )
    draft["prompt"] += " {{slot:clip}}"
    _save(client, headers, draft)
    published = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert published.status_code == 200, published.text
    return draft


def test_编译_用户视频槽位超30秒被拒(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _user_video_draft(client, headers, video, first, second)
    long31 = _upload_video(client, headers, 31.0)
    long21 = _upload_video(client, headers, 21.55)

    rejected = client.post(
        f"{API}/{draft['key']}/compile",
        json={"slotValues": {"hero": [first], "clip": [long31]}},
        headers=headers,
    )
    assert rejected.status_code == 400, rejected.text
    message = rejected.json()["message"]
    assert "槽位「参考视频」" in message
    assert "时长超过 30 秒" in message

    accepted = client.post(
        f"{API}/{draft['key']}/compile",
        json={"slotValues": {"hero": [first], "clip": [long21]}},
        headers=headers,
    )
    assert accepted.status_code == 200, accepted.text
    assert long21 in accepted.json()["data"]["referenceLibraryIds"]


def test_编译_用户视频槽位合计超30秒被拒(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _user_video_draft(client, headers, video, first, second)
    long29 = _upload_video(client, headers, 29.0)

    rejected = client.post(
        f"{API}/{draft['key']}/compile",
        json={"slotValues": {"hero": [first], "clip": [long29]}},
        headers=headers,
    )
    assert rejected.status_code == 400, rejected.text
    message = rejected.json()["message"]
    assert "槽位「参考视频」" in message
    assert "总时长不能超过 30 秒（本次合计 31 秒）" in message


# --------------------------------------------------------------------------- #
# 模板库日期：首次公开发布时间 / 排序 / 日期筛选
# --------------------------------------------------------------------------- #
def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _set_spec_fields(key: str, **fields: Any) -> None:
    """直接改 head 行的时间字段，造确定性的排序/筛选现场。"""
    import asyncio

    from sqlalchemy import select

    from db.session import get_session_factory
    from modules.template_pack.models import TemplateSpec as SpecRow

    async def run() -> None:
        async with get_session_factory()() as session:
            row = await session.scalar(select(SpecRow).where(SpecRow.spec_key == key))
            assert row is not None, key
            for name, value in fields.items():
                setattr(row, name, value)
            await session.commit()

    asyncio.run(run())


def _publish_new_spec(
    client: TestClient,
    headers: dict[str, str],
    video: str,
    first: str,
    second: str,
    token: str,
) -> str:
    draft = _draft(video, first, second, name=f"dates-{token}")
    _save(client, headers, draft)
    response = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert response.status_code == 200, response.text
    return str(draft["key"])


def _publish_new_testing_only_spec(
    client: TestClient,
    headers: dict[str, str],
    video: str,
    first: str,
    second: str,
    token: str,
) -> str:
    draft = _draft(video, first, second, name=f"dates-{token}")
    _save(client, headers, draft)
    response = client.post(f"{API}/{draft['key']}/publish-test", headers=headers)
    assert response.status_code == 200, response.text
    return str(draft["key"])


def test_first_published_at_is_set_once_on_first_public_publish(
    client: TestClient,
) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    saved = _save(client, headers, draft)
    assert saved["firstPublishedAt"] is None

    first_publish = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert first_publish.status_code == 200, first_publish.text
    first_spec = first_publish.json()["data"]["spec"]
    first_value = first_spec["firstPublishedAt"]
    assert first_value and first_value.endswith("Z")
    assert first_spec["publishedAt"].endswith("Z")

    # 把首次公开时间固定成一个旧值，确认重新发版不会覆盖它，
    # 而 publishedAt（当前版本发布时间）确实被新版本刷新。
    fixed_old = _utc("2026-01-02T03:04:05Z")
    _set_spec_fields(draft["key"], first_published_at=fixed_old, published_at=fixed_old)

    changed = dict(draft, prompt=f"{draft['prompt']}\n第二版")
    _save(client, headers, changed)
    second_publish = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert second_publish.status_code == 200, second_publish.text
    payload = second_publish.json()["data"]
    assert payload["version"] == 2
    second_spec = payload["spec"]
    assert second_spec["firstPublishedAt"] == "2026-01-02T03:04:05Z"
    assert second_spec["publishedAt"] != "2026-01-02T03:04:05Z"
    assert second_spec["publishedAt"].endswith("Z")

    detail = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]
    assert detail["firstPublishedAt"] == "2026-01-02T03:04:05Z"


def test_first_published_at_survives_withdraw_disable_restore(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)

    published = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert published.status_code == 200, published.text
    first_value = published.json()["data"]["spec"]["firstPublishedAt"]
    assert first_value and first_value.endswith("Z")

    withdrawn = client.post(f"{API}/{draft['key']}/withdraw", headers=headers)
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["data"]["firstPublishedAt"] == first_value

    disabled = client.post(f"{API}/{draft['key']}/disable", headers=headers)
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["data"]["firstPublishedAt"] == first_value

    deleted = client.delete(f"{API}/{draft['key']}", headers=headers)
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"]["firstPublishedAt"] == first_value

    restored = client.post(f"{API}/{draft['key']}/restore", headers=headers)
    assert restored.status_code == 200, restored.text
    assert restored.json()["data"]["firstPublishedAt"] == first_value

    # 同草稿重新发布：走幂等状态恢复分支
    revived = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert revived.status_code == 200, revived.text
    assert revived.json()["data"]["spec"]["status"] == "published"
    assert revived.json()["data"]["spec"]["firstPublishedAt"] == first_value

    # 改草稿再发布：走新增版本分支
    changed = dict(draft, prompt=f"{draft['prompt']}\n停用后改过的句子。")
    _save(client, headers, changed)
    republished = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert republished.status_code == 200, republished.text
    assert republished.json()["data"]["version"] == 2
    assert republished.json()["data"]["spec"]["firstPublishedAt"] == first_value


def test_publish_test_does_not_set_first_published_at(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)

    tested = client.post(f"{API}/{draft['key']}/publish-test", headers=headers)
    assert tested.status_code == 200, tested.text
    spec = tested.json()["data"]["spec"]
    assert spec["status"] == "testing"
    assert spec["firstPublishedAt"] is None
    assert spec["publishedAt"] is None

    detail = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]
    assert detail["firstPublishedAt"] is None
    assert detail["publishedAt"] is None

    public = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert public.status_code == 200, public.text
    public_spec = public.json()["data"]["spec"]
    assert public_spec["status"] == "published"
    assert public_spec["firstPublishedAt"] is not None
    assert public_spec["firstPublishedAt"].endswith("Z")
    assert public_spec["publishedAt"] is not None


def test_failed_public_publish_does_not_write_first_published_at(
    client: TestClient,
) -> None:
    headers = _headers(client)
    _, first, second = _media(client, headers)
    private_video = upload(
        client,
        f"private-{suffix()}.mp4",
        "source",
        video_bytes(2, audio=True),
        headers=headers,
    )
    draft = _draft(str(private_video["id"]), first, second)
    _save(client, headers, draft)

    failed = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert failed.status_code == 400, failed.text

    detail = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]
    assert detail["firstPublishedAt"] is None
    assert detail["publishedAt"] is None

    set_visibility(str(private_video["id"]), "team")
    ok = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert ok.status_code == 200, ok.text
    spec = ok.json()["data"]["spec"]
    assert spec["firstPublishedAt"] is not None
    assert spec["firstPublishedAt"].endswith("Z")
    assert spec["publishedAt"] is not None


def test_saving_draft_and_tags_do_not_set_first_published_at(
    client: TestClient,
) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    saved = _save(client, headers, draft)
    assert saved["firstPublishedAt"] is None

    tag = client.post(f"{API}/tags", json={"name": f"dates-{suffix()}"}, headers=headers)
    assert tag.status_code == 201, tag.text
    tag_id = tag.json()["data"]["id"]
    tagged = client.patch(
        f"{API}/{draft['key']}/tags", json={"tagIds": [tag_id]}, headers=headers
    )
    assert tagged.status_code == 200, tagged.text
    assert tagged.json()["data"]["firstPublishedAt"] is None

    detail = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]
    assert detail["firstPublishedAt"] is None


def test_published_list_sort_default_is_updated_desc(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    token = suffix()
    keys = [
        _publish_new_spec(client, headers, video, first, second, token) for _ in range(3)
    ]
    _set_spec_fields(keys[0], updated_at=_utc("2031-01-01T00:00:00Z"))
    _set_spec_fields(keys[1], updated_at=_utc("2031-01-02T00:00:00Z"))
    _set_spec_fields(keys[2], updated_at=_utc("2031-01-03T00:00:00Z"))

    response = client.get(
        f"{API}/published",
        params={"keyword": token, "pageSize": 100},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] == 3
    assert [item["key"] for item in data["items"]] == [keys[2], keys[1], keys[0]]


def test_published_list_sort_updated_asc(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    token = suffix()
    keys = [
        _publish_new_spec(client, headers, video, first, second, token) for _ in range(3)
    ]
    _set_spec_fields(keys[0], updated_at=_utc("2031-01-01T00:00:00Z"))
    _set_spec_fields(keys[1], updated_at=_utc("2031-01-02T00:00:00Z"))
    _set_spec_fields(keys[2], updated_at=_utc("2031-01-03T00:00:00Z"))

    response = client.get(
        f"{API}/published",
        params={"keyword": token, "pageSize": 100, "sort": "updatedAt"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] == 3
    assert [item["key"] for item in data["items"]] == [keys[0], keys[1], keys[2]]


def test_published_list_sort_first_published_nulls_last(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    token = suffix()
    key_a = _publish_new_spec(client, headers, video, first, second, token)
    key_b = _publish_new_spec(client, headers, video, first, second, token)
    key_d = _publish_new_spec(client, headers, video, first, second, token)
    key_e = _publish_new_spec(client, headers, video, first, second, token)
    key_c = _publish_new_testing_only_spec(client, headers, video, first, second, token)

    _set_spec_fields(key_a, first_published_at=_utc("2031-01-01T00:00:00Z"))
    _set_spec_fields(key_b, first_published_at=_utc("2031-01-02T00:00:00Z"))
    # 曾公开发布后撤回：firstPublishedAt 仍非空（时间 T3）
    _set_spec_fields(key_d, first_published_at=_utc("2031-01-03T00:00:00Z"))
    withdraw_d = client.post(f"{API}/{key_d}/withdraw", headers=headers)
    assert withdraw_d.status_code == 200, withdraw_d.text
    # 另一条撤回模板：时间 T0，用来区分升序与倒序
    _set_spec_fields(key_e, first_published_at=_utc("2030-12-31T00:00:00Z"))
    withdraw_e = client.post(f"{API}/{key_e}/withdraw", headers=headers)
    assert withdraw_e.status_code == 200, withdraw_e.text

    published_desc = client.get(
        f"{API}/published",
        params={
            "keyword": token,
            "pageSize": 100,
            "status": "published",
            "sort": "-firstPublishedAt",
        },
        headers=headers,
    )
    assert published_desc.status_code == 200, published_desc.text
    assert [item["key"] for item in published_desc.json()["data"]["items"]] == [
        key_b,
        key_a,
    ]

    published_asc = client.get(
        f"{API}/published",
        params={
            "keyword": token,
            "pageSize": 100,
            "status": "published",
            "sort": "firstPublishedAt",
        },
        headers=headers,
    )
    assert published_asc.status_code == 200, published_asc.text
    assert [item["key"] for item in published_asc.json()["data"]["items"]] == [
        key_a,
        key_b,
    ]

    testing_desc = client.get(
        f"{API}/published",
        params={
            "keyword": token,
            "pageSize": 100,
            "status": "testing",
            "sort": "-firstPublishedAt",
        },
        headers=headers,
    )
    assert testing_desc.status_code == 200, testing_desc.text
    assert [item["key"] for item in testing_desc.json()["data"]["items"]] == [
        key_d,
        key_e,
        key_c,
    ]

    testing_asc = client.get(
        f"{API}/published",
        params={
            "keyword": token,
            "pageSize": 100,
            "status": "testing",
            "sort": "firstPublishedAt",
        },
        headers=headers,
    )
    assert testing_asc.status_code == 200, testing_asc.text
    assert [item["key"] for item in testing_asc.json()["data"]["items"]] == [
        key_e,
        key_d,
        key_c,
    ]


def test_published_list_filters_updated_range_half_open(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    token = suffix()
    key_t1 = _publish_new_spec(client, headers, video, first, second, token)
    key_t2 = _publish_new_spec(client, headers, video, first, second, token)
    key_t3 = _publish_new_spec(client, headers, video, first, second, token)
    _set_spec_fields(key_t1, updated_at=_utc("2031-02-01T00:00:00Z"))
    _set_spec_fields(key_t2, updated_at=_utc("2031-02-02T00:00:00Z"))
    _set_spec_fields(key_t3, updated_at=_utc("2031-02-03T00:00:00Z"))

    ranged = client.get(
        f"{API}/published",
        params={
            "keyword": token,
            "pageSize": 100,
            "dateFrom": "2031-02-02T00:00:00Z",
            "dateTo": "2031-02-03T00:00:00Z",
        },
        headers=headers,
    )
    assert ranged.status_code == 200, ranged.text
    data = ranged.json()["data"]
    assert data["total"] == 1
    assert [item["key"] for item in data["items"]] == [key_t2]

    explicit = client.get(
        f"{API}/published",
        params={
            "keyword": token,
            "pageSize": 100,
            "dateField": "updatedAt",
            "dateFrom": "2031-02-02T00:00:00Z",
            "dateTo": "2031-02-03T00:00:00Z",
        },
        headers=headers,
    )
    assert explicit.status_code == 200, explicit.text
    assert [item["key"] for item in explicit.json()["data"]["items"]] == [key_t2]

    from_only = client.get(
        f"{API}/published",
        params={
            "keyword": token,
            "pageSize": 100,
            "dateFrom": "2031-02-02T00:00:00Z",
        },
        headers=headers,
    )
    assert from_only.status_code == 200, from_only.text
    assert from_only.json()["data"]["total"] == 2
    assert [item["key"] for item in from_only.json()["data"]["items"]] == [
        key_t3,
        key_t2,
    ]

    to_only = client.get(
        f"{API}/published",
        params={
            "keyword": token,
            "pageSize": 100,
            "dateTo": "2031-02-03T00:00:00Z",
        },
        headers=headers,
    )
    assert to_only.status_code == 200, to_only.text
    assert to_only.json()["data"]["total"] == 2
    assert [item["key"] for item in to_only.json()["data"]["items"]] == [
        key_t2,
        key_t1,
    ]

    for date_from, date_to in (
        ("2031-02-02T00:00:00Z", "2031-02-02T00:00:00Z"),
        ("2031-02-03T00:00:00Z", "2031-02-02T00:00:00Z"),
    ):
        invalid = client.get(
            f"{API}/published",
            params={"keyword": token, "dateFrom": date_from, "dateTo": date_to},
            headers=headers,
        )
        assert invalid.status_code == 400, invalid.text
        assert "开始时间必须早于结束时间" in invalid.json()["message"]


def test_published_list_filters_first_published_excludes_null(
    client: TestClient,
) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    token = suffix()
    key_a = _publish_new_spec(client, headers, video, first, second, token)
    key_b = _publish_new_spec(client, headers, video, first, second, token)
    key_d = _publish_new_spec(client, headers, video, first, second, token)
    key_c = _publish_new_testing_only_spec(client, headers, video, first, second, token)

    _set_spec_fields(key_a, first_published_at=_utc("2031-03-01T00:00:00Z"))
    _set_spec_fields(key_b, first_published_at=_utc("2031-03-03T00:00:00Z"))
    _set_spec_fields(key_d, first_published_at=_utc("2031-03-02T00:00:00Z"))
    withdraw_d = client.post(f"{API}/{key_d}/withdraw", headers=headers)
    assert withdraw_d.status_code == 200, withdraw_d.text

    # 测试中列表不筛日期时 C（NULL）确实存在
    testing_all = client.get(
        f"{API}/published",
        params={"keyword": token, "pageSize": 100, "status": "testing"},
        headers=headers,
    )
    assert testing_all.status_code == 200, testing_all.text
    assert {item["key"] for item in testing_all.json()["data"]["items"]} == {
        key_d,
        key_c,
    }

    testing_ranged = client.get(
        f"{API}/published",
        params={
            "keyword": token,
            "pageSize": 100,
            "status": "testing",
            "dateField": "firstPublishedAt",
            "dateFrom": "2031-03-02T00:00:00Z",
            "dateTo": "2031-03-04T00:00:00Z",
        },
        headers=headers,
    )
    assert testing_ranged.status_code == 200, testing_ranged.text
    data = testing_ranged.json()["data"]
    assert data["total"] == 1
    assert [item["key"] for item in data["items"]] == [key_d]

    published_ranged = client.get(
        f"{API}/published",
        params={
            "keyword": token,
            "pageSize": 100,
            "status": "published",
            "sort": "-firstPublishedAt",
            "dateField": "firstPublishedAt",
            "dateFrom": "2031-03-01T00:00:00Z",
            "dateTo": "2031-03-04T00:00:00Z",
        },
        headers=headers,
    )
    assert published_ranged.status_code == 200, published_ranged.text
    data = published_ranged.json()["data"]
    assert data["total"] == 2
    assert [item["key"] for item in data["items"]] == [key_b, key_a]

    # 半开区间：from 含、to 不含
    boundary = client.get(
        f"{API}/published",
        params={
            "keyword": token,
            "pageSize": 100,
            "status": "published",
            "dateField": "firstPublishedAt",
            "dateFrom": "2031-03-01T00:00:00Z",
            "dateTo": "2031-03-03T00:00:00Z",
        },
        headers=headers,
    )
    assert boundary.status_code == 200, boundary.text
    data = boundary.json()["data"]
    assert data["total"] == 1
    assert [item["key"] for item in data["items"]] == [key_a]


def test_published_list_filter_sort_combine_with_tag_and_pagination(
    client: TestClient,
) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    token = suffix()
    tag = client.post(f"{API}/tags", json={"name": f"dates-{token}"}, headers=headers)
    assert tag.status_code == 201, tag.text
    tag_id = tag.json()["data"]["id"]

    keys = [
        _publish_new_spec(client, headers, video, first, second, token) for _ in range(3)
    ]
    for index, key in enumerate(keys):
        tagged = client.patch(
            f"{API}/{key}/tags", json={"tagIds": [tag_id]}, headers=headers
        )
        assert tagged.status_code == 200, tagged.text
        _set_spec_fields(
            key,
            first_published_at=_utc(f"2031-04-0{index + 1}T00:00:00Z"),
            updated_at=_utc(f"2031-05-0{3 - index}T00:00:00Z"),
        )

    base = [
        ("keyword", token),
        ("tagIds", tag_id),
        ("sort", "-firstPublishedAt"),
        ("dateField", "firstPublishedAt"),
        ("dateFrom", "2031-04-01T00:00:00Z"),
        ("dateTo", "2031-04-04T00:00:00Z"),
    ]
    first_page = client.get(
        f"{API}/published",
        params=[*base, ("pageSize", "2"), ("page", "1")],
        headers=headers,
    )
    assert first_page.status_code == 200, first_page.text
    data = first_page.json()["data"]
    assert data["total"] == 3
    assert [item["key"] for item in data["items"]] == [keys[2], keys[1]]

    second_page = client.get(
        f"{API}/published",
        params=[*base, ("pageSize", "1"), ("page", "2")],
        headers=headers,
    )
    assert second_page.status_code == 200, second_page.text
    data = second_page.json()["data"]
    assert data["total"] == 3
    assert [item["key"] for item in data["items"]] == [keys[1]]


def test_published_list_invalid_sort_or_date_field_is_422(client: TestClient) -> None:
    headers = _headers(client)
    for params in (
        {"sort": "bogus"},
        {"dateField": "bogus"},
        {"dateFrom": "not-a-date"},
        {"dateTo": "not-a-date"},
    ):
        response = client.get(f"{API}/published", params=params, headers=headers)
        assert response.status_code == 422, (params, response.status_code, response.text)


# --------------------------------------------------------------------------- #
# 帧插槽（截帧换元素）
# --------------------------------------------------------------------------- #
IMAGE_MODEL = "agnes-image-2.5-flash"


def _frame_draft(
    video: str,
    first: str,
    second: str,
    *,
    frame_image_model: str = IMAGE_MODEL,
    time_sec: float = 1.0,
    **over: Any,
) -> dict[str, Any]:
    draft = _draft(video, first, second, **over)
    draft["prompt"] = f"{draft['prompt']}\n{{{{slot:frame_1}}}}"
    draft["frameCandidateCount"] = 4
    draft["frameImageModel"] = frame_image_model
    draft["slots"].append(
        {
            "key": "frame_1",
            "type": "image",
            "binding": "user",
            "refMode": "mixed",
            "minCount": 1,
            "maxCount": 1,
            "position": 3,
            "label": "帧替换",
            "frame": {
                "videoSlotKey": "source",
                "timeSec": time_sec,
                "targetSlotKeys": ["hero"],
                "prompt": "把背景换成海边",
            },
        }
    )
    return draft


def _frame_slot(payload: dict[str, Any]) -> dict[str, Any]:
    return next(slot for slot in payload["slots"] if slot["key"] == "frame_1")


def test_frame_template_saves_publishes_and_reads_full_fields(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _frame_draft(video, first, second, name="帧模板")

    saved = _save(client, headers, draft)
    assert saved["frameCandidateCount"] == 4
    assert saved["frameImageModel"] == IMAGE_MODEL
    saved_draft = saved["draft"]
    assert saved_draft["frameCandidateCount"] == 4
    assert saved_draft["frameImageModel"] == IMAGE_MODEL
    saved_frame = _frame_slot(saved_draft)
    assert saved_frame["frame"] == {
        "videoSlotKey": "source",
        "timeSec": 1.0,
        "targetSlotKeys": ["hero"],
        "prompt": "把背景换成海边",
    }
    # 老槽位没有 frame 键 → None
    assert next(slot for slot in saved_draft["slots"] if slot["key"] == "hero")["frame"] is None

    published = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert published.status_code == 200, published.text
    spec = published.json()["data"]["spec"]
    latest = spec["latest"]
    assert latest["frameCandidateCount"] == 4
    assert latest["frameImageModel"] == IMAGE_MODEL
    latest_frame = _frame_slot(latest)
    assert latest_frame["frame"]["videoSlotKey"] == "source"
    assert latest_frame["frame"]["timeSec"] == 1.0
    assert latest_frame["frame"]["targetSlotKeys"] == ["hero"]
    assert latest_frame["frame"]["prompt"] == "把背景换成海边"
    assert spec["frameCandidateCount"] == 4
    assert spec["frameImageModel"] == IMAGE_MODEL

    detail = client.get(f"{API}/{draft['key']}", headers=headers).json()["data"]
    assert detail["draft"]["frameCandidateCount"] == 4
    assert detail["draft"]["frameImageModel"] == IMAGE_MODEL
    assert _frame_slot(detail["draft"])["frame"]["targetSlotKeys"] == ["hero"]
    assert detail["latest"]["frameCandidateCount"] == 4
    assert detail["latest"]["frameImageModel"] == IMAGE_MODEL
    assert _frame_slot(detail["latest"])["frame"]["timeSec"] == 1.0


def test_legacy_single_target_slot_key_is_normalized(client: TestClient) -> None:
    """老草稿的 targetSlotKey 单槽写法仍可保存，读回统一成 targetSlotKeys 列表。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _frame_draft(video, first, second)
    frame = _frame_slot(draft)["frame"]
    frame["targetSlotKey"] = frame.pop("targetSlotKeys")[0]
    saved = _save(client, headers, draft)
    assert _frame_slot(saved["draft"])["frame"]["targetSlotKeys"] == ["hero"]


def test_frame_target_slot_keys_reject_duplicates(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _frame_draft(video, first, second)
    _frame_slot(draft)["frame"]["targetSlotKeys"] = ["hero", "hero"]
    response = client.post(API, json=draft, headers=headers)
    assert response.status_code == 422, response.text


def test_legacy_template_frame_fields_default_when_missing(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    saved = _save(client, headers, draft)
    assert saved["draft"]["frameCandidateCount"] == 1
    assert saved["draft"]["frameImageModel"] == ""
    assert next(slot for slot in saved["draft"]["slots"] if slot["key"] == "hero")["frame"] is None

    published = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert published.status_code == 200, published.text
    latest = published.json()["data"]["spec"]["latest"]
    assert latest["frameCandidateCount"] == 1
    assert latest["frameImageModel"] == ""
    assert next(slot for slot in latest["slots"] if slot["key"] == "hero")["frame"] is None


def test_frame_template_rejects_bad_frame_image_model(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    for bad_model in ("", "no-such-frame-model"):
        draft = _frame_draft(video, first, second, frame_image_model=bad_model)
        response = client.post(f"{API}/validate", json=draft, headers=headers)
        assert response.status_code == 400, response.text
        assert "帧生图模型未选择或不可用" in response.json()["message"]


def test_frame_template_rejects_frame_time_beyond_video_duration(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _frame_draft(video, first, second, time_sec=9.0)
    response = client.post(f"{API}/validate", json=draft, headers=headers)
    assert response.status_code == 400, response.text
    assert "超出参考视频时长" in response.json()["message"]


def test_frame_template_rejects_optional_target_slot(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _frame_draft(video, first, second)
    draft["slots"][1]["minCount"] = 0
    response = client.post(f"{API}/validate", json=draft, headers=headers)
    assert response.status_code == 400, response.text
    assert "被帧插槽引用，必须设为必填" in response.json()["message"]


def test_frame_template_random_compile_is_rejected(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _frame_draft(video, first, second)
    _save(client, headers, draft)
    published = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert published.status_code == 200, published.text

    response = client.post(
        f"{API}/{draft['key']}/compile",
        json={"useRandomPrompt": True},
        headers=headers,
    )
    assert response.status_code == 400, response.text
    assert "含帧插槽的模板不支持随机档" in response.json()["message"]


# --------------------------------------------------------------------------- #
# 模板封装（本人列表）：名称 / 状态 / 排序 / 日期范围（与模板库同一套参数）
# --------------------------------------------------------------------------- #
def test_mine_list_filters_by_keyword_and_status(client: TestClient) -> None:
    """模板封装页的按名称 / 状态筛选：服务端过滤，total 与 items 同口径。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    token = suffix()
    draft = _draft(video, first, second, name=f"封装筛选-{token}-草稿")
    _save(client, headers, draft)
    published = _draft(video, first, second, name=f"封装筛选-{token}-已发")
    _save(client, headers, published)
    assert client.post(f"{API}/{published['key']}/publish", headers=headers).status_code == 200

    by_name = client.get(
        f"{API}", params={"keyword": f"封装筛选-{token}-草稿", "pageSize": 100}, headers=headers
    )
    assert by_name.status_code == 200, by_name.text
    data = by_name.json()["data"]
    assert [item["key"] for item in data["items"]] == [draft["key"]]
    assert data["total"] == 1

    drafts = client.get(
        f"{API}", params={"keyword": token, "status": "draft", "pageSize": 100}, headers=headers
    ).json()["data"]
    assert [item["key"] for item in drafts["items"]] == [draft["key"]]
    assert drafts["total"] == 1

    pubs = client.get(
        f"{API}", params={"keyword": token, "status": "published", "pageSize": 100}, headers=headers
    ).json()["data"]
    assert [item["key"] for item in pubs["items"]] == [published["key"]]


def test_mine_list_sorts_and_filters_by_date_range(client: TestClient) -> None:
    """模板封装页的排序 / 时间范围：默认按更新时间倒序，日期是半开区间。"""
    headers = _headers(client)
    video, first, second = _media(client, headers)
    token = suffix()
    drafts = [_draft(video, first, second, name=f"封装排序-{token}-{i}") for i in range(3)]
    for item in drafts:
        _save(client, headers, item)
    keys = [item["key"] for item in drafts]
    _set_spec_fields(keys[0], updated_at=_utc("2031-01-01T00:00:00Z"))
    _set_spec_fields(keys[1], updated_at=_utc("2031-01-02T00:00:00Z"))
    _set_spec_fields(keys[2], updated_at=_utc("2031-01-03T00:00:00Z"))

    desc = client.get(
        f"{API}", params={"keyword": token, "pageSize": 100}, headers=headers
    ).json()["data"]
    assert [item["key"] for item in desc["items"]] == [keys[2], keys[1], keys[0]]

    asc = client.get(
        f"{API}", params={"keyword": token, "pageSize": 100, "sort": "updatedAt"}, headers=headers
    ).json()["data"]
    assert [item["key"] for item in asc["items"]] == [keys[0], keys[1], keys[2]]

    window = client.get(
        f"{API}",
        params={
            "keyword": token,
            "pageSize": 100,
            "dateField": "updatedAt",
            "dateFrom": "2031-01-02T00:00:00Z",
            "dateTo": "2031-01-03T00:00:00Z",
        },
        headers=headers,
    ).json()["data"]
    assert [item["key"] for item in window["items"]] == [keys[1]]
    assert window["total"] == 1

    # 草稿没有首次发布时间：按 firstPublishedAt 筛选时被排除（与模板库同一口径）
    none = client.get(
        f"{API}",
        params={
            "keyword": token,
            "pageSize": 100,
            "dateField": "firstPublishedAt",
            "dateFrom": "2020-01-01T00:00:00Z",
        },
        headers=headers,
    ).json()["data"]
    assert none["total"] == 0
