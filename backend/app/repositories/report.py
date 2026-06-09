"""AI Hot Radar - Report 仓储

提供 Report 的 CRUD 操作。
"""
import uuid
from datetime import UTC, datetime

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.enums import ReportType
from app.models.report import Report


class ReportRepository:
    """报告仓储。"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_report(
        self,
        subscription_id: uuid.UUID,
        report_type: ReportType,
        window_start: datetime | None = None,
        window_end: datetime | None = None,
        summary_language: str = "original",
        title: str | None = None,
        content: str | None = None,
        item_count: int = 0,
    ) -> Report:
        """创建报告。

        Args:
            subscription_id: 订阅 ID
            report_type: 报告类型
            window_start: 时间窗口开始
            window_end: 时间窗口结束
            summary_language: 摘要语言
            title: 报告标题
            content: 报告内容
            item_count: 热点数量

        Returns:
            创建的 Report
        """
        report = Report(
            subscription_id=subscription_id,
            report_type=report_type,
            window_start=window_start,
            window_end=window_end,
            summary_language=summary_language,
            title=title,
            content=content,
            item_count=item_count,
            generated_at=datetime.now(UTC),
        )
        self.session.add(report)
        await self.session.flush()
        await self.session.refresh(report)
        return report

    async def get_by_id(self, report_id: uuid.UUID) -> Report | None:
        """根据 ID 获取报告。

        Args:
            report_id: 报告 ID

        Returns:
            Report 或 None
        """
        return await self.session.get(
            Report,
            report_id,
            options=[selectinload(Report.subscription)],
        )

    async def find_existing_report(
        self,
        subscription_id: uuid.UUID,
        report_type: ReportType,
        window_start: datetime,
        window_end: datetime,
    ) -> Report | None:
        """查找已存在的报告（用于幂等）。

        Args:
            subscription_id: 订阅 ID
            report_type: 报告类型
            window_start: 时间窗口开始
            window_end: 时间窗口结束

        Returns:
            Report 或 None
        """
        stmt = select(Report).where(
            and_(
                Report.subscription_id == subscription_id,
                Report.report_type == report_type,
                Report.window_start == window_start,
                Report.window_end == window_end,
            )
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def list_reports(
        self,
        subscription_id: uuid.UUID | None = None,
        report_type: ReportType | None = None,
        window_start: datetime | None = None,
        window_end: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Report], int]:
        """列出报告。

        Args:
            subscription_id: 订阅 ID 过滤（可选）
            report_type: 报告类型过滤（可选）
            window_start: 时间窗口开始过滤（可选）
            window_end: 时间窗口结束过滤（可选）
            limit: 返回数量限制
            offset: 偏移量

        Returns:
            (报告列表, 总数)
        """
        # 构建基础查询
        stmt = select(Report)

        # 添加过滤条件
        conditions = []
        if subscription_id:
            conditions.append(Report.subscription_id == subscription_id)
        if report_type:
            conditions.append(Report.report_type == report_type)
        if window_start:
            conditions.append(Report.window_start >= window_start)
        if window_end:
            conditions.append(Report.window_end <= window_end)

        if conditions:
            stmt = stmt.where(and_(*conditions))

        # 获取总数
        count_stmt = select(Report.id)
        if conditions:
            count_stmt = count_stmt.where(and_(*conditions))

        count_result = await self.session.execute(count_stmt)
        total = len(count_result.all())

        # 添加排序和分页
        stmt = stmt.order_by(Report.generated_at.desc()).limit(limit).offset(offset)

        # 添加预加载
        stmt = stmt.options(selectinload(Report.subscription))

        # 执行查询
        result = await self.session.execute(stmt)
        reports = list(result.scalars().all())

        return reports, total
