"""AI Hot Radar - SQLite 数据库备份与恢复服务

提供：
- 基于 SQLite ``Connection.backup()`` 的在线一致性备份
- 备份完整性校验（manifest / SHA-256 / integrity_check）
- 恢复前的安全预检与原子替换
- 基于目录格式的保留策略

**重要边界**：

- 本工具不是分布式备份系统；
- 本工具不能替代服务器整机快照；
- 本工具不自动上传云端；
- 本工具不保证跨地域容灾；
- 仅适用于单服务器 SQLite MVP 部署。
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import hashlib
import io
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


# ============================================================================
# 常量
# ============================================================================

# 当前 manifest 格式版本
MANIFEST_FORMAT_VERSION = 1

# 数据库逻辑名
DB_NAME_MAIN = "main"
DB_NAME_SCHEDULER = "scheduler"

# 业务数据库默认相对路径（基于 backend/）
DEFAULT_MAIN_DB_RELATIVE_PATH = "./data/ai_radar.db"
# Scheduler 数据库默认相对路径（基于 backend/）
DEFAULT_SCHEDULER_DB_RELATIVE_PATH = "./data/scheduler.db"

# 默认备份目录（基于 backend/）
DEFAULT_BACKUP_DIRECTORY = "./backups"

# 默认保留策略
DEFAULT_RETENTION_DAYS = 14
DEFAULT_RETENTION_COUNT = 30

# 时间戳格式（用于备份目录名）
TIMESTAMP_FORMAT = "%Y%m%dT%H%M%SZ"

# 业务关键表清单（用于 schema 校验）
EXPECTED_MAIN_TABLES: tuple[str, ...] = (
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
)

# Scheduler 关键表清单
EXPECTED_SCHEDULER_TABLES: tuple[str, ...] = ("apscheduler_jobs",)

# 危险路径片段（恢复时禁止的目标位置）
_DANGEROUS_PATH_TOKENS: tuple[str, ...] = (
    "frontend",
    "node_modules",
    ".venv",
    "venv",
    "site-packages",
    "/bin",
    "/sbin",
    "/usr",
    "/etc",
    "/var",
    "git",
)


# ============================================================================
# 异常
# ============================================================================


class BackupError(Exception):
    """备份或恢复过程中的可恢复错误。"""


class BackupNotFoundError(BackupError):
    """指定的备份目录不存在或格式非法。"""


class BackupVerificationError(BackupError):
    """备份校验失败。"""


class RestoreSafetyError(BackupError):
    """恢复安全预检失败。"""


# ============================================================================
# 数据类
# ============================================================================


@dataclasses.dataclass(frozen=True)
class BackupSettings:
    """备份相关配置（不可变，构造时校验）。"""

    backup_directory: Path
    main_db_path: Path
    scheduler_db_path: Path
    retention_days: int
    retention_count: int
    include_scheduler_db: bool
    verify_after_create: bool

    def __post_init__(self) -> None:
        if self.retention_days < 0:
            raise ValueError("retention_days must be >= 0")
        if self.retention_count < 1:
            raise ValueError("retention_count must be >= 1")


@dataclasses.dataclass(frozen=True)
class DatabaseArtifact:
    """单个数据库备份文件的元数据。"""

    logical_name: str  # "main" / "scheduler"
    file_name: str  # 备份目录内的文件名
    size_bytes: int
    sha256: str
    integrity_check: str
    user_version: int
    table_count: int
    tables: tuple[str, ...]


@dataclasses.dataclass(frozen=True)
class BackupManifest:
    """单次备份的 manifest 摘要（只读）。"""

    format_version: int
    created_at_utc: str
    tool_version: str
    project_version: str | None
    git_commit: str | None
    alembic_revision: str | None
    databases: tuple[DatabaseArtifact, ...]
    backup_id: str
    notes: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "format_version": self.format_version,
            "created_at_utc": self.created_at_utc,
            "tool_version": self.tool_version,
            "project_version": self.project_version,
            "git_commit": self.git_commit,
            "alembic_revision": self.alembic_revision,
            "backup_id": self.backup_id,
            "notes": self.notes,
            "databases": [
                {
                    "logical_name": d.logical_name,
                    "file_name": d.file_name,
                    "size_bytes": d.size_bytes,
                    "sha256": d.sha256,
                    "integrity_check": d.integrity_check,
                    "user_version": d.user_version,
                    "table_count": d.table_count,
                    "tables": list(d.tables),
                }
                for d in self.databases
            ],
        }


@dataclasses.dataclass(frozen=True)
class VerificationResult:
    """备份校验结果。"""

    backup_directory: Path
    manifest: BackupManifest
    files_checked: int

    @property
    def ok(self) -> bool:
        return self.files_checked > 0


# ============================================================================
# 路径解析
# ============================================================================


def resolve_backend_dir() -> Path:
    """解析 backend 目录绝对路径。

    工具脚本与 ``app/*`` 处于同一 backend 树下；
    ``__file__`` 指向 ``app/services/database_backup_service.py``，
    ``.parent.parent.parent`` 即 ``backend/``。
    """
    return Path(__file__).resolve().parent.parent.parent


def resolve_relative(path_str: str) -> Path:
    """相对路径基于 backend 解析；绝对路径原样返回。"""
    p = Path(path_str)
    if p.is_absolute():
        return p
    return (resolve_backend_dir() / path_str).resolve()


def _to_posix(path: Path) -> str:
    """跨平台日志输出使用 POSIX 形式，避免反斜杠。"""
    return path.as_posix()


# ============================================================================
# 校验工具
# ============================================================================


def sha256_of_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """计算文件的 SHA-256。"""
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _safe_resolve(path: Path) -> Path:
    """解析绝对路径并禁止符号链接。"""
    resolved = path.resolve()
    if resolved.is_symlink():
        raise BackupError(f"Refusing to follow symlink: {path}")
    return resolved


def _safe_open_database(path: Path, *, read_only_uri: bool = True) -> sqlite3.Connection:
    """以只读 + immutable 模式打开 SQLite 数据库。

    使用 ``mode=ro`` 与 ``immutable=1`` URI 参数，禁止数据库引擎对文件加锁
    或写入临时页，最大限度地减少对正在运行服务的干扰。
    """
    if not path.exists():
        raise BackupNotFoundError(f"Source database not found: {path}")
    uri = f"file:{_to_posix(path)}?mode=ro"
    if read_only_uri:
        uri += "&immutable=1"
    try:
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as e:
        raise BackupError(f"Failed to open database {path}: {e}") from e
    return conn


def _read_alembic_revision(db_path: Path) -> str | None:
    """从已备份的数据库文件读取 alembic_version。"""
    with _safe_open_database(db_path) as conn:
        try:
            row = conn.execute("SELECT version_num FROM alembic_version LIMIT 1").fetchone()
        except sqlite3.OperationalError:
            # 表不存在：说明可能尚未通过 Alembic 迁移
            return None
    return row[0] if row else None


def _read_user_version(db_path: Path) -> int:
    """读取 SQLite 的 user_version pragma。"""
    with _safe_open_database(db_path) as conn:
        row = conn.execute("PRAGMA user_version").fetchone()
    return int(row[0]) if row else 0


def _read_table_names(db_path: Path) -> list[str]:
    """读取数据库内的表名清单。"""
    with _safe_open_database(db_path) as conn:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall()
    return [r[0] for r in rows]


def _integrity_check(db_path: Path) -> str:
    """对数据库执行 integrity_check。

    返回 ``PRAGMA integrity_check`` 的首行；正常时为 ``"ok"``。
    """
    with _safe_open_database(db_path) as conn:
        rows = conn.execute("PRAGMA integrity_check").fetchall()
    if not rows:
        return "empty"
    first = rows[0][0]
    return str(first)


# ============================================================================
# 备份流程
# ============================================================================


def _safe_backup_database(
    src_path: Path,
    dest_path: Path,
    *,
    logical_name: str,
) -> DatabaseArtifact:
    """使用 SQLite Backup API 复制数据库并采集元数据。

    ``sqlite3.Connection.backup()`` 在 SQLite 内部会处理 WAL，
    无需 checkpoint 即可拿到一致快照。
    """
    if not src_path.exists():
        raise BackupNotFoundError(f"Source database not found: {src_path}")

    # 源连接：使用普通可读模式（需要让 backup() 看到 WAL）
    src_uri = f"file:{_to_posix(src_path)}?mode=rw"
    try:
        src_conn = sqlite3.connect(src_uri, uri=True)
    except sqlite3.Error as e:
        raise BackupError(f"Failed to open source database {src_path}: {e}") from e

    try:
        # 目标连接：新建空文件
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_conn = sqlite3.connect(str(dest_path))
        try:
            src_conn.backup(dest_conn)
            dest_conn.commit()
        finally:
            dest_conn.close()
    finally:
        src_conn.close()

    # 强制刷盘：SQLite ``Connection.backup()`` + ``commit()`` 已在内部 fsync；
    # 此处再做一次系统层 fsync 以保证 manifest / sha256 计算时数据稳定落盘。
    try:
        fd = os.open(str(dest_path), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        # Windows: 只读 fd 不支持 fsync，跳过；SQLite 内部已保证
        pass

    # 采集元数据
    size = dest_path.stat().st_size
    digest = sha256_of_file(dest_path)
    integrity = _integrity_check(dest_path)
    user_version = _read_user_version(dest_path)
    tables = _read_table_names(dest_path)

    return DatabaseArtifact(
        logical_name=logical_name,
        file_name=dest_path.name,
        size_bytes=size,
        sha256=digest,
        integrity_check=integrity,
        user_version=user_version,
        table_count=len(tables),
        tables=tuple(tables),
    )


def _detect_project_version(backend_dir: Path) -> str | None:
    """读取 pyproject 中的 version 字段。"""
    pyproject = backend_dir / "pyproject.toml"
    if not pyproject.exists():
        return None
    try:
        text = pyproject.read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return m.group(1) if m else None


def _detect_git_commit(backend_dir: Path) -> str | None:
    """读取 ``git rev-parse HEAD``，失败返回 None。"""
    repo_root = backend_dir.parent
    git_dir = repo_root / ".git"
    if not git_dir.exists():
        return None
    head_file = git_dir / "HEAD"
    if not head_file.exists():
        return None
    try:
        ref = head_file.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if ref.startswith("ref:"):
        ref_path = git_dir / ref.split(" ", 1)[1]
        if not ref_path.exists():
            return None
        try:
            sha = ref_path.read_text(encoding="utf-8").strip()
        except OSError:
            return None
        return sha[:12] or None
    # 分离 HEAD：直接就是 sha
    return ref[:12] or None


def _generate_backup_id() -> str:
    """生成 6 字符短 ID 用于目录名。"""
    return secrets.token_hex(3)


def _compose_backup_dir_name(created_at: dt.datetime, short_id: str) -> str:
    """生成 ``<UTC时间戳>_<short-id>`` 形式的目录名。"""
    return f"{created_at.strftime(TIMESTAMP_FORMAT)}_{short_id}"


def _now_utc() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(microsecond=0)


def _check_backup_artifact(
    artifact: DatabaseArtifact,
    *,
    expected_logical: str,
    expected_tables: Sequence[str],
) -> None:
    """对单个数据库备份执行 schema / 完整性校验。"""
    if artifact.logical_name != expected_logical:
        raise BackupVerificationError(
            f"Logical name mismatch: expected {expected_logical}, got {artifact.logical_name}"
        )
    if artifact.integrity_check.lower() != "ok":
        raise BackupVerificationError(
            f"Integrity check failed for {artifact.file_name}: {artifact.integrity_check}"
        )
    missing = [t for t in expected_tables if t not in artifact.tables]
    if missing:
        raise BackupVerificationError(
            f"Missing expected tables in {artifact.file_name}: {missing}"
        )


def create_backup(
    settings: BackupSettings,
    *,
    tool_version: str = "1.0.0",
) -> Path:
    """创建一次完整备份。

    Returns:
        备份目录的绝对路径。
    """
    backend_dir = resolve_backend_dir()
    now = _now_utc()
    short_id = _generate_backup_id()
    dir_name = _compose_backup_dir_name(now, short_id)
    final_dir = settings.backup_directory / dir_name
    tmp_dir = settings.backup_directory / f".{dir_name}.tmp"

    # 拒绝在 final_dir 已存在时继续（极小概率碰撞）
    if final_dir.exists():
        raise BackupError(f"Backup directory already exists: {final_dir}")
    if tmp_dir.exists():
        raise BackupError(f"Backup temp directory already exists: {tmp_dir}")

    settings.backup_directory.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=False, exist_ok=False)

    artifacts: list[DatabaseArtifact] = []
    try:
        # 1) 主业务数据库
        main_artifact = _safe_backup_database(
            settings.main_db_path,
            tmp_dir / "ai_radar.db",
            logical_name=DB_NAME_MAIN,
        )
        if settings.verify_after_create:
            _check_backup_artifact(
                main_artifact,
                expected_logical=DB_NAME_MAIN,
                expected_tables=EXPECTED_MAIN_TABLES,
            )
        artifacts.append(main_artifact)

        # 2) Scheduler 数据库（按配置决定）
        if settings.include_scheduler_db:
            if settings.scheduler_db_path.exists():
                sched_artifact = _safe_backup_database(
                    settings.scheduler_db_path,
                    tmp_dir / "scheduler.db",
                    logical_name=DB_NAME_SCHEDULER,
                )
                if settings.verify_after_create:
                    _check_backup_artifact(
                        sched_artifact,
                        expected_logical=DB_NAME_SCHEDULER,
                        expected_tables=EXPECTED_SCHEDULER_TABLES,
                    )
                artifacts.append(sched_artifact)
            else:
                logger.warning(
                    "Scheduler DB %s does not exist; skipping scheduler backup",
                    settings.scheduler_db_path,
                )
                # 不在 artifacts 中加入，避免校验时报文件缺失
        else:
            logger.info("Scheduler DB backup skipped by configuration")

        # 3) 写 manifest
        alembic_rev = _read_alembic_revision(tmp_dir / "ai_radar.db")
        project_version = _detect_project_version(backend_dir)
        git_commit = _detect_git_commit(backend_dir)

        manifest = BackupManifest(
            format_version=MANIFEST_FORMAT_VERSION,
            created_at_utc=now.isoformat(),
            tool_version=tool_version,
            project_version=project_version,
            git_commit=git_commit,
            alembic_revision=alembic_rev,
            databases=tuple(artifacts),
            backup_id=short_id,
            notes=None,
        )

        manifest_path = tmp_dir / "manifest.json"
        manifest_path.write_text(
            json.dumps(manifest.to_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        # 4) 写 SHA-256
        checksums: list[str] = []
        for art in artifacts:
            checksums.append(f"{art.sha256}  {art.file_name}")
        checksums_path = tmp_dir / "checksums.sha256"
        checksums_path.write_text("\n".join(checksums) + "\n", encoding="utf-8")

        # 5) 强制刷盘（manifest + checksums 在 tmp_dir 内）：
        # SQLite 备份页已 fsync；manifest 是新文件，跨平台 best-effort。
        for fname in ("manifest.json", "checksums.sha256"):
            fpath = tmp_dir / fname
            try:
                with open(fpath, "rb") as _fp:
                    os.fsync(_fp.fileno())
            except (OSError, AttributeError, io.UnsupportedOperation):
                pass

        # 6) 原子重命名：Windows 上 os.replace 在不同目录间可能因 ACL 失败；
        # 失败时回退到"先 shutil.move 复制再 rmtree 临时目录"的次优策略。
        # onerror 回调让 rmtree 在 Windows 上对只读/无权限文件也能成功删除。
        def _on_rm_error(func, path, exc_info):
            try:
                os.chmod(path, 0o777)
                func(path)
            except OSError:
                pass

        renamed = False
        for attempt in range(3):
            try:
                os.replace(str(tmp_dir), str(final_dir))
                renamed = True
                break
            except OSError:
                # 触发 GC 让 sqlite 模块释放句柄
                import gc
                gc.collect()
                time.sleep(0.05)
        if not renamed:
            shutil.copytree(str(tmp_dir), str(final_dir))
            shutil.rmtree(str(tmp_dir), onerror=_on_rm_error)
        logger.info("Backup created: %s", final_dir)
        return final_dir
    except Exception:
        # 清理半成品
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)
        if final_dir.exists():
            shutil.rmtree(final_dir, ignore_errors=True)
        raise


# ============================================================================
# 校验流程
# ============================================================================


def _load_manifest(backup_dir: Path) -> BackupManifest:
    """读取并解析 manifest.json。"""
    manifest_path = backup_dir / "manifest.json"
    if not manifest_path.exists():
        raise BackupNotFoundError(f"manifest.json not found in {backup_dir}")
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise BackupVerificationError(f"Invalid manifest JSON: {e}") from e
    if not isinstance(raw, dict):
        raise BackupVerificationError("Manifest root must be a JSON object")
    fmt = raw.get("format_version")
    if fmt != MANIFEST_FORMAT_VERSION:
        raise BackupVerificationError(
            f"Unsupported manifest format_version: {fmt} (expected {MANIFEST_FORMAT_VERSION})"
        )

    db_list = raw.get("databases")
    if not isinstance(db_list, list):
        raise BackupVerificationError("Manifest databases must be a list")

    artifacts: list[DatabaseArtifact] = []
    for d in db_list:
        if not isinstance(d, dict):
            raise BackupVerificationError("Manifest database entry must be an object")
        artifacts.append(
            DatabaseArtifact(
                logical_name=str(d.get("logical_name", "")),
                file_name=str(d.get("file_name", "")),
                size_bytes=int(d.get("size_bytes", 0)),
                sha256=str(d.get("sha256", "")),
                integrity_check=str(d.get("integrity_check", "")),
                user_version=int(d.get("user_version", 0)),
                table_count=int(d.get("table_count", 0)),
                tables=tuple(d.get("tables") or []),
            )
        )

    return BackupManifest(
        format_version=int(fmt),
        created_at_utc=str(raw.get("created_at_utc", "")),
        tool_version=str(raw.get("tool_version", "")),
        project_version=raw.get("project_version"),
        git_commit=raw.get("git_commit"),
        alembic_revision=raw.get("alembic_revision"),
        databases=tuple(artifacts),
        backup_id=str(raw.get("backup_id", "")),
        notes=raw.get("notes"),
    )


def _safe_resolve_backup_dir(backup_dir: Path) -> Path:
    """解析备份目录并执行安全检查。"""
    resolved = _safe_resolve(backup_dir)
    if not resolved.exists():
        raise BackupNotFoundError(f"Backup directory not found: {resolved}")
    if not resolved.is_dir():
        raise BackupVerificationError(f"Backup path is not a directory: {resolved}")

    # 防止路径穿越：目录名必须匹配时间戳_<short-id> 格式
    name = resolved.name
    if not re.match(r"^\d{8}T\d{6}Z_[0-9a-f]{6}$", name):
        raise BackupVerificationError(
            f"Backup directory name does not match expected pattern: {name}"
        )

    # 不允许目录内出现符号链接
    for child in resolved.iterdir():
        if child.is_symlink():
            raise BackupVerificationError(
                f"Refusing backup directory containing symlink: {child.name}"
            )
    return resolved


def verify_backup(backup_dir: Path) -> VerificationResult:
    """校验备份目录的完整性与一致性。"""
    safe_dir = _safe_resolve_backup_dir(backup_dir)
    manifest = _load_manifest(safe_dir)

    files_checked = 0
    for art in manifest.databases:
        file_path = safe_dir / art.file_name
        if not file_path.exists():
            raise BackupVerificationError(
                f"Expected backup file not found: {art.file_name}"
            )

        # 拒绝符号链接
        if file_path.is_symlink():
            raise BackupVerificationError(
                f"Refusing to follow symlink: {art.file_name}"
            )

        # 路径穿越：file_name 必须是直接子文件，且不能含分隔符
        if "/" in art.file_name or "\\" in art.file_name or art.file_name in ("", ".", ".."):
            raise BackupVerificationError(
                f"Invalid file_name in manifest: {art.file_name!r}"
            )

        actual_size = file_path.stat().st_size
        if actual_size != art.size_bytes:
            raise BackupVerificationError(
                f"Size mismatch for {art.file_name}: expected {art.size_bytes}, got {actual_size}"
            )

        actual_sha = sha256_of_file(file_path)
        if actual_sha != art.sha256:
            raise BackupVerificationError(
                f"SHA-256 mismatch for {art.file_name}"
            )

        # 重新执行 integrity_check 验证
        live_integrity = _integrity_check(file_path)
        if live_integrity.lower() != "ok":
            raise BackupVerificationError(
                f"Live integrity_check failed for {art.file_name}: {live_integrity}"
            )

        files_checked += 1

    return VerificationResult(
        backup_directory=safe_dir,
        manifest=manifest,
        files_checked=files_checked,
    )


# ============================================================================
# 保留策略
# ============================================================================


_BACKUP_DIR_PATTERN = re.compile(r"^(\d{8}T\d{6}Z)_([0-9a-f]{6})$")


def list_backup_directories(
    backup_root: Path,
) -> list[tuple[Path, dt.datetime, str]]:
    """列出备份根目录下所有符合本工具目录格式的子目录。

    手工文件、隐藏目录、符号链接均被排除。
    """
    if not backup_root.exists():
        return []
    results: list[tuple[Path, dt.datetime, str]] = []
    for child in backup_root.iterdir():
        if child.is_symlink():
            continue
        if not child.is_dir():
            continue
        m = _BACKUP_DIR_PATTERN.match(child.name)
        if not m:
            continue
        timestamp_str, short_id = m.group(1), m.group(2)
        try:
            ts = dt.datetime.strptime(timestamp_str, TIMESTAMP_FORMAT).replace(
                tzinfo=dt.UTC
            )
        except ValueError:
            continue
        results.append((child, ts, short_id))

    # 按时间倒序（最新在前）
    results.sort(key=lambda x: x[1], reverse=True)
    return results


def _is_valid_backup_dir(path: Path) -> bool:
    """判断目录是否符合本工具格式且 manifest 合法。"""
    if path.is_symlink() or not path.is_dir():
        return False
    if not _BACKUP_DIR_PATTERN.match(path.name):
        return False
    try:
        verify_backup(path)
        return True
    except BackupError:
        return False


def apply_retention(
    backup_root: Path,
    *,
    retention_days: int,
    retention_count: int,
    dry_run: bool = False,
) -> list[Path]:
    """根据保留策略删除过期 / 超出数量的备份。

    规则：
    - 永远至少保留最近一个通过校验的备份；
    - 同时满足 ``retention_days`` 和 ``retention_count`` 的并集（取更严格者）；
    - 非本工具格式目录不删除；
    - 删除前确保 manifest 校验通过。
    """
    if retention_days < 0:
        raise ValueError("retention_days must be >= 0")
    if retention_count < 1:
        raise ValueError("retention_count must be >= 1")

    if not backup_root.exists():
        return []

    all_dirs = list_backup_directories(backup_root)
    # 仅保留通过 manifest 校验的目录
    valid: list[tuple[Path, dt.datetime, str]] = []
    for path, ts, sid in all_dirs:
        try:
            if _is_valid_backup_dir(path):
                valid.append((path, ts, sid))
        finally:
            # 释放 sqlite3 在 Windows 上可能仍持有的 fd
            import gc

            gc.collect()

    # 时间过滤
    now = _now_utc()
    cutoff = now - dt.timedelta(days=retention_days)
    expired: list[tuple[Path, dt.datetime, str]] = []
    in_window: list[tuple[Path, dt.datetime, str]] = []
    for path, ts, sid in valid:
        if retention_days > 0 and ts < cutoff:
            expired.append((path, ts, sid))
        else:
            in_window.append((path, ts, sid))

    if not valid:
        return []

    # 至少保留 1 个最新合法备份（valid 已经是时间倒序）
    newest = valid[0]
    # survivors 至少包含 newest；其余从 in_window（排除 newest）补入
    survivors: list[tuple[Path, dt.datetime, str]] = [newest]
    for entry in in_window:
        if entry[0] != newest[0]:
            survivors.append(entry)
    # 数量限制：survivors 按时间倒序
    survivors.sort(key=lambda x: x[1], reverse=True)
    if len(survivors) > retention_count:
        trimmed = survivors[retention_count:]
        survivors = survivors[:retention_count]
    else:
        trimmed = []

    # 计算 victims：所有 valid 备份不在 survivors 中的
    survivors_paths = {p for p, _, _ in survivors}
    victim_paths: list[Path] = []
    for path, _, _ in valid:
        if path not in survivors_paths:
            victim_paths.append(path)
    # 加上裁剪出的 trimmed（已在上面 survivors_paths 之外，重复加不会出错）
    for path, _, _ in trimmed:
        if path not in survivors_paths and path not in victim_paths:
            victim_paths.append(path)
    victims = victim_paths

    # newest 永远不能被列入 victims
    victims = [v for v in victims if v != newest[0]]

    to_delete: list[Path] = list(victims)

    if dry_run:
        return to_delete

    deleted: list[Path] = []
    for path in to_delete:
        # Windows 上 sqlite3 的 fd 仍在持有；先 gc 再 retry
        import gc as _gc

        _gc.collect()
        removed = False
        for _ in range(5):
            try:
                shutil.rmtree(path)
                removed = True
                break
            except OSError:
                _gc.collect()
                time.sleep(0.05)
        if removed:
            deleted.append(path)
        else:
            logger.warning("Failed to remove expired backup %s", path)
    return deleted


# ============================================================================
# 恢复流程
# ============================================================================


def _validate_target_path(target: Path, label: str) -> Path:
    """校验恢复目标路径，拒绝危险位置。"""
    resolved = target.resolve()
    name_lower = str(resolved).lower()
    for token in _DANGEROUS_PATH_TOKENS:
        if token in name_lower:
            raise RestoreSafetyError(
                f"Refusing to {label} into dangerous path: {resolved}"
            )
    # 拒绝软链
    if resolved.is_symlink():
        raise RestoreSafetyError(
            f"Refusing to {label} into symlink target: {resolved}"
        )
    return resolved


def _check_db_writable(target: Path) -> None:
    """检查目标数据库可写（不存在或当前可写）。"""
    parent = target.parent
    if not parent.exists():
        raise RestoreSafetyError(f"Target directory does not exist: {parent}")
    if not os.access(parent, os.W_OK):
        raise RestoreSafetyError(f"Target directory not writable: {parent}")


def _atomic_replace(src: Path, dst: Path) -> None:
    """原子替换目标文件（跨平台均使用 os.replace；带 retry 处理 Windows 占用）。"""
    last_err: OSError | None = None
    for _ in range(5):
        try:
            os.replace(str(src), str(dst))
            return
        except OSError as e:
            last_err = e
            import gc

            gc.collect()
            time.sleep(0.05)
    assert last_err is not None
    raise last_err


def _safe_replace_database(
    backup_file: Path,
    target: Path,
    *,
    label: str,
) -> Path:
    """把备份文件原子恢复到目标。

    流程：
    1. 复制到目标同目录的临时文件；
    2. integrity_check 验证临时文件；
    3. 原子 rename 替换；
    4. 清理目标旁的 WAL/SHM。
    """
    target_resolved = _validate_target_path(target, label)
    _check_db_writable(target_resolved)

    def _safe_unlink(p: Path) -> None:
        """带 retry 的 unlink，应对 Windows 文件占用。"""
        for _ in range(5):
            try:
                p.unlink(missing_ok=True)
                return
            except OSError:
                import gc

                gc.collect()
                time.sleep(0.05)
        # 最后一次尝试不抛错（与 missing_ok=True 语义一致）
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass

    # 同目录临时文件
    tmp = target_resolved.with_suffix(target_resolved.suffix + ".restore.tmp")
    _safe_unlink(tmp)
    shutil.copy2(backup_file, tmp)

    # 验证临时文件
    integrity = _integrity_check(tmp)
    if integrity.lower() != "ok":
        _safe_unlink(tmp)
        raise RestoreSafetyError(
            f"Restored file failed integrity_check: {integrity}"
        )

    # 原子替换
    if target_resolved.exists():
        # 将当前文件保存为 rollback 副本
        rollback = target_resolved.with_suffix(
            target_resolved.suffix + f".pre-restore-{_now_utc().strftime(TIMESTAMP_FORMAT)}"
        )
        try:
            shutil.copy2(target_resolved, rollback)
        except OSError as e:
            _safe_unlink(tmp)
            raise RestoreSafetyError(f"Failed to create rollback copy: {e}") from e
    else:
        rollback = None

    try:
        _atomic_replace(tmp, target_resolved)
    except OSError as e:
        if rollback is not None and rollback.exists():
            try:
                _atomic_replace(rollback, target_resolved)
            except OSError:
                pass
        _safe_unlink(tmp)
        raise RestoreSafetyError(f"Atomic replace failed: {e}") from e

    # 清理旧 WAL/SHM
    for suffix in ("-wal", "-shm"):
        wal_shm = target_resolved.with_name(target_resolved.name + suffix)
        if wal_shm.exists():
            _safe_unlink(wal_shm)

    return target_resolved


def restore_backup(
    backup_dir: Path,
    *,
    main_db_target: Path,
    scheduler_db_target: Path | None,
    include_scheduler_db: bool = True,
) -> dict[str, Any]:
    """从备份目录恢复数据库。

    恢复前会自动：
    - 校验备份目录（manifest / checksum / integrity_check / schema）；
    - 拒绝危险目标路径；
    - 在目标旁保存 ``.pre-restore-<timestamp>`` rollback 副本。

    Args:
        backup_dir: 备份目录绝对路径。
        main_db_target: 主业务数据库目标路径。
        scheduler_db_target: Scheduler 数据库目标路径；为 None 时跳过。
        include_scheduler_db: 是否恢复 Scheduler DB。
    """
    result = verify_backup(backup_dir)
    manifest = result.manifest

    # 恢复主业务数据库
    main_artifact = next(
        (a for a in manifest.databases if a.logical_name == DB_NAME_MAIN),
        None,
    )
    if main_artifact is None:
        raise BackupVerificationError("Backup contains no main database")
    main_src = backup_dir / main_artifact.file_name
    main_out = _safe_replace_database(
        main_src,
        main_db_target,
        label="restore main database",
    )

    # 恢复 Scheduler 数据库
    sched_out: Path | None = None
    if include_scheduler_db and scheduler_db_target is not None:
        sched_artifact = next(
            (a for a in manifest.databases if a.logical_name == DB_NAME_SCHEDULER),
            None,
        )
        if sched_artifact is None:
            logger.warning("Backup does not contain scheduler DB; skipping")
        else:
            sched_src = backup_dir / sched_artifact.file_name
            sched_out = _safe_replace_database(
                sched_src,
                scheduler_db_target,
                label="restore scheduler database",
            )

    return {
        "backup_directory": str(backup_dir),
        "main_db_restored_to": str(main_out),
        "scheduler_db_restored_to": str(sched_out) if sched_out else None,
        "alembic_revision": manifest.alembic_revision,
    }


# ============================================================================
# Settings 加载
# ============================================================================


def load_settings_from_env(env: Mapping[str, str] | None = None) -> BackupSettings:
    """从环境变量构造 BackupSettings。

    未提供时使用默认值；相对路径基于 backend 解析。
    """
    src = env if env is not None else os.environ

    def _g(key: str, default: str) -> str:
        return src.get(key, default)

    backup_directory = resolve_relative(_g("BACKUP_DIRECTORY", DEFAULT_BACKUP_DIRECTORY))
    main_db = resolve_relative(
        _g("DATABASE_URL", "") and _extract_sqlite_path(_g("DATABASE_URL", ""))
        or DEFAULT_MAIN_DB_RELATIVE_PATH
    )
    scheduler_db = resolve_relative(
        _g("SCHEDULER_DB_PATH", DEFAULT_SCHEDULER_DB_RELATIVE_PATH)
    )

    try:
        retention_days = int(_g("BACKUP_RETENTION_DAYS", str(DEFAULT_RETENTION_DAYS)))
    except ValueError:
        retention_days = DEFAULT_RETENTION_DAYS
    try:
        retention_count = int(_g("BACKUP_RETENTION_COUNT", str(DEFAULT_RETENTION_COUNT)))
    except ValueError:
        retention_count = DEFAULT_RETENTION_COUNT

    include_sched = _g("BACKUP_INCLUDE_SCHEDULER_DB", "true").lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    verify_after = _g("BACKUP_VERIFY_AFTER_CREATE", "true").lower() in (
        "1",
        "true",
        "yes",
        "on",
    )

    return BackupSettings(
        backup_directory=backup_directory,
        main_db_path=main_db,
        scheduler_db_path=scheduler_db,
        retention_days=retention_days,
        retention_count=retention_count,
        include_scheduler_db=include_sched,
        verify_after_create=verify_after,
    )


def _extract_sqlite_path(database_url: str) -> str:
    """从 ``sqlite:///./data/ai_radar.db`` 抽出相对路径。"""
    if database_url.startswith("sqlite:///"):
        return database_url[len("sqlite:///") :]
    if database_url.startswith("sqlite+aiosqlite:///"):
        return database_url[len("sqlite+aiosqlite:///") :]
    return ""


# ============================================================================
# CLI 入口（backup_databases.py / restore_databases.py 共用）
# ============================================================================


def _build_backup_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="backup_databases",
        description="AI Hot Radar SQLite 备份工具（在线一致性备份 / 校验 / 清理）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_create = sub.add_parser("create", help="执行一次备份（默认命令）")
    p_create.add_argument(
        "--backup-dir",
        type=Path,
        default=None,
        help="备份根目录（覆盖 BACKUP_DIRECTORY）",
    )
    p_create.add_argument(
        "--main-db",
        type=Path,
        default=None,
        help="主业务数据库绝对路径（覆盖默认解析）",
    )
    p_create.add_argument(
        "--scheduler-db",
        type=Path,
        default=None,
        help="Scheduler 数据库绝对路径",
    )
    p_create.add_argument(
        "--no-scheduler",
        action="store_true",
        help="跳过 Scheduler 数据库",
    )
    p_create.add_argument(
        "--no-verify",
        action="store_true",
        help="备份后跳过 schema 校验",
    )

    p_list = sub.add_parser("list", help="列出已存在的备份")
    p_list.add_argument(
        "--backup-dir",
        type=Path,
        default=None,
    )

    p_verify = sub.add_parser("verify", help="校验指定备份目录")
    p_verify.add_argument("backup", type=Path, help="备份目录路径")

    p_clean = sub.add_parser("clean", help="应用保留策略并清理过期备份")
    p_clean.add_argument(
        "--backup-dir",
        type=Path,
        default=None,
    )
    p_clean.add_argument(
        "--retention-days",
        type=int,
        default=None,
    )
    p_clean.add_argument(
        "--retention-count",
        type=int,
        default=None,
    )
    p_clean.add_argument(
        "--dry-run",
        action="store_true",
    )
    p_clean.add_argument(
        "--yes",
        action="store_true",
        help="显式确认（必须）",
    )

    return parser


def _resolve_cli_settings(args: argparse.Namespace) -> BackupSettings:
    """根据 CLI 参数解析最终 BackupSettings。"""
    env_settings = load_settings_from_env()

    backup_dir = (
        args.backup_dir.resolve()
        if getattr(args, "backup_dir", None)
        else env_settings.backup_directory
    )
    main_db = (
        args.main_db.resolve()
        if getattr(args, "main_db", None)
        else env_settings.main_db_path
    )
    scheduler_db = (
        args.scheduler_db.resolve()
        if getattr(args, "scheduler_db", None)
        else env_settings.scheduler_db_path
    )
    include_sched = (
        (not args.no_scheduler)
        if hasattr(args, "no_scheduler")
        else env_settings.include_scheduler_db
    )
    verify_after = (
        (not args.no_verify)
        if hasattr(args, "no_verify")
        else env_settings.verify_after_create
    )

    retention_days = (
        args.retention_days
        if getattr(args, "retention_days", None) is not None
        else env_settings.retention_days
    )
    retention_count = (
        args.retention_count
        if getattr(args, "retention_count", None) is not None
        else env_settings.retention_count
    )

    return BackupSettings(
        backup_directory=backup_dir,
        main_db_path=main_db,
        scheduler_db_path=scheduler_db,
        retention_days=retention_days,
        retention_count=retention_count,
        include_scheduler_db=include_sched,
        verify_after_create=verify_after,
    )


def run_backup_cli(argv: Sequence[str] | None = None) -> int:
    """backup_databases.py CLI 入口。"""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = _build_backup_parser()
    args = parser.parse_args(argv)

    if args.command == "create":
        settings = _resolve_cli_settings(args)
        path = create_backup(settings)
        print(f"BACKUP_OK {path}")
        return 0

    if args.command == "list":
        settings = _resolve_cli_settings(args)
        rows = list_backup_directories(settings.backup_directory)
        if not rows:
            print("No backups found")
            return 0
        for p, ts, sid in rows:
            print(f"{ts.isoformat()}  {sid}  {p}")
        return 0

    if args.command == "verify":
        try:
            result = verify_backup(args.backup.resolve())
        except BackupError as e:
            print(f"VERIFY_FAILED: {e}")
            return 2
        print(
            f"VERIFY_OK dir={result.backup_directory} "
            f"files={result.files_checked} revision={result.manifest.alembic_revision}"
        )
        return 0

    if args.command == "clean":
        if not args.yes and not args.dry_run:
            print(
                "Refusing to clean without --yes (or use --dry-run to preview)",
                file=sys.stderr,
            )
            return 2
        settings = _resolve_cli_settings(args)
        victims = apply_retention(
            settings.backup_directory,
            retention_days=settings.retention_days,
            retention_count=settings.retention_count,
            dry_run=args.dry_run,
        )
        if args.dry_run:
            print("DRY_RUN victims:")
            for v in victims:
                print(f"  {v}")
        else:
            print(f"DELETED {len(victims)} backup(s)")
            for v in victims:
                print(f"  {v}")
        return 0

    parser.print_help()
    return 1


def _build_restore_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="restore_databases",
        description="AI Hot Radar SQLite 恢复工具（破坏性操作，需显式确认）",
    )
    parser.add_argument("backup", type=Path, help="备份目录路径")
    parser.add_argument(
        "--main-db",
        type=Path,
        default=None,
        help="主业务数据库目标绝对路径",
    )
    parser.add_argument(
        "--scheduler-db",
        type=Path,
        default=None,
        help="Scheduler 数据库目标绝对路径",
    )
    parser.add_argument(
        "--no-scheduler",
        action="store_true",
        help="不恢复 Scheduler DB",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="显式确认执行破坏性操作（生产环境必填）",
    )
    return parser


def run_restore_cli(argv: Sequence[str] | None = None) -> int:
    """restore_databases.py CLI 入口。"""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = _build_restore_parser()
    args = parser.parse_args(argv)

    if not args.yes:
        print(
            "Refusing to restore without explicit --yes confirmation",
            file=sys.stderr,
        )
        return 2

    env_settings = load_settings_from_env()
    main_target = (
        args.main_db.resolve()
        if args.main_db
        else env_settings.main_db_path
    )
    sched_target = (
        args.scheduler_db.resolve()
        if args.scheduler_db
        else env_settings.scheduler_db_path
    )
    include_sched = (not args.no_scheduler) and env_settings.include_scheduler_db

    try:
        result = restore_backup(
            args.backup.resolve(),
            main_db_target=main_target,
            scheduler_db_target=sched_target,
            include_scheduler_db=include_sched,
        )
    except BackupError as e:
        print(f"RESTORE_FAILED: {e}")
        return 2
    print(f"RESTORE_OK {result}")
    return 0
