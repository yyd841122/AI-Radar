"""AI Hot Radar - Scoring Rules

确定性评分规则常量：权重、阈值、归一化参数。
所有评分统一 0.0 ~ 100.0 范围。
"""


# ============================================================
# 通用范围
# ============================================================

SCORE_MIN = 0.0
SCORE_MAX = 100.0


# ============================================================
# Priority 权重（PRD §9.3）
# ============================================================

PRIORITY_WEIGHT_RELEVANCE = 0.30
PRIORITY_WEIGHT_CONFIDENCE = 0.25
PRIORITY_WEIGHT_HEAT = 0.25
PRIORITY_WEIGHT_FRESHNESS = 0.20

# 确保权重总和为 1
assert (
    abs(PRIORITY_WEIGHT_RELEVANCE + PRIORITY_WEIGHT_CONFIDENCE + PRIORITY_WEIGHT_HEAT + PRIORITY_WEIGHT_FRESHNESS - 1.0)
    < 1e-9
), "Priority weights must sum to 1.0"


# ============================================================
# Relevance 权重
# ============================================================

# 规则评分：不调用 AI，将 AI 权重重新分配
RELEVANCE_WEIGHT_KEYWORD_MATCH = 0.50  # PRD 原始 40% + AI 40% → 50%
RELEVANCE_WEIGHT_ENTITY_MATCH = 0.30  # PRD 原始 20% + 部分 AI → 30%
RELEVANCE_WEIGHT_NEGATIVE_PENALTY = 0.20  # 负面关键词惩罚

# 关键词匹配
RELEVANCE_EXACT_TITLE_BONUS = 20.0  # 标题中命中 exact query 的额外加分
RELEVANCE_TITLE_HIT_MULTIPLIER = 1.5  # 标题命中的倍率
RELEVANCE_CONTENT_HIT_MULTIPLIER = 1.0  # 正文命中的倍率
RELEVANCE_NEGATIVE_PENALTY = 30.0  # 每个 negative keyword 命中扣分


# ============================================================
# Confidence 权重
# ============================================================

# PRD: source_type 25%, has_official 20%, multi_source 25%,
#      field_completeness 20%, cross_validation 10% (AI 10% → redistribute)
CONFIDENCE_WEIGHT_SOURCE_TYPE = 0.25
CONFIDENCE_WEIGHT_HAS_OFFICIAL = 0.20
CONFIDENCE_WEIGHT_MULTI_SOURCE = 0.25
CONFIDENCE_WEIGHT_FIELD_COMPLETENESS = 0.20
CONFIDENCE_WEIGHT_CROSS_VALIDATION = 0.10

# Source type base scores (keys must match SourceType StrEnum values: lowercase)
SOURCE_TYPE_SCORE: dict[str, float] = {
    "blog": 70.0,  # RSS/官方博客
    "news": 65.0,  # 新闻
    "forum": 50.0,  # HN 等论坛讨论
    "social": 35.0,  # Twitter 等社交媒体
    "code": 55.0,  # GitHub 等代码平台
    "search": 40.0,  # 搜索引擎
}

# 来源数量阶梯
SINGLE_SOURCE_BONUS = 0.0
TWO_THREE_SOURCE_BONUS = 20.0
FOUR_PLUS_SOURCE_BONUS = 30.0

# 官方来源加分
HAS_OFFICIAL_BONUS = 30.0

# 字段完整度
FIELD_COMPLETENESS_WEIGHTS: dict[str, float] = {
    "title": 0.25,
    "content": 0.20,
    "source_url": 0.20,
    "published_at": 0.20,
    "author_name": 0.15,
}


# ============================================================
# Heat 权重
# ============================================================

# PRD: engagement 40%, source_count 30%, growth_speed 20%, AI 10%
# 规则评分：growth + AI redistribute → engagement 55%, source_count 45%
HEAT_WEIGHT_ENGAGEMENT = 0.55
HEAT_WEIGHT_SOURCE_COUNT = 0.45

# 对数归一化缩放因子
ENGAGEMENT_LOG_SCALE_TWITTER = 15.0  # log(1+x)*scale → Twitter 范围较大
ENGAGEMENT_LOG_SCALE_HN = 20.0  # HN 范围较小

# Twitter 各指标权重
TWITTER_ENGAGEMENT_WEIGHTS: dict[str, float] = {
    "view_count": 0.10,
    "like_count": 0.25,
    "retweet_count": 0.25,
    "reply_count": 0.15,
    "quote_count": 0.15,
    "bookmark_count": 0.10,
}

# HN 各指标权重
HN_ENGAGEMENT_WEIGHTS: dict[str, float] = {
    "points": 0.60,
    "num_comments": 0.40,
}

# RSS 无互动时基础值
RSS_BASE_ENGAGEMENT_SCORE = 5.0

# source_count 阶梯（PRD §9.3）
SOURCE_COUNT_SCORE_1 = 10.0
SOURCE_COUNT_SCORE_2_3 = 20.0
SOURCE_COUNT_SCORE_4_PLUS = 30.0


# ============================================================
# Freshness 阈值（PRD §9.3）
# ============================================================

# 时间窗口与对应分数
FRESHNESS_TIERS: list[tuple[float, float]] = [
    (1.0, 100.0),  # < 1 小时
    (6.0, 80.0),  # < 6 小时
    (24.0, 60.0),  # < 24 小时
    (72.0, 40.0),  # < 72 小时
    (168.0, 20.0),  # < 7 天
]

# 超过 7 天的基础分
FRESHNESS_MIN_SCORE = 10.0

# Freshness 权重：发布时间 70%，首次报道 30%
FRESHNESS_WEIGHT_PUBLISH_TIME = 0.70
FRESHNESS_WEIGHT_FIRST_REPORT = 0.30


# ============================================================
# VerificationStatus 映射（PRD §9.4）
# ============================================================

VERIFICATION_CONFIRMED_MIN_CONFIDENCE = 80.0
VERIFICATION_LIKELY_TRUE_MIN_CONFIDENCE = 60.0
VERIFICATION_LIKELY_TRUE_MIN_SOURCES = 2
VERIFICATION_NEEDS_MIN_CONFIDENCE = 40.0
# confidence < 40 → suspicious


# ============================================================
# 归一化与安全
# ============================================================

import math  # noqa: E402


def clamp_score(value: float) -> float:
    """将评分限制在 [SCORE_MIN, SCORE_MAX] 范围。"""
    return max(SCORE_MIN, min(SCORE_MAX, value))


def safe_log_normalize(value: float, scale: float) -> float:
    """对数归一化：log(1 + value) * scale，结果 clamp 到 [0, 100]。"""
    if value <= 0 or scale <= 0:
        return SCORE_MIN
    return clamp_score(math.log1p(value) * scale)
