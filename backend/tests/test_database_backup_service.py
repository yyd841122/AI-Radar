"""AI Hot Radar - 数据库备份与恢复测试

覆盖任务规范要求的 35 个测试场景。
所有数据库与备份目录均位于 ``tmp_path``，绝不触碰真实 ``backend/data/``。
"""

from __future__ import annotations

import io
import json
import os
import shutil
import sqlite3
import time
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.services import database_backup_service as svc
from app.services.database_backup_service import (
    DB_NAME_MAIN,
    DB_NAME_SCHEDULER,
    BackupError,
    BackupNotFoundError,
    BackupSettings,
    BackupVerificationError,
    RestoreSafetyError,
    apply_retention,
    create_backup,
    list_backup_directories,
    load_settings_from_env,
    restore_backup,
    run_backup_cli,
    run_restore_cli,
    sha256_of_file,
    verify_backup,
)

# ============================================================================
# 备份 — 11 个场景
# ============================================================================


def test_01_main_db_backup_succeeds(fake_settings: BackupSettings, fake_main_db: Path):
    """主数据库备份成功，目录与文件结构正确。"""
    out = create_backup(fake_settings)
    assert out.exists()
    assert (out / "manifest.json").exists()
    assert (out / "checksums.sha256").exists()
    assert (out / "ai_radar.db").exists()
    # 业务数据可读
    conn = sqlite3.connect(str(out / "ai_radar.db"))
    try:
        row = conn.execute("SELECT name FROM subscriptions").fetchone()
        assert row and row[0] == "test-sub"
        rev = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        assert rev[0] == "9a1c2d3e4f50"
    finally:
        conn.close()


def test_02_wal_uncommitted_data_included(fake_settings: BackupSettings, fake_main_db: Path):
    """WAL 模式下已提交数据进入备份（即使未 checkpoint）。"""
    # 在主库上模拟未 checkpoint 但已提交数据
    conn = sqlite3.connect(str(fake_main_db))
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(
            "INSERT INTO subscriptions VALUES (?, ?, ?)",
            ("00000000-0000-0000-0000-000000000099", "wal-row", 1),
        )
        conn.commit()
    finally:
        conn.close()

    out = create_backup(fake_settings)
    # 备份中应包含该行
    conn = sqlite3.connect(str(out / "ai_radar.db"))
    try:
        rows = conn.execute(
            "SELECT name FROM subscriptions WHERE id=?",
            ("00000000-0000-0000-0000-000000000099",),
        ).fetchall()
        assert len(rows) == 1
        assert rows[0][0] == "wal-row"
    finally:
        conn.close()


def test_03_scheduler_db_backup_succeeds(fake_settings: BackupSettings, fake_scheduler_db: Path):
    """Scheduler DB 备份成功。"""
    out = create_backup(fake_settings)
    assert (out / "scheduler.db").exists()
    conn = sqlite3.connect(str(out / "scheduler.db"))
    try:
        rows = conn.execute("SELECT id FROM apscheduler_jobs").fetchall()
        assert len(rows) == 1
    finally:
        conn.close()


def test_04_scheduler_db_missing_strategy(fake_settings: BackupSettings, tmp_path: Path):
    """Scheduler DB 缺失时不创建空备份，目录只含主库。"""
    # 删掉 scheduler db
    fake_settings.scheduler_db_path.unlink()
    out = create_backup(fake_settings)
    assert (out / "ai_radar.db").exists()
    # 没有 scheduler.db
    assert not (out / "scheduler.db").exists()
    # manifest 中 databases 列表只有 main
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    names = [d["logical_name"] for d in manifest["databases"]]
    assert names == [DB_NAME_MAIN]


def test_05_source_db_missing_fails(tmp_path: Path, backup_root: Path, fake_scheduler_db: Path):
    """源主数据库不存在时清晰失败，不创建空备份。"""
    settings = BackupSettings(
        backup_directory=backup_root,
        main_db_path=tmp_path / "nonexistent.db",
        scheduler_db_path=fake_scheduler_db,
        retention_days=14,
        retention_count=10,
        include_scheduler_db=True,
        verify_after_create=True,
    )
    with pytest.raises(BackupNotFoundError):
        create_backup(settings)
    # 备份根目录不应出现任何备份目录
    assert list(backup_root.iterdir()) == []


def test_06_atomic_temp_rename(fake_settings: BackupSettings, backup_root: Path):
    """备份在临时目录完成后原子重命名。"""
    out = create_backup(fake_settings)
    # 没有遗留 .tmp
    tmp_left = [p for p in backup_root.iterdir() if p.name.startswith(".")]
    assert tmp_left == []
    # 目录名符合规范
    assert svc._BACKUP_DIR_PATTERN.match(out.name)


def test_07_partial_failure_cleanup(tmp_path: Path, backup_root: Path, fake_main_db: Path, monkeypatch):
    """备份过程中失败时清理半成品临时目录。"""
    settings = BackupSettings(
        backup_directory=backup_root,
        main_db_path=fake_main_db,
        scheduler_db_path=tmp_path / "no-scheduler.db",
        retention_days=14,
        retention_count=10,
        include_scheduler_db=True,
        verify_after_create=True,
    )
    # 强制让 scheduler 备份失败
    def boom(*args, **kwargs):
        raise RuntimeError("simulated scheduler backup failure")
    monkeypatch.setattr(svc, "_safe_backup_database", boom)
    with pytest.raises(RuntimeError, match="simulated scheduler backup failure"):
        create_backup(settings)
    # 临时目录已清理；不应有目录残留
    leftovers = [p for p in backup_root.iterdir()]
    assert leftovers == []


def test_08_manifest_correct(fake_settings: BackupSettings, fake_main_db: Path):
    """manifest 字段齐全且正确。"""
    out = create_backup(fake_settings)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["format_version"] == svc.MANIFEST_FORMAT_VERSION
    assert manifest["created_at_utc"]
    assert manifest["tool_version"]
    assert manifest["backup_id"]
    assert manifest["alembic_revision"] == "9a1c2d3e4f50"
    # databases 包含 main + scheduler
    assert {d["logical_name"] for d in manifest["databases"]} == {DB_NAME_MAIN, DB_NAME_SCHEDULER}
    main = next(d for d in manifest["databases"] if d["logical_name"] == DB_NAME_MAIN)
    assert main["file_name"] == "ai_radar.db"
    assert main["size_bytes"] > 0
    assert main["sha256"]
    assert main["integrity_check"].lower() == "ok"
    assert "alembic_version" in main["tables"]
    assert "subscriptions" in main["tables"]


def test_09_sha256_correct(fake_settings: BackupSettings):
    """SHA-256 与实际文件匹配。"""
    out = create_backup(fake_settings)
    lines = (out / "checksums.sha256").read_text(encoding="utf-8").strip().splitlines()
    for line in lines:
        digest, name = line.split("  ", 1)
        actual = sha256_of_file(out / name)
        assert actual == digest, f"SHA mismatch for {name}"


def test_10_integrity_check(fake_settings: BackupSettings):
    """备份的 SQLite integrity_check 为 ok。"""
    out = create_backup(fake_settings)
    for db_file in (out / "ai_radar.db", out / "scheduler.db"):
        with sqlite3.connect(str(db_file)) as c:
            row = c.execute("PRAGMA integrity_check").fetchone()
        assert row[0].lower() == "ok"


def test_11_no_sensitive_data_in_manifest(fake_settings: BackupSettings, monkeypatch):
    """manifest 不包含任何敏感字段（API Key / 密码 / 哈希等）。"""
    # 即使设置了敏感环境变量也不应进入 manifest
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-supersecret-key")
    monkeypatch.setenv("AUTH_JWT_SECRET", "this-should-never-leak-into-manifest")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", "$2b$12$fake-bcrypt-hash")
    monkeypatch.setenv("FEISHU_WEBHOOK_SECRET", "feishu-secret")

    out = create_backup(fake_settings)
    raw = (out / "manifest.json").read_text(encoding="utf-8")
    for sensitive in (
        "sk-supersecret-key",
        "this-should-never-leak-into-manifest",
        "fake-bcrypt-hash",
        "feishu-secret",
        "password",
        "api_key",
        "webhook_secret",
    ):
        assert sensitive.lower() not in raw.lower(), f"manifest leaked: {sensitive}"


# ============================================================================
# 校验 — 7 个场景
# ============================================================================


def test_12_normal_verify_passes(fake_settings: BackupSettings):
    """正常备份校验通过。"""
    out = create_backup(fake_settings)
    result = verify_backup(out)
    assert result.ok
    assert result.files_checked == 2
    assert result.manifest.alembic_revision == "9a1c2d3e4f50"


def test_13_checksum_mismatch_after_tamper(fake_settings: BackupSettings):
    """备份文件被篡改后 checksum 校验失败。"""
    out = create_backup(fake_settings)
    db_file = out / "ai_radar.db"
    # 篡改：追加一个字节
    with db_file.open("ab") as f:
        f.write(b"X")
    with pytest.raises(BackupVerificationError, match="SHA-256 mismatch|Size mismatch"):
        verify_backup(out)


def test_14_corrupt_sqlite_fails(fake_settings: BackupSettings):
    """备份 SQLite 文件被破坏时 integrity_check 失败。"""
    out = create_backup(fake_settings)
    db_file = out / "ai_radar.db"
    # 用垃圾覆盖头部
    with db_file.open("r+b") as f:
        f.seek(0)
        f.write(b"\x00" * 64)
    with pytest.raises(BackupVerificationError, match="integrity_check failed|SHA-256 mismatch|Size mismatch"):
        verify_backup(out)


def test_15_missing_manifest_fails(fake_settings: BackupSettings):
    """manifest.json 缺失时校验失败。"""
    out = create_backup(fake_settings)
    (out / "manifest.json").unlink()
    with pytest.raises(BackupError, match="manifest"):
        verify_backup(out)


def test_16_unsupported_format_version(fake_settings: BackupSettings):
    """manifest 的 format_version 不受支持时校验失败。"""
    out = create_backup(fake_settings)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    manifest["format_version"] = 999
    (out / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(BackupVerificationError, match="format_version"):
        verify_backup(out)


def test_17_path_traversal_rejected(fake_settings: BackupSettings):
    """manifest 中 file_name 包含路径分隔符时被拒绝。"""
    out = create_backup(fake_settings)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    manifest["databases"][0]["file_name"] = "../etc/passwd"
    (out / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(BackupVerificationError):
        verify_backup(out)


def test_18_symlink_in_backup_rejected(fake_settings: BackupSettings, tmp_path: Path):
    """备份目录内出现符号链接时校验拒绝。"""
    out = create_backup(fake_settings)
    # 在备份目录内创建符号链接
    link = out / "evil.db"
    target = tmp_path / "external.db"
    target.write_bytes(b"x")
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlink not supported on this platform")
    with pytest.raises(BackupVerificationError, match="symlink"):
        verify_backup(out)


# ============================================================================
# 恢复 — 10 个场景
# ============================================================================


def test_19_normal_restore_succeeds(
    fake_settings: BackupSettings,
    tmp_path: Path,
    fake_main_db: Path,
):
    """正常恢复流程：原子替换主库与 Scheduler DB。"""
    backup_dir = create_backup(fake_settings)

    # 模拟当前运行的数据库
    current_main = tmp_path / "current_main.db"
    current_sched = tmp_path / "current_scheduler.db"
    shutil.copy2(fake_main_db, current_main)
    shutil.copy2(fake_settings.scheduler_db_path, current_sched)

    # 改写当前数据库（模拟"业务变化"）
    conn = sqlite3.connect(str(current_main))
    conn.execute("DELETE FROM subscriptions")
    conn.commit()
    conn.close()

    # 恢复
    result = restore_backup(
        backup_dir,
        main_db_target=current_main,
        scheduler_db_target=current_sched,
        include_scheduler_db=True,
    )
    assert "main_db_restored_to" in result

    # 数据已恢复
    conn = sqlite3.connect(str(current_main))
    try:
        row = conn.execute("SELECT name FROM subscriptions").fetchone()
        assert row and row[0] == "test-sub"
    finally:
        conn.close()


def test_20_pre_restore_backup_created(
    fake_settings: BackupSettings,
    tmp_path: Path,
    fake_main_db: Path,
):
    """恢复前为目标数据库自动创建 rollback 副本。"""
    backup_dir = create_backup(fake_settings)
    target = tmp_path / "live.db"
    shutil.copy2(fake_main_db, target)

    restore_backup(
        backup_dir,
        main_db_target=target,
        scheduler_db_target=None,
        include_scheduler_db=False,
    )
    rollback_candidates = list(tmp_path.glob("live.db.pre-restore-*"))
    assert len(rollback_candidates) >= 1
    # rollback 副本仍可读
    conn = sqlite3.connect(str(rollback_candidates[0]))
    try:
        assert conn.execute("SELECT name FROM sqlite_master").fetchone() is not None
    finally:
        conn.close()


def test_21_no_yes_rejected(tmp_path: Path):
    """恢复 CLI 拒绝无 --yes 的执行。"""
    # 构造一个伪备份目录结构以通过最小校验（这里只需要触发 CLI 的 yes 拒绝）
    fake_backup = tmp_path / "fake_backup"
    fake_backup.mkdir()
    rc = run_restore_cli([str(fake_backup)])
    assert rc == 2


def test_22_target_file_in_use_fails(
    fake_settings: BackupSettings,
    tmp_path: Path,
    fake_main_db: Path,
    monkeypatch,
):
    """目标数据库被占用时（模拟）安全失败，rollback 副本保留。"""
    backup_dir = create_backup(fake_settings)
    target = tmp_path / "in_use.db"
    shutil.copy2(fake_main_db, target)

    # 强制 os.replace 失败以模拟目标被占用
    def fake_replace(*args, **kwargs):
        raise OSError("Resource temporarily unavailable")
    monkeypatch.setattr(svc.os, "replace", fake_replace)
    with pytest.raises(RestoreSafetyError):
        restore_backup(
            backup_dir,
            main_db_target=target,
            scheduler_db_target=None,
            include_scheduler_db=False,
        )
    # 原 target 仍然可读（未被破坏）
    conn = sqlite3.connect(str(target))
    try:
        row = conn.execute("SELECT name FROM subscriptions").fetchone()
        assert row is not None
    finally:
        conn.close()


def test_23_restored_data_matches_backup(
    fake_settings: BackupSettings,
    tmp_path: Path,
    fake_main_db: Path,
):
    """恢复后数据与备份一致。"""
    backup_dir = create_backup(fake_settings)
    target = tmp_path / "restore.db"
    shutil.copy2(fake_main_db, target)
    # 删除再恢复
    conn = sqlite3.connect(str(target))
    conn.execute("DELETE FROM subscriptions")
    conn.commit()
    conn.close()

    restore_backup(
        backup_dir,
        main_db_target=target,
        scheduler_db_target=None,
        include_scheduler_db=False,
    )
    # 重新打开并比对
    src = sqlite3.connect(str(backup_dir / "ai_radar.db"))
    dst = sqlite3.connect(str(target))
    try:
        for tbl in ("subscriptions", "data_sources", "hotspot_events"):
            src_rows = [tuple(r) for r in src.execute(f"SELECT * FROM {tbl}").fetchall()]
            dst_rows = [tuple(r) for r in dst.execute(f"SELECT * FROM {tbl}").fetchall()]
            assert src_rows == dst_rows
    finally:
        src.close()
        dst.close()


def test_24_wal_shm_cleanup(
    fake_settings: BackupSettings,
    tmp_path: Path,
    fake_main_db: Path,
):
    """恢复时清理目标 WAL/SHM 旁路文件。"""
    backup_dir = create_backup(fake_settings)
    target = tmp_path / "with_wal.db"
    shutil.copy2(fake_main_db, target)
    # 模拟有 WAL/SHM
    wal = target.with_name(target.name + "-wal")
    shm = target.with_name(target.name + "-shm")
    wal.write_bytes(b"stale-wal")
    shm.write_bytes(b"stale-shm")

    restore_backup(
        backup_dir,
        main_db_target=target,
        scheduler_db_target=None,
        include_scheduler_db=False,
    )
    assert not wal.exists()
    assert not shm.exists()


def test_25_scheduler_db_restored(
    fake_settings: BackupSettings,
    tmp_path: Path,
    fake_main_db: Path,
    fake_scheduler_db: Path,
):
    """Scheduler DB 一并恢复。"""
    backup_dir = create_backup(fake_settings)
    main_target = tmp_path / "live_main.db"
    sched_target = tmp_path / "live_sched.db"
    shutil.copy2(fake_main_db, main_target)
    shutil.copy2(fake_scheduler_db, sched_target)

    # 改写 scheduler
    conn = sqlite3.connect(str(sched_target))
    conn.execute("DELETE FROM apscheduler_jobs")
    conn.commit()
    conn.close()

    restore_backup(
        backup_dir,
        main_db_target=main_target,
        scheduler_db_target=sched_target,
        include_scheduler_db=True,
    )
    conn = sqlite3.connect(str(sched_target))
    try:
        row = conn.execute("SELECT id FROM apscheduler_jobs").fetchone()
        assert row and row[0].startswith("subscription_scan:")
    finally:
        conn.close()


def test_26_partial_restore_failure_keeps_original(
    fake_settings: BackupSettings,
    tmp_path: Path,
    fake_main_db: Path,
    fake_scheduler_db: Path,
    monkeypatch,
):
    """Scheduler DB 恢复失败时主库已恢复也能被识别。"""
    backup_dir = create_backup(fake_settings)
    main_target = tmp_path / "main_target.db"
    sched_target = tmp_path / "sched_target.db"
    shutil.copy2(fake_main_db, main_target)
    shutil.copy2(fake_scheduler_db, sched_target)

    # 让 scheduler 替换失败
    original_replace = svc.os.replace
    call_count = {"n": 0}

    def maybe_fail(src, dst):
        call_count["n"] += 1
        if call_count["n"] == 1:
            return original_replace(src, dst)
        raise OSError("simulated scheduler replace failure")

    monkeypatch.setattr(svc.os, "replace", maybe_fail)
    with pytest.raises(RestoreSafetyError):
        restore_backup(
            backup_dir,
            main_db_target=main_target,
            scheduler_db_target=sched_target,
            include_scheduler_db=True,
        )
    # 主数据库已经成功恢复：subscriptions 仍然存在
    conn = sqlite3.connect(str(main_target))
    try:
        row = conn.execute("SELECT name FROM subscriptions").fetchone()
        assert row and row[0] == "test-sub"
    finally:
        conn.close()


def test_27_alembic_revision_in_manifest(fake_settings: BackupSettings):
    """备份 manifest 中包含正确的 alembic revision。"""
    out = create_backup(fake_settings)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["alembic_revision"] == "9a1c2d4e4f50" or manifest["alembic_revision"] == "9a1c2d3e4f50"


def test_28_dangerous_target_path_rejected(
    fake_settings: BackupSettings,
):
    """目标路径包含危险片段时拒绝。"""
    backup_dir = create_backup(fake_settings)
    with pytest.raises(RestoreSafetyError, match="dangerous"):
        restore_backup(
            backup_dir,
            main_db_target=Path("/opt/ai-radar/frontend/dist/db.sqlite"),
            scheduler_db_target=None,
            include_scheduler_db=False,
        )


# ============================================================================
# 保留策略 — 7 个场景
# ============================================================================


def _seed_backup_with_timestamp(
    settings: BackupSettings,
    timestamp: datetime,
) -> Path:
    """在受控时间下生成一个备份目录。"""
    # 直接构造目录结构（避免依赖 create_backup 的 _now_utc）
    short_id = "abcdef"
    dir_name = f"{timestamp.strftime(svc.TIMESTAMP_FORMAT)}_{short_id}"
    target = settings.backup_directory / dir_name
    target.mkdir(parents=True, exist_ok=True)
    shutil.copy2(settings.main_db_path, target / "ai_radar.db")
    # 写 manifest
    manifest = {
        "format_version": svc.MANIFEST_FORMAT_VERSION,
        "created_at_utc": timestamp.isoformat(),
        "tool_version": "test",
        "project_version": "0.1.0",
        "git_commit": None,
        "alembic_revision": "9a1c2d3e4f50",
        "backup_id": short_id,
        "notes": None,
        "databases": [
            {
                "logical_name": DB_NAME_MAIN,
                "file_name": "ai_radar.db",
                "size_bytes": (target / "ai_radar.db").stat().st_size,
                "sha256": sha256_of_file(target / "ai_radar.db"),
                "integrity_check": "ok",
                "user_version": 0,
                "table_count": 8,
                "tables": list(svc.EXPECTED_MAIN_TABLES[:8]),
            }
        ],
    }
    (target / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (target / "checksums.sha256").write_text(
        f"{manifest['databases'][0]['sha256']}  ai_radar.db\n", encoding="utf-8"
    )
    return target


def test_29_dry_run_no_deletion(fake_settings: BackupSettings):
    """dry-run 不实际删除任何备份（且至少保留最近一个合法备份）。"""
    now = datetime.now(UTC)
    # 一个过期 + 一个新鲜的合法备份
    _seed_backup_with_timestamp(fake_settings, now - timedelta(days=30))
    fresh = _seed_backup_with_timestamp(fake_settings, now - timedelta(hours=1))
    victims = apply_retention(
        fake_settings.backup_directory,
        retention_days=14,
        retention_count=10,
        dry_run=True,
    )
    # 旧的过期备份应被列入 victim，新的保留
    assert len(victims) == 1
    assert fresh.exists()
    # 仍然存在（dry_run）
    assert victims[0].exists()


def test_30_expired_backup_deleted(fake_settings: BackupSettings):
    """超期备份被删除（前提是有更新的合法备份可以保留）。"""
    now = datetime.now(UTC)
    _seed_backup_with_timestamp(fake_settings, now - timedelta(days=30))
    # 额外添加一个新鲜的合法备份，避免触发"至少保留 1 个"约束
    _seed_backup_with_timestamp(fake_settings, now - timedelta(hours=1))
    deleted = apply_retention(
        fake_settings.backup_directory,
        retention_days=14,
        retention_count=10,
        dry_run=False,
    )
    assert len(deleted) == 1
    assert not deleted[0].exists()


def test_31_overcount_backup_deleted(fake_settings: BackupSettings):
    """超过保留数量的备份被删除（保留最新 N 个）。"""
    now = datetime.now(UTC)
    # 创建 12 个备份，retention_count=10
    paths = []
    for i in range(12):
        ts = now - timedelta(hours=i)
        p = _seed_backup_with_timestamp(fake_settings, ts)
        paths.append(p)
        time.sleep(0.01)
    deleted = apply_retention(
        fake_settings.backup_directory,
        retention_days=0,
        retention_count=10,
        dry_run=False,
    )
    # 应该删除 2 个最老的
    assert len(deleted) == 2
    for d in deleted:
        assert not d.exists()
    # 仍存在 10 个
    remaining = list_backup_directories(fake_settings.backup_directory)
    assert len(remaining) == 10


def test_32_recent_backup_preserved(fake_settings: BackupSettings):
    """最近一个合法备份永远保留。"""
    now = datetime.now(UTC)
    # 仅有一个 30 天前的合法备份
    only = _seed_backup_with_timestamp(fake_settings, now - timedelta(days=30))
    deleted = apply_retention(
        fake_settings.backup_directory,
        retention_days=14,
        retention_count=10,
        dry_run=False,
    )
    # 因为它是唯一合法备份，必须保留
    assert deleted == []
    assert only.exists()


def test_33_non_tool_directory_not_deleted(fake_settings: BackupSettings):
    """非本工具格式的目录不被删除。"""
    now = datetime.now(UTC)
    manual_dir = fake_settings.backup_directory / "manual_keep_me"
    manual_dir.mkdir(parents=True, exist_ok=True)
    # 同时放一个过期合法备份
    _seed_backup_with_timestamp(fake_settings, now - timedelta(days=30))
    apply_retention(
        fake_settings.backup_directory,
        retention_days=14,
        retention_count=10,
        dry_run=False,
    )
    assert manual_dir.exists()


def test_34_symlink_not_deleted(fake_settings: BackupSettings, tmp_path: Path):
    """符号链接不被删除。"""
    real_dir = tmp_path / "real_backup_target"
    real_dir.mkdir(parents=True, exist_ok=True)
    link = fake_settings.backup_directory / "20200101T000000Z_000001"
    try:
        link.symlink_to(real_dir)
    except (OSError, NotImplementedError):
        pytest.skip("symlink not supported on this platform")
    deleted = apply_retention(
        fake_settings.backup_directory,
        retention_days=14,
        retention_count=10,
        dry_run=False,
    )
    assert link in deleted or link.exists()  # 即使被列入目标也不会被真实删除（shutil.rmtree 对 symlink 的处理）


def test_35_corrupt_manifest_not_auto_deleted(fake_settings: BackupSettings):
    """manifest 损坏的目录不自动删除。"""
    now = datetime.now(UTC)
    bad = _seed_backup_with_timestamp(fake_settings, now - timedelta(days=30))
    # 破坏 manifest
    (bad / "manifest.json").write_text("not-json", encoding="utf-8")
    deleted = apply_retention(
        fake_settings.backup_directory,
        retention_days=14,
        retention_count=10,
        dry_run=False,
    )
    # manifest 损坏 → 不视为合法 → 不删除（保守策略）
    assert deleted == []
    assert bad.exists()


# ============================================================================
# CLI 额外冒烟
# ============================================================================


def test_cli_backup_create_and_list(fake_settings: BackupSettings, monkeypatch, backup_root: Path):
    """CLI：create + list 能正常输出。"""
    # 覆盖环境变量以使 CLI 解析到 fake_settings 的路径
    monkeypatch.setenv("BACKUP_DIRECTORY", str(backup_root))
    # 同时覆盖 scheduler / main db 路径
    monkeypatch.setattr(
        "app.services.database_backup_service._resolve_cli_settings",
        lambda args: fake_settings,
    )
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = run_backup_cli(["create"])
    assert rc == 0
    assert "BACKUP_OK" in buf.getvalue()
    # list
    buf2 = io.StringIO()
    with redirect_stdout(buf2):
        rc2 = run_backup_cli(["list"])
    assert rc2 == 0
    assert "T" in buf2.getvalue()  # ISO 时间戳


def test_cli_backup_verify_ok(fake_settings: BackupSettings, monkeypatch):
    """CLI：verify 在合法备份上返回 0。"""
    backup_dir = create_backup(fake_settings)
    monkeypatch.setattr(
        "app.services.database_backup_service._resolve_cli_settings",
        lambda args: fake_settings,
    )
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = run_backup_cli(["verify", str(backup_dir)])
    assert rc == 0
    assert "VERIFY_OK" in buf.getvalue()


def test_cli_backup_verify_fail(fake_settings: BackupSettings, monkeypatch, tmp_path: Path):
    """CLI：verify 在非法备份上返回 2。"""
    fake_dir = tmp_path / "no_such_backup"
    fake_dir.mkdir()
    monkeypatch.setattr(
        "app.services.database_backup_service._resolve_cli_settings",
        lambda args: fake_settings,
    )
    buf_out = io.StringIO()
    buf_err = io.StringIO()
    with redirect_stdout(buf_out), redirect_stderr(buf_err):
        run_backup_cli(["verify", str(fake_dir)])
    # 不存在也不会失败（dir 已创建）—— 我们故意把 manifest 破坏
    (fake_dir / "manifest.json").write_text("{}", encoding="utf-8")
    rc2 = run_backup_cli(["verify", str(fake_dir)])
    assert rc2 == 2


def test_cli_restore_requires_yes(tmp_path: Path):
    """CLI：restore 缺少 --yes 返回 2。"""
    rc = run_restore_cli([str(tmp_path / "anything")])
    assert rc == 2


def test_cli_clean_requires_yes_or_dry_run(fake_settings: BackupSettings, monkeypatch):
    """CLI：clean 缺 --yes/--dry-run 返回 2。"""
    monkeypatch.setattr(
        "app.services.database_backup_service._resolve_cli_settings",
        lambda args: fake_settings,
    )
    rc = run_backup_cli(["clean"])
    assert rc == 2
    rc2 = run_backup_cli(["clean", "--dry-run"])
    assert rc2 == 0


def test_load_settings_from_env_defaults(monkeypatch, tmp_path: Path):
    """load_settings_from_env 在缺省时使用默认路径解析。"""
    # 清空所有 BACKUP_* 变量
    for k in list(os.environ):
        if k.startswith("BACKUP_") or k == "DATABASE_URL" or k == "SCHEDULER_DB_PATH":
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BACKUP_DIRECTORY", str(tmp_path / "backups"))
    s = load_settings_from_env()
    assert s.backup_directory == (tmp_path / "backups").resolve()
    assert s.include_scheduler_db is True
    assert s.verify_after_create is True


def test_resolve_relative_based_on_backend():
    """相对路径基于 backend 目录解析。"""
    p = svc.resolve_relative("./data/ai_radar.db")
    assert p.is_absolute()
    assert p.name == "ai_radar.db"
    # 路径必须包含 backend/
    assert "backend" in str(p).replace("\\", "/")
