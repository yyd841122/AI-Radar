"""AI Hot Radar - 密码哈希 CLI

使用：
    python -m app.scripts.hash_password
    python -m app.scripts.hash_password --password "mySecret123"

将生成的哈希粘贴到 .env 中的 ADMIN_PASSWORD_HASH 字段。
"""

from __future__ import annotations

import argparse
import sys

from app.core.auth import hash_password


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a bcrypt hash for ADMIN_PASSWORD_HASH")
    parser.add_argument(
        "--password",
        help="Plain text password (>= 8 chars). If omitted, read from prompt.",
    )
    args = parser.parse_args()

    if args.password:
        password = args.password
    else:
        # 交互式输入（不回显）
        import getpass

        password = getpass.getpass("Password: ")
        confirm = getpass.getpass("Confirm: ")
        if password != confirm:
            print("Passwords do not match", file=sys.stderr)
            return 1

    if not password or len(password) < 8:
        print("Password must be at least 8 characters", file=sys.stderr)
        return 1

    hashed = hash_password(password)
    print(hashed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
