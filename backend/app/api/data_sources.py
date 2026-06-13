"""AI Hot Radar - DataSource API Routes

数据源 CRUD 操作端点。
"""

import logging
import re
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import require_admin
from app.db.session import get_db
from app.models.data_source import DataSource
from app.repositories.data_source import DataSourceRepository
from app.schemas.data_source import (
    DataSourceCreate,
    DataSourceListResponse,
    DataSourceResponse,
    DataSourceUpdate,
)
from app.sources.registry import list_registered

router = APIRouter(
    prefix="/api/data-sources",
    tags=["data-sources"],
    dependencies=[Depends(require_admin)],
)

logger = logging.getLogger(__name__)


def _sanitize_code(code: str) -> str:
    """清理 code 字段，确保小写字母、数字和下划线。"""
    return re.sub(r"[^a-z0-9_]", "", code.lower())


def _mask_sensitive_in_config(config: dict | None) -> dict | None:
    """从配置中移除敏感信息，返回安全摘要。"""
    if not config:
        return None

    safe_config = dict(config) if config else {}

    # 移除可能的敏感字段
    sensitive_keys = ["api_key", "apiKey", "secret", "token", "password", "credential"]
    for key in sensitive_keys:
        if key in safe_config:
            safe_config[key] = "***MASKED***"

    return safe_config


def _build_config_summary(config: dict | None, code: str) -> str:
    """构建配置摘要字符串。"""
    if not config:
        return "未配置"

    if code == "rss":
        feed_urls = config.get("feed_urls", [])
        if feed_urls:
            count = len(feed_urls)
            return f"{count} 个 Feed URL" if count == 1 else f"{count} 个 Feed"
        return "未配置 Feed URL"

    if code == "hackernews":
        tags = config.get("tags", [])
        base_url = config.get("base_url", "")
        if base_url and base_url != "https://hn.algolia.com/api/v1":
            return f"自定义 API ({tags[0] if tags else 'story'})"
        return f"Tags: {', '.join(tags) if tags else 'story'}"

    if code == "twitter":
        return "使用全局 API Key"

    # 默认摘要
    keys = list(config.keys())[:3]
    return f"配置项: {', '.join(keys)}"


@router.get("", response_model=DataSourceListResponse)
async def list_data_sources(
    session: AsyncSession = Depends(get_db),
):
    """列出所有数据源。"""
    repo = DataSourceRepository(session)
    sources = await repo.list_all()
    total = len(sources)

    items = []
    for ds in sources:
        config_summary = _build_config_summary(ds.configuration, ds.code)
        items.append({
            "id": str(ds.id),
            "code": ds.code,
            "name": ds.name,
            "source_type": ds.source_type.value if hasattr(ds.source_type, "value") else str(ds.source_type),
            "enabled": ds.enabled,
            "trust_level": ds.trust_level,
            "requires_api_key": ds.requires_api_key,
            "has_api_key_configured": bool(ds.configuration and any(
                k in ds.configuration for k in ["api_key", "apiKey", "token"]
            )),
            "configuration_summary": config_summary,
            "health_status": ds.health_status,
            "last_success_at": ds.last_success_at,
            "last_failure_at": ds.last_failure_at,
        })

    return DataSourceListResponse(items=items, total=total)


@router.get("/{source_id}", response_model=DataSourceResponse)
async def get_data_source(
    source_id: UUID,
    session: AsyncSession = Depends(get_db),
):
    """获取单个数据源详情。"""
    repo = DataSourceRepository(session)
    ds = await repo.get_by_id(source_id)

    if not ds:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="数据源不存在",
        )

    # 返回完整配置，但不返回敏感信息
    safe_config = _mask_sensitive_in_config(ds.configuration)

    return DataSourceResponse(
        id=str(ds.id),
        code=ds.code,
        name=ds.name,
        source_type=ds.source_type.value if hasattr(ds.source_type, "value") else str(ds.source_type),
        enabled=ds.enabled,
        trust_level=ds.trust_level,
        requires_api_key=ds.requires_api_key,
        configuration=safe_config,
        health_status=ds.health_status,
        last_success_at=ds.last_success_at,
        last_failure_at=ds.last_failure_at,
        created_at=ds.created_at,
        updated_at=ds.updated_at,
    )


@router.post("", response_model=DataSourceResponse, status_code=status.HTTP_201_CREATED)
async def create_data_source(
    data: DataSourceCreate,
    session: AsyncSession = Depends(get_db),
):
    """创建新数据源。"""
    repo = DataSourceRepository(session)
    try:
        # 检查 code 是否已存在
        existing = await repo.get_by_code(data.code)
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"数据源代码 '{data.code}' 已存在",
            )

        # 检查 code 是否为已注册 adapter（支持带后缀的形式如 rss_123）
        registered = list_registered()
        clean_code = _sanitize_code(data.code)

        # 检查清理后的 code 是否以已注册 adapter 开头
        code_is_valid = any(clean_code.startswith(r) for r in registered)
        if not code_is_valid:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"无效的数据源代码: {clean_code}。需要以 {', '.join(registered)} 开头",
            )

        # 创建数据源
        ds = DataSource(
            code=clean_code,
            name=data.name,
            source_type=data.source_type,
            enabled=data.enabled,
            trust_level=data.trust_level,
            requires_api_key=data.requires_api_key,
            configuration=data.configuration,
        )

        ds = await repo.create(ds)
        await session.commit()
    except HTTPException:
        await session.rollback()
        raise
    except Exception as exc:
        await session.rollback()
        logger.exception("create_data_source failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="创建数据源失败",
        ) from exc

    return DataSourceResponse(
        id=str(ds.id),
        code=ds.code,
        name=ds.name,
        source_type=ds.source_type.value if hasattr(ds.source_type, "value") else str(ds.source_type),
        enabled=ds.enabled,
        trust_level=ds.trust_level,
        requires_api_key=ds.requires_api_key,
        configuration=ds.configuration,
        health_status=ds.health_status,
        last_success_at=ds.last_success_at,
        last_failure_at=ds.last_failure_at,
        created_at=ds.created_at,
        updated_at=ds.updated_at,
    )


@router.put("/{source_id}", response_model=DataSourceResponse)
async def update_data_source(
    source_id: UUID,
    data: DataSourceUpdate,
    session: AsyncSession = Depends(get_db),
):
    """更新数据源。"""
    repo = DataSourceRepository(session)
    try:
        ds = await repo.get_by_id(source_id)

        if not ds:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="数据源不存在",
            )

        # 更新字段
        if data.name is not None:
            ds.name = data.name
        if data.enabled is not None:
            ds.enabled = data.enabled
        if data.trust_level is not None:
            ds.trust_level = data.trust_level

        # 配置更新：只更新非敏感字段
        if data.configuration is not None:
            # 保留现有敏感字段，不覆盖
            current_config = dict(ds.configuration) if ds.configuration else {}
            new_config = dict(data.configuration)

            # 不覆盖现有 API key
            for key in ["api_key", "apiKey", "token"]:
                if key in current_config and key not in new_config:
                    new_config[key] = current_config[key]

            ds.configuration = new_config

        ds = await repo.update(ds)
        await session.commit()
    except HTTPException:
        await session.rollback()
        raise
    except Exception as exc:
        await session.rollback()
        logger.exception("update_data_source failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="更新数据源失败",
        ) from exc

    safe_config = _mask_sensitive_in_config(ds.configuration)

    return DataSourceResponse(
        id=str(ds.id),
        code=ds.code,
        name=ds.name,
        source_type=ds.source_type.value if hasattr(ds.source_type, "value") else str(ds.source_type),
        enabled=ds.enabled,
        trust_level=ds.trust_level,
        requires_api_key=ds.requires_api_key,
        configuration=safe_config,
        health_status=ds.health_status,
        last_success_at=ds.last_success_at,
        last_failure_at=ds.last_failure_at,
        created_at=ds.created_at,
        updated_at=ds.updated_at,
    )


@router.patch("/{source_id}/toggle", response_model=DataSourceResponse)
async def toggle_data_source(
    source_id: UUID,
    enabled: bool,
    session: AsyncSession = Depends(get_db),
):
    """启用或停用数据源。"""
    repo = DataSourceRepository(session)
    try:
        ds = await repo.get_by_id(source_id)

        if not ds:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="数据源不存在",
            )

        ds.enabled = enabled
        ds = await repo.update(ds)
        await session.commit()
    except HTTPException:
        await session.rollback()
        raise
    except Exception as exc:
        await session.rollback()
        logger.exception("toggle_data_source failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="切换数据源状态失败",
        ) from exc

    return DataSourceResponse(
        id=str(ds.id),
        code=ds.code,
        name=ds.name,
        source_type=ds.source_type.value if hasattr(ds.source_type, "value") else str(ds.source_type),
        enabled=ds.enabled,
        trust_level=ds.trust_level,
        requires_api_key=ds.requires_api_key,
        configuration=_mask_sensitive_in_config(ds.configuration),
        health_status=ds.health_status,
        last_success_at=ds.last_success_at,
        last_failure_at=ds.last_failure_at,
        created_at=ds.created_at,
        updated_at=ds.updated_at,
    )


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_data_source(
    source_id: UUID,
    session: AsyncSession = Depends(get_db),
):
    """删除数据源。"""
    repo = DataSourceRepository(session)
    try:
        ds = await repo.get_by_id(source_id)

        if not ds:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="数据源不存在",
            )

        # 检查是否有关联数据
        from sqlalchemy import select, func
        from app.models.raw_content import RawContent
        from app.models.scan_run import ScanSourceRun

        # 检查 RawContent
        raw_count = await session.scalar(
            select(func.count()).select_from(RawContent).where(RawContent.source_id == source_id)
        )
        if raw_count and raw_count > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"该数据源已关联 {raw_count} 条抓取内容，无法删除",
            )

        # 检查 ScanSourceRun
        scan_count = await session.scalar(
            select(func.count()).select_from(ScanSourceRun).where(ScanSourceRun.source_id == source_id)
        )
        if scan_count and scan_count > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"该数据源已关联 {scan_count} 条扫描记录，无法删除",
            )

        await repo.delete(ds)
        await session.commit()
    except HTTPException:
        await session.rollback()
        raise
    except Exception as exc:
        await session.rollback()
        logger.exception("delete_data_source failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="删除数据源失败",
        ) from exc

    return None