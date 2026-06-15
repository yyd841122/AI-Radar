"""T036 — Alembic 迁移链、首次安装与 README 一致性专项测试

覆盖：
1. 单一 head；
2. revision 链连续；
3. 空数据库 upgrade head；
4. 关键表存在；
5. 历史 revision upgrade；
6. 旧数据保留；
7. login_attempts migration；
8. downgrade / upgrade 循环；
9. ORM metadata 与数据库关键表一致；
10. README 中的 Alembic head 与当前 head 一致；
11. .env.example 必需变量存在；
12. Scheduler DB 不由主 Alembic 管理。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory

from app.db.base import Base
from app.models import (
    ApiUsageLog,
    DataSource,
    HotspotEvent,
    HotspotSource,
    LoginAttempt,
    NotificationDelivery,
    NotificationRule,
    RawContent,
    Report,
    ScanRun,
    ScanSourceRun,
    SearchStrategy,
    SourceCursor,
    Subscription,
    SubscriptionMatch,
    SystemSetting,
)

BACKEND_DIR = Path(__file__).resolve().parent.parent
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
ALEMBIC_DIR = BACKEND_DIR / "alembic"
PROJECT_ROOT = BACKEND_DIR.parent
README_PATH = PROJECT_ROOT / "README.md"
ENV_EXAMPLE_PATH = BACKEND_DIR / ".env.example"
CONFIG_PATH = BACKEND_DIR / "app" / "core" / "config.py"

EXPECTED_HEAD = "9a1c2d3e4f50"
EXPECTED_PREV = "fed59b3d6108"

EXPECTED_TABLES: frozenset[str] = frozenset(
    {
        "data_sources",
        "subscriptions",
        "search_strategies",
        "source_cursors",
        "scan_runs",
        "scan_source_runs",
        "raw_contents",
        "hotspot_events",
        "hotspot_sources",
        "subscription_matches",
        "notification_rules",
        "notification_deliveries",
        "reports",
        "api_usage_logs",
        "system_settings",
        "login_attempts",
        "alembic_version",
    }
)

ORM_TABLE_MAP: dict[str, type[Base]] = {
    "data_sources": DataSource,
    "subscriptions": Subscription,
    "search_strategies": SearchStrategy,
    "source_cursors": SourceCursor,
    "scan_runs": ScanRun,
    "scan_source_runs": ScanSourceRun,
    "raw_contents": RawContent,
    "hotspot_events": HotspotEvent,
    "hotspot_sources": HotspotSource,
    "subscription_matches": SubscriptionMatch,
    "notification_rules": NotificationRule,
    "notification_deliveries": NotificationDelivery,
    "reports": Report,
    "api_usage_logs": ApiUsageLog,
    "system_settings": SystemSetting,
    "login_attempts": LoginAttempt,
}


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------


def _make_alembic_config(database_url: str) -> AlembicConfig:
    cfg = AlembicConfig(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", database_url)
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    return cfg


def _run_alembic(database_url: str, *args: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["DATABASE_URL"] = database_url
    cmd = [sys.executable, "-m", "alembic", "-c", str(ALEMBIC_INI), *args]
    return subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=str(BACKEND_DIR))


@pytest.fixture
def temp_db_url() -> str:
    """生成临时 SQLite URL（基于 tempfile.mkdtemp，避免污染 backend/data）。

    使用 ``sqlite+aiosqlite:///`` 与 ``alembic/env.py`` 中 ``async_engine_from_config`` 保持一致。
    """
    tmp_dir = Path(tempfile.mkdtemp(prefix="t036_alembic_"))
    db_path = tmp_dir / "t036.db"
    yield f"sqlite+aiosqlite:///{db_path.as_posix()}"
    # 清理
    for ext in ("", "-wal", "-shm", "-journal"):
        p = db_path.with_name(db_path.name + ext)
        if p.exists():
            p.unlink()
    try:
        tmp_dir.rmdir()
    except OSError:
        pass


# ---------------------------------------------------------------------------
# 1-2. 单一 head / revision 链连续
# ---------------------------------------------------------------------------


def test_single_alembic_head():
    """项目应当只存在一个 Alembic head。"""
    cfg = _make_alembic_config("sqlite+aiosqlite:///:memory:")
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert heads == [EXPECTED_HEAD], f"expected single head {EXPECTED_HEAD}, got {heads}"


def test_revision_chain_linear():
    """revision 链必须是单一前驱，且 base → head 连续。"""
    cfg = _make_alembic_config("sqlite+aiosqlite:///:memory:")
    script = ScriptDirectory.from_config(cfg)
    revisions = list(script.walk_revisions())
    # base → 9a1c2d3e4f50（head）应仅两条
    rev_ids = [r.revision for r in revisions]
    assert rev_ids == [EXPECTED_HEAD, EXPECTED_PREV], rev_ids
    # 链向下游
    head = script.get_revision(EXPECTED_HEAD)
    assert head.down_revision == EXPECTED_PREV
    base = script.get_revision(EXPECTED_PREV)
    assert base.down_revision is None


def test_no_branch_no_orphan():
    """不存在 branch、orphan revision。"""
    cfg = _make_alembic_config("sqlite+aiosqlite:///:memory:")
    script = ScriptDirectory.from_config(cfg)
    revs = list(script.walk_revisions())
    # 仅允许一个 head；说明无多分支
    assert script.get_heads() == [EXPECTED_HEAD]
    # 链长度必须为 2（base + head），无中间孤立节点
    rev_ids = [r.revision for r in revs]
    assert len(rev_ids) == 2, f"unexpected revisions: {rev_ids}"
    for rev in revs:
        assert not rev.branch_labels, f"unexpected branch labels: {rev.branch_labels}"


# ---------------------------------------------------------------------------
# 3-4. 空数据库 upgrade head / 关键表存在
# ---------------------------------------------------------------------------


def _sync_url(async_url: str) -> str:
    """将 ``sqlite+aiosqlite:///`` 转换为 ``sqlite:///`` 用于同步检查。"""
    if async_url.startswith("sqlite+aiosqlite:///"):
        return "sqlite:///" + async_url[len("sqlite+aiosqlite:///") :]
    return async_url


def test_empty_db_upgrade_creates_all_tables(temp_db_url: str):
    """空数据库执行 upgrade head 后应创建所有关键业务表。"""
    result = _run_alembic(temp_db_url, "upgrade", "head")
    assert result.returncode == 0, result.stderr
    combined = result.stdout + result.stderr
    assert "Running upgrade" in combined

    eng = sa.create_engine(_sync_url(temp_db_url))
    try:
        with eng.connect() as conn:
            rows = conn.execute(
                sa.text("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
            ).fetchall()
            actual = {r[0] for r in rows}
        missing = EXPECTED_TABLES - actual
        assert not missing, f"missing tables after upgrade head: {missing}"
    finally:
        eng.dispose()


def test_alembic_version_matches_head(temp_db_url: str):
    """upgrade head 后 alembic_version 应为 EXPECTED_HEAD。"""
    _run_alembic(temp_db_url, "upgrade", "head")
    eng = sa.create_engine(_sync_url(temp_db_url))
    try:
        with eng.connect() as conn:
            rev = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
        assert rev == EXPECTED_HEAD
    finally:
        eng.dispose()


# ---------------------------------------------------------------------------
# 5-7. 历史 revision 升级 / 旧数据保留 / login_attempts migration
# ---------------------------------------------------------------------------


def test_historical_upgrade_preserves_data_and_adds_login_attempts(temp_db_url: str):
    """从 fed59b3d6108 升级到 head，应保留旧数据并新增 login_attempts。"""
    assert _run_alembic(temp_db_url, "upgrade", EXPECTED_PREV).returncode == 0

    eng = sa.create_engine(_sync_url(temp_db_url))
    try:
        with eng.begin() as conn:
            now = datetime.now(UTC).isoformat()
            sub_id = str(uuid.uuid4())
        with eng.begin() as conn:
            conn.execute(
                sa.text(
                    "INSERT INTO subscriptions (id, name, topic, monitoring_mode, enabled, "
                    "content_languages, summary_language, regions, include_keywords, exclude_keywords, "
                    "scan_frequency, minimum_relevance_score, minimum_confidence_score, minimum_heat_score, "
                    "maximum_report_items, sort_mode, immediate_alert_enabled, created_at, updated_at) "
                    "VALUES (:id, :n, :t, :m, 1, :cl, :sl, :r, :ik, :ek, :sf, 0, 0, 0, 10, :sm, 0, :ts, :ts)"
                ),
                {
                    "id": sub_id,
                    "n": "T036 historical sub",
                    "t": "topic",
                    "m": "DOMAIN_DISCOVERY",
                    "cl": "[\"en\"]",
                    "sl": "en",
                    "r": "[]",
                    "ik": "[]",
                    "ek": "[]",
                    "sf": "1h",
                    "sm": "PRIORITY",
                    "ts": now,
                },
            )
            la = conn.execute(
                sa.text("SELECT name FROM sqlite_master WHERE type='table' AND name='login_attempts'")
            ).first()
            assert la is None, "login_attempts 应尚未存在"
    finally:
        eng.dispose()

    assert _run_alembic(temp_db_url, "upgrade", "head").returncode == 0

    eng = sa.create_engine(_sync_url(temp_db_url))
    try:
        with eng.connect() as conn:
            count = conn.execute(sa.text("SELECT COUNT(*) FROM subscriptions")).scalar()
            assert count == 1
            # login_attempts 表 + 索引
            tbl = conn.execute(
                sa.text("SELECT name FROM sqlite_master WHERE type='table' AND name='login_attempts'")
            ).first()
            assert tbl is not None
            idx_names = [
                r[0]
                for r in conn.execute(
                    sa.text(
                        "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='login_attempts' "
                        "AND name NOT LIKE 'sqlite_%' ORDER BY name"
                    )
                ).fetchall()
            ]
            assert "ix_login_attempts_blocked_until" in idx_names
            assert "ix_login_attempts_last_failure_at" in idx_names
            # 唯一约束 (dimension, key_hash) 触发
            now = datetime.now(UTC).isoformat()
            constraint_triggered = False
            try:
                with eng.begin() as tx_conn:
                    tx_conn.execute(
                        sa.text(
                            "INSERT INTO login_attempts (id, dimension, key_hash, failure_count, "
                            "window_started_at, last_failure_at, created_at, updated_at) "
                            "VALUES (:id, 'ip', 'k', 0, :t, :t, :t, :t)"
                        ),
                        {"id": str(uuid.uuid4()), "t": now},
                    )
                    tx_conn.execute(
                        sa.text(
                            "INSERT INTO login_attempts (id, dimension, key_hash, failure_count, "
                            "window_started_at, last_failure_at, created_at, updated_at) "
                            "VALUES (:id, 'ip', 'k', 0, :t, :t, :t, :t)"
                        ),
                        {"id": str(uuid.uuid4()), "t": now},
                    )
            except sa.exc.IntegrityError:
                constraint_triggered = True
            assert constraint_triggered, "唯一约束未触发"
    finally:
        eng.dispose()


# ---------------------------------------------------------------------------
# 8. downgrade / upgrade 循环
# ---------------------------------------------------------------------------


def test_downgrade_then_upgrade_roundtrip(temp_db_url: str):
    """downgrade 到 fed59b3d6108 仅删 login_attempts；再 upgrade head 恢复。"""
    assert _run_alembic(temp_db_url, "upgrade", "head").returncode == 0
    eng = sa.create_engine(_sync_url(temp_db_url))
    try:
        with eng.begin() as conn:
            now = datetime.now(UTC).isoformat()
            conn.execute(
                sa.text(
                    "INSERT INTO subscriptions (id, name, topic, monitoring_mode, enabled, "
                    "content_languages, summary_language, regions, include_keywords, exclude_keywords, "
                    "scan_frequency, minimum_relevance_score, minimum_confidence_score, minimum_heat_score, "
                    "maximum_report_items, sort_mode, immediate_alert_enabled, created_at, updated_at) "
                    "VALUES (:id, :n, :t, :m, 1, :cl, :sl, :r, :ik, :ek, :sf, 0, 0, 0, 10, :sm, 0, :ts, :ts)"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "n": "T036 downgrade sub",
                    "t": "topic",
                    "m": "DOMAIN_DISCOVERY",
                    "cl": "[\"en\"]",
                    "sl": "en",
                    "r": "[]",
                    "ik": "[]",
                    "ek": "[]",
                    "sf": "1h",
                    "sm": "PRIORITY",
                    "ts": now,
                },
            )
    finally:
        eng.dispose()

    # downgrade
    assert _run_alembic(temp_db_url, "downgrade", EXPECTED_PREV).returncode == 0
    eng = sa.create_engine(_sync_url(temp_db_url))
    try:
        with eng.connect() as conn:
            la = conn.execute(
                sa.text("SELECT name FROM sqlite_master WHERE type='table' AND name='login_attempts'")
            ).first()
            assert la is None
            assert conn.execute(sa.text("SELECT COUNT(*) FROM subscriptions")).scalar() == 1
            assert conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar() == EXPECTED_PREV
    finally:
        eng.dispose()

    # 再 upgrade
    assert _run_alembic(temp_db_url, "upgrade", "head").returncode == 0
    eng = sa.create_engine(_sync_url(temp_db_url))
    try:
        with eng.connect() as conn:
            la = conn.execute(
                sa.text("SELECT name FROM sqlite_master WHERE type='table' AND name='login_attempts'")
            ).first()
            assert la is not None
            assert conn.execute(sa.text("SELECT COUNT(*) FROM subscriptions")).scalar() == 1
            assert conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar() == EXPECTED_HEAD
    finally:
        eng.dispose()


# ---------------------------------------------------------------------------
# 9. ORM metadata 与数据库关键表一致
# ---------------------------------------------------------------------------


def test_orm_metadata_matches_migration_tables():
    """ORM 模型声明的表名集合必须包含在 migration 创建的表集合内。"""
    orm_tables = {mapper.__tablename__ for mapper in ORM_TABLE_MAP.values()}
    assert orm_tables.issubset(EXPECTED_TABLES), orm_tables - EXPECTED_TABLES
    # 反向：migration 表必须在 ORM 中注册（除 alembic_version）
    migration_business_tables = EXPECTED_TABLES - {"alembic_version"}
    missing = migration_business_tables - orm_tables
    assert not missing, missing


# ---------------------------------------------------------------------------
# 10. README 中不应硬编码过期 Alembic head
# ---------------------------------------------------------------------------


def test_readme_mentions_current_head():
    """README 必须显式提及当前 Alembic head（9a1c2d3e4f50），避免用户跟进过时文档。

    注：可以同时提及历史 revision 作为基线说明；只要当前 head 出现即合规。
    """
    readme = README_PATH.read_text(encoding="utf-8")
    assert EXPECTED_HEAD in readme, (
        f"README 未提及当前 Alembic head {EXPECTED_HEAD}；请在快速启动段或数据库注意事项中补充"
    )


# ---------------------------------------------------------------------------
# 11. .env.example 必需变量存在
# ---------------------------------------------------------------------------


def test_env_example_required_vars():
    """所有 Settings 字段必须在 .env.example 中有对应占位。"""
    env_text = ENV_EXAMPLE_PATH.read_text(encoding="utf-8")
    config_text = CONFIG_PATH.read_text(encoding="utf-8")
    # 解析 Settings 字段
    field_names = re.findall(r"^\s{4}([A-Z][A-Z0-9_]+):\s*", config_text, flags=re.MULTILINE)
    missing = []
    for name in field_names:
        if not re.search(rf"^{re.escape(name)}\s*=", env_text, flags=re.MULTILINE):
            missing.append(name)
    assert not missing, f".env.example missing required vars: {missing}"


# ---------------------------------------------------------------------------
# 12. Scheduler DB 不由主 Alembic 管理
# ---------------------------------------------------------------------------


def test_scheduler_db_not_managed_by_alembic():
    """主 Alembic migration 不应触碰 scheduler.db / apscheduler_jobs 表。"""
    versions_dir = ALEMBIC_DIR / "versions"
    for rev_file in versions_dir.glob("*.py"):
        text = rev_file.read_text(encoding="utf-8")
        assert "scheduler.db" not in text
        assert "apscheduler_jobs" not in text


def test_scheduler_db_self_managed_by_apscheduler():
    """scheduler_service 中应包含 SQLAlchemyJobStore 自建 scheduler.db。"""
    scheduler_service = (BACKEND_DIR / "app" / "services" / "scheduler_service.py").read_text(encoding="utf-8")
    assert "SQLAlchemyJobStore" in scheduler_service
    assert "scheduler.db" in scheduler_service
