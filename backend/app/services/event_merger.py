"""AI Hot Radar - Event Merger

确定性规则驱动的事件合并服务。

将 RawContent 合并到 HotspotEvent：
- 按固定顺序匹配已有事件（URL → 标题 → 关键词 + 时间窗口）
- 命中则关联已有事件，未命中则创建新事件
- 创建 HotspotSource 和 SubscriptionMatch
- 幂等：同一 RawContent 重复处理安全
"""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import RelationshipType
from app.models.hotspot_event import HotspotEvent
from app.models.hotspot_source import HotspotSource
from app.models.match import SubscriptionMatch
from app.models.raw_content import RawContent
from app.repositories.hotspot_event import (
    HotspotEventRepository,
    compute_window_cutoff,
    within_merge_window,
)
from app.repositories.hotspot_source import HotspotSourceRepository
from app.repositories.subscription_match import SubscriptionMatchRepository
from app.services.text_similarity import (
    MergeConfig,
    extract_keywords,
    keyword_overlap,
    normalize_title,
    title_similarity,
)

logger = logging.getLogger(__name__)


# ============================================================
# MergeResult
# ============================================================


@dataclass
class MergeResult:
    """单次合并操作的结果。"""

    event: HotspotEvent
    hotspot_source: HotspotSource | None = None
    subscription_match: SubscriptionMatch | None = None
    is_new_event: bool = False
    is_new_source: bool = False
    is_new_match: bool = False
    matched_rule: str | None = None


@dataclass
class BatchMergeResult:
    """批量合并结果汇总。"""

    results: list[MergeResult] = field(default_factory=list)
    total_processed: int = 0
    new_events: int = 0
    new_sources: int = 0
    new_matches: int = 0


# ============================================================
# EventMerger
# ============================================================


class EventMerger:
    """基于确定性规则的事件合并服务。"""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.event_repo = HotspotEventRepository(session)
        self.source_repo = HotspotSourceRepository(session)
        self.match_repo = SubscriptionMatchRepository(session)

    async def merge_raw_content(
        self,
        raw_content: RawContent,
        subscription_id: uuid.UUID,
    ) -> MergeResult:
        """将单条 RawContent 合并到 HotspotEvent。

        1. 按规则顺序查找匹配的已有事件
        2. 命中则关联已有事件
        3. 未命中则创建新事件
        4. 创建/获取 HotspotSource（幂等）
        5. 创建/获取 SubscriptionMatch（幂等）
        6. 更新事件统计和代表来源
        """
        # Step 1: 查找匹配事件
        matched_event, matched_rule = await self._find_matching_event(raw_content)

        # Step 2: 命中则关联，未命中则创建
        if matched_event:
            is_new_event = False
            event = matched_event
        else:
            event = await self.event_repo.create_event(
                title=raw_content.title,
                original_title=raw_content.title,
                original_language=raw_content.original_language,
                first_published_at=raw_content.published_at,
            )
            is_new_event = True
            matched_rule = None

        # Step 3: 创建/获取 HotspotSource（幂等）
        rel_type = self._determine_relationship_type(matched_rule)
        is_official = raw_content.is_official

        source, is_new_source = await self.source_repo.get_or_create(
            hotspot_event_id=event.id,
            raw_content_id=raw_content.id,
            relationship_type=rel_type or RelationshipType.URL_MATCH,
            is_primary=is_official,
            evidence_weight=1.0,
        )

        # Step 4: 创建/获取 SubscriptionMatch（幂等）
        match_reasons = {"merge_rule": matched_rule} if matched_rule else {"merge_rule": "new_event"}
        match, is_new_match = await self.match_repo.get_or_create(
            subscription_id=subscription_id,
            hotspot_event_id=event.id,
            match_reasons=match_reasons,
        )

        # Step 5: 更新事件统计
        if is_new_source or is_new_event:
            await self._update_event_after_merge(event, raw_content, is_new_event, is_official)

        return MergeResult(
            event=event,
            hotspot_source=source,
            subscription_match=match,
            is_new_event=is_new_event,
            is_new_source=is_new_source,
            is_new_match=is_new_match,
            matched_rule=matched_rule,
        )

    async def merge_batch(
        self,
        raw_contents: list[RawContent],
        subscription_id: uuid.UUID,
    ) -> BatchMergeResult:
        """批量合并多条 RawContent。每条独立合并，单条失败不影响其他。"""
        batch = BatchMergeResult()
        batch.total_processed = len(raw_contents)

        for raw in raw_contents:
            try:
                result = await self.merge_raw_content(raw, subscription_id)
                batch.results.append(result)
                if result.is_new_event:
                    batch.new_events += 1
                if result.is_new_source:
                    batch.new_sources += 1
                if result.is_new_match:
                    batch.new_matches += 1
            except Exception:
                logger.exception(
                    "Failed to merge raw_content %s for subscription %s",
                    raw.id,
                    subscription_id,
                )

        await self.session.flush()
        return batch

    # ============================================================
    # 内部：事件匹配
    # ============================================================

    async def _find_matching_event(
        self,
        raw: RawContent,
    ) -> tuple[HotspotEvent | None, str | None]:
        """按固定顺序查找匹配的已有 HotspotEvent。

        Returns:
            (event, rule_name): 匹配的事件和规则名。
        """
        canonical_url = raw.canonical_url
        url_hash = raw.url_hash
        normalized_title = normalize_title(raw.title)
        title = raw.title
        content = raw.content
        published_at = raw.published_at

        cutoff = compute_window_cutoff(published_at)
        candidates = await self.event_repo.find_candidates_in_window(cutoff)

        if not candidates:
            return None, None

        # Rule 1: canonical_url 完全相同
        if canonical_url:
            for c in candidates:
                urls = await self.event_repo.get_event_canonical_urls(c.id)
                if canonical_url in urls:
                    return c, "canonical_url"

        # Rule 2: url_hash 相同
        if url_hash:
            for c in candidates:
                hashes = await self.event_repo.get_event_url_hashes(c.id)
                if url_hash in hashes:
                    return c, "url_hash"

        # Rule 3: 标准化标题完全相同
        if normalized_title:
            for c in candidates:
                titles = await self.event_repo.get_event_normalized_titles(c.id)
                if normalized_title in titles:
                    return c, "title_exact"

        # Rule 4: 标题相似度 >= 阈值 且 时间在窗口内
        if normalized_title:
            for c in candidates:
                if not within_merge_window(published_at, c.first_published_at):
                    continue
                titles = await self.event_repo.get_event_normalized_titles(c.id)
                for t in titles:
                    sim = title_similarity(normalized_title, t)
                    if sim >= MergeConfig.TITLE_SIMILARITY_THRESHOLD:
                        return c, "title_similarity"

        # Rule 5: 关键词重叠 >= 阈值 且 时间在窗口内
        raw_keywords = extract_keywords(title, content)
        if raw_keywords:
            for c in candidates:
                if not within_merge_window(published_at, c.first_published_at):
                    continue
                kw_list = await self.event_repo.get_event_keywords(c.id)
                for kw in kw_list:
                    overlap = keyword_overlap(raw_keywords, kw)
                    if overlap >= MergeConfig.KEYWORD_OVERLAP_THRESHOLD:
                        return c, "keyword_overlap"

        return None, None

    # ============================================================
    # 内部：事件更新
    # ============================================================

    async def _update_event_after_merge(
        self,
        event: HotspotEvent,
        raw: RawContent,
        is_new_event: bool,
        new_source_is_official: bool,
    ) -> None:
        """合并后更新事件统计和代表来源。"""
        now = datetime.now(UTC)

        # source_count / official_source_count
        total_count, official_count = await self.event_repo.get_source_count(event.id)
        event.source_count = total_count
        event.official_source_count = official_count

        # last_updated_at 推进
        if event.last_updated_at is None or now.replace(tzinfo=None) > event.last_updated_at.replace(tzinfo=None):
            event.last_updated_at = now

        # first_published_at 取最早
        if raw.published_at:
            if event.first_published_at is None or _compare_dt(raw.published_at, event.first_published_at) < 0:
                event.first_published_at = raw.published_at

        # 代表来源与标题
        if new_source_is_official:
            await self.source_repo.set_primary(event.id, raw.id)
            # 官方来源标题作为代表标题
            if raw.title:
                event.original_title = raw.title
                event.title = raw.title

        # 非官方内容不覆盖官方标题
        if not new_source_is_official:
            has_official = await self.event_repo.has_official_source(event.id)
            if not has_official:
                # 没有官方来源时，用当前标题（如果尚无代表标题）
                if not event.title and raw.title:
                    event.title = raw.title
                if not event.original_title and raw.title:
                    event.original_title = raw.title
            # 有官方来源：不覆盖

        await self.session.flush()

    @staticmethod
    def _determine_relationship_type(matched_rule: str | None) -> RelationshipType | None:
        """根据匹配规则确定关系类型。"""
        if matched_rule in ("canonical_url", "url_hash"):
            return RelationshipType.URL_MATCH
        elif matched_rule in ("title_exact", "title_similarity"):
            return RelationshipType.TITLE_SIMILARITY
        elif matched_rule == "keyword_overlap":
            return RelationshipType.ENTITY_OVERLAP
        else:
            return None


def _compare_dt(a: datetime | None, b: datetime | None) -> int:
    """Compare two datetimes safely (handles naive vs aware from SQLite)."""
    if a is None or b is None:
        return 0
    a_naive = a.replace(tzinfo=None)
    b_naive = b.replace(tzinfo=None)
    if a_naive < b_naive:
        return -1
    elif a_naive > b_naive:
        return 1
    return 0
