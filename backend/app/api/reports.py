"""AI Hot Radar - Report API 路由"""
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.db.session import get_db
from app.models.enums import ReportType
from app.models.hotspot_event import HotspotEvent
from app.models.hotspot_source import HotspotSource
from app.models.match import SubscriptionMatch
from app.repositories.report import ReportRepository
from app.schemas.report import (
    ReportGenerateRequest,
    ReportListResponse,
    ReportResponse,
)
from app.services.report_service import ReportService

router = APIRouter(prefix="/api/reports", tags=["reports"])


async def _add_markdown_to_response(report: Any, session: AsyncSession) -> ReportResponse:
    """为报告响应添加动态生成的 Markdown。

    Args:
        report: 报告 ORM 对象
        session: 数据库会话

    Returns:
        包含 Markdown 的 ReportResponse
    """
    # 查询报告对应的热点
    stmt = select(HotspotEvent).join(
        SubscriptionMatch, HotspotEvent.id == SubscriptionMatch.hotspot_event_id
    ).where(
        SubscriptionMatch.subscription_id == report.subscription_id
    ).options(
        selectinload(HotspotEvent.hotspot_sources).selectinload(HotspotSource.raw_content)
    )

    # 应用时间窗口过滤
    if report.window_start and report.window_end:
        from sqlalchemy import and_
        stmt = stmt.where(
            and_(
                HotspotEvent.first_published_at >= report.window_start,
                HotspotEvent.first_published_at <= report.window_end,
            )
        )

    stmt = stmt.order_by(
        HotspotEvent.priority_score.desc(),
        HotspotEvent.confidence_score.desc(),
        HotspotEvent.first_published_at.desc(),
    )

    result = await session.execute(stmt)
    hotspots = list(result.scalars().all())

    # 生成 Markdown
    service = ReportService(session)
    markdown = service._build_markdown_content(
        hotspots=hotspots,
        window_start=report.window_start or report.generated_at,
        window_end=report.window_end or report.generated_at,
        report_type=report.report_type,
        title=report.title or "",
    )

    # 先从 ORM 对象创建基础响应（不包含 markdown）
    # 使用 model_dump 配置 exclude 来处理缺失的字段
    response_dict = {
        "id": report.id,
        "subscription_id": report.subscription_id,
        "report_type": report.report_type,
        "window_start": report.window_start,
        "window_end": report.window_end,
        "summary_language": report.summary_language,
        "title": report.title,
        "content": report.content,
        "item_count": report.item_count,
        "generated_at": report.generated_at,
        "created_at": report.created_at,
        "updated_at": report.updated_at,
        "markdown": markdown,
    }

    return ReportResponse(**response_dict)


@router.post("/generate", response_model=ReportResponse, status_code=status.HTTP_201_CREATED)
async def generate_report(
    request: ReportGenerateRequest,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """生成报告。

    为指定订阅生成日报、早报、晚报或时间窗口汇总。
    """
    service = ReportService(db)

    try:
        report = await service.generate_report(request)
        # 添加 Markdown 并返回
        return await _add_markdown_to_response(report, db)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate report: {str(e)}",
        )


@router.get("", response_model=ReportListResponse)
async def list_reports(
    subscription_id: uuid.UUID | None = Query(None, description="订阅 ID 过滤"),
    report_type: ReportType | None = Query(None, description="报告类型过滤"),
    window_start: str | None = Query(None, description="时间窗口开始过滤 (ISO 8601)"),
    window_end: str | None = Query(None, description="时间窗口结束过滤 (ISO 8601)"),
    limit: int = Query(50, ge=1, le=100, description="返回数量限制"),
    offset: int = Query(0, ge=0, description="偏移量"),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """列出报告。"""
    repo = ReportRepository(db)

    # 解析时间过滤
    from datetime import datetime

    start_dt = None
    end_dt = None
    if window_start:
        try:
            start_dt = datetime.fromisoformat(window_start)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid window_start format, use ISO 8601",
            )
    if window_end:
        try:
            end_dt = datetime.fromisoformat(window_end)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid window_end format, use ISO 8601",
            )

    reports, total = await repo.list_reports(
        subscription_id=subscription_id,
        report_type=report_type,
        window_start=start_dt,
        window_end=end_dt,
        limit=limit,
        offset=offset,
    )

    # 为每个报告添加 Markdown
    items_with_markdown = []
    for report in reports:
        response_with_markdown = await _add_markdown_to_response(report, db)
        items_with_markdown.append(response_with_markdown)

    return ReportListResponse(
        items=items_with_markdown,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{report_id}", response_model=ReportResponse)
async def get_report(
    report_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """获取报告详情。"""
    repo = ReportRepository(db)
    report = await repo.get_by_id(report_id)

    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Report not found",
        )

    # 添加 Markdown 并返回
    return await _add_markdown_to_response(report, db)
