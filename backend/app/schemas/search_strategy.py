"""AI Hot Radar - SearchStrategy Pydantic Schema"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.subscription import _normalize_str_list

# --- 受控常量 ---
MAX_SUBTOPICS = 20
MAX_QUERIES_PER_CATEGORY = 20
MAX_ENTITY_COUNT = 30
MAX_SUGGESTED_SOURCES = 10
VALID_SUGGESTED_SOURCES = {"twitter", "hackernews", "rss"}
VALID_MODEL_ROLES = {"fast", "analysis"}
MAX_ADDITIONAL_INSTRUCTION_LENGTH = 500


def _normalize_strategy_list(items: list[str] | None) -> list[str] | None:
    """标准化策略列表：去空、strip、去重。"""
    return _normalize_str_list(items)


def _validate_and_cap_list(
    items: list[str] | None,
    max_count: int,
    field_name: str,
) -> list[str] | None:
    """校验并限制列表数量。"""
    if items is None:
        return None
    cleaned = _normalize_strategy_list(items)
    if cleaned is None:
        return None
    if len(cleaned) > max_count:
        cleaned = cleaned[:max_count]
    return cleaned


# --- AI 结构化输出 Schema ---


class SearchStrategyGenerated(BaseModel):
    """AI 模型原始结构化输出校验。"""

    original_topic: str = Field(..., min_length=1, max_length=500)
    normalized_topic: str = Field(..., min_length=1, max_length=500)
    detected_language: str = Field(..., max_length=10)
    monitoring_intent: str = Field(..., max_length=50)
    entities: list[str] | None = Field(None, max_length=MAX_ENTITY_COUNT)
    subtopics: list[str] | None = Field(None, max_length=MAX_SUBTOPICS)
    synonyms: list[str] | None = Field(None)
    aliases: list[str] | None = Field(None)
    english_queries: list[str] | None = Field(None, max_length=MAX_QUERIES_PER_CATEGORY)
    chinese_queries: list[str] | None = Field(None, max_length=MAX_QUERIES_PER_CATEGORY)
    other_language_queries: list[str] | None = Field(None, max_length=MAX_QUERIES_PER_CATEGORY)
    exact_queries: list[str] | None = Field(None, max_length=MAX_QUERIES_PER_CATEGORY)
    broad_queries: list[str] | None = Field(None, max_length=MAX_QUERIES_PER_CATEGORY)
    negative_keywords: list[str] | None = Field(None)
    suggested_sources: list[str] | None = Field(None, max_length=MAX_SUGGESTED_SOURCES)
    ambiguities: list[str] | None = Field(None)
    split_recommended: bool = Field(False)
    split_suggestions: list[str] | None = Field(None)

    model_config = {"extra": "ignore"}

    @field_validator(
        "entities",
        "subtopics",
        "synonyms",
        "aliases",
        "english_queries",
        "chinese_queries",
        "other_language_queries",
        "exact_queries",
        "broad_queries",
        "negative_keywords",
        "ambiguities",
        "split_suggestions",
    )
    @classmethod
    def normalize_list_fields(cls, v: list[str] | None) -> list[str] | None:
        return _normalize_strategy_list(v)

    @field_validator("suggested_sources")
    @classmethod
    def validate_sources(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        cleaned = _normalize_strategy_list(v)
        if cleaned is None:
            return None
        # 只保留有效数据源
        return [s for s in cleaned if s.lower() in VALID_SUGGESTED_SOURCES]


# --- API Schema ---


class SearchStrategyGenerateRequest(BaseModel):
    """策略生成请求"""

    model_role: str = Field("fast", description="模型角色: fast / analysis")
    force_regenerate: bool = Field(False, description="强制重新生成（即使已有 active 策略）")
    additional_instruction: str | None = Field(None, max_length=MAX_ADDITIONAL_INSTRUCTION_LENGTH)

    @field_validator("model_role")
    @classmethod
    def validate_model_role(cls, v: str) -> str:
        if v not in VALID_MODEL_ROLES:
            raise ValueError(f"model_role must be one of {sorted(VALID_MODEL_ROLES)}")
        return v


class SearchStrategyGenerateResponse(BaseModel):
    """策略生成响应"""

    strategy: "SearchStrategyRead"
    generated: bool = Field(True, description="是否实际调用了 AI 生成")


class SearchStrategyRead(BaseModel):
    """策略读取响应"""

    id: UUID
    subscription_id: UUID
    version: int
    detected_language: str | None
    normalized_topic: str | None
    monitoring_intent: str | None
    entities: list[str] | None
    subtopics: list[str] | None
    synonyms: list[str] | None
    aliases: list[str] | None
    english_queries: list[str] | None
    chinese_queries: list[str] | None
    other_language_queries: list[str] | None
    exact_queries: list[str] | None
    broad_queries: list[str] | None
    negative_keywords: list[str] | None
    suggested_sources: list[str] | None
    ambiguities: list[str] | None
    split_recommended: bool
    split_suggestions: list[str] | None
    is_active: bool
    generated_by_model: str | None
    generated_at: datetime
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class SearchStrategyUpdate(BaseModel):
    """策略编辑请求（用户手动编辑）"""

    normalized_topic: str | None = Field(None, min_length=1, max_length=500)
    monitoring_intent: str | None = Field(None, max_length=50)
    entities: list[str] | None = Field(None, max_length=MAX_ENTITY_COUNT)
    subtopics: list[str] | None = Field(None, max_length=MAX_SUBTOPICS)
    synonyms: list[str] | None = Field(None)
    aliases: list[str] | None = Field(None)
    english_queries: list[str] | None = Field(None, max_length=MAX_QUERIES_PER_CATEGORY)
    chinese_queries: list[str] | None = Field(None, max_length=MAX_QUERIES_PER_CATEGORY)
    other_language_queries: list[str] | None = Field(None, max_length=MAX_QUERIES_PER_CATEGORY)
    exact_queries: list[str] | None = Field(None, max_length=MAX_QUERIES_PER_CATEGORY)
    broad_queries: list[str] | None = Field(None, max_length=MAX_QUERIES_PER_CATEGORY)
    negative_keywords: list[str] | None = Field(None)
    suggested_sources: list[str] | None = Field(None, max_length=MAX_SUGGESTED_SOURCES)
    ambiguities: list[str] | None = Field(None)
    split_recommended: bool | None = None
    split_suggestions: list[str] | None = Field(None)

    @field_validator(
        "entities",
        "subtopics",
        "synonyms",
        "aliases",
        "english_queries",
        "chinese_queries",
        "other_language_queries",
        "exact_queries",
        "broad_queries",
        "negative_keywords",
        "ambiguities",
        "split_suggestions",
    )
    @classmethod
    def normalize_list_fields(cls, v: list[str] | None) -> list[str] | None:
        return _normalize_strategy_list(v)

    @field_validator("suggested_sources")
    @classmethod
    def validate_sources(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        cleaned = _normalize_strategy_list(v)
        if cleaned is None:
            return None
        return [s for s in cleaned if s.lower() in VALID_SUGGESTED_SOURCES]

    @model_validator(mode="after")
    def check_has_updates(self) -> "SearchStrategyUpdate":
        """确保至少有一个字段被设置"""
        if all(v is None for v in self.model_dump().values()):
            raise ValueError("At least one field must be provided for update")
        return self


class SearchStrategyListResponse(BaseModel):
    """策略列表响应"""

    items: list[SearchStrategyRead]
    page: int
    page_size: int
    total: int
    total_pages: int
