"""AI Hot Radar - SourceCursor Repository

负责增量扫描游标的查询和更新。
"""

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.source_cursor import SourceCursor

logger = logging.getLogger(__name__)


class SourceCursorRepository:
    """SourceCursor 数据访问层。"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_cursor(
        self,
        source_id: uuid.UUID,
        subscription_id: uuid.UUID,
    ) -> SourceCursor | None:
        """查询指定 source + subscription 的游标。"""
        stmt = select(SourceCursor).where(
            SourceCursor.source_id == source_id,
            SourceCursor.subscription_id == subscription_id,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def update_cursor(
        self,
        source_id: uuid.UUID,
        subscription_id: uuid.UUID,
        cursor_value: str | None,
        last_item_timestamp: datetime | None,
        last_external_id: str | None,
        next_window_start: datetime | None = None,
    ) -> SourceCursor:
        """更新或创建游标。仅在扫描成功后调用。"""
        cursor = await self.get_cursor(source_id, subscription_id)

        if cursor is None:
            cursor = SourceCursor(
                source_id=source_id,
                subscription_id=subscription_id,
            )
            self.session.add(cursor)

        cursor.cursor_value = cursor_value
        cursor.last_item_timestamp = last_item_timestamp
        cursor.last_external_id = last_external_id
        cursor.last_success_at = datetime.now(UTC)
        cursor.next_window_start = next_window_start

        await self.session.flush()
        return cursor
