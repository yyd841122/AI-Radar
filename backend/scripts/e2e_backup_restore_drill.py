"""T035 隔离端到端恢复演练脚本

完全在临时目录中执行：

1. 创建临时业务 SQLite（写入可识别数据）；
2. 创建临时 Scheduler DB（写入测试 job）；
3. 执行备份；
4. 破坏原数据库；
5. 执行恢复；
6. 验证原数据是否被恢复；
7. 验证 Scheduler 数据是否被恢复；
8. 验证 checksum / integrity_check / Alembic revision；
9. 删除全部临时数据。

**绝不触碰** 真实 ``backend/data/`` 下的数据库。
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

# 把 backend 加入 sys.path，让脚本可独立运行
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.database_backup_service import (  # noqa: E402
    BackupSettings,
    create_backup,
    restore_backup,
    sha256_of_file,
    verify_backup,
)

BUSINESS_TABLES = [
    "alembic_version",
    "subscriptions",
    "data_sources",
    "search_strategies",
    "scan_runs",
    "scan_source_runs",
    "subscription_matches",
    "hotspot_events",
    "hotspot_sources",
    "raw_contents",
    "reports",
    "notification_rules",
    "notification_deliveries",
    "system_settings",
    "api_usage_logs",
    "source_cursors",
    "login_attempts",
]


def create_fake_main_db(path: Path) -> str:
    """构造一个仿生产结构的临时主数据库。"""
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        conn.execute("INSERT INTO alembic_version VALUES ('9a1c2d3e4f50')")
        conn.execute("""CREATE TABLE subscriptions (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1
        )""")
        conn.execute("""CREATE TABLE data_sources (
            id TEXT PRIMARY KEY, name TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE search_strategies (
            id TEXT PRIMARY KEY, subscription_id TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE scan_runs (
            id TEXT PRIMARY KEY, status TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE scan_source_runs (
            id TEXT PRIMARY KEY, scan_run_id TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE subscription_matches (
            id TEXT PRIMARY KEY, subscription_id TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE hotspot_events (
            id TEXT PRIMARY KEY, title TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE hotspot_sources (
            id TEXT PRIMARY KEY, hotspot_id TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE raw_contents (
            id TEXT PRIMARY KEY, source_id TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE reports (
            id TEXT PRIMARY KEY, title TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE notification_rules (
            id TEXT PRIMARY KEY, channel TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE notification_deliveries (
            id TEXT PRIMARY KEY, rule_id TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE system_settings (
            key TEXT PRIMARY KEY, value TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE api_usage_logs (
            id TEXT PRIMARY KEY, endpoint TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE source_cursors (
            source_id TEXT PRIMARY KEY, cursor TEXT
        )""")
        conn.execute("""CREATE TABLE login_attempts (
            id TEXT PRIMARY KEY, dimension TEXT NOT NULL
        )""")

        # 写入可识别数据
        for tbl, sql in [
            ("subscriptions", "INSERT INTO subscriptions VALUES (?, ?, ?)"),
            ("data_sources", "INSERT INTO data_sources VALUES (?, ?)"),
            ("hotspot_events", "INSERT INTO hotspot_events VALUES (?, ?)"),
            ("reports", "INSERT INTO reports VALUES (?, ?)"),
        ]:
            pass

        conn.execute(
            "INSERT INTO subscriptions VALUES (?, ?, ?)",
            ("11111111-1111-1111-1111-111111111111", "e2e-subscription-1", 1),
        )
        conn.execute(
            "INSERT INTO data_sources VALUES (?, ?)",
            ("22222222-2222-2222-2222-222222222222", "e2e-source-1"),
        )
        conn.execute(
            "INSERT INTO hotspot_events VALUES (?, ?)",
            ("33333333-3333-3333-3333-333333333333", "e2e-hotspot-title"),
        )
        conn.execute(
            "INSERT INTO reports VALUES (?, ?)",
            ("44444444-4444-4444-4444-444444444444", "e2e-report-1"),
        )
        conn.execute(
            "INSERT INTO system_settings VALUES (?, ?)",
            ("site_name", "E2E_DRILL"),
        )
        conn.commit()
    finally:
        conn.close()
    return "9a1c2d3e4f50"


def create_fake_scheduler_db(path: Path) -> None:
    """构造一个仿 APScheduler 结构的临时 Scheduler DB。"""
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(
            """CREATE TABLE apscheduler_jobs (
                id VARCHAR(191) PRIMARY KEY,
                next_run_time FLOAT,
                job_state BLOB
            )"""
        )
        conn.execute(
            "INSERT INTO apscheduler_jobs VALUES (?, ?, ?)",
            (
                "subscription_scan:11111111-1111-1111-1111-111111111111",
                9999999999.0,
                b"e2e-job-state",
            ),
        )
        conn.commit()
    finally:
        conn.close()


def assert_main_db_intact(path: Path) -> None:
    """校验恢复后的主数据库内容。"""
    conn = sqlite3.connect(str(path))
    try:
        rev = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        assert rev and rev[0] == "9a1c2d3e4f50", f"alembic version mismatch: {rev}"

        sub = conn.execute(
            "SELECT name FROM subscriptions WHERE id=?",
            ("11111111-1111-1111-1111-111111111111",),
        ).fetchone()
        assert sub and sub[0] == "e2e-subscription-1", f"subscription missing: {sub}"

        src = conn.execute(
            "SELECT name FROM data_sources WHERE id=?",
            ("22222222-2222-2222-2222-222222222222",),
        ).fetchone()
        assert src and src[0] == "e2e-source-1", f"data_source missing: {src}"

        hot = conn.execute(
            "SELECT title FROM hotspot_events WHERE id=?",
            ("33333333-3333-3333-3333-333333333333",),
        ).fetchone()
        assert hot and hot[0] == "e2e-hotspot-title", f"hotspot missing: {hot}"

        setting = conn.execute(
            "SELECT value FROM system_settings WHERE key=?", ("site_name",)
        ).fetchone()
        assert setting and setting[0] == "E2E_DRILL", f"setting missing: {setting}"

        # 表数量
        tables = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        ]
        for t in BUSINESS_TABLES:
            assert t in tables, f"missing table: {t}"

        # integrity_check
        integrity = conn.execute("PRAGMA integrity_check").fetchone()
        assert integrity and integrity[0].lower() == "ok", f"integrity: {integrity}"
    finally:
        conn.close()


def assert_scheduler_db_intact(path: Path) -> None:
    """校验恢复后的 Scheduler DB。"""
    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute("SELECT id, job_state FROM apscheduler_jobs").fetchone()
        assert row is not None, "no jobs in scheduler DB"
        assert row[0] == "subscription_scan:11111111-1111-1111-1111-111111111111"
        assert row[1] == b"e2e-job-state"
        integrity = conn.execute("PRAGMA integrity_check").fetchone()
        assert integrity and integrity[0].lower() == "ok"
    finally:
        conn.close()


def main() -> int:
    print(f"[{datetime.now(UTC).isoformat()}] E2E drill starting")
    workdir = Path(tempfile.mkdtemp(prefix="ai_radar_e2e_drill_"))
    try:
        # 1) 准备数据
        main_db = workdir / "ai_radar.db"
        scheduler_db = workdir / "scheduler.db"
        backup_root = workdir / "backups"
        backup_root.mkdir(parents=True, exist_ok=True)
        create_fake_main_db(main_db)
        create_fake_scheduler_db(scheduler_db)
        print(f"  created: {main_db}")
        print(f"  created: {scheduler_db}")
        print(f"  backup root: {backup_root}")

        # 2) 备份
        settings = BackupSettings(
            backup_directory=backup_root,
            main_db_path=main_db,
            scheduler_db_path=scheduler_db,
            retention_days=14,
            retention_count=10,
            include_scheduler_db=True,
            verify_after_create=True,
        )
        backup_dir = create_backup(settings)
        print(f"  backup created: {backup_dir}")

        # 3) 校验备份
        v = verify_backup(backup_dir)
        assert v.ok and v.files_checked == 2
        print(
            f"  backup verified: files={v.files_checked} "
            f"revision={v.manifest.alembic_revision}"
        )

        # 4) 破坏原数据
        conn = sqlite3.connect(str(main_db))
        conn.execute("DELETE FROM subscriptions")
        conn.execute("UPDATE system_settings SET value='MUTATED' WHERE key='site_name'")
        conn.commit()
        conn.close()
        conn = sqlite3.connect(str(scheduler_db))
        conn.execute("DELETE FROM apscheduler_jobs")
        conn.commit()
        conn.close()
        print("  source databases destroyed")

        # 5) 恢复
        result = restore_backup(
            backup_dir,
            main_db_target=main_db,
            scheduler_db_target=scheduler_db,
            include_scheduler_db=True,
        )
        print(f"  restore result: {result}")

        # 6) 验证
        assert_main_db_intact(main_db)
        print("  main DB recovery verified")
        assert_scheduler_db_intact(scheduler_db)
        print("  scheduler DB recovery verified")

        # 7) 重新校验 manifest
        v2 = verify_backup(backup_dir)
        assert v2.ok
        print(f"  backup re-verify OK revision={v2.manifest.alembic_revision}")

        # 8) 文件级检查
        manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
        for db in manifest["databases"]:
            actual_sha = sha256_of_file(backup_dir / db["file_name"])
            assert actual_sha == db["sha256"], (
                f"sha mismatch for {db['file_name']}"
            )
        print("  all sha256 verified against manifest")

        print(f"[{datetime.now(UTC).isoformat()}] E2E drill SUCCESS")
        return 0
    except Exception as e:
        print(f"[FAIL] {e!r}")
        import traceback

        traceback.print_exc()
        return 1
    finally:
        # 9) 清理
        # Windows 上 sqlite3 fd 仍可能持有；先 GC 再尝试删除
        import gc

        gc.collect()
        time.sleep(0.2)
        try:
            shutil.rmtree(workdir)
        except OSError:
            pass
        print(f"  cleaned: {workdir}")


if __name__ == "__main__":
    raise SystemExit(main())
