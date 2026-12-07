"""本地化界面适配核查服务。

职责边界：
- 设计人员（pm）登记消息键的“使用位置”与约束（容器宽度、允许行数、可否省略、是否常显）。
- 运行页按所选呈现协议实际渲染并把真实 DOM 测量值上报；本模块只按约束判定是否越界，
  越界即开问题单，不允许通过隐藏语言、删变量等方式逃避。
- 内容指纹把“译稿采用稿 + 原文版本 + 变量 + 位置约束版本 + 字体模式”绑在一起：
  译稿改长、变量换长姓名、复数分支切换、设计调整约束都会改变指纹，
  旧核查与旧截图立即失效，必须在受影响位置重新核查；同键其他位置不受影响。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import i18n_template as tpl
from .config import LANGUAGES
from .models import (
    KeyRevision,
    LayoutCheck,
    LayoutIssue,
    LayoutPosition,
    MessageKey,
    Translation,
)
from .services import ServiceError, _loads, log_event

PRESENTATION_FULL = "full"
PRESENTATION_WRAP = "wrap"
PRESENTATION_ELLIPSIS = "ellipsis"

FONT_MODES = ("actual", "mono8")

# 问题单终态/暂态
ISSUE_OPEN = "open"
ISSUE_RETRANSLATE = "retranslate"
ISSUE_DESIGN_CHANGE = "design_change"
ISSUE_ACCEPTED = "accepted"
ISSUE_RESOLVED = "resolved"
# 仍会阻止发布的状态
BLOCKING_STATUSES = (ISSUE_OPEN, ISSUE_RETRANSLATE, ISSUE_DESIGN_CHANGE)
# 指纹变化后需要自动重开的“已结论”状态
STALE_REOPEN_STATUSES = (ISSUE_ACCEPTED, ISSUE_RESOLVED, ISSUE_RETRANSLATE, ISSUE_DESIGN_CHANGE)


# ---------- 指纹与工具 ----------

def _canonical_vars(variables: dict[str, Any]) -> str:
    return json.dumps(variables or {}, ensure_ascii=False, sort_keys=True)


def content_hash(
    target_template: str | None,
    source_revision: int,
    variables: dict[str, Any],
    constraint_revision: int,
    font_mode: str,
    plural_branch: str | None,
) -> str:
    """核查指纹：任一影响实际呈现的输入变化都会得到新指纹。"""
    payload = [
        target_template or "__EMPTY__",
        source_revision,
        _canonical_vars(variables),
        constraint_revision,
        font_mode,
        plural_branch or "",
    ]
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=False).encode("utf-8")
    ).hexdigest()


def current_hash(db: Session, pos: LayoutPosition, language: str,
                 variables: dict[str, Any], font_mode: str,
                 plural_branch: str | None) -> str:
    mk = db.get(MessageKey, pos.key_id)
    tr = next((t for t in mk.translations if t.language == language), None)
    return content_hash(
        tr.target_template if tr and tr.target_template else None,
        mk.current_revision,
        variables,
        pos.constraint_revision,
        font_mode,
        plural_branch,
    )


def _get_position(db: Session, position_id: int) -> LayoutPosition:
    pos = db.get(LayoutPosition, position_id)
    if not pos or pos.is_deleted:
        raise ServiceError(404, "设计位置不存在或已删除")
    return pos


def _get_key(db: Session, key: str) -> MessageKey:
    mk = db.scalar(select(MessageKey).where(MessageKey.key == key))
    if not mk or mk.is_deleted:
        raise ServiceError(404, f"消息键 {key} 不存在或已删除")
    return mk


def serialize_position(db: Session, pos: LayoutPosition) -> dict[str, Any]:
    mk = db.get(MessageKey, pos.key_id)
    return {
        "id": pos.id,
        "key_id": pos.key_id,
        "key": mk.key if mk else f"id={pos.key_id}",
        "page_code": pos.page_code,
        "location_code": pos.location_code,
        "location_name": pos.location_name,
        "container_width": pos.container_width,
        "max_lines": pos.max_lines,
        "allow_ellipsis": pos.allow_ellipsis,
        "always_visible": pos.always_visible,
        "list_item_count": pos.list_item_count,
        "note": pos.note,
        "constraint_revision": pos.constraint_revision,
        "is_deleted": pos.is_deleted,
    }


def serialize_check(chk: LayoutCheck, current: bool | None = None) -> dict[str, Any]:
    return {
        "id": chk.id,
        "position_id": chk.position_id,
        "key_id": chk.key_id,
        "language": chk.language,
        "variables": json.loads(chk.variables_json or "{}"),
        "plural_branch": chk.plural_branch,
        "rendered_text": chk.rendered_text,
        "content_hash": chk.content_hash,
        "source_revision": chk.source_revision,
        "constraint_revision": chk.constraint_revision,
        "font_mode": chk.font_mode,
        "viewport_width": chk.viewport_width,
        "container_width_px": chk.container_width_px,
        "text_width_px": chk.text_width_px,
        "line_count": chk.line_count,
        "item_height_px": chk.item_height_px,
        "presentation": chk.presentation,
        "clipped": chk.clipped,
        "passed": chk.passed,
        "findings": json.loads(chk.findings_json or "[]"),
        "checked_by": chk.checked_by,
        "created_at": chk.created_at.isoformat(),
        "is_current": current,
    }


def serialize_issue(issue: LayoutIssue, current: bool | None = None) -> dict[str, Any]:
    return {
        "id": issue.id,
        "position_id": issue.position_id,
        "key_id": issue.key_id,
        "key": issue.key,
        "language": issue.language,
        "location_code": issue.location_code,
        "location_name": issue.location_name,
        "source_revision": issue.source_revision,
        "source_template": _loads(issue.source_template),
        "target_template": _loads(issue.target_template),
        "constraint_revision": issue.constraint_revision,
        "content_hash": issue.content_hash,
        "reason": issue.reason,
        "measurement": json.loads(issue.measurement_json or "{}"),
        "status": issue.status,
        "acceptance_reason": issue.acceptance_reason,
        "evidence_note": issue.evidence_note,
        "decided_by": issue.decided_by,
        "decided_at": issue.decided_at.isoformat() if issue.decided_at else None,
        "created_at": issue.created_at.isoformat(),
        "is_current": current,
    }


# ---------- 设计位置登记（pm） ----------

def create_position(db: Session, actor: str, payload: dict[str, Any]) -> dict[str, Any]:
    mk = _get_key(db, payload["key"])
    if payload["page_code"] != mk.page.code:
        raise ServiceError(422, f"位置页面 {payload['page_code']} 与键所属页面 {mk.page.code} 不一致")
    dup = db.scalar(
        select(LayoutPosition).where(
            LayoutPosition.key_id == mk.id,
            LayoutPosition.location_code == payload["location_code"],
        )
    )
    if dup:
        raise ServiceError(
            409,
            f"键 {mk.key} 在位置 {payload['location_code']} 已登记（同一键可登记其他位置）",
        )
    _validate_constraints(payload)
    pos = LayoutPosition(
        key_id=mk.id,
        location_code=payload["location_code"],
        location_name=payload["location_name"],
        page_code=payload["page_code"],
        container_width=payload["container_width"],
        max_lines=payload["max_lines"],
        allow_ellipsis=payload.get("allow_ellipsis", False),
        always_visible=payload.get("always_visible", False),
        list_item_count=payload.get("list_item_count", 1),
        note=payload.get("note", ""),
    )
    db.add(pos)
    log_event(
        db, actor, "layout.position_create", mk.key,
        f"location={pos.location_code} width={pos.container_width} lines={pos.max_lines} "
        f"ellipsis={pos.allow_ellipsis} always_visible={pos.always_visible}",
    )
    db.commit()
    db.refresh(pos)
    return serialize_position(db, pos)


def _validate_constraints(data: dict[str, Any]) -> None:
    if data.get("max_lines", 1) < 1:
        raise ServiceError(422, "允许行数至少为 1")
    # 常显位置不许省略：设计约束层面直接拒绝这种自相矛盾的登记。
    if data.get("always_visible") and data.get("allow_ellipsis"):
        raise ServiceError(422, "常显内容（错误说明、金额单位等）不允许省略，不能同时勾选允许省略")


def update_position(db: Session, actor: str, position_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    pos = _get_key_position(db, position_id)
    data = {k: v for k, v in payload.items() if v is not None}
    merged = {
        "max_lines": data.get("max_lines", pos.max_lines),
        "allow_ellipsis": data.get("allow_ellipsis", pos.allow_ellipsis),
        "always_visible": data.get("always_visible", pos.always_visible),
    }
    _validate_constraints(merged)

    constrained_fields = ("container_width", "max_lines", "allow_ellipsis",
                          "always_visible", "list_item_count")
    changed = [f for f in constrained_fields if f in data and getattr(pos, f) != data[f]]
    for f in ("location_name", "note"):
        if f in data:
            setattr(pos, f, data[f])
    for f in constrained_fields:
        if f in data:
            setattr(pos, f, data[f])

    mk = db.get(MessageKey, pos.key_id)
    if changed:
        pos.constraint_revision += 1
        # 约束变化：该位置所有“已结论”问题单自动重开，其他位置不动。
        reopened = _reopen_stale_issues(db, [pos], reason_prefix="设计约束调整")
        log_event(
            db, actor, "layout.position_revision", mk.key,
            f"location={pos.location_code} revision={pos.constraint_revision} "
            f"changed={','.join(changed)} reopened_issues={reopened}",
        )
    else:
        log_event(db, actor, "layout.position_update_meta", mk.key,
                  f"location={pos.location_code}（仅名称/备注变化，约束版本不变）")
    db.commit()
    db.refresh(pos)
    return serialize_position(db, pos)


def _get_key_position(db: Session, position_id: int) -> LayoutPosition:
    return _get_position(db, position_id)


def delete_position(db: Session, actor: str, position_id: int) -> dict[str, Any]:
    pos = _get_position(db, position_id)
    pos.is_deleted = True
    mk = db.get(MessageKey, pos.key_id)
    log_event(db, actor, "layout.position_delete", mk.key, f"location={pos.location_code} 软删除")
    db.commit()
    return {"id": pos.id, "is_deleted": True}


def list_positions(db: Session, page_code: str | None = None) -> list[dict[str, Any]]:
    stmt = select(LayoutPosition).where(LayoutPosition.is_deleted == False)  # noqa: E712
    if page_code:
        stmt = stmt.where(LayoutPosition.page_code == page_code)
    out = []
    for pos in db.scalars(stmt.order_by(LayoutPosition.page_code, LayoutPosition.key_id,
                                        LayoutPosition.location_code)):
        row = serialize_position(db, pos)
        mk = db.get(MessageKey, pos.key_id)
        row["sample_data"] = json.loads(mk.sample_data or "{}")
        out.append(row)
    return out


# ---------- 预览：逐位置给出当前采用稿的实际渲染文本 ----------

def preview(db: Session, language: str, variables: dict[str, Any] | None = None,
            page_code: str | None = None) -> dict[str, Any]:
    if language not in LANGUAGES:
        raise ServiceError(422, f"不支持的语言 {language}")
    variables = variables or {}
    stmt = select(LayoutPosition).where(LayoutPosition.is_deleted == False)  # noqa: E712
    if page_code:
        stmt = stmt.where(LayoutPosition.page_code == page_code)
    items: list[dict[str, Any]] = []
    for pos in db.scalars(stmt.order_by(LayoutPosition.id)):
        mk = db.get(MessageKey, pos.key_id)
        rev = db.scalar(
            select(KeyRevision).where(
                KeyRevision.key_id == mk.id, KeyRevision.revision == mk.current_revision
            )
        )
        tr = next((t for t in mk.translations if t.language == language), None)
        sample = json.loads(mk.sample_data or "{}")
        # 页面级变量覆盖合并到键自带示例数据上（长姓名/金额/数量都从这里进来）。
        merged = {**sample, **variables}
        source_template = _loads(rev.source_template)
        target_template = _loads(tr.target_template) if tr and tr.target_template else None
        row: dict[str, Any] = {
            "position_id": pos.id,
            "key": mk.key,
            "key_id": mk.id,
            "location_code": pos.location_code,
            "location_name": pos.location_name,
            "page_code": pos.page_code,
            "constraint": {
                "container_width": pos.container_width,
                "max_lines": pos.max_lines,
                "allow_ellipsis": pos.allow_ellipsis,
                "always_visible": pos.always_visible,
                "list_item_count": pos.list_item_count,
                "constraint_revision": pos.constraint_revision,
            },
            "language": language,
            "translation_status": tr.status if tr else "empty",
            "source_revision": mk.current_revision,
            "variables": merged,
            "source_template": source_template,
            "target_template": target_template,
        }
        for side, template in (("source", source_template), ("target", target_template)):
            if template is None:
                row[f"{side}_text"] = None
                row[f"{side}_error"] = "无译稿，发布将回退原文"
                continue
            try:
                row[f"{side}_text"] = tpl.render(template, merged)
                row[f"{side}_error"] = None
            except (tpl.TemplateError, tpl.RenderError) as exc:
                row[f"{side}_text"] = None
                row[f"{side}_error"] = str(exc)
        items.append(row)
    return {"language": language, "variables": variables, "items": items}


# ---------- 测量上报与问题单 ----------

def _evaluate(pos: LayoutPosition, report: dict[str, Any]) -> tuple[bool, list[str]]:
    """按位置约束判定一次测量是否越界。返回 (通过, 问题说明)。"""
    findings = list(report.get("findings") or [])
    presentation = report["presentation"]
    clipped = bool(report["clipped"])
    line_count = int(report["line_count"])

    if presentation not in (PRESENTATION_FULL, PRESENTATION_WRAP, PRESENTATION_ELLIPSIS):
        findings.append(f"未知呈现方式 {presentation}")
    if line_count > pos.max_lines:
        findings.append(
            f"实际 {line_count} 行，超过位置允许的 {pos.max_lines} 行"
        )
    if clipped:
        if pos.always_visible:
            findings.append("常显内容（错误说明/金额单位等）被省略，设计标记为必须常显，禁止省略")
        elif not pos.allow_ellipsis:
            findings.append("内容被省略，但该位置未允许省略")
    if presentation == PRESENTATION_ELLIPSIS:
        if pos.always_visible:
            findings.append("该位置为常显内容，不能采用单行省略协议")
        elif not pos.allow_ellipsis:
            findings.append("该位置不允许省略，单行省略协议不可用")
        elif not report.get("full_text_focusable"):
            findings.append("省略后全文不能通过键盘聚焦查看（提示框/辅助名称缺全文）")
    if presentation == PRESENTATION_WRAP and line_count > pos.max_lines:
        findings.append("换行协议下实际行数仍超过允许行数")
    if report.get("tooltip_within_viewport") is False:
        findings.append("全文提示框超出视口，键盘/悬停用户无法看全")
    return (len(findings) == 0, findings)


def report_checks(db: Session, actor: str, reports: list[dict[str, Any]]) -> dict[str, Any]:
    if not reports:
        raise ServiceError(422, "核查批次为空")
    saved: list[dict[str, Any]] = []
    issue_ids: list[int] = []
    for r in reports:
        pos = _get_position(db, r["position_id"])
        language = r["language"]
        if language not in LANGUAGES:
            raise ServiceError(422, f"不支持的语言 {language}")
        if r["font_mode"] not in FONT_MODES:
            raise ServiceError(422, f"font_mode 只能是 {FONT_MODES}")
        mk = db.get(MessageKey, pos.key_id)
        tr = next((t for t in mk.translations if t.language == language), None)
        variables = r.get("variables") or {}
        h = content_hash(
            tr.target_template if tr and tr.target_template else None,
            mk.current_revision,
            variables,
            pos.constraint_revision,
            r["font_mode"],
            r.get("plural_branch"),
        )
        passed, findings = _evaluate(pos, r)
        chk = LayoutCheck(
            position_id=pos.id,
            key_id=mk.id,
            language=language,
            variables_json=_canonical_vars(variables),
            plural_branch=r.get("plural_branch"),
            rendered_text=r["rendered_text"],
            content_hash=h,
            source_revision=mk.current_revision,
            constraint_revision=pos.constraint_revision,
            font_mode=r["font_mode"],
            viewport_width=r["viewport_width"],
            container_width_px=r["container_width_px"],
            text_width_px=r["text_width_px"],
            line_count=r["line_count"],
            item_height_px=r["item_height_px"],
            presentation=r["presentation"],
            clipped=bool(r["clipped"]),
            passed=passed,
            findings_json=json.dumps(findings, ensure_ascii=False),
            checked_by=actor,
        )
        db.add(chk)
        db.flush()
        saved.append(serialize_check(chk, current=True))

        if passed:
            # 通过核查关闭问题单的三种情形：
            # 1) 同指纹复测通过；2) 问题单处于“改译/设计调整”等待态，新采用稿/新约束下已通过；
            # 3) 同变量、同复数分支，仅约束版本变化（设计按单调整宽度）后通过。
            # 其他变量集（如长姓名）开的问题单不会被短姓名核查顺手关闭。
            for issue in db.scalars(
                select(LayoutIssue).where(
                    LayoutIssue.position_id == pos.id,
                    LayoutIssue.language == language,
                    LayoutIssue.status.in_(BLOCKING_STATUSES),
                )
            ):
                same_vars = issue.measurement_json and json.loads(issue.measurement_json).get(
                    "variables"
                ) == variables
                same_branch = json.loads(issue.measurement_json or "{}").get(
                    "plural_branch"
                ) == r.get("plural_branch")
                width_matches = r["container_width_px"] == pos.container_width
                # 任何关单路径都要求测量宽度=设计宽度：拉宽容器测得的“通过”不能关闭窄位问题单。
                should_close = width_matches and (
                    issue.content_hash == h
                    or issue.status in (ISSUE_RETRANSLATE, ISSUE_DESIGN_CHANGE)
                    or (same_vars and same_branch)
                )
                if should_close:
                    issue.status = ISSUE_RESOLVED
                    issue.decided_by = actor
                    from datetime import datetime, timezone
                    issue.decided_at = datetime.now(timezone.utc)
                    log_event(db, actor, "layout.issue_resolve", issue.key,
                              f"issue={issue.id} location={pos.location_code} 重新核查通过")
        else:
            issue_ids.append(
                _open_or_update_issue(db, actor, pos, mk, tr, h, findings, r).id
            )
    log_event(db, actor, "layout.check_report", "",
              f"checks={len(saved)} new_or_open_issues={len(issue_ids)}")
    db.commit()
    return {"checks": saved, "issue_ids": issue_ids}


def _open_or_update_issue(db: Session, actor: str, pos: LayoutPosition, mk: MessageKey,
                          tr: Translation | None, h: str, findings: list[str],
                          report: dict[str, Any]) -> LayoutIssue:
    rev = db.scalar(
        select(KeyRevision).where(
            KeyRevision.key_id == mk.id, KeyRevision.revision == mk.current_revision
        )
    )
    existing = db.scalar(
        select(LayoutIssue).where(
            LayoutIssue.position_id == pos.id,
            LayoutIssue.language == report["language"],
            LayoutIssue.content_hash == h,
            LayoutIssue.status.in_(BLOCKING_STATUSES),
        )
    )
    measurement = {
        "font_mode": report["font_mode"],
        "viewport_width": report["viewport_width"],
        "container_width_px": report["container_width_px"],
        "text_width_px": report["text_width_px"],
        "line_count": report["line_count"],
        "item_height_px": report["item_height_px"],
        "presentation": report["presentation"],
        "clipped": report["clipped"],
        "full_text_focusable": report.get("full_text_focusable"),
        "list_item_count": report.get("list_item_count"),
        "visible_item_count": report.get("visible_item_count"),
        "tooltip_width_px": report.get("tooltip_width_px"),
        "tooltip_within_viewport": report.get("tooltip_within_viewport"),
        "variables": report.get("variables") or {},
        "plural_branch": report.get("plural_branch"),
    }
    reason = "；".join(findings)
    if existing:
        existing.reason = reason
        existing.measurement_json = json.dumps(measurement, ensure_ascii=False)
        log_event(db, actor, "layout.issue_update", existing.key,
                  f"issue={existing.id} 同指纹复测仍越界")
        return existing
    issue = LayoutIssue(
        position_id=pos.id,
        key_id=mk.id,
        language=report["language"],
        key=mk.key,
        location_code=pos.location_code,
        location_name=pos.location_name,
        source_revision=mk.current_revision,
        source_template=rev.source_template,
        target_template=tr.target_template if tr and tr.target_template else json.dumps("", ensure_ascii=False),
        constraint_revision=pos.constraint_revision,
        content_hash=h,
        reason=reason,
        measurement_json=json.dumps(measurement, ensure_ascii=False),
        status=ISSUE_OPEN,
    )
    db.add(issue)
    db.flush()
    log_event(db, actor, "layout.issue_open", mk.key,
              f"issue={issue.id} lang={report['language']} location={pos.location_code} {reason}")
    return issue


def decide_issue(db: Session, actor: str, issue_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    issue = db.get(LayoutIssue, issue_id)
    if not issue:
        raise ServiceError(404, "问题单不存在")
    if issue.status not in BLOCKING_STATUSES:
        raise ServiceError(409, f"问题单当前状态 {issue.status}，无需办理")
    action = payload["action"]
    from datetime import datetime, timezone
    if action == "retranslate":
        issue.status = ISSUE_RETRANSLATE
        issue.decided_by = actor
        issue.decided_at = datetime.now(timezone.utc)
        log_event(db, actor, "layout.issue_decide", issue.key,
                  f"issue={issue.id} 改译：{payload.get('comment', '')}")
    elif action == "design_change":
        issue.status = ISSUE_DESIGN_CHANGE
        issue.decided_by = actor
        issue.decided_at = datetime.now(timezone.utc)
        log_event(db, actor, "layout.issue_decide", issue.key,
                  f"issue={issue.id} 设计调整：{payload.get('comment', '')}")
    elif action == "accept":
        reason = (payload.get("acceptance_reason") or "").strip()
        evidence = (payload.get("evidence_note") or "").strip()
        if not reason:
            raise ServiceError(422, "有范围接受必须填写接受理由")
        if not evidence:
            raise ServiceError(422, "有范围接受必须附实际截图说明或可复现参数")
        issue.status = ISSUE_ACCEPTED
        issue.acceptance_reason = reason
        issue.evidence_note = evidence
        issue.decided_by = actor
        issue.decided_at = datetime.now(timezone.utc)
        log_event(db, actor, "layout.issue_accept", issue.key,
                  f"issue={issue.id} 理由={reason!r} 证据={evidence!r}（仅限本位置本指纹）")
    else:
        raise ServiceError(422, "action 只能是 retranslate / design_change / accept")
    db.commit()
    db.refresh(issue)
    return serialize_issue(issue, current=True)


def list_issues(db: Session, language: str | None = None,
                status: str | None = None) -> list[dict[str, Any]]:
    stmt = select(LayoutIssue).order_by(LayoutIssue.id.desc())
    if language:
        stmt = stmt.where(LayoutIssue.language == language)
    if status:
        stmt = stmt.where(LayoutIssue.status == status)
    out = []
    for issue in db.scalars(stmt):
        pos = db.get(LayoutPosition, issue.position_id)
        is_current = None
        if pos and not pos.is_deleted:
            measurement = json.loads(issue.measurement_json or "{}")
            is_current = issue.content_hash == current_hash(
                db, pos, issue.language,
                measurement.get("variables") or {},
                measurement.get("font_mode", "actual"),
                measurement.get("plural_branch"),
            )
        out.append(serialize_issue(issue, current=is_current))
    return out


def list_checks(db: Session, position_id: int | None = None,
                language: str | None = None) -> list[dict[str, Any]]:
    stmt = select(LayoutCheck).order_by(LayoutCheck.id.desc())
    if position_id:
        stmt = stmt.where(LayoutCheck.position_id == position_id)
    if language:
        stmt = stmt.where(LayoutCheck.language == language)
    out = []
    for chk in db.scalars(stmt.limit(200)):
        pos = db.get(LayoutPosition, chk.position_id)
        is_current = None
        if pos and not pos.is_deleted:
            is_current = chk.content_hash == current_hash(
                db, pos, chk.language, json.loads(chk.variables_json or "{}"),
                chk.font_mode, chk.plural_branch,
            )
        out.append(serialize_check(chk, current=is_current))
    return out


# ---------- 指纹漂移：自动重开 ----------

def _reopen_stale_issues(db: Session, positions: list[LayoutPosition],
                         reason_prefix: str = "内容指纹变化") -> int:
    """已结论问题单所依据的指纹不再是当前指纹时自动重开（接受不跨变更继承）。"""
    count = 0
    for pos in positions:
        for issue in db.scalars(
            select(LayoutIssue).where(
                LayoutIssue.position_id == pos.id,
                LayoutIssue.status.in_(STALE_REOPEN_STATUSES),
            )
        ):
            measurement = json.loads(issue.measurement_json or "{}")
            h = current_hash(
                db, pos, issue.language,
                measurement.get("variables") or {},
                measurement.get("font_mode", "actual"),
                measurement.get("plural_branch"),
            )
            if h != issue.content_hash:
                measurement = json.loads(issue.measurement_json or "{}")
                variables = measurement.get("variables") or {}
                branch = measurement.get("plural_branch")
                # 漂移时若该变量集/分支在设计宽度下已有“现行通过核查”，
                # 说明新采用稿已在同一位置重新核查通过：刷新指纹、保持结论，不重开。
                covered = any(
                    chk.passed
                    and chk.container_width_px == pos.container_width
                    and chk.plural_branch == branch
                    and json.loads(chk.variables_json or "{}") == variables
                    and chk.content_hash == h
                    for chk in db.scalars(
                        select(LayoutCheck).where(
                            LayoutCheck.position_id == pos.id,
                            LayoutCheck.language == issue.language,
                        )
                    )
                )
                if covered:
                    issue.content_hash = h
                    issue.constraint_revision = pos.constraint_revision
                    continue
                old_status = issue.status
                issue.status = ISSUE_OPEN
                issue.content_hash = h
                issue.constraint_revision = pos.constraint_revision
                issue.acceptance_reason = None
                issue.evidence_note = None
                issue.decided_by = None
                issue.decided_at = None
                count += 1
                log_event(
                    db, "system", "layout.issue_reopen", issue.key,
                    f"issue={issue.id} {old_status}->open（{reason_prefix}，旧截图/接受不再有效）",
                )
    return count


def synchronize(db: Session) -> int:
    """供上报/发布门禁调用：把所有指纹漂移的已结论问题单重开。"""
    positions = list(db.scalars(
        select(LayoutPosition).where(LayoutPosition.is_deleted == False)  # noqa: E712
    ))
    reopened = _reopen_stale_issues(db, positions)
    if reopened:
        db.commit()
    return reopened


# ---------- 发布门禁 ----------

def gate_status(db: Session, language: str) -> dict[str, Any]:
    """返回该语言每个位置的核查门禁状态。

    位置可发布条件：没有阻断态问题单，且存在当前指纹的通过核查，或存在当前指纹的有效接受。
    不同变量集（普通姓名/长姓名）、不同复数分支是不同指纹，各自闭环、互不冒充。
    """
    synchronize(db)
    stmt = select(LayoutPosition).where(LayoutPosition.is_deleted == False)  # noqa: E712
    rows: list[dict[str, Any]] = []
    blocking = 0
    for pos in db.scalars(stmt.order_by(LayoutPosition.id)):
        mk = db.get(MessageKey, pos.key_id)
        latest = db.scalar(
            select(LayoutCheck)
            .where(LayoutCheck.position_id == pos.id, LayoutCheck.language == language)
            .order_by(LayoutCheck.id.desc())
        )
        issues = list(db.scalars(
            select(LayoutIssue).where(
                LayoutIssue.position_id == pos.id, LayoutIssue.language == language
            )
        ))
        open_issues = [i for i in issues if i.status in BLOCKING_STATUSES]
        # 有效接受：接受所依据的指纹在其测量变量集下仍是当前指纹，且测量宽度=设计宽度。
        accepted_current = []
        for i in issues:
            if i.status != ISSUE_ACCEPTED:
                continue
            measurement = json.loads(i.measurement_json or "{}")
            h = current_hash(
                db, pos, language, measurement.get("variables") or {},
                measurement.get("font_mode", "actual"), measurement.get("plural_branch"),
            )
            if h == i.content_hash and (
                latest is not None and latest.container_width_px == pos.container_width
            ):
                accepted_current.append(i.id)
        # 当前通过核查：指纹现行、设计宽度下测量、判定通过。
        current_passing = [
            chk for chk in db.scalars(
                select(LayoutCheck).where(
                    LayoutCheck.position_id == pos.id, LayoutCheck.language == language
                )
            )
            if chk.passed and _is_check_current(db, pos, chk)
            and chk.container_width_px == pos.container_width
        ]
        ok = not open_issues and bool(current_passing or accepted_current)
        if not ok:
            blocking += 1
        rows.append({
            "position_id": pos.id,
            "key": mk.key,
            "location_code": pos.location_code,
            "location_name": pos.location_name,
            "ok": ok,
            "has_passing_current_check": bool(current_passing),
            "accepted_current": len(accepted_current),
            "open_issue_ids": [i.id for i in open_issues],
            "latest_check": serialize_check(latest, current=_is_check_current(db, pos, latest))
            if latest else None,
        })
    return {
        "language": language,
        "total_positions": len(rows),
        "blocking_positions": blocking,
        "releasable": blocking == 0,
        "positions": rows,
    }


def _is_check_current(db: Session, pos: LayoutPosition, chk: LayoutCheck) -> bool:
    return chk.content_hash == current_hash(
        db, pos, chk.language, json.loads(chk.variables_json or "{}"),
        chk.font_mode, chk.plural_branch,
    )


def assert_gate(db: Session, language: str) -> None:
    gate = gate_status(db, language)
    if not gate["releasable"]:
        detail = [
            f"{r['key']}@{r['location_code']}"
            for r in gate["positions"] if not r["ok"]
        ]
        raise ServiceError(
            409,
            "发布被界面适配核查门禁拦截：以下位置在当前采用稿上既无通过核查也无有效接受："
            + "、".join(detail[:20])
            + (f" 等 {len(detail)} 处" if len(detail) > 20 else ""),
        )
