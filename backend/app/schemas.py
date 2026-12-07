"""请求/响应模式。模板字段统一接收“已 JSON 解析”的 Python 对象（字符串或对象）。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    username: str
    password: str


class UserOut(BaseModel):
    id: int
    username: str
    display_name: str
    role: str


class KeyCreateIn(BaseModel):
    key: str
    page_code: str
    context_tag: str
    description: str = ""
    sample_data: dict[str, Any] = Field(default_factory=dict)
    source_template: Any  # JSON 字符串或复数对象


class KeyUpdateIn(BaseModel):
    description: str | None = None
    sample_data: dict[str, Any] | None = None
    source_template: Any | None = None
    context_tag: str | None = None
    page_code: str | None = None


class KeyOut(BaseModel):
    id: int
    key: str
    page_code: str
    page_name: str
    context_tag: str
    description: str
    sample_data: dict[str, Any]
    source_template: Any
    current_revision: int
    is_deleted: bool


class TranslationIn(BaseModel):
    target_template: Any


class TranslationOut(BaseModel):
    id: int
    key_id: int
    key: str
    page_code: str
    context_tag: str
    language: str
    target_template: Any | None
    status: str
    source_revision: int
    current_revision: int
    stale: bool
    suggested: bool
    last_translator: str | None
    last_reviewer: str | None
    source_template: Any
    sample_data: dict[str, Any]


class ReviewIn(BaseModel):
    comment: str = ""


class PrefillIn(BaseModel):
    language: str
    strategy: str  # cross_context / context_bound


class PrefillResult(BaseModel):
    strategy: str
    suggested: int
    skipped_already_filled: int
    suggestions: list[dict[str, Any]]


class RenderIn(BaseModel):
    template: Any
    variables: dict[str, Any] = Field(default_factory=dict)


class ReleaseCreateIn(BaseModel):
    language: str


class ReleaseItemOut(BaseModel):
    key: str
    page_code: str
    context_tag: str
    source_revision: int
    source_template: Any
    target_template: Any
    is_fallback: bool
    reviewer: str | None


class ReleaseOut(BaseModel):
    id: int
    batch_no: str
    language: str
    total_keys: int
    translated_count: int
    fallback_count: int
    created_by: str
    created_at: str
    items: list[ReleaseItemOut]


class EventOut(BaseModel):
    id: int
    actor: str
    action: str
    target: str
    detail: str
    created_at: str


# ---------- 本地化界面适配核查 ----------

class PositionIn(BaseModel):
    key: str
    location_code: str
    location_name: str
    page_code: str
    container_width: int = Field(gt=0)
    max_lines: int = Field(ge=1, le=4)
    allow_ellipsis: bool = False
    always_visible: bool = False
    list_item_count: int = Field(default=1, ge=1, le=200)
    note: str = ""


class PositionUpdateIn(BaseModel):
    location_name: str | None = None
    container_width: int | None = Field(default=None, gt=0)
    max_lines: int | None = Field(default=None, ge=1, le=4)
    allow_ellipsis: bool | None = None
    always_visible: bool | None = None
    list_item_count: int | None = Field(default=None, ge=1, le=200)
    note: str | None = None


class CheckReportIn(BaseModel):
    position_id: int
    language: str
    variables: dict[str, Any] = Field(default_factory=dict)
    plural_branch: str | None = None
    rendered_text: str
    font_mode: str  # actual / mono8
    viewport_width: int = Field(gt=0)
    container_width_px: int = Field(gt=0)
    text_width_px: int = Field(ge=0)
    line_count: int = Field(ge=1)
    item_height_px: int = Field(gt=0)
    presentation: str  # full / wrap / ellipsis
    clipped: bool = False
    full_text_focusable: bool = False
    list_item_count: int | None = Field(default=None, ge=0)
    visible_item_count: int | None = Field(default=None, ge=0)
    tooltip_width_px: int | None = Field(default=None, ge=0)
    tooltip_within_viewport: bool | None = None
    findings: list[str] = Field(default_factory=list)


class CheckBatchIn(BaseModel):
    checks: list[CheckReportIn]


class IssueDecisionIn(BaseModel):
    action: str  # retranslate / design_change / accept
    comment: str = ""
    acceptance_reason: str = ""
    evidence_note: str = ""
