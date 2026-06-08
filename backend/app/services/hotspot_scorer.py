"""AI Hot Radar - Hotspot Scorer

确定性规则驱动的热点事件五维评分服务。

评分维度：relevance, confidence, heat, freshness, priority
评分范围：0.0 ~ 100.0
不调用 OpenRouter、Embedding 或外部网络。
"""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.data_source import DataSource
from app.models.enums import VerificationStatus
from app.models.hotspot_event import HotspotEvent
from app.models.hotspot_source import HotspotSource
from app.models.match import SubscriptionMatch
from app.models.raw_content import RawContent
from app.models.search_strategy import SearchStrategy
from app.services.scoring_rules import (
    CONFIDENCE_WEIGHT_CROSS_VALIDATION,
    CONFIDENCE_WEIGHT_FIELD_COMPLETENESS,
    CONFIDENCE_WEIGHT_HAS_OFFICIAL,
    CONFIDENCE_WEIGHT_MULTI_SOURCE,
    CONFIDENCE_WEIGHT_SOURCE_TYPE,
    ENGAGEMENT_LOG_SCALE_HN,
    ENGAGEMENT_LOG_SCALE_TWITTER,
    FIELD_COMPLETENESS_WEIGHTS,
    FOUR_PLUS_SOURCE_BONUS,
    FRESHNESS_MIN_SCORE,
    FRESHNESS_TIERS,
    FRESHNESS_WEIGHT_FIRST_REPORT,
    FRESHNESS_WEIGHT_PUBLISH_TIME,
    HAS_OFFICIAL_BONUS,
    HEAT_WEIGHT_ENGAGEMENT,
    HEAT_WEIGHT_SOURCE_COUNT,
    HN_ENGAGEMENT_WEIGHTS,
    PRIORITY_WEIGHT_CONFIDENCE,
    PRIORITY_WEIGHT_FRESHNESS,
    PRIORITY_WEIGHT_HEAT,
    PRIORITY_WEIGHT_RELEVANCE,
    RELEVANCE_CONTENT_HIT_MULTIPLIER,
    RELEVANCE_EXACT_TITLE_BONUS,
    RELEVANCE_NEGATIVE_PENALTY,
    RELEVANCE_TITLE_HIT_MULTIPLIER,
    RELEVANCE_WEIGHT_ENTITY_MATCH,
    RELEVANCE_WEIGHT_KEYWORD_MATCH,
    RELEVANCE_WEIGHT_NEGATIVE_PENALTY,
    RSS_BASE_ENGAGEMENT_SCORE,
    SCORE_MIN,
    SOURCE_COUNT_SCORE_1,
    SOURCE_COUNT_SCORE_2_3,
    SOURCE_COUNT_SCORE_4_PLUS,
    SOURCE_TYPE_SCORE,
    TWITTER_ENGAGEMENT_WEIGHTS,
    TWO_THREE_SOURCE_BONUS,
    VERIFICATION_CONFIRMED_MIN_CONFIDENCE,
    VERIFICATION_LIKELY_TRUE_MIN_CONFIDENCE,
    VERIFICATION_LIKELY_TRUE_MIN_SOURCES,
    VERIFICATION_NEEDS_MIN_CONFIDENCE,
    clamp_score,
    safe_log_normalize,
)
from app.services.text_similarity import extract_keywords

logger = logging.getLogger(__name__)


@dataclass
class ScoreExplanation:
    """单个维度的评分解释。"""

    score: float
    components: dict[str, float] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)


@dataclass
class HotspotScoreResult:
    """五维评分结果。"""

    relevance: ScoreExplanation = field(default_factory=lambda: ScoreExplanation(score=0.0))
    confidence: ScoreExplanation = field(default_factory=lambda: ScoreExplanation(score=0.0))
    heat: ScoreExplanation = field(default_factory=lambda: ScoreExplanation(score=0.0))
    freshness: ScoreExplanation = field(default_factory=lambda: ScoreExplanation(score=0.0))
    priority: ScoreExplanation = field(default_factory=lambda: ScoreExplanation(score=0.0))
    verification_status: VerificationStatus = VerificationStatus.NEEDS_VERIFICATION

    @property
    def all_scores(self) -> dict[str, float]:
        return {
            "relevance": self.relevance.score,
            "confidence": self.confidence.score,
            "heat": self.heat.score,
            "freshness": self.freshness.score,
            "priority": self.priority.score,
        }


class HotspotScorer:
    """基于确定性规则的热点事件评分服务。"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def score_event(
        self,
        event_id: uuid.UUID,
        subscription_id: uuid.UUID,
    ) -> HotspotScoreResult:
        """对单个 HotspotEvent 执行五维评分。

        Args:
            event_id: HotspotEvent ID。
            subscription_id: 用于计算相关性的订阅 ID。

        Returns:
            HotspotScoreResult 包含五维评分和解释。
        """
        # 1. 加载事件
        event = await self._get_event(event_id)
        if event is None:
            return HotspotScoreResult()

        # 2. 加载关联数据
        raw_contents, data_sources = await self._load_event_data(event_id)
        strategy = await self._load_strategy(subscription_id)

        # 3. 计算五维评分
        relevance = self._compute_relevance(event, raw_contents, strategy)
        confidence = self._compute_confidence(event, raw_contents, data_sources)
        heat = self._compute_heat(raw_contents, event)
        freshness = self._compute_freshness(event)
        priority = self._compute_priority(relevance.score, confidence.score, heat.score, freshness.score)
        verification = self._determine_verification(confidence.score, event, raw_contents)

        result = HotspotScoreResult(
            relevance=relevance,
            confidence=confidence,
            heat=heat,
            freshness=freshness,
            priority=priority,
            verification_status=verification,
        )

        # 4. 持久化到 HotspotEvent
        self._update_event(event, result)

        # 5. 更新 SubscriptionMatch
        await self._update_subscription_match(subscription_id, event_id, result)

        await self.session.flush()
        return result

    # ============================================================
    # 数据加载
    # ============================================================

    async def _get_event(self, event_id: uuid.UUID) -> HotspotEvent | None:
        stmt = select(HotspotEvent).where(HotspotEvent.id == event_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def _load_event_data(self, event_id: uuid.UUID) -> tuple[list[RawContent], dict[uuid.UUID, DataSource]]:
        """加载事件关联的 RawContent 和 DataSource。"""
        # 获取所有 HotspotSource → RawContent
        stmt = (
            select(RawContent)
            .join(HotspotSource, HotspotSource.raw_content_id == RawContent.id)
            .where(HotspotSource.hotspot_event_id == event_id)
        )
        result = await self.session.execute(stmt)
        raw_contents = list(result.scalars().all())

        # 获取涉及的 DataSource
        source_ids = {rc.source_id for rc in raw_contents}
        data_sources: dict[uuid.UUID, DataSource] = {}
        if source_ids:
            ds_stmt = select(DataSource).where(DataSource.id.in_(source_ids))
            ds_result = await self.session.execute(ds_stmt)
            for ds in ds_result.scalars().all():
                data_sources[ds.id] = ds

        return raw_contents, data_sources

    async def _load_strategy(self, subscription_id: uuid.UUID) -> SearchStrategy | None:
        stmt = select(SearchStrategy).where(
            SearchStrategy.subscription_id == subscription_id,
            SearchStrategy.is_active == True,  # noqa: E712
        )
        result = await self.session.execute(stmt)
        strategies = list(result.scalars().all())
        return strategies[0] if strategies else None

    # ============================================================
    # 一、Relevance 相关性
    # ============================================================

    def _compute_relevance(
        self,
        event: HotspotEvent,
        raw_contents: list[RawContent],
        strategy: SearchStrategy | None,
    ) -> ScoreExplanation:
        """计算相关性评分。"""
        components: dict[str, float] = {}
        reasons: list[str] = []

        if strategy is None:
            return ScoreExplanation(
                score=50.0,
                components={"fallback": 50.0},
                reasons=["No active strategy, using baseline relevance"],
            )

        # 提取查询关键词
        exact_queries = self._extract_queries(strategy.exact_queries)
        broad_queries = self._extract_queries(strategy.broad_queries)
        english_queries = self._extract_queries(strategy.english_queries)
        negative_keywords = self._extract_queries(strategy.negative_keywords)

        all_queries = exact_queries + broad_queries + english_queries
        if not all_queries:
            return ScoreExplanation(
                score=50.0,
                components={"fallback": 50.0},
                reasons=["No queries defined, using baseline"],
            )

        # 收集文本
        title = (event.title or "").lower()
        titles = [(rc.title or "").lower() for rc in raw_contents]
        contents = [(rc.content_excerpt or rc.content or "").lower() for rc in raw_contents]

        # 1. 关键词匹配度
        keyword_score = self._compute_keyword_score(all_queries, exact_queries, title, titles, contents)
        components["keyword_match"] = keyword_score

        # 2. 实体匹配
        entity_score = self._compute_entity_score(title, titles, contents)
        components["entity_match"] = entity_score

        # 3. 负面关键词惩罚
        negative_score = self._compute_negative_score(negative_keywords, title, titles, contents)
        components["negative_penalty"] = negative_score

        # 加权计算
        raw_score = (
            keyword_score * RELEVANCE_WEIGHT_KEYWORD_MATCH
            + entity_score * RELEVANCE_WEIGHT_ENTITY_MATCH
            - negative_score * RELEVANCE_WEIGHT_NEGATIVE_PENALTY
        )
        score = clamp_score(raw_score)

        if keyword_score > 60:
            reasons.append(f"High keyword match ({keyword_score:.0f})")
        if negative_score > 0:
            reasons.append(f"Negative keyword penalty ({negative_score:.0f})")
        if score < 30:
            reasons.append("Low topic relevance")

        return ScoreExplanation(score=score, components=components, reasons=reasons)

    def _compute_keyword_score(
        self,
        all_queries: list[str],
        exact_queries: list[str],
        event_title: str,
        titles: list[str],
        contents: list[str],
    ) -> float:
        """计算关键词匹配分数。"""
        if not all_queries:
            return 50.0

        all_lower = [q.lower() for q in all_queries]
        exact_lower = [q.lower() for q in exact_queries]
        total_queries = len(all_lower)
        title_hits = 0
        content_hits = 0
        exact_title_hits = 0

        for q in all_lower:
            # 检查事件标题
            if q in event_title:
                title_hits += 1
                if q in exact_lower:
                    exact_title_hits += 1
                continue
            # 检查 RawContent 标题
            found_in_title = any(q in t for t in titles)
            if found_in_title:
                title_hits += 1
                if q in exact_lower:
                    exact_title_hits += 1
                continue
            # 检查正文
            if any(q in c for c in contents):
                content_hits += 1

        # 命中率
        title_weighted = title_hits * RELEVANCE_TITLE_HIT_MULTIPLIER
        content_weighted = content_hits * RELEVANCE_CONTENT_HIT_MULTIPLIER
        hit_rate = (title_weighted + content_weighted) / total_queries
        base_score = min(100.0, hit_rate * 100.0)

        # Exact query 标题命中额外加分
        exact_bonus = exact_title_hits * RELEVANCE_EXACT_TITLE_BONUS / max(1, len(exact_lower))

        return clamp_score(base_score + exact_bonus)

    def _compute_entity_score(
        self,
        event_title: str,
        titles: list[str],
        contents: list[str],
    ) -> float:
        """计算实体匹配分数（基于关键词提取重叠）。"""
        event_keywords = extract_keywords(event_title, None)
        if not event_keywords:
            return 50.0

        all_text = " ".join(titles + contents)
        content_keywords = extract_keywords(None, all_text)
        if not content_keywords:
            return 20.0

        overlap = len(event_keywords & content_keywords) / max(1, len(event_keywords))
        return clamp_score(overlap * 100.0)

    def _compute_negative_score(
        self,
        negative_keywords: list[str],
        event_title: str,
        titles: list[str],
        contents: list[str],
    ) -> float:
        """计算负面关键词惩罚（0 表示无惩罚）。"""
        if not negative_keywords:
            return 0.0

        neg_lower = [k.lower() for k in negative_keywords]
        hits = 0
        all_text = event_title + " " + " ".join(titles) + " " + " ".join(contents)
        for kw in neg_lower:
            if kw in all_text:
                hits += 1

        return min(100.0, hits * RELEVANCE_NEGATIVE_PENALTY)

    # ============================================================
    # 二、Confidence 可信度
    # ============================================================

    def _compute_confidence(
        self,
        event: HotspotEvent,
        raw_contents: list[RawContent],
        data_sources: dict[uuid.UUID, DataSource],
    ) -> ScoreExplanation:
        """计算可信度评分。"""
        components: dict[str, float] = {}
        reasons: list[str] = []

        # 1. 来源类型得分
        source_type_score = self._compute_source_type_score(raw_contents, data_sources)
        components["source_type"] = source_type_score

        # 2. 官方来源加分
        has_official = any(rc.is_official for rc in raw_contents)
        official_base = 50.0 if has_official else 20.0
        official_score = clamp_score(official_base + (HAS_OFFICIAL_BONUS if has_official else 0.0))
        components["has_official"] = official_score
        if has_official:
            reasons.append("Has official source(s)")

        # 3. 多源验证
        multi_source_score = self._compute_multi_source_score(event.source_count)
        components["multi_source"] = multi_source_score
        if event.source_count >= 2:
            reasons.append(f"{event.source_count} independent sources")

        # 4. 字段完整度
        completeness_score = self._compute_field_completeness(raw_contents)
        components["field_completeness"] = completeness_score

        # 5. 交叉验证（多源 + 官方）
        cross_score = 0.0
        if has_official and event.source_count >= 2:
            cross_score = 80.0
            reasons.append("Cross-validated with official + independent sources")
        elif event.source_count >= 3:
            cross_score = 60.0
            reasons.append("Multiple independent sources")
        elif event.source_count >= 2:
            cross_score = 40.0
        else:
            cross_score = 20.0
        components["cross_validation"] = cross_score

        raw_score = (
            source_type_score * CONFIDENCE_WEIGHT_SOURCE_TYPE
            + official_score * CONFIDENCE_WEIGHT_HAS_OFFICIAL
            + multi_source_score * CONFIDENCE_WEIGHT_MULTI_SOURCE
            + completeness_score * CONFIDENCE_WEIGHT_FIELD_COMPLETENESS
            + cross_score * CONFIDENCE_WEIGHT_CROSS_VALIDATION
        )
        score = clamp_score(raw_score)

        return ScoreExplanation(score=score, components=components, reasons=reasons)

    def _compute_source_type_score(
        self,
        raw_contents: list[RawContent],
        data_sources: dict[uuid.UUID, DataSource],
    ) -> float:
        """计算基于来源类型的得分。"""
        if not raw_contents:
            return 20.0

        scores = []
        for rc in raw_contents:
            ds = data_sources.get(rc.source_id)
            if ds:
                base = SOURCE_TYPE_SCORE.get(ds.source_type.value, 40.0)
                # trust_level 归一化：0-100 映射到 0-20 的调节
                trust_mod = (ds.trust_level - 50) * 0.2  # default 50 → 0
                scores.append(clamp_score(base + trust_mod))
            else:
                scores.append(SOURCE_TYPE_SCORE.get(rc.source_type or "SOCIAL", 40.0))

        return sum(scores) / len(scores) if scores else 20.0

    def _compute_multi_source_score(self, source_count: int) -> float:
        """计算多源验证分数。"""
        if source_count >= 4:
            return 80.0 + FOUR_PLUS_SOURCE_BONUS * 0.5
        elif source_count >= 2:
            return 50.0 + TWO_THREE_SOURCE_BONUS * 0.5
        else:
            return 30.0

    def _compute_field_completeness(self, raw_contents: list[RawContent]) -> float:
        """计算字段完整度分数。"""
        if not raw_contents:
            return 0.0

        total_score = 0.0
        for rc in raw_contents:
            rc_score = 0.0
            for field_name, weight in FIELD_COMPLETENESS_WEIGHTS.items():
                value = getattr(rc, field_name, None)
                if value:
                    rc_score += weight * 100.0
            total_score += rc_score

        return total_score / len(raw_contents)

    # ============================================================
    # 三、Heat 热度
    # ============================================================

    def _compute_heat(
        self,
        raw_contents: list[RawContent],
        event: HotspotEvent,
    ) -> ScoreExplanation:
        """计算热度评分。"""
        components: dict[str, float] = {}
        reasons: list[str] = []

        # 1. 互动指标得分
        engagement_score = self._compute_engagement_score(raw_contents)
        components["engagement"] = engagement_score

        # 2. 来源数量得分
        source_count_score = self._compute_source_count_heat_score(event.source_count)
        components["source_count"] = source_count_score

        raw_score = engagement_score * HEAT_WEIGHT_ENGAGEMENT + source_count_score * HEAT_WEIGHT_SOURCE_COUNT
        score = clamp_score(raw_score)

        if engagement_score > 50:
            reasons.append(f"High engagement ({engagement_score:.0f})")
        if event.source_count >= 3:
            reasons.append(f"Covered by {event.source_count} sources")

        return ScoreExplanation(score=score, components=components, reasons=reasons)

    def _compute_engagement_score(self, raw_contents: list[RawContent]) -> float:
        """计算各来源互动指标的归一化得分。"""
        if not raw_contents:
            return SCORE_MIN

        platform_scores: list[float] = []
        for rc in raw_contents:
            metrics = rc.engagement_metrics
            if not metrics:
                # RSS 等无互动来源
                platform_scores.append(RSS_BASE_ENGAGEMENT_SCORE)
                continue

            # 判断来源类型并计算
            ds_source_type = (rc.source_type or "social").lower()
            if ds_source_type == "social":
                score = self._score_twitter_engagement(metrics)
            elif ds_source_type == "forum":
                score = self._score_hn_engagement(metrics)
            else:
                score = RSS_BASE_ENGAGEMENT_SCORE

            platform_scores.append(score)

        # 取所有来源中的最高互动分
        return max(platform_scores) if platform_scores else SCORE_MIN

    def _score_twitter_engagement(self, metrics: dict) -> float:
        """Twitter 互动指标归一化。"""
        weighted_sum = 0.0
        for key, weight in TWITTER_ENGAGEMENT_WEIGHTS.items():
            val = metrics.get(key, 0)
            if isinstance(val, (int, float)) and val > 0:
                weighted_sum += val * weight

        return safe_log_normalize(weighted_sum, ENGAGEMENT_LOG_SCALE_TWITTER)

    def _score_hn_engagement(self, metrics: dict) -> float:
        """HN 互动指标归一化。"""
        weighted_sum = 0.0
        for key, weight in HN_ENGAGEMENT_WEIGHTS.items():
            val = metrics.get(key, 0)
            if isinstance(val, (int, float)) and val > 0:
                weighted_sum += val * weight

        return safe_log_normalize(weighted_sum, ENGAGEMENT_LOG_SCALE_HN)

    def _compute_source_count_heat_score(self, source_count: int) -> float:
        """来源数量热度阶梯。"""
        if source_count >= 4:
            return SOURCE_COUNT_SCORE_4_PLUS
        elif source_count >= 2:
            return SOURCE_COUNT_SCORE_2_3
        else:
            return SOURCE_COUNT_SCORE_1

    # ============================================================
    # 四、Freshness 新鲜度
    # ============================================================

    def _compute_freshness(self, event: HotspotEvent) -> ScoreExplanation:
        """计算新鲜度评分。"""
        components: dict[str, float] = {}
        reasons: list[str] = []

        now = datetime.now(UTC)

        # 发布时间分数
        publish_score = FRESHNESS_MIN_SCORE
        published_at = event.first_published_at
        if published_at:
            age_hours = self._safe_age_hours(published_at, now)
            publish_score = self._tier_score(age_hours)
            components["age_hours"] = age_hours
            if age_hours <= 1:
                reasons.append("Published within 1 hour")
            elif age_hours <= 24:
                reasons.append(f"Published {age_hours:.0f} hours ago")
        else:
            reasons.append("No publish time available")
            publish_score = 30.0

        # 首次报道分数
        first_report_score = FRESHNESS_MIN_SCORE
        if event.first_discovered_at:
            discovered_hours = self._safe_age_hours(event.first_discovered_at, now)
            first_report_score = self._tier_score(discovered_hours)
            components["discovered_hours"] = discovered_hours
        else:
            first_report_score = 30.0

        score = clamp_score(
            publish_score * FRESHNESS_WEIGHT_PUBLISH_TIME + first_report_score * FRESHNESS_WEIGHT_FIRST_REPORT
        )
        components["publish_time_score"] = publish_score
        components["first_report_score"] = first_report_score

        return ScoreExplanation(score=score, components=components, reasons=reasons)

    @staticmethod
    def _safe_age_hours(past: datetime, now: datetime) -> float:
        """安全计算时间差（小时），处理未来时间戳。"""
        try:
            delta = (now.replace(tzinfo=None) - past.replace(tzinfo=None)).total_seconds()
        except Exception:
            return 999.0
        if delta < 0:
            return 0.0  # 未来时间戳视为刚刚
        return delta / 3600.0

    @staticmethod
    def _tier_score(age_hours: float) -> float:
        """根据时间窗口返回对应分数。"""
        for threshold, score in FRESHNESS_TIERS:
            if age_hours <= threshold:
                return score
        return FRESHNESS_MIN_SCORE

    # ============================================================
    # 五、Priority 优先级
    # ============================================================

    @staticmethod
    def _compute_priority(
        relevance: float,
        confidence: float,
        heat: float,
        freshness: float,
    ) -> ScoreExplanation:
        """计算加权优先级。"""
        score = clamp_score(
            relevance * PRIORITY_WEIGHT_RELEVANCE
            + confidence * PRIORITY_WEIGHT_CONFIDENCE
            + heat * PRIORITY_WEIGHT_HEAT
            + freshness * PRIORITY_WEIGHT_FRESHNESS
        )
        components = {
            "relevance_contribution": relevance * PRIORITY_WEIGHT_RELEVANCE,
            "confidence_contribution": confidence * PRIORITY_WEIGHT_CONFIDENCE,
            "heat_contribution": heat * PRIORITY_WEIGHT_HEAT,
            "freshness_contribution": freshness * PRIORITY_WEIGHT_FRESHNESS,
        }
        return ScoreExplanation(
            score=score,
            components=components,
            reasons=["Weighted sum of 4 dimensions"],
        )

    # ============================================================
    # VerificationStatus 映射
    # ============================================================

    def _determine_verification(
        self,
        confidence_score: float,
        event: HotspotEvent,
        raw_contents: list[RawContent],
    ) -> VerificationStatus:
        """根据可信度和来源情况确定验证状态。"""
        has_official = any(rc.is_official for rc in raw_contents)

        # confidence >= 80 且有官方来源 → confirmed
        if confidence_score >= VERIFICATION_CONFIRMED_MIN_CONFIDENCE and has_official:
            return VerificationStatus.CONFIRMED

        # confidence >= 60 且 2+ 独立来源 → likely_true
        if (
            confidence_score >= VERIFICATION_LIKELY_TRUE_MIN_CONFIDENCE
            and event.source_count >= VERIFICATION_LIKELY_TRUE_MIN_SOURCES
        ):
            return VerificationStatus.LIKELY_TRUE

        # confidence >= 40 → needs_verification
        if confidence_score >= VERIFICATION_NEEDS_MIN_CONFIDENCE:
            return VerificationStatus.NEEDS_VERIFICATION

        # confidence < 40 → suspicious
        return VerificationStatus.SUSPICIOUS

    # ============================================================
    # 持久化
    # ============================================================

    def _update_event(self, event: HotspotEvent, result: HotspotScoreResult) -> None:
        """更新 HotspotEvent 的评分字段。"""
        event.relevance_score = result.relevance.score
        event.confidence_score = result.confidence.score
        event.heat_score = result.heat.score
        event.freshness_score = result.freshness.score
        event.priority_score = result.priority.score
        event.verification_status = result.verification_status

        # 安全构建 score_reasons，防止 None 值导致序列化失败
        try:
            event.score_reasons = {
                "relevance": {
                    "components": result.relevance.components or {},
                    "reasons": result.relevance.reasons or [],
                },
                "confidence": {
                    "components": result.confidence.components or {},
                    "reasons": result.confidence.reasons or [],
                },
                "heat": {
                    "components": result.heat.components or {},
                    "reasons": result.heat.reasons or [],
                },
                "freshness": {
                    "components": result.freshness.components or {},
                    "reasons": result.freshness.reasons or [],
                },
                "priority": {
                    "components": result.priority.components or {},
                    "reasons": result.priority.reasons or [],
                },
            }
        except Exception as e:
            # 如果构建失败，记录警告并使用安全的默认值
            logger.warning(
                "Failed to build score_reasons for event %s: %s. Using empty dict.",
                event.id,
                type(e).__name__,
            )
            event.score_reasons = {}

    async def _update_subscription_match(
        self,
        subscription_id: uuid.UUID,
        event_id: uuid.UUID,
        result: HotspotScoreResult,
    ) -> None:
        """更新 SubscriptionMatch 的评分。"""
        stmt = select(SubscriptionMatch).where(
            SubscriptionMatch.subscription_id == subscription_id,
            SubscriptionMatch.hotspot_event_id == event_id,
        )
        db_result = await self.session.execute(stmt)
        match = db_result.scalar_one_or_none()
        if match:
            # 安全访问评分字段，防止 None 值
            match.relevance_score = result.relevance.score if result.relevance else 0.0
            match.priority_score = result.priority.score if result.priority else 0.0

    # ============================================================
    # 辅助方法
    # ============================================================

    @staticmethod
    def _extract_queries(queries_field: dict | None) -> list[str]:
        """从 SearchStrategy 的 JSON 字段提取查询列表。"""
        if not queries_field:
            return []
        if isinstance(queries_field, list):
            return queries_field
        if isinstance(queries_field, dict):
            return queries_field.get("queries", [])
        return []
