"""AI Hot Radar - 数据库恢复 CLI（破坏性操作）

使用：
    python -m app.scripts.restore_databases <backup_dir> --yes

默认从环境变量 / 配置解析主数据库与 Scheduler 数据库的目标路径；
可通过 ``--main-db`` / ``--scheduler-db`` 覆盖。

生产环境必须：
  1. 先停止后端与 Scheduler（``systemctl stop ai-radar-backend``）；
  2. 校验备份（``backup_databases verify <dir>``）；
  3. 执行恢复（本命令，``--yes``）；
  4. ``alembic upgrade head``（如需要）；
  5. 重启后端。
"""

from __future__ import annotations

from app.services.database_backup_service import run_restore_cli


def main() -> int:
    return run_restore_cli()


if __name__ == "__main__":
    raise SystemExit(main())
