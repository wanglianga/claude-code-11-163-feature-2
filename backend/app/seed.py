"""种子数据：账号、两个虚构页面、40 个 Save/Reset 核心键、模板演示键、布局适配演示键。

核心布局（题目固定）：
- 文件页 file / 促销页 promo，每页 10 个 Save 键 + 10 个 Reset 键，同页语境标签一致。
- file.save.01 译“保存”、file.reset.01 译“重置”，二者 zh-CN 已审；其余 38 键为空。
- 促销 Save 的正确含义是“节省”，两页 Reset 都是“重置”——这些结论留给译审流程产出，种子不写死。

界面适配核查（本迭代新增）：
- 共 47 个消息键、11 个设计位置（同一标签的 80px 窄侧栏与 240px 宽工具条成对登记）。
- 18 字符英文标签、必须常显的长错误说明、金额常显位、含姓名/数量的宽/窄位置，
  并配 zh-CN 已审演示译文，使窄位在 8px 等宽示意下可直接复现溢出与省略。
"""

from __future__ import annotations

import json

from sqlalchemy import select

from .database import Base, SessionLocal, engine
from .models import (
    EventLog,
    KeyRevision,
    LayoutPosition,
    MessageKey,
    Page,
    ReviewRecord,
    Translation,
    User,
)

USERS = [
    ("pm", "PM 产品经理", "pm123", "pm"),
    ("trans", "小译（译者）", "trans123", "translator"),
    ("rev", "小审（审核人）", "rev123", "reviewer"),
    # 同时具备译者与审核人角色，用于验证“审核人与译者同一账号”必须被阻断。
    ("dual", "双职账号（译+审）", "dual123", "translator,reviewer"),
]

PAGES = [
    ("file", "文件工作台", "file-page", "文档管理产品里的文件操作页面"),
    ("promo", "促销活动页", "promo-page", "营销促销产品里的折扣活动页面"),
]


def _j(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


DEMO_KEYS = [
    # (key, page, context, 描述, 示例数据, 原文模板)
    (
        "file.welcome",
        "file",
        "file-page",
        "页面欢迎语，含具名占位符 {name}",
        {"name": "Ada"},
        "Welcome back, {name}",
    ),
    (
        "file.item_count",
        "file",
        "file-page",
        "文件数量复数消息，countVar=count，含 {count} 与 {name}",
        {"count": 3, "name": "Ada"},
        {
            "countVar": "count",
            "one": "You have 1 file, {name}",
            "other": "You have {count} files, {name}",
        },
    ),
    (
        "promo.offer",
        "promo",
        "promo-page",
        "促销省钱文案，含 {amount} 与 {name}（这里的 Save 是节省）",
        {"amount": "¥20", "name": "Ada"},
        "Save {amount} today, {name}!",
    ),
    (
        "promo.bonus_count",
        "promo",
        "promo-page",
        "剩余奖励复数消息，countVar=count",
        {"count": 1},
        {"countVar": "count", "one": "Only 1 bonus left", "other": "Only {count} bonuses left"},
    ),
    # —— 界面适配核查演示键：英文标签均为恰好 18 个字符（8px 等宽示意下 144px）——
    (
        "file.sidebar_label",
        "file",
        "file-page",
        "手机侧栏导航标签（18 字符）：同一标签在 80px 窄侧栏与 240px 主工具条各出现一次",
        {},
        "Review saved files",
    ),
    (
        "promo.sidebar_label",
        "promo",
        "promo-page",
        "促销侧栏导航标签（18 字符）：Exclusive discount = 9+1+8 = 18 字符",
        {},
        "Exclusive discount",
    ),
    (
        "file.upload_error",
        "file",
        "file-page",
        "上传失败错误说明，设计标记必须常显，任何宽度都不许省略",
        {"name": "Ada"},
        "Upload failed for {name}: the file exceeds the allowed size, reduce it and retry",
    ),
]

# 设计位置登记：(消息键, 位置码, 位置名, 宽度px, 允许行数, 允许省略, 必须常显, 列表项数, 备注)
LAYOUT_POSITIONS = [
    ("file.sidebar_label", "sidebar-nav", "手机侧栏导航项", 80, 2, False, False, 20,
     "窄位允许两行换行；20 项列表，换行后每项 64px，同屏 10 项"),
    ("file.sidebar_label", "main-toolbar", "主区工具条按钮", 240, 1, False, False, 1,
     "宽位单行；容器再拉宽 160px 后 18 字标签应全显"),
    ("promo.sidebar_label", "sidebar-nav", "手机侧栏导航项", 80, 2, False, False, 20,
     "促销页侧栏，同一消息键的另一页面位置，须独立核查"),
    ("promo.sidebar_label", "main-toolbar", "主区工具条按钮", 240, 1, False, False, 1,
     "促销页宽位，不能用窄位或文件页的截图代替"),
    ("file.upload_error", "error-banner-narrow", "窄屏错误条", 80, 2, False, True, 1,
     "错误说明必须常显，禁止省略；超长只能开问题单走改译或设计调整"),
    ("file.upload_error", "error-banner-wide", "桌面错误条", 320, 2, False, True, 1,
     "常显错误文本的宽位，仍需逐位置实测"),
    ("promo.offer", "price-tag-narrow", "价格标签窄位", 120, 1, False, True, 1,
     "金额单位 {amount} 必须常显，换长金额变量后须重测"),
    ("promo.offer", "promo-heading-wide", "促销主标题宽位", 260, 2, False, False, 1,
     "含 {name} 与 {amount} 的长文案宽位"),
    ("file.welcome", "sidebar-greeting", "侧栏问候语", 80, 2, False, False, 1,
     "含 {name}，换长姓名后指纹变化须重核"),
    ("file.welcome", "main-greeting", "主区问候语", 240, 1, False, False, 1,
     "同键宽位，与侧栏位置结论互不串用"),
    ("file.item_count", "sidebar-count", "侧栏数量提示", 80, 1, True, False, 1,
     "复数消息窄位，允许单行省略；one/other 分支切换须分别核查，全文可键盘聚焦查看"),
]


def seed() -> None:
    Base.metadata.create_all(engine)
    db = SessionLocal()
    try:
        if db.scalar(select(User).where(User.username == "pm")):
            print("seed: 已存在数据，跳过")
            return

        for username, display, pwd, role in USERS:
            db.add(User(username=username, display_name=display, password=pwd, role=role))

        page_map: dict[str, Page] = {}
        for code, name, ctx, desc in PAGES:
            p = Page(code=code, name=name, context_tag=ctx, description=desc)
            db.add(p)
            db.flush()
            page_map[code] = p

        def add_key(key: str, page_code: str, ctx: str, desc: str, sample: dict, source) -> MessageKey:
            mk = MessageKey(
                key=key,
                page_id=page_map[page_code].id,
                context_tag=ctx,
                description=desc,
                sample_data=_j(sample),
                current_revision=1,
            )
            db.add(mk)
            db.flush()
            db.add(
                KeyRevision(
                    key_id=mk.id,
                    revision=1,
                    source_template=_j(source),
                    context_tag=ctx,
                    page_id=page_map[page_code].id,
                    change_note="初始录入",
                )
            )
            for lang in ("zh-CN", "fr-FR"):
                db.add(Translation(key_id=mk.id, language=lang, status="empty", source_revision=1))
            return mk

        # 40 个核心键
        for page_code, ctx, save_meaning in (
            ("file", "file-page", "保存文件动作"),
            ("promo", "promo-page", "节省费用动作"),
        ):
            for i in range(1, 11):
                suffix = f"{i:02d}"
                add_key(
                    f"{page_code}.save.{suffix}",
                    page_code,
                    ctx,
                    f"{page_code} 页面 Save（{save_meaning}）第 {i} 个键",
                    {},
                    "Save",
                )
                add_key(
                    f"{page_code}.reset.{suffix}",
                    page_code,
                    ctx,
                    f"{page_code} 页面 Reset（重置）第 {i} 个键",
                    {},
                    "Reset",
                )

        for key, page_code, ctx, desc, sample, source in DEMO_KEYS:
            add_key(key, page_code, ctx, desc, sample, source)

        # 界面适配核查：设计位置登记（同一键的宽/窄位置分别登记，核查逐位置进行）
        for (key, loc_code, loc_name, width, lines, ellipsis, always,
             item_count, note) in LAYOUT_POSITIONS:
            mk = db.scalar(select(MessageKey).where(MessageKey.key == key))
            db.add(LayoutPosition(
                key_id=mk.id,
                location_code=loc_code,
                location_name=loc_name,
                page_code=mk.page.code,
                container_width=width,
                max_lines=lines,
                allow_ellipsis=ellipsis,
                always_visible=always,
                list_item_count=item_count,
                note=note,
            ))

        # 适配核查演示译文（zh-CN 已审）：等宽示意下逐字 8px，可直接复现窄位溢出。
        # 法语留空，用于演示缺译回退与门禁未通过。
        db.flush()  # 会话关闭了 autoflush，先落库才能按 key_id 回查 Translation
        layout_zh = {
            "file.sidebar_label": "查看已保存的文件列表",          # 11 字 ×8 = 88px > 80px 窄位
            "promo.sidebar_label": "专属限时折扣活动入口标签",      # 12 字 ×8 = 96px > 80px 窄位
            "file.upload_error": "文件 {name} 上传失败：超出允许大小，请压缩后重新上传",
            "promo.offer": "今日立省 {amount}，{name}！",
            "file.welcome": "欢迎回来，{name}",
            "file.item_count": {
                "countVar": "count",
                "one": "{name}，你有 1 个文件",
                "other": "{name}，你有 {count} 个文件",
            },
        }
        for key, target in layout_zh.items():
            mk = db.scalar(select(MessageKey).where(MessageKey.key == key))
            tr = db.scalar(
                select(Translation).where(
                    Translation.key_id == mk.id, Translation.language == "zh-CN"
                )
            )
            tr.target_template = _j(target)
            tr.status = "approved"
            tr.source_revision = 1
            tr.last_translator = "trans"
            tr.last_reviewer = "rev"
            db.add(
                ReviewRecord(
                    translation_id=tr.id,
                    key_id=mk.id,
                    language="zh-CN",
                    action="approved",
                    source_revision=1,
                    target_template=_j(target),
                    reviewer="rev",
                    comment="种子数据：适配核查演示译文",
                )
            )

        # 两条已审译文：file.save.01=保存，file.reset.01=重置（zh-CN）
        approved = [("file.save.01", "保存"), ("file.reset.01", "重置")]
        for key, text in approved:
            mk = db.scalar(select(MessageKey).where(MessageKey.key == key))
            tr = db.scalar(
                select(Translation).where(
                    Translation.key_id == mk.id, Translation.language == "zh-CN"
                )
            )
            tr.target_template = _j(text)
            tr.status = "approved"
            tr.source_revision = 1
            tr.last_translator = "trans"
            tr.last_reviewer = "rev"
            db.add(
                ReviewRecord(
                    translation_id=tr.id,
                    key_id=mk.id,
                    language="zh-CN",
                    action="approved",
                    source_revision=1,
                    target_template=_j(text),
                    reviewer="rev",
                    comment="种子数据：页面样例确认通过",
                )
            )

        db.add(
            EventLog(
                actor="system",
                action="seed",
                target="init",
                detail=(
                    "40 个 Save/Reset 核心键 + 7 个模板/布局演示键；2 条核心 zh-CN 已审 + "
                    f"{len(layout_zh)} 条布局演示 zh-CN 已审；{len(LAYOUT_POSITIONS)} 个设计位置"
                ),
            )
        )
        db.commit()
        print(
            f"seed: 完成（{40 + len(DEMO_KEYS)} 键 / 4 用户 / 2 页面 / "
            f"{len(LAYOUT_POSITIONS)} 个设计位置）"
        )
    finally:
        db.close()


if __name__ == "__main__":
    seed()
