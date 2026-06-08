"""AI Hot Radar - RawContent Repository

负责 RawContent 的去重查询和批量入库。
"""

import hashlib
import json
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.raw_content import RawContent
from app.sources.types import SourceItem

logger = logging.getLogger(__name__)

# raw_metadata 最大字节数
MAX_RAW_METADATA_BYTES = 65536


def _compute_content_hash(title: str | None, content: str | None, source_url: str | None) -> str:
    """计算内容稳定哈希。"""
    parts = [
        str(title or ""),
        str(content or ""),
        str(source_url or ""),
    ]
    raw = "|".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _compute_url_hash(url: str | None) -> str | None:
    """计算 URL 哈希。"""
    if not url:
        return None
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


def _truncate_raw_metadata(metadata: dict | None) -> dict | None:
    """截断 raw_metadata 到安全大小。"""
    if metadata is None:
        return None
    serialized = json.dumps(metadata, default=str)
    if len(serialized) > MAX_RAW_METADATA_BYTES:
        # 限制到前 5 个 key，同时截断过长的字符串值
        truncated = {}
        for k in list(metadata.keys())[:5]:
            v = metadata[k]
            if isinstance(v, str) and len(v) > 10000:
                v = v[:10000]
            truncated[k] = v
        return truncated
    return metadata


def source_item_to_raw_content(
    item: SourceItem,
    source_id: uuid.UUID,
) -> RawContent:
    """将 SourceItem 映射为 RawContent ORM 对象。"""
    content_hash = _compute_content_hash(item.title, item.content, item.source_url)
    url_hash = _compute_url_hash(item.canonical_url or item.source_url)

    # content_excerpt: 取前 500 字符
    content_excerpt = None
    if item.content and len(item.content) > 500:
        content_excerpt = item.content[:500]

    return RawContent(
        source_id=source_id,
        external_id=item.external_id,
        source_type=item.source_type,
        source_url=item.source_url,
        canonical_url=item.canonical_url,
        author_name=item.author_name,
        author_external_id=item.author_external_id,
        title=item.title,
        content=item.content,
        content_excerpt=content_excerpt,
        original_language=item.original_language,
        published_at=item.published_at,
        discovered_at=item.discovered_at,
        engagement_metrics=item.engagement_metrics,
        raw_metadata=_truncate_raw_metadata(item.raw_metadata),
        content_hash=content_hash,
        url_hash=url_hash,
        is_official=item.is_official,
    )


class RawContentRepository:
    """RawContent 数据访问层。"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def find_existing_ids(
        self,
        source_id: uuid.UUID,
        external_ids: list[str],
    ) -> set[str]:
        """查询已存在的 external_id 集合。"""
        if not external_ids:
            return set()
        stmt = select(RawContent.external_id).where(
            RawContent.source_id == source_id,
            RawContent.external_id.in_(external_ids),
        )
        result = await self.session.execute(stmt)
        return {row[0] for row in result.all()}

    async def bulk_insert(
        self,
        items: list[SourceItem],
        source_id: uuid.UUID,
    ) -> tuple[int, int, list[uuid.UUID]]:
        """批量入库，去重。返回 (新增数, 重复数, 新增记录ID列表)。"""
        if not items:
            return 0, 0, []

        external_ids = [item.external_id for item in items]
        existing = await self.find_existing_ids(source_id, external_ids)

        inserted = 0
        duplicated = 0
        new_external_ids = []

        for item in items:
            if item.external_id in existing:
                duplicated += 1
                continue

            raw = source_item_to_raw_content(item, source_id)
            self.session.add(raw)
            inserted += 1
            existing.add(item.external_id)
            # 记录新插入的 external_id
            new_external_ids.append(item.external_id)

        await self.session.flush()

        # 精确查询本次插入的记录ID
        inserted_raw_ids: list[uuid.UUID] = []
        if new_external_ids:
            stmt = select(RawContent.id).where(
                RawContent.source_id == source_id,
                RawContent.external_id.in_(new_external_ids),
            )
            result = await self.session.execute(stmt)
            inserted_raw_ids = [row[0] for row in result.all()]

        return inserted, duplicated, inserted_raw_ids
