"""AI Hot Radar - 数据库备份 CLI

使用：
    python -m app.scripts.backup_databases                       # 执行一次备份
    python -m app.scripts.backup_databases create                # 等价于默认
    python -m app.scripts.backup_databases list                  # 列出已存在的备份
    python -m app.scripts.backup_databases verify <dir>          # 校验备份目录
    python -m app.scripts.backup_databases clean --dry-run       # 预览待清理
    python -m app.scripts.backup_databases clean --yes           # 实际清理
"""

from __future__ import annotations

from app.services.database_backup_service import run_backup_cli


def main() -> int:
    return run_backup_cli()


if __name__ == "__main__":
    raise SystemExit(main())
