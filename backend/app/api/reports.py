"""AI Hot Radar - Report API 路由"""
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.enums import ReportType
from app.repositories.report import ReportRepository
from app.schemas.report import (
    ReportGenerateRequest,
    ReportListResponse,
    ReportResponse,
)
from app.services.report_service import ReportService

router = APIRouter(prefix="/api/reports", tags=["reports"])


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
        return report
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

    return ReportListResponse(
        items=[ReportResponse.model_validate(r) for r in reports],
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

    return ReportResponse.model_validate(report)
