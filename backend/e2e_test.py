"""端到端验证脚本（不依赖外部服务，全部走 FastAPI TestClient + 临时 SQLite）。

场景：
  gov      治理规则：同名键冲突、占位符缺失/重复、源分支变化重审、译审同人阻断、
           生成时原文又改的阻断、软删除保引用、渲染规则、HTML 不执行、跨语言独立
  cross    跨语境预填：38 建议、促销 10 个 Save 退回改译、其余逐键审核后发布
  context  语境限定预填：仅文件页 18 建议、促销 20 键新录（10 个 Reset 复用译文）

每个场景使用独立临时库；用法：python e2e_test.py [gov|cross|context|all]
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import uuid

SCENARIOS = ("gov", "cross", "context", "layout")


# ---------- 基础工具 ----------

class Fail(AssertionError):
    pass


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise Fail(msg)


def expect_error(client, method: str, url: str, status: int, contains: str, **kw):
    resp = getattr(client, method)(url, **kw)
    check(resp.status_code == status, f"{method} {url} 应返回 {status}，实际 {resp.status_code}: {resp.text}")
    check(contains in resp.text, f"{method} {url} 错误信息应包含 {contains!r}，实际 {resp.text}")
    return resp


def login(client, username: str, password: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    check(r.status_code == 200, f"登录 {username} 失败: {r.text}")
    return {"X-Username": username}


def key_map(client, h) -> dict[str, dict]:
    rows = client.get("/api/keys", headers=h).json()
    return {r["key"]: r for r in rows}


def tr_map(client, h, language: str) -> dict[str, dict]:
    rows = client.get("/api/translations", params={"language": language}, headers=h).json()
    return {r["key"]: r for r in rows}


def save_draft(client, h, tid: int, template) -> dict:
    r = client.put(f"/api/translations/{tid}/draft", headers=h, json={"target_template": template})
    check(r.status_code == 200, f"保存草稿失败 tid={tid}: {r.text}")
    return r.json()


def submit_tr(client, h, tid: int) -> None:
    r = client.post(f"/api/translations/{tid}/submit", headers=h)
    check(r.status_code == 200, f"提交失败 tid={tid}: {r.text}")


def review_tr(client, h, tid: int, approve: bool, comment: str = "") -> dict:
    r = client.post(
        f"/api/translations/{tid}/review", params={"approve": str(approve).lower()},
        headers=h, json={"comment": comment},
    )
    check(r.status_code == 200, f"审核(approve={approve})失败 tid={tid}: {r.text}")
    return r.json()


def render(client, h, template, variables=None):
    return client.post("/api/templates/render", headers=h,
                       json={"template": template, "variables": variables or {}})


# ---------- 布局适配核查辅助 ----------

def pos_map(client, h):
    return {(p["key"], p["location_code"]): p for p in
            client.get("/api/layout/positions", headers=h).json()}


def satisfy_layout_gate(client, h, language, variables=None):
    """对全部设计位置上报一次合规测量，使该语言门禁放行（用于与布局无关的旧场景）。"""
    params = {"language": language}
    if variables:
        params["variables"] = json.dumps(variables)
    preview = client.get("/api/layout/preview", params=params, headers=h).json()
    checks = []
    for it in preview["items"]:
        text = it["target_text"] if it["target_text"] is not None else (it["source_text"] or "")
        c = it["constraint"]
        width = c["container_width"]
        text_width = len(text) * 8
        if text_width <= width:
            presentation, line_count, clipped = "full", 1, False
        elif c["max_lines"] >= 2:
            presentation, line_count, clipped = "wrap", min(c["max_lines"], 2), False
        else:
            presentation, line_count, clipped = "full", 1, False
            text_width = width  # 常显单行位：视为设计宽度内放下
        checks.append({
            "position_id": it["position_id"],
            "language": language,
            "variables": it["variables"],
            "plural_branch": "other" if isinstance(it["target_template"], dict) else None,
            "rendered_text": text,
            "font_mode": "mono8",
            "viewport_width": 640,
            "container_width_px": width,
            "text_width_px": min(text_width, width * line_count),
            "line_count": line_count,
            "item_height_px": 64 if line_count == 2 else 32,
            "presentation": presentation,
            "clipped": clipped,
            "full_text_focusable": True,
            "list_item_count": c["list_item_count"],
            "visible_item_count": 10 if line_count == 2 else 20,
            "tooltip_within_viewport": True,
            "findings": [],
        })
    r = client.post("/api/layout/checks", headers=h, json={"checks": checks})
    check(r.status_code == 200, f"布局核查批量上报失败: {r.text}")
    gate = client.get(f"/api/layout/gate/{language}", headers=h).json()
    check(gate["releasable"] is True, f"门禁应放行，实际阻塞 {gate['blocking_positions']}")
    return gate


def mono8_report(position_id, language, text, width, line_count, item_height,
                 presentation, clipped, *, variables=None, plural_branch=None,
                 viewport=640, full_focusable=True, list_items=20, visible_items=None,
                 tooltip_width=None, tooltip_within=None, findings=None,
                 text_width=None):
    """按 8px 等宽示意常数构造一次真实测量上报（数值与前端 mono8 协议一致）。"""
    if text_width is None:
        text_width = len(text) * 8
    return {
        "position_id": position_id,
        "language": language,
        "variables": variables or {},
        "plural_branch": plural_branch,
        "rendered_text": text,
        "font_mode": "mono8",
        "viewport_width": viewport,
        "container_width_px": width,
        "text_width_px": text_width,
        "line_count": line_count,
        "item_height_px": item_height,
        "presentation": presentation,
        "clipped": clipped,
        "full_text_focusable": full_focusable,
        "list_item_count": list_items,
        "visible_item_count": visible_items if visible_items is not None
        else (640 // item_height),
        "tooltip_width_px": tooltip_width,
        "tooltip_within_viewport": tooltip_within,
        "findings": findings or [],
    }


# ---------- 场景一：治理规则 ----------

def scenario_gov() -> dict:
    from fastapi.testclient import TestClient
    from app.main import app, SESSIONS
    from app.seed import seed

    seed()
    SESSIONS.clear()
    c = TestClient(app)
    h_pm = login(c, "pm", "pm123")
    h_tr = login(c, "trans", "trans123")
    h_rev = login(c, "rev", "rev123")
    h_dual = login(c, "dual", "dual123")
    counts = {"blocked": 0, "rejected": 0, "approved": 0, "reopened": 0}

    # 1. 认证与权限
    check(c.get("/api/keys").status_code == 401, "未登录应被拦截")
    expect_error(c, "post", "/api/auth/login", 401, "账号或密码错误",
                 json={"username": "pm", "password": "wrong"})
    expect_error(c, "post", "/api/keys", 403, "产品经理", headers=h_tr,
                 json={"key": "x", "page_code": "file", "context_tag": "file-page",
                       "source_template": "X"})
    expect_error(c, "post", "/api/releases", 403, "产品经理", headers=h_tr,
                 json={"language": "zh-CN"})

    # 2. 同名键冲突
    expect_error(c, "post", "/api/keys", 409, "已存在", headers=h_pm,
                 json={"key": "file.save.01", "page_code": "file",
                       "context_tag": "file-page", "source_template": "Save"})
    counts["blocked"] += 1

    # 3. 模板结构错误在录入时阻断
    bad_braces = [
        ("Hello {name", "未闭合"),
        ("Hello }", "未配对"),
        ("Hi {1a}", "非法占位符名"),
        ("Hi {}", "非法占位符名"),
    ]
    for bad, expect in bad_braces:
        expect_error(c, "post", "/api/keys", 422, expect, headers=h_pm,
                     json={"key": f"tmp.{uuid.uuid4().hex[:6]}", "page_code": "file",
                           "context_tag": "file-page", "source_template": bad})
        counts["blocked"] += 1
    expect_error(c, "post", "/api/keys", 422, "countVar/one/other", headers=h_pm,
                 json={"key": "tmp.badplural", "page_code": "file", "context_tag": "file-page",
                       "source_template": {"countVar": "count", "one": "a"}})
    expect_error(c, "post", "/api/keys", 422, "嵌套", headers=h_pm,
                 json={"key": "tmp.nested", "page_code": "file", "context_tag": "file-page",
                       "source_template": {"countVar": "count", "one": "a",
                                           "other": {"x": 1}}})
    counts["blocked"] += 2

    # 4. 译稿占位符：少一个 / 多一个 / 重复一次
    km = key_map(c, h_pm)
    tm = tr_map(c, h_tr, "zh-CN")
    welcome_tid = tm["file.welcome"]["id"]
    expect_error(c, "put", f"/api/translations/{welcome_tid}/draft", 422, "缺少占位符",
                 headers=h_tr, json={"target_template": "欢迎回来"})
    expect_error(c, "put", f"/api/translations/{welcome_tid}/draft", 422, "原文没有的占位符",
                 headers=h_tr, json={"target_template": "欢迎 {name}，{extra}"})
    expect_error(c, "put", f"/api/translations/{welcome_tid}/draft", 422, "出现次数不一致",
                 headers=h_tr, json={"target_template": "{name}{name} 你好"})
    counts["blocked"] += 3
    save_draft(c, h_tr, welcome_tid, "欢迎回来，{name}")

    # 复数：类型不匹配 / 分支占位符不一致 / 合法通过
    item_tid = tm["file.item_count"]["id"]
    expect_error(c, "put", f"/api/translations/{item_tid}/draft", 422, "类型必须与原文一致",
                 headers=h_tr, json={"target_template": "纯字符串译稿"})
    bad_plural = {"countVar": "count", "one": "你有 1 个文件，{name}",
                  "other": "你有文件，{name}"}  # other 缺 {count}
    expect_error(c, "put", f"/api/translations/{item_tid}/draft", 422, "复数分支 other",
                 headers=h_tr, json={"target_template": bad_plural})
    counts["blocked"] += 2
    good_plural = {"countVar": "count", "one": "你有 1 个文件，{name}",
                   "other": "你有 {count} 个文件，{name}"}
    save_draft(c, h_tr, item_tid, good_plural)
    submit_tr(c, h_tr, item_tid)
    review_tr(c, h_rev, item_tid, True, "单复数与占位符核对通过")
    counts["approved"] += 1

    # 5. 译审同人阻断（dual 自己译自己审）
    reset03 = tr_map(c, h_tr, "zh-CN")["file.reset.03"]
    save_draft(c, h_dual, reset03["id"], "重置")
    submit_tr(c, h_dual, reset03["id"])
    expect_error(c, "post", f"/api/translations/{reset03['id']}/review", 409, "职责分离冲突",
                 params={"approve": "true"}, headers=h_dual, json={"comment": ""})
    counts["blocked"] += 1
    review_tr(c, h_rev, reset03["id"], True)
    counts["approved"] += 1
    # 译者不能审核、审核人不能译
    expect_error(c, "post", f"/api/translations/{reset03['id']}/review", 403, "审核人",
                 params={"approve": "true"}, headers=h_tr, json={"comment": ""})

    # 6. 原文改字不换键 + 已审译稿重开
    save01 = km["file.save.01"]
    r = c.patch(f"/api/keys/{save01['id']}", headers=h_pm,
                json={"source_template": "Save file now"})
    check(r.status_code == 200, f"原文改版失败: {r.text}")
    check(r.json()["current_revision"] == 2, "改原文应升版本号且不换键")
    tm2 = tr_map(c, h_tr, "zh-CN")
    save01_tr = tm2["file.save.01"]
    check(save01_tr["status"] == "submitted" and save01_tr["stale"] is True,
          "已审译稿在源文变化后应重开为待审且标记过期")
    counts["reopened"] += 1
    # 过期译稿不能直接批准
    expect_error(c, "post", f"/api/translations/{save01_tr['id']}/review", 409, "原文已变更",
                 params={"approve": "true"}, headers=h_rev, json={"comment": ""})
    counts["blocked"] += 1
    save_draft(c, h_tr, save01_tr["id"], "立即保存文件")
    submit_tr(c, h_tr, save01_tr["id"])
    review_tr(c, h_rev, save01_tr["id"], True, "按 v2 新原文重审通过")
    counts["approved"] += 1

    # 7. 复数源分支变化 → 旧批准失效，发布按回退处理
    item_key = km["file.item_count"]
    r = c.patch(f"/api/keys/{item_key['id']}", headers=h_pm, json={
        "source_template": {"countVar": "count", "one": "You own 1 file, {name}",
                            "other": "You own {count} files, {name}"}})
    check(r.status_code == 200, r.text)
    tm3 = tr_map(c, h_tr, "zh-CN")["file.item_count"]
    check(tm3["stale"] and tm3["status"] == "submitted", "复数源分支变化也应重开审核")
    counts["reopened"] += 1

    # 8. 发布 B1：只收当前版本已批译稿；缺译回退原文并标识
    satisfy_layout_gate(c, h_pm, "zh-CN", {"name": "Ada", "amount": "¥20", "count": 3})
    r = c.post("/api/releases", headers=h_pm, json={"language": "zh-CN"})
    check(r.status_code == 201, r.text)
    b1 = r.json()
    check(b1["total_keys"] == 47, f"应对全部 47 个在用键打包，实际 {b1['total_keys']}")
    b1_reset03 = next(i for i in b1["items"] if i["key"] == "file.reset.03")
    check(not b1_reset03["is_fallback"] and b1_reset03["reviewer"] == "rev",
          "已批译文进包且记录审核人")
    b1_item = next(i for i in b1["items"] if i["key"] == "file.item_count")
    check(b1_item["is_fallback"] and b1_item["target_template"]["one"] == "You own 1 file, {name}",
          "源文变更后旧批准不得进包，须回退当前新原文")
    pkg1 = c.get(f"/api/releases/{b1['id']}/package", headers=h_pm).json()
    check("file.item_count" in pkg1["fallback_keys"], "语言包须显式列出回退键")

    # 9. 生成后原文又改：B1 快照不变，B2 不混入新旧原文
    reset02 = tr_map(c, h_tr, "zh-CN")["file.reset.02"]
    save_draft(c, h_dual, reset02["id"], "重置")
    submit_tr(c, h_dual, reset02["id"])
    review_tr(c, h_rev, reset02["id"], True)
    counts["approved"] += 1
    key_reset02 = key_map(c, h_pm)["file.reset.02"]
    c.patch(f"/api/keys/{key_reset02['id']}", headers=h_pm,
            json={"source_template": "Reset now"})
    b2 = c.post("/api/releases", headers=h_pm, json={"language": "zh-CN"}).json()
    b1_again = c.get(f"/api/releases/{b1['id']}", headers=h_pm).json()
    old_item = next(i for i in b1_again["items"] if i["key"] == "file.reset.02")
    new_item = next(i for i in b2["items"] if i["key"] == "file.reset.02")
    check(old_item["target_template"] == "Reset" and old_item["source_revision"] == 1
          and old_item["is_fallback"] is True,
          "旧批次快照冻结：B1 仍保留生成时的 v1 原文与回退标识，不受后续翻译/改版影响")
    check(new_item["is_fallback"] and new_item["target_template"] == "Reset now"
          and new_item["source_revision"] == 2, "新批次只含新原文，缺译回退并标识")

    # 10. 渲染规则：单复数、缺变量、非法 count、不输出 undefined
    plural = {"countVar": "count", "one": "Only 1 bonus left",
              "other": "Only {count} bonuses left"}
    check(render(c, h_pm, plural, {"count": 1}).json()["text"] == "Only 1 bonus left", "count=1 选 one")
    check(render(c, h_pm, plural, {"count": 0}).json()["text"] == "Only 0 bonuses left", "count=0 选 other")
    check(render(c, h_pm, plural, {"count": 5}).json()["text"] == "Only 5 bonuses left", "count=5 选 other")
    expect_error(c, "post", "/api/templates/render", 422, "非负整数", headers=h_pm,
                 json={"template": plural, "variables": {"count": -1}})
    expect_error(c, "post", "/api/templates/render", 422, "非负整数", headers=h_pm,
                 json={"template": plural, "variables": {"count": "3"}})
    expect_error(c, "post", "/api/templates/render", 422, "缺少示例变量", headers=h_pm,
                 json={"template": "Hi {name}", "variables": {}})
    out = render(c, h_pm, "<b>{x}</b>", {"x": "<script>alert(1)</script>"}).json()
    check(out["text"] == "<b><script>alert(1)</script></b>", "渲染必须是纯文本，不执行 HTML")
    check("&lt;script&gt;" in out["html_escaped"], "应提供转义形式供页面安全展示")

    # 11. 样例页面实际加载批次：缺变量明确报错，不出现 undefined
    sp = c.get("/api/sample-pages/file", params={"batch_id": b2["id"], "variables": "{}"},
               headers=h_pm).json()
    err_keys = {e["key"] for e in sp["errors"]}
    check("file.welcome" in err_keys and "file.item_count" in err_keys,
          "缺示例变量的键应在样例页面明确报错")
    check(all("undefined" not in (i["text"] or "") for i in sp["items"]),
          "任何渲染结果都不能输出 undefined")

    # 12. 软删除保留历史发布引用
    bonus = key_map(c, h_pm)["promo.bonus_count"]
    r = c.delete(f"/api/keys/{bonus['id']}", headers=h_pm)
    check(r.status_code == 200, r.text)
    check("promo.bonus_count" not in key_map(c, h_pm), "软删除后默认列表不可见")
    hidden = c.get("/api/keys", params={"include_deleted": "true"}, headers=h_pm).json()
    check(any(k["key"] == "promo.bonus_count" for k in hidden), "include_deleted 仍可查到")
    old_batch = c.get(f"/api/releases/{b1['id']}", headers=h_pm).json()
    check(any(i["key"] == "promo.bonus_count" for i in old_batch["items"]),
          "历史批次引用必须保留")
    bonus_tid = tm["promo.bonus_count"]["id"]
    expect_error(c, "put", f"/api/translations/{bonus_tid}/draft", 404, "已删除",
                 headers=h_tr, json={"target_template": "x"})

    # 13. 第二语言独立：fr-FR 无已审译稿，整包回退原文
    # 先满足布局门禁：核查针对位置约束，与译稿是否已批准无关
    satisfy_layout_gate(c, h_pm, "fr-FR", {"name": "Ada", "amount": "¥20", "count": 3})
    fr = c.post("/api/releases", headers=h_pm, json={"language": "fr-FR"}).json()
    check(fr["fallback_count"] == fr["total_keys"] and fr["translated_count"] == 0,
          "fr-FR 不应复用 zh-CN 译文，应全部回退")
    fr_pkg = c.get(f"/api/releases/{fr['id']}/package", headers=h_pm).json()
    check(len(fr_pkg["fallback_keys"]) == fr["total_keys"], "法语包回退清单应含全部在用键")

    # 14. 可追溯：键历史含版本与审核流水
    hist = c.get(f"/api/keys/{save01['id']}/history", headers=h_pm).json()
    check(len(hist["revisions"]) == 2, "原文改版应保留两个版本")
    check(any(r["action"] == "approved" and r["source_revision"] == 2
              for r in hist["review_records"]), "审核流水可追到具体原文版本")
    return counts


# ---------- 场景二：跨语境预填 ----------

def scenario_cross() -> dict:
    from fastapi.testclient import TestClient
    from app.main import app, SESSIONS
    from app.seed import seed

    seed()
    SESSIONS.clear()
    c = TestClient(app)
    h_pm = login(c, "pm", "pm123")
    h_tr = login(c, "trans", "trans123")
    h_rev = login(c, "rev", "rev123")
    counts = {"suggestions": 0, "rejected": 0, "rework_new": 0, "approved": 0}

    r = c.post("/api/prefill", headers=h_tr,
               json={"language": "zh-CN", "strategy": "cross_context"})
    check(r.status_code == 200, r.text)
    pre = r.json()
    check(pre["suggested"] == 38, f"跨语境应预填 38 键，实际 {pre['suggested']}")
    check(pre["skipped_already_filled"] == 1,
          "唯一无匹配来源的空键是复数 promo.bonus_count；布局演示 6 键已有已审译文不在目标集合")
    counts["suggestions"] = 38
    targets = {s["target_key"]: s for s in pre["suggestions"]}
    promo_saves = [k for k in targets if k.startswith("promo.save.")]
    check(len(promo_saves) == 10, "促销 10 个 Save 应被跨语境预填")
    check(all(targets[k]["donor_key"] == "file.save.01"
              and targets[k]["target_template"] == "保存" for k in promo_saves),
          "促销 Save 的建议来源是文件页“保存”——这正是需要人工退回的错义风险")
    # 建议永不自动通过：全部是 draft 且 suggested=true
    tm = tr_map(c, h_tr, "zh-CN")
    check(all(tm[k]["status"] == "draft" and tm[k]["suggested"] for k in targets),
          "预填建议只能是待审草稿，永不直接通过")

    # 促销 10 个 Save：先提交，审核人对照促销页面语境全部退回
    for k in promo_saves:
        submit_tr(c, h_tr, tm[k]["id"])
    for k in promo_saves:
        r = c.post(f"/api/translations/{tm[k]['id']}/review",
                   params={"approve": "false"}, headers=h_rev,
                   json={"comment": "促销语境 Save=节省费用，不是保存文件"})
        check(r.status_code == 200, r.text)
        counts["rejected"] += 1
    # 译者改译为“节省”（新录入），再提交批准
    tm = tr_map(c, h_tr, "zh-CN")
    for k in promo_saves:
        save_draft(c, h_tr, tm[k]["id"], "节省")
        counts["rework_new"] += 1
        submit_tr(c, h_tr, tm[k]["id"])
        review_tr(c, h_rev, tm[k]["id"], True, "促销页样例确认=节省")
        counts["approved"] += 1

    # 其余 28 个建议（18 文件页 + 10 促销 Reset）含义正确，逐键提交并审核
    tm = tr_map(c, h_tr, "zh-CN")
    rest = [k for k in targets if not k.startswith("promo.save.")]
    check(len(rest) == 28, f"剩余建议应为 28，实际 {len(rest)}")
    for k in rest:
        check(tm[k]["status"] == "draft", f"{k} 应仍为草稿")
        submit_tr(c, h_tr, tm[k]["id"])
        review_tr(c, h_rev, tm[k]["id"], True, "页面样例确认语境无误")
        counts["approved"] += 1

    # 发布：40 个核心键 + 6 个布局演示键已批（46），仅 bonus_count 缺译回退
    satisfy_layout_gate(c, h_pm, "zh-CN", {"name": "Ada", "amount": "¥20", "count": 3})
    batch = c.post("/api/releases", headers=h_pm, json={"language": "zh-CN"}).json()
    check(batch["translated_count"] == 46 and batch["fallback_count"] == 1,
          f"46 键进包、bonus_count 回退，实际 {batch['translated_count']}/{batch['fallback_count']}")
    promo = c.get("/api/sample-pages/promo", params={"batch_id": batch["id"],
                  "variables": json.dumps({"name": "Ada", "amount": "¥20", "count": 1})},
                  headers=h_pm).json()
    save_texts = {i["key"]: i["text"] for i in promo["items"] if ".save." in i["key"]}
    reset_texts = {i["key"]: i["text"] for i in promo["items"] if ".reset." in i["key"]}
    check(all(t == "节省" for t in save_texts.values()), "促销页 Save 必须显示“节省”")
    check(all(t == "重置" for t in reset_texts.values()), "促销页 Reset 必须显示“重置”")
    filep = c.get("/api/sample-pages/file", params={"batch_id": batch["id"],
                  "variables": json.dumps({"name": "Ada", "amount": "¥20", "count": 3})},
                  headers=h_pm).json()
    file_save = {i["key"]: i["text"] for i in filep["items"] if ".save." in i["key"]}
    check(all(t == "保存" for t in file_save.values()), "文件页 Save 必须显示“保存”")
    # 同原文不同键分别保留审核结论
    h1 = c.get(f"/api/keys/{key_map(c, h_pm)['promo.save.01']['id']}/history",
               headers=h_pm).json()
    h2 = c.get(f"/api/keys/{key_map(c, h_pm)['file.save.01']['id']}/history",
               headers=h_pm).json()
    check(any(r["action"] == "rejected" for r in h1["review_records"]),
          "促销 save 键应保留退回记录")
    check(all(r["action"] != "rejected" for r in h2["review_records"]),
          "文件 save 键不应被串入促销键的退回结论")
    return counts


# ---------- 场景三：语境限定预填 ----------

def scenario_context() -> dict:
    from fastapi.testclient import TestClient
    from app.main import app, SESSIONS
    from app.seed import seed

    seed()
    SESSIONS.clear()
    c = TestClient(app)
    h_pm = login(c, "pm", "pm123")
    h_tr = login(c, "trans", "trans123")
    h_rev = login(c, "rev", "rev123")
    counts = {"suggestions": 0, "new_entries": 0, "reset_reused": 0, "approved": 0}

    pre = c.post("/api/prefill", headers=h_tr,
                 json={"language": "zh-CN", "strategy": "context_bound"}).json()
    check(pre["suggested"] == 18, f"语境限定应只预填文件页 18 键，实际 {pre['suggested']}")
    check(all(s["target_key"].startswith("file.") for s in pre["suggestions"]),
          "语境不同的促销页一个都不应预填")
    counts["suggestions"] = 18

    tm = tr_map(c, h_tr, "zh-CN")
    promo_empty = [k for k, v in tm.items() if k.startswith("promo.") and v["status"] == "empty"
                   and (".save." in k or ".reset." in k)]
    check(len(promo_empty) == 20, f"促销 20 键必须全部新录，实际空键 {len(promo_empty)}")

    # 文件页 18 条建议：逐键提交审核
    suggested_keys = [s["target_key"] for s in pre["suggestions"]]
    for k in suggested_keys:
        submit_tr(c, h_tr, tm[k]["id"])
        review_tr(c, h_rev, tm[k]["id"], True)
        counts["approved"] += 1

    # 促销 20 键新录：10 个 Reset 人工复用“重置”，10 个 Save 新译“节省”
    for k in promo_empty:
        text = "重置" if ".reset." in k else "节省"
        save_draft(c, h_tr, tm[k]["id"], text)
        counts["new_entries"] += 1
        if ".reset." in k:
            counts["reset_reused"] += 1
        submit_tr(c, h_tr, tm[k]["id"])
        review_tr(c, h_rev, tm[k]["id"], True,
                  "跨页面同译短句经人工录入并在本页样例确认")
        counts["approved"] += 1

    satisfy_layout_gate(c, h_pm, "zh-CN", {"name": "Ada", "amount": "¥20", "count": 3})
    batch = c.post("/api/releases", headers=h_pm, json={"language": "zh-CN"}).json()
    check(batch["translated_count"] == 46 and batch["fallback_count"] == 1,
          "语境限定流程完成后同样应交付 40 个核心译文")
    promo = c.get("/api/sample-pages/promo",
                  params={"batch_id": batch["id"],
                          "variables": json.dumps({"name": "Ada", "amount": "¥20", "count": 1})},
                  headers=h_pm).json()
    check(all(i["text"] == "节省" for i in promo["items"] if ".save." in i["key"]),
          "促销 Save=节省")
    check(all(i["text"] == "重置" for i in promo["items"] if ".reset." in i["key"]),
          "促销 Reset=重置")
    return counts


# ---------- 场景四：本地化界面适配核查 ----------

def scenario_layout() -> dict:
    from fastapi.testclient import TestClient
    from app.main import app, SESSIONS
    from app.seed import seed

    seed()
    SESSIONS.clear()
    c = TestClient(app)
    h_pm = login(c, "pm", "pm123")
    h_tr = login(c, "trans", "trans123")
    h_rev = login(c, "rev", "rev123")
    counts = {"issues_opened": 0, "issues_resolved": 0, "blocked": 0, "accepted": 0}

    # 1. 种子位置：11 个；同一键的宽/窄位置成对存在，逐位置独立
    positions = c.get("/api/layout/positions", headers=h_pm).json()
    check(len(positions) == 11, f"种子应登记 11 个设计位置，实际 {len(positions)}")
    pm = pos_map(c, h_pm)
    narrow = pm[("file.sidebar_label", "sidebar-nav")]
    wide = pm[("file.sidebar_label", "main-toolbar")]
    check(narrow["container_width"] == 80 and narrow["max_lines"] == 2
          and narrow["list_item_count"] == 20, "窄位 80px / 两行 / 20 项")
    check(wide["container_width"] == 240 and wide["max_lines"] == 1, "宽位 240px / 单行")
    err_narrow = pm[("file.upload_error", "error-banner-narrow")]
    check(err_narrow["always_visible"] is True, "错误说明位置必须常显")

    # 2. 权限与约束自相矛盾的登记被阻断
    expect_error(c, "post", "/api/layout/positions", 403, "产品经理", headers=h_tr,
                 json={"key": "file.sidebar_label", "location_code": "x", "location_name": "x",
                       "page_code": "file", "container_width": 80, "max_lines": 1})
    expect_error(c, "post", "/api/layout/positions", 422, "不允许省略", headers=h_pm,
                 json={"key": "file.upload_error", "location_code": "bad", "location_name": "矛盾位",
                       "page_code": "file", "container_width": 80, "max_lines": 1,
                       "allow_ellipsis": True, "always_visible": True})
    expect_error(c, "post", "/api/layout/positions", 409, "已登记", headers=h_pm,
                 json={"key": "file.sidebar_label", "location_code": "sidebar-nav",
                       "location_name": "重复登记", "page_code": "file",
                       "container_width": 80, "max_lines": 2})
    counts["blocked"] += 3

    # 3. 新建 18 字符标签键（与题给常数一致），分别登记换行窄位与省略窄位
    r = c.post("/api/keys", headers=h_pm, json={
        "key": "test.long_label", "page_code": "file", "context_tag": "file-page",
        "description": "适配核查专用 18 字符标签", "sample_data": {},
        "source_template": "Review saved files"})  # 恰好 18 字符
    check(r.status_code == 201, r.text)
    label18 = "Review saved files"
    check(len(label18) == 18, "题给标签必须是 18 字符")
    r = c.post("/api/layout/positions", headers=h_pm, json={
        "key": "test.long_label", "location_code": "narrow-wrap", "location_name": "换行窄位",
        "page_code": "file", "container_width": 80, "max_lines": 2,
        "allow_ellipsis": False, "list_item_count": 20})
    check(r.status_code == 201, r.text)
    wrap_pos = r.json()
    r = c.post("/api/layout/positions", headers=h_pm, json={
        "key": "test.long_label", "location_code": "narrow-ellipsis", "location_name": "省略窄位",
        "page_code": "file", "container_width": 80, "max_lines": 1,
        "allow_ellipsis": True, "list_item_count": 20})
    check(r.status_code == 201, r.text)
    ell_pos = r.json()

    # 4. 8px 等宽示意：18 字 ×8 = 144px。换行协议两行可见全文、每项 64px、同屏 10 项
    rep = mono8_report(wrap_pos["id"], "zh-CN", label18, 80, 2, 64, "wrap", False,
                       list_items=20, visible_items=10, text_width=144)
    r = c.post("/api/layout/checks", headers=h_pm, json={"checks": [rep]})
    check(r.status_code == 200, r.text)
    chk = r.json()["checks"][0]
    check(chk["passed"] is True and chk["line_count"] == 2 and chk["item_height_px"] == 64,
          "两行换行：全文可见、每项 64px")
    check(chk["viewport_width"] == 640 and chk["container_width_px"] == 80, "视口 640 / 容器 80")

    # 5. 单行省略协议：前 9 字+省略号共 80px、每项 32px、同屏 20 项，全文可键盘聚焦
    rep = mono8_report(ell_pos["id"], "zh-CN", label18[:9] + "…", 80, 1, 32, "ellipsis", True,
                       list_items=20, visible_items=20, text_width=144,
                       tooltip_width=200, tooltip_within=True)
    r = c.post("/api/layout/checks", headers=h_pm, json={"checks": [rep]})
    check(r.json()["checks"][0]["passed"] is True, "允许省略且全文可聚焦时应通过")
    # 全文不可聚焦 → 必须开问题单
    rep_bad = mono8_report(ell_pos["id"], "zh-CN", label18[:9] + "…", 80, 1, 32, "ellipsis", True,
                           list_items=20, visible_items=20, text_width=144,
                           full_focusable=False)
    r = c.post("/api/layout/checks", headers=h_pm, json={"checks": [rep_bad]})
    check(r.json()["checks"][0]["passed"] is False and len(r.json()["issue_ids"]) == 1,
          "省略后全文不能键盘聚焦必须开问题单")
    focus_issue = r.json()["issue_ids"][0]
    counts["issues_opened"] += 1

    # 6. 常显错误文本过长：不许省略，超长即问题单（两种越界都拦截）
    rep = mono8_report(err_narrow["id"], "zh-CN",
                       "文件 Ada 上传失败：超出允许大小，请压缩后重新上传",
                       80, 1, 32, "ellipsis", True, variables={"name": "Ada"})
    r = c.post("/api/layout/checks", headers=h_pm, json={"checks": [rep]})
    check(r.json()["checks"][0]["passed"] is False, "常显内容采用省略协议必须判越界")
    issue = c.get("/api/layout/issues", params={"status": "open"}, headers=h_pm).json()
    check(any("常显" in i["reason"] for i in issue), "问题说明须指出常显内容禁止省略")
    counts["issues_opened"] += 1
    rep = mono8_report(err_narrow["id"], "zh-CN",
                       "文件 Maximiliana 上传失败：超出允许大小，请压缩后重新上传",
                       80, 3, 96, "wrap", False, variables={"name": "Maximiliana"})
    r = c.post("/api/layout/checks", headers=h_pm, json={"checks": [rep]})
    check(r.json()["checks"][0]["passed"] is False, "换行后实际 3 行超过允许 2 行也要开单")
    counts["issues_opened"] += 1

    # 7. 提示框越视口
    rep = mono8_report(ell_pos["id"], "zh-CN", label18[:9] + "…", 80, 1, 32, "ellipsis", True,
                       list_items=20, visible_items=20, text_width=144,
                       tooltip_width=700, tooltip_within=False)
    r = c.post("/api/layout/checks", headers=h_pm, json={"checks": [rep]})
    check(not r.json()["checks"][0]["passed"], "提示框越视口判越界")
    check(any("视口" in f for f in r.json()["checks"][0]["findings"]), "越界说明含视口")
    counts["issues_opened"] += 1

    # 8. 宽位通过不能证明窄位：宽位 240px 下单行全显 144px 通过，窄位仍阻塞
    rep = mono8_report(wide["id"], "zh-CN", label18, 240, 1, 32, "full", False, text_width=144)
    r = c.post("/api/layout/checks", headers=h_pm, json={"checks": [rep]})
    check(r.json()["checks"][0]["passed"], "宽位 240px 可全显 18 字标签")
    gate = c.get("/api/layout/gate/zh-CN", headers=h_pm).json()
    gwide = next(p for p in gate["positions"] if p["position_id"] == wide["id"])
    gnarrow_ell = next(p for p in gate["positions"] if p["position_id"] == ell_pos["id"])
    check(gwide["ok"] is True and gnarrow_ell["ok"] is False,
          "宽位通过不得让同键窄位自动通过")

    # 9. 错误宽度的测量不能冒充窄位核查：在 240px 下测“通过”，80px 位置门禁仍阻塞
    rep = mono8_report(ell_pos["id"], "zh-CN", label18, 240, 1, 32, "full", False, text_width=144)
    r = c.post("/api/layout/checks", headers=h_pm, json={"checks": [rep]})
    check(r.json()["checks"][0]["passed"] is True, "测量本身在 240px 下通过")
    gate = c.get("/api/layout/gate/zh-CN", headers=h_pm).json()
    gnarrow_ell = next(p for p in gate["positions"] if p["position_id"] == ell_pos["id"])
    check(gnarrow_ell["ok"] is False, "容器宽度与设计宽度不符的通过核查不能解锁窄位门禁")

    # 10. 发布先被门禁拦截
    expect_error(c, "post", "/api/releases", 409, "界面适配核查门禁拦截",
                 headers=h_pm, json={"language": "zh-CN"})
    counts["blocked"] += 1

    # 11. 问题办理路径一：改译。译者先缩短译稿，审核人决定改译后重新核查通过
    tm = tr_map(c, h_tr, "zh-CN")
    label_tid = tm["test.long_label"]["id"]
    issue_id = c.get("/api/layout/issues", params={"status": "open"}, headers=h_rev).json()
    target_issue = next(i for i in issue_id if i["position_id"] == ell_pos["id"])
    expect_error(c, "post", f"/api/layout/issues/{target_issue['id']}/decision", 403, "审核人",
                 headers=h_tr, json={"action": "retranslate"})
    r = c.post(f"/api/layout/issues/{target_issue['id']}/decision", headers=h_rev,
               json={"action": "retranslate", "comment": "请提供更短等义译稿"})
    check(r.status_code == 200 and r.json()["status"] == "retranslate", r.text)
    save_draft(c, h_tr, label_tid, "已存文件")  # 4 字 ×8 = 32px
    submit_tr(c, h_tr, label_tid)
    review_tr(c, h_rev, label_tid, True, "短译稿等义，窄位复测")
    rep = mono8_report(ell_pos["id"], "zh-CN", "已存文件", 80, 1, 32, "full", False,
                       text_width=32)
    r = c.post("/api/layout/checks", headers=h_pm, json={"checks": [rep]})
    check(r.json()["checks"][0]["passed"], "改短后窄位单行全显")
    remaining = {i["id"]: i["status"] for i in
                 c.get("/api/layout/issues", headers=h_pm).json()}
    check(remaining.get(target_issue["id"]) == "resolved", "改译后重核通过，问题单关闭")
    counts["issues_resolved"] += 1

    # 12. 路径二：设计调整。PM 把常显错误窄位放宽到 240px，约束版本 +1，其他位置不受影响
    open_err_issues = [i for i in c.get("/api/layout/issues", params={"status": "open"},
                                        headers=h_pm).json()
                       if i["position_id"] == err_narrow["id"]]
    check(len(open_err_issues) >= 2, "步骤 6 应在不同变量集下各开一个问题单")
    for iss in open_err_issues:
        c.post(f"/api/layout/issues/{iss['id']}/decision", headers=h_rev,
               json={"action": "design_change", "comment": "错误条需要更宽容器"})
    r = c.patch(f"/api/layout/positions/{err_narrow['id']}", headers=h_pm,
                json={"container_width": 240})
    check(r.status_code == 200 and r.json()["constraint_revision"] == 2, r.text)
    pm2 = pos_map(c, h_pm)
    check(pm2[("file.sidebar_label", "sidebar-nav")]["constraint_revision"] == 1,
          "一个位置的约束调整不得改动同键或其他位置的约束版本")
    # 放宽后对每个变量集分别实测（不同指纹各自闭环，不能用短姓名核查冒充长姓名）
    for name, text in (("Ada", "文件 Ada 上传失败：超出允许大小，请压缩后重新上传"),
                       ("Maximiliana", "文件 Maximiliana 上传失败：超出允许大小，请压缩后重新上传")):
        rep = mono8_report(err_narrow["id"], "zh-CN", text, 240, 2, 64, "wrap", False,
                           variables={"name": name}, text_width=len(text) * 8)
        r = c.post("/api/layout/checks", headers=h_pm, json={"checks": [rep]})
        check(r.json()["checks"][0]["passed"], f"放宽后 {name} 变量集两行内全文可见")
    statuses = {i["id"]: i["status"] for i in c.get("/api/layout/issues", headers=h_pm).json()}
    check(all(statuses.get(i["id"]) == "resolved" for i in open_err_issues),
          "设计调整后各变量集重核通过，问题单全部关闭")
    counts["issues_resolved"] += len(open_err_issues)

    # 13. 路径三：有范围接受。理由/证据缺一即阻断；接受只对本位置本指纹有效
    rep = mono8_report(wrap_pos["id"], "zh-CN", label18, 80, 2, 64, "wrap", False,
                       list_items=20, visible_items=10, text_width=144)
    c.post("/api/layout/checks", headers=h_pm, json={"checks": [rep]})  # 先保证基线干净
    # 制造一个越界：把译稿改长
    save_draft(c, h_tr, label_tid, "查看全部已经保存的文件")  # 10 字 ×8=80 边界外两行仍可，换更长
    save_draft(c, h_tr, label_tid, "请查看全部已经保存好了的文件清单")  # 15 字 120px，两行 160 容量内？改用三行
    rep = mono8_report(wrap_pos["id"], "zh-CN", "请查看全部已经保存好了的文件清单",
                       80, 3, 96, "wrap", False, text_width=120)
    r = c.post("/api/layout/checks", headers=h_pm, json={"checks": [rep]})
    accept_issue = r.json()["issue_ids"][0]
    expect_error(c, "post", f"/api/layout/issues/{accept_issue}/decision", 422, "接受理由",
                 headers=h_rev, json={"action": "accept", "acceptance_reason": "",
                                      "evidence_note": "x"})
    expect_error(c, "post", f"/api/layout/issues/{accept_issue}/decision", 422, "截图",
                 headers=h_rev, json={"action": "accept", "acceptance_reason": "三期改版统一处理",
                                      "evidence_note": ""})
    r = c.post(f"/api/layout/issues/{accept_issue}/decision", headers=h_rev, json={
        "action": "accept", "acceptance_reason": "三期导航改版前临时接受，仅本窄位本稿有效",
        "evidence_note": "截图 mono8/80px/640视口/2026-12-07；可复现参数 font_mode=mono8 width=80"})
    check(r.status_code == 200 and r.json()["status"] == "accepted", r.text)
    counts["accepted"] += 1
    gate = c.get("/api/layout/gate/zh-CN", headers=h_pm).json()
    gwrap = next(p for p in gate["positions"] if p["position_id"] == wrap_pos["id"])
    check(gwrap["ok"] is True and gwrap["accepted_current"] == 1, "有效接受可满足门禁")
    # 译稿再变 → 指纹漂移，接受不继承，问题单自动重开，旧截图失效
    save_draft(c, h_tr, label_tid, "查看已保存文件清单")
    gate = c.get("/api/layout/gate/zh-CN", headers=h_pm).json()
    gwrap = next(p for p in gate["positions"] if p["position_id"] == wrap_pos["id"])
    check(gwrap["ok"] is False, "指纹变化后旧接受不得继续放行")
    reopened = next(i for i in c.get("/api/layout/issues", headers=h_pm).json()
                    if i["id"] == accept_issue)
    check(reopened["status"] == "open" and reopened["is_current"] is True,
          "接受过的问题单在内容变化后自动重开")
    # 重新核查通过关闭
    rep = mono8_report(wrap_pos["id"], "zh-CN", "查看已保存文件清单", 80, 2, 64, "wrap",
                       False, text_width=80, list_items=20, visible_items=10)
    r = c.post("/api/layout/checks", headers=h_pm, json={"checks": [rep]})
    check(r.json()["checks"][0]["passed"], "9 字 72px 两行内通过")
    counts["issues_resolved"] += 1

    # 14. 变量换长姓名、复数分支切换都产生新指纹，不能只按模板字数判断
    welcome_narrow = pm[("file.welcome", "sidebar-greeting")]
    rep_short = mono8_report(welcome_narrow["id"], "zh-CN", "欢迎回来，Ada", 80, 2, 64,
                             "wrap", False, variables={"name": "Ada"}, text_width=56)
    c.post("/api/layout/checks", headers=h_pm, json={"checks": [rep_short]})
    rep_long = mono8_report(welcome_narrow["id"], "zh-CN", "欢迎回来，Maximiliana", 80, 3, 96,
                            "wrap", False, variables={"name": "Maximiliana"}, text_width=120)
    r = c.post("/api/layout/checks", headers=h_pm, json={"checks": [rep_long]})
    check(r.json()["checks"][0]["passed"] is False, "长姓名变量下同一模板也要重新判越界")
    long_issue = r.json()["issue_ids"][0]
    counts["issues_opened"] += 1
    # 闭环：审核人决定改译 → 译者改短等义译稿 → 长姓名变量集下复测通过，问题单关闭
    c.post(f"/api/layout/issues/{long_issue}/decision", headers=h_rev,
           json={"action": "retranslate", "comment": "侧栏位需要更短的等义问候"})
    welcome_tid = tm["file.welcome"]["id"]
    save_draft(c, h_tr, welcome_tid, "你好，{name}")
    submit_tr(c, h_tr, welcome_tid)
    review_tr(c, h_rev, welcome_tid, True, "短译稿等义，长姓名复测")
    rep_long2 = mono8_report(welcome_narrow["id"], "zh-CN", "你好，Maximiliana", 80, 2, 64,
                             "wrap", False, variables={"name": "Maximiliana"}, text_width=112)
    r = c.post("/api/layout/checks", headers=h_pm, json={"checks": [rep_long2]})
    check(r.json()["checks"][0]["passed"], "改短后长姓名两行内可见")
    check(all(i["status"] != "open" for i in c.get("/api/layout/issues", headers=h_pm).json()
              if i["id"] == long_issue), "长姓名问题单已关闭")
    counts["issues_resolved"] += 1
    count_pos = pm[("file.item_count", "sidebar-count")]
    for branch, text, cnt in (("one", "Ada，你有 1 个文件", 1),
                              ("other", "Ada，你有 5 个文件", 5)):
        rep = mono8_report(count_pos["id"], "zh-CN", text, 80, 1, 32, "ellipsis", False,
                           variables={"name": "Ada", "count": cnt}, plural_branch=branch,
                           text_width=len(text) * 8)
        r = c.post("/api/layout/checks", headers=h_pm, json={"checks": [rep]})
        check(r.status_code == 200, f"复数分支 {branch} 上报失败: {r.text}")
    branches = {chk["plural_branch"]: chk["content_hash"]
                for chk in c.get("/api/layout/checks", params={"position_id": count_pos["id"]},
                                 headers=h_pm).json()}
    check(branches["one"] != branches["other"], "one/other 分支指纹必须不同，须分别核查")

    # 15. 修稿后旧截图误作已验证：原文改版使历史核查 is_current=false
    hist = c.get("/api/layout/checks", params={"position_id": wrap_pos["id"]},
                 headers=h_pm).json()
    check(any(chk["is_current"] is True for chk in hist), "改版前应存在现行核查")
    key_id = tm["test.long_label"]["key_id"]
    c.patch(f"/api/keys/{key_id}", headers=h_pm, json={"source_template": "Review saved files now"})
    hist = c.get("/api/layout/checks", params={"position_id": wrap_pos["id"]},
                 headers=h_pm).json()
    check(all(chk["is_current"] is False for chk in hist),
          "原文改版后旧核查/旧截图全部不再现行，不得当作已验证")
    gate = c.get("/api/layout/gate/zh-CN", headers=h_pm).json()
    gwrap_gate = next(p for p in gate["positions"] if p["position_id"] == wrap_pos["id"])
    check(gwrap_gate["ok"] is False, "改版后即使曾经通过也要重新核查")
    # 按新原文重译并在原位置复测，恢复门禁
    new_tid = tr_map(c, h_tr, "zh-CN")["test.long_label"]["id"]
    save_draft(c, h_tr, new_tid, "查看已存文件")
    submit_tr(c, h_tr, new_tid)
    review_tr(c, h_rev, new_tid, True, "按新原文重审")
    rep = mono8_report(wrap_pos["id"], "zh-CN", "查看已存文件", 80, 2, 64, "wrap",
                       False, text_width=48, list_items=20, visible_items=10)
    c.post("/api/layout/checks", headers=h_pm, json={"checks": [rep]})
    rep = mono8_report(ell_pos["id"], "zh-CN", "查看已存文件", 80, 1, 32, "full",
                       False, text_width=48)
    c.post("/api/layout/checks", headers=h_pm, json={"checks": [rep]})

    # 16. 收尾：把剩余位置全部按当前采用稿实测通过，门禁放行，发布成功
    satisfy_layout_gate(c, h_pm, "zh-CN", {"name": "Ada", "amount": "¥20", "count": 3})
    gate = c.get("/api/layout/gate/zh-CN", headers=h_pm).json()
    check(gate["releasable"] is True, f"全部位置处置完毕应可发布，剩余阻塞 {gate['blocking_positions']}")
    rel = c.post("/api/releases", headers=h_pm, json={"language": "zh-CN"})
    check(rel.status_code == 201, rel.text)
    rel_body = rel.json()
    check(rel_body["total_keys"] >= 47, "发布成功：门禁只放行当前采用稿上问题已解决或获准接受的位置")
    check(rel_body["translated_count"] + rel_body["fallback_count"] == rel_body["total_keys"],
          "每个键要么进译文要么明确回退，不遗漏")
    return counts


def run_one(name: str) -> dict:
    tmp = tempfile.mkdtemp(prefix=f"i18n-e2e-{name}-")
    env = {**os.environ, "APP_DATA_DIR": tmp}
    code = (
        "import os, sys, json; "
        f"sys.path.insert(0, {os.path.dirname(os.path.abspath(__file__))!r}); "
        f"from e2e_test import scenario_{name} as f; "
        "print('RESULT=' + json.dumps(f(), ensure_ascii=False))"
    )
    proc = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr)
        raise Fail(f"场景 {name} 失败")
    line = next(l for l in proc.stdout.splitlines() if l.startswith("RESULT="))
    return json.loads(line[len("RESULT="):])


def main() -> None:
    target = sys.argv[1] if len(sys.argv) > 1 else "all"
    names = SCENARIOS if target == "all" else (target,)
    summaries = {}
    for name in names:
        summaries[name] = run_one(name)
        print(f"[OK] 场景 {name}: {json.dumps(summaries[name], ensure_ascii=False)}")
    print("\n===== 验证汇总 =====")
    for name, s in summaries.items():
        print(f"{name:8s} {json.dumps(s, ensure_ascii=False)}")
    print("E2E_ALL_PASSED")


if __name__ == "__main__":
    main()
