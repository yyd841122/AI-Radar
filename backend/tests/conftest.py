"""AI Hot Radar - Test Configuration

Sets up fail-closed network isolation for all tests.
This fixture runs automatically for every test to ensure no real
HTTP requests or SMTP connections are made during testing.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def block_real_network(monkeypatch):
    """Block all real network calls in tests.

    This fixture runs automatically for every test to ensure no real
    HTTP requests or SMTP connections are made during testing.
    Tests that use MockTransport with explicit transport parameter
    are allowed to pass through.
    """
    import smtplib

    import httpx

    # Block httpx real requests - allow MockTransport
    class SafeAsyncClient(httpx.AsyncClient):
        """AsyncClient that blocks real network unless transport is provided."""

        def __init__(self, *args, **kwargs):
            # Check if transport is provided (test mock)
            has_transport = "transport" in kwargs or (
                args and hasattr(args[0], "__class__")
                and "transport" in str(type(args[0]).__init__.__code__.co_varnames)
            )
            # If no transport, we need to block. But we can't call super() without a real transport.
            # Instead, store a flag and handle in request()
            self._has_mock_transport = has_transport
            if not has_transport:
                # Use a null transport to prevent real network calls
                kwargs["transport"] = httpx.MockTransport(lambda req: httpx.Response(200, text=""))
            super().__init__(*args, **kwargs)

        async def request(self, *args, **kwargs):
            # If we have a real transport (not our mock), block it
            if not self._has_mock_transport:
                raise RuntimeError(
                    "Real network access is forbidden in tests. "
                    "Use mock clients or MockTransport instead."
                )
            return await super().request(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", SafeAsyncClient)

    # Block smtplib.SMTP
    class BlockedSMTP:
        def __init__(self, *args, **kwargs):
            raise RuntimeError(
                "Real SMTP access is forbidden in tests. "
                "Use mock clients instead."
            )

        def __enter__(self):
            raise RuntimeError("Real SMTP access is forbidden in tests.")

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(smtplib, "SMTP", BlockedSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", BlockedSMTP)

    # Block synchronous httpx.Client - allow if transport provided
    class SafeSyncClient(httpx.Client):
        """SyncClient that blocks real network unless transport is provided."""

        def __init__(self, *args, **kwargs):
            has_transport = "transport" in kwargs
            self._has_mock_transport = has_transport
            if not has_transport:
                kwargs["transport"] = httpx.MockTransport(lambda req: httpx.Response(200, text=""))
            super().__init__(*args, **kwargs)

        def request(self, *args, **kwargs):
            if not self._has_mock_transport:
                raise RuntimeError(
                    "Real network access is forbidden in tests. "
                    "Use mock clients or MockTransport instead."
                )
            return super().request(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", SafeSyncClient)


# ============================================================================
# T035 数据库备份测试共享 fixture
# ============================================================================


@pytest.fixture
def backup_root(tmp_path: Path) -> Path:
    """隔离的备份根目录。"""
    root = tmp_path / "backups"
    root.mkdir(parents=True, exist_ok=True)
    return root


@pytest.fixture
def fake_main_db(tmp_path: Path) -> Path:
    """创建一个含真实业务表结构 + 测试数据的临时主数据库。"""
    db_path = tmp_path / "main.db"
    conn = sqlite3.connect(str(db_path))
    try:
        # 模拟 Alembic version
        conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        conn.execute("INSERT INTO alembic_version VALUES ('9a1c2d3e4f50')")

        # 模拟业务关键表（覆盖 EXPECTED_MAIN_TABLES 所有项）
        for ddl in [
            """CREATE TABLE subscriptions (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1
            )""",
            """CREATE TABLE data_sources (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL
            )""",
            """CREATE TABLE search_strategies (
                id TEXT PRIMARY KEY,
                subscription_id TEXT NOT NULL
            )""",
            """CREATE TABLE scan_runs (
                id TEXT PRIMARY KEY,
                status TEXT NOT NULL
            )""",
            """CREATE TABLE scan_source_runs (
                id TEXT PRIMARY KEY,
                scan_run_id TEXT NOT NULL
            )""",
            """CREATE TABLE subscription_matches (
                id TEXT PRIMARY KEY,
                subscription_id TEXT NOT NULL
            )""",
            """CREATE TABLE hotspot_events (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL
            )""",
            """CREATE TABLE hotspot_sources (
                id TEXT PRIMARY KEY,
                hotspot_id TEXT NOT NULL
            )""",
            """CREATE TABLE raw_contents (
                id TEXT PRIMARY KEY,
                source_id TEXT NOT NULL
            )""",
            """CREATE TABLE reports (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL
            )""",
            """CREATE TABLE notification_rules (
                id TEXT PRIMARY KEY,
                channel TEXT NOT NULL
            )""",
            """CREATE TABLE notification_deliveries (
                id TEXT PRIMARY KEY,
                rule_id TEXT NOT NULL
            )""",
            """CREATE TABLE system_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )""",
            """CREATE TABLE api_usage_logs (
                id TEXT PRIMARY KEY,
                endpoint TEXT NOT NULL
            )""",
            """CREATE TABLE source_cursors (
                source_id TEXT PRIMARY KEY,
                cursor TEXT
            )""",
            """CREATE TABLE login_attempts (
                id TEXT PRIMARY KEY,
                dimension TEXT NOT NULL
            )""",
        ]:
            conn.execute(ddl)
        conn.execute(
            "INSERT INTO subscriptions VALUES (?, ?, ?)",
            ("00000000-0000-0000-0000-000000000001", "test-sub", 1),
        )
        conn.execute(
            "INSERT INTO data_sources VALUES (?, ?)",
            ("00000000-0000-0000-0000-000000000002", "src-1"),
        )
        conn.execute(
            "INSERT INTO hotspot_events VALUES (?, ?)",
            ("00000000-0000-0000-0000-000000000003", "hot-1"),
        )
        conn.commit()
    finally:
        conn.close()
    return db_path


@pytest.fixture
def fake_scheduler_db(tmp_path: Path) -> Path:
    """创建一个含 apscheduler_jobs 表的临时 Scheduler 数据库。"""
    db_path = tmp_path / "scheduler.db"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """CREATE TABLE apscheduler_jobs (
                id VARCHAR(191) PRIMARY KEY,
                next_run_time FLOAT
            )"""
        )
        conn.execute(
            "INSERT INTO apscheduler_jobs VALUES (?, ?)",
            ("subscription_scan:00000000-0000-0000-0000-000000000001", 1234567890.0),
        )
        conn.commit()
    finally:
        conn.close()
    return db_path


@pytest.fixture
def fake_settings(
    backup_root: Path,
    fake_main_db: Path,
    fake_scheduler_db: Path,
):
    """构造一个完全在 tmp_path 内的 BackupSettings。"""
    from app.services import database_backup_service as svc

    return svc.BackupSettings(
        backup_directory=backup_root,
        main_db_path=fake_main_db,
        scheduler_db_path=fake_scheduler_db,
        retention_days=14,
        retention_count=10,
        include_scheduler_db=True,
        verify_after_create=True,
    )


@pytest.fixture
def isolated_env(monkeypatch, tmp_path: Path):
    """隔离环境变量，避免加载真实 .env。"""
    monkeypatch.setenv("BACKUP_DIRECTORY", str(tmp_path / "backups"))
    monkeypatch.setenv("BACKUP_RETENTION_DAYS", "14")
    monkeypatch.setenv("BACKUP_RETENTION_COUNT", "30")
    monkeypatch.setenv("BACKUP_INCLUDE_SCHEDULER_DB", "true")
    monkeypatch.setenv("BACKUP_VERIFY_AFTER_CREATE", "true")
    yield tmp_path
