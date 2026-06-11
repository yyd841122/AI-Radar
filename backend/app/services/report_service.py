"""AI Hot Radar - 日报生成服务

生成日报、早报、晚报或时间窗口汇总。
"""

import json
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.enums import ReportType, VerificationStatus
from app.models.hotspot_event import HotspotEvent
from app.models.hotspot_source import HotspotSource
from app.models.match import SubscriptionMatch
from app.repositories.report import ReportRepository
from app.schemas.report import ReportGenerateRequest, ReportResponse


# 默认时间范围（小时）
DEFAULT_WINDOW_HOURS = 24
# 最大时间范围（天）
MAX_WINDOW_DAYS = 30

# Top 热点数量
TOP_HOTSPOTS_LIMIT = 20

# 字段限制
MAX_TITLE_LENGTH = 200
MAX_URL_LENGTH = 500


class ReportService:
    """日报生成服务。"""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.report_repo = ReportRepository(session)

    async def generate_report(self, request: ReportGenerateRequest) -> ReportResponse:
        """生成报告。

        Args:
            request: 生成报告请求

        Returns:
            生成的报告
        """
        # 1. 确定时间范围（归一化默认时间到秒级精度，确保幂等性）
        window_end = request.window_end
        if window_end is None:
            # 默认使用当前时间，归一化到秒（去掉微秒）
            now = datetime.now(UTC)
            window_end = now.replace(microsecond=0)

        window_start = request.window_start
        if window_start is None:
            # 默认为 24 小时前
            window_start = window_end - timedelta(hours=DEFAULT_WINDOW_HOURS)

        # 验证时间范围
        if window_start >= window_end:
            raise ValueError("window_start must be before window_end")

        window_days = (window_end - window_start).days
        if window_days > MAX_WINDOW_DAYS:
            raise ValueError(f"Time window too large, maximum {MAX_WINDOW_DAYS} days")

        # 2. 确定订阅（全局报告使用虚拟订阅 ID）
        subscription_id = request.subscription_id or self._get_global_subscription_id()

        # 3. 检查是否已存在相同报告（幂等）
        existing = await self.report_repo.find_existing_report(
            subscription_id=subscription_id,
            report_type=request.report_type,
            window_start=window_start,
            window_end=window_end,
        )
        if existing:
            # 返回已存在的报告
            return ReportResponse.model_validate(existing)

        # 4. 查询时间范围内的热点
        hotspots = await self._get_hotspots_in_window(
            subscription_id=subscription_id,
            window_start=window_start,
            window_end=window_end,
        )

        # 5. 生成报告内容
        report_content = self._build_report_content(
            hotspots=hotspots,
            subscription_id=subscription_id,
            window_start=window_start,
            window_end=window_end,
            report_type=request.report_type,
        )

        # 6. 统计信息
        item_count = len(hotspots)
        title = self._generate_title(
            subscription_id=subscription_id,
            window_start=window_start,
            window_end=window_end,
            report_type=request.report_type,
        )

        # 7. 创建报告记录
        report = await self.report_repo.create_report(
            subscription_id=subscription_id,
            report_type=request.report_type,
            window_start=window_start,
            window_end=window_end,
            summary_language=request.summary_language,
            title=title,
            content=report_content,
            item_count=item_count,
        )

        await self.session.commit()
        await self.session.refresh(report)

        return ReportResponse.model_validate(report)

    async def _get_hotspots_in_window(
        self,
        subscription_id: uuid.UUID,
        window_start: datetime,
        window_end: datetime,
    ) -> list[HotspotEvent]:
        """获取时间窗口内的热点。

        Args:
            subscription_id: 订阅 ID
            window_start: 时间窗口开始
            window_end: 时间窗口结束

        Returns:
            热点列表
        """
        # 查询订阅匹配
        match_stmt = select(SubscriptionMatch.hotspot_event_id).where(
            SubscriptionMatch.subscription_id == subscription_id
        )
        match_result = await self.session.execute(match_stmt)
        hotspot_ids = [row[0] for row in match_result.all()]

        if not hotspot_ids:
            return []

        # 查询热点事件（在时间窗口内）
        stmt = (
            select(HotspotEvent)
            .where(
                and_(
                    HotspotEvent.id.in_(hotspot_ids),
                    HotspotEvent.first_published_at >= window_start,
                    HotspotEvent.first_published_at <= window_end,
                )
            )
            .options(selectinload(HotspotEvent.hotspot_sources).selectinload(HotspotSource.raw_content))
        )

        # 排序：优先级 > 可信度 > 发布时间
        stmt = stmt.order_by(
            desc(HotspotEvent.priority_score),
            desc(HotspotEvent.confidence_score),
            desc(HotspotEvent.first_published_at),
        )

        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    def _build_report_content(
        self,
        hotspots: list[HotspotEvent],
        subscription_id: uuid.UUID,
        window_start: datetime,
        window_end: datetime,
        report_type: ReportType,
    ) -> str:
        """构建报告内容（JSON 格式）。

        Args:
            hotspots: 热点列表
            subscription_id: 订阅 ID
            window_start: 时间窗口开始
            window_end: 时间窗口结束
            report_type: 报告类型

        Returns:
            报告内容（JSON 字符串）
        """
        # 统计信息
        total_count = len(hotspots)
        high_priority_count = sum(1 for h in hotspots if h.priority_score >= 80)
        confirmed_count = sum(1 for h in hotspots if h.verification_status == VerificationStatus.CONFIRMED)
        official_source_count = sum(h.official_source_count for h in hotspots)

        # Verification status 分布
        status_distribution = {}
        for h in hotspots:
            status = h.verification_status.value
            status_distribution[status] = status_distribution.get(status, 0) + 1

        # Top 热点
        top_hotspots = []
        for h in hotspots[:TOP_HOTSPOTS_LIMIT]:
            # 获取主来源链接
            primary_url = None
            if h.hotspot_sources:
                for source in h.hotspot_sources:
                    if source.raw_content and source.raw_content.source_url:
                        url = source.raw_content.source_url
                        if self._is_safe_url(url):
                            primary_url = url[:MAX_URL_LENGTH]
                            break

            hotspot_data = {
                "id": str(h.id),
                "title": h.title[:MAX_TITLE_LENGTH] if h.title else h.original_title[:MAX_TITLE_LENGTH],
                "summary": h.summary[:500] if h.summary else None,
                "priority_score": h.priority_score,
                "confidence_score": h.confidence_score,
                "relevance_score": h.relevance_score,
                "heat_score": h.heat_score,
                "verification_status": h.verification_status.value,
                "source_count": h.source_count,
                "official_source_count": h.official_source_count,
                "primary_url": primary_url,
                "first_published_at": h.first_published_at.isoformat() if h.first_published_at else None,
            }
            top_hotspots.append(hotspot_data)

        # 构建报告结构
        report_data = {
            "window_start": window_start.isoformat(),
            "window_end": window_end.isoformat(),
            "report_type": report_type.value,
            "statistics": {
                "total_count": total_count,
                "high_priority_count": high_priority_count,
                "confirmed_count": confirmed_count,
                "official_source_count": official_source_count,
                "verification_status_distribution": status_distribution,
            },
            "top_hotspots": top_hotspots,
            "generated_at": datetime.now(UTC).isoformat(),
        }

        return json.dumps(report_data, ensure_ascii=False, indent=2)

    def _build_markdown_content(
        self,
        hotspots: list[HotspotEvent],
        window_start: datetime,
        window_end: datetime,
        report_type: ReportType,
        title: str,
    ) -> str:
        """构建 Markdown 格式的报告内容。

        Args:
            hotspots: 热点列表
            window_start: 时间窗口开始
            window_end: 时间窗口结束
            report_type: 报告类型
            title: 报告标题

        Returns:
            Markdown 格式的报告内容
        """
        # 统计信息
        total_count = len(hotspots)
        high_priority_count = sum(1 for h in hotspots if h.priority_score >= 80)
        confirmed_count = sum(1 for h in hotspots if h.verification_status == VerificationStatus.CONFIRMED)
        official_source_count = sum(h.official_source_count for h in hotspots)

        # 报告类型名称
        report_type_name = {
            ReportType.DAILY: "日报",
            ReportType.MORNING: "早报",
            ReportType.EVENING: "晚报",
            ReportType.WINDOW_SUMMARY: "汇总",
        }.get(report_type, "报告")

        # 构建 Markdown
        lines = []
        lines.append(f"# {title}")
        lines.append("")
        lines.append(f"**报告类型**: {report_type_name}")
        lines.append(f"**时间范围**: {window_start.strftime('%Y-%m-%d %H:%M')} ~ {window_end.strftime('%Y-%m-%d %H:%M')} UTC")
        lines.append(f"**生成时间**: {datetime.now(UTC).strftime('%Y-%m-%d %H:%M:%S')} UTC")
        lines.append("")
        lines.append("## 📊 统计概览")
        lines.append("")
        lines.append(f"- **热点总数**: {total_count}")
        lines.append(f"- **高优先级** (≥80): {high_priority_count}")
        lines.append(f"- **已确认**: {confirmed_count}")
        lines.append(f"- **官方来源数**: {official_source_count}")
        lines.append("")

        if hotspots:
            lines.append("## 🔥 热点列表")
            lines.append("")

            for i, h in enumerate(hotspots[:TOP_HOTSPOTS_LIMIT], 1):
                # 获取主来源链接
                primary_url = None
                if h.hotspot_sources:
                    for source in h.hotspot_sources:
                        if source.raw_content and source.raw_content.source_url:
                            url = source.raw_content.source_url
                            if self._is_safe_url(url):
                                primary_url = url[:MAX_URL_LENGTH]
                                break

                # 状态标签
                status_emoji = {
                    VerificationStatus.CONFIRMED: "✅",
                    VerificationStatus.LIKELY_TRUE: "✅",
                    VerificationStatus.NEEDS_VERIFICATION: "⏳",
                    VerificationStatus.SUSPICIOUS: "⚠️",
                }.get(h.verification_status, "❓")

                lines.append(f"### {i}. {status_emoji} {h.title[:MAX_TITLE_LENGTH] if h.title else h.original_title[:MAX_TITLE_LENGTH]}")
                lines.append("")

                if h.summary:
                    summary = h.summary[:300] if len(h.summary) > 300 else h.summary
                    lines.append(f"{summary}...")
                    lines.append("")

                lines.append(f"**优先级**: {h.priority_score:.1f} | **可信度**: {h.confidence_score:.1f} | **热度**: {h.heat_score:.1f}")
                lines.append("")

                if primary_url:
                    lines.append(f"🔗 [查看原文]({primary_url})")
                else:
                    lines.append("🔗 无可用链接")
                lines.append("")

                lines.append("---")
                lines.append("")
        else:
            lines.append("## 🔥 热点列表")
            lines.append("")
            lines.append("*本时段内无匹配热点*")
            lines.append("")

        lines.append("---")
        lines.append("")
        lines.append(f"*由 AI Hot Radar 自动生成 | 报告 ID: {uuid.uuid4()}*")

        return "\n".join(lines)

    def _generate_title(
        self,
        subscription_id: uuid.UUID,
        window_start: datetime,
        window_end: datetime,
        report_type: ReportType,
    ) -> str:
        """生成报告标题。

        Args:
            subscription_id: 订阅 ID
            window_start: 时间窗口开始
            window_end: 时间窗口结束
            report_type: 报告类型

        Returns:
            报告标题
        """
        date_str = window_start.strftime("%Y-%m-%d")
        report_type_name = {
            ReportType.DAILY: "日报",
            ReportType.MORNING: "早报",
            ReportType.EVENING: "晚报",
            ReportType.WINDOW_SUMMARY: "汇总",
        }.get(report_type, "报告")

        return f"{date_str} {report_type_name}"

    def _get_global_subscription_id(self) -> uuid.UUID:
        """获取全局报告的虚拟订阅 ID。

        全局报告使用一个特殊的 UUID 表示。
        """
        # 使用固定的 UUID 作为全局订阅 ID
        return uuid.UUID("00000000-0000-0000-0000-000000000000")

    def _is_safe_url(self, url: str) -> bool:
        """检查 URL 是否安全（仅允许 http/https）。"""
        if not url:
            return False
        try:
            from urllib.parse import urlparse

            parsed = urlparse(url)
            return parsed.scheme in ("http", "https")
        except Exception:
            return False
