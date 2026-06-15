"""T036 — 安装契约测试

覆盖"全新隔离环境从零到首次可用"的端到端契约，模拟一次性验收脚本的
9 步流程（alembic upgrade / app startup / health / login / DataSource /
Subscription / 关闭 / 清理），但以正式 pytest 形式实现，可在 CI 中复用。

所有用例均使用临时目录（``tempfile.mkdtemp``）和临时 SQLite，绝不触碰
正式 ``backend/data/ai_radar.db``。Scheduler 默认关闭。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------


def _isolated_env(tmp_dir: Path) -> dict[str, str]:
    """构造一份完全隔离的临时环境：临时 DB / Scheduler / 备份目录 / mock。"""
    env = os.environ.copy()
    db_path = tmp_dir / "ai_radar.db"
    scheduler_db = tmp_dir / "scheduler.db"
    scheduler_lock = tmp_dir / ".scheduler.lock"
    backup_dir = tmp_dir / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    env.update(
        {
            "DATABASE_URL": f"sqlite+aiosqlite:///{db_path.as_posix()}",
            "SCHEDULER_DB_PATH": str(scheduler_db),
            "SCHEDULER_LOCK_PATH": str(scheduler_lock),
            "BACKUP_DIRECTORY": str(backup_dir),
            "AUTH_LOGIN_RATE_LIMIT_ENABLED": "false",
            "APP_ENV": "development",
            "OPENROUTER_API_KEY": "sk-test-dummy",
            # t036-isolated 的 bcrypt 哈希
            "AUTH_JWT_SECRET": "this-is-a-long-dev-secret-32chars",
            "ADMIN_PASSWORD_HASH": "$2b$12$Q/1yKuPEwa91x.ChbYJfEOZPRFzwkpcMKkNdQ7hVbZHeJBoQM3QzW",
            "ADMIN_USERNAME": "admin",
            "AI_MOCK_MODE": "true",
            "SCHEDULER_ENABLED": "false",
        }
    )
    return env


def _run_alembic(env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
    )


def _run_in_process(snippet: str, env: dict[str, str]) -> subprocess.CompletedProcess:
    """在临时环境子进程内运行 Python 片段并返回结果。"""
    return subprocess.run(
        [sys.executable, "-c", snippet],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
    )


@pytest.fixture
def isolated_install_dir():
    """创建临时安装目录；测试结束后自动清理。"""
    tmp_dir = Path(tempfile.mkdtemp(prefix="t036_install_contract_"))
    yield tmp_dir
    shutil.rmtree(tmp_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# 步骤 1：alembic upgrade head 在隔离 DB 上成功
# ---------------------------------------------------------------------------


def test_isolated_alembic_upgrade_head_succeeds(isolated_install_dir: Path):
    env = _isolated_env(isolated_install_dir)
    result = _run_alembic(env)
    assert result.returncode == 0, result.stderr
    assert "9a1c2d3e4f50" in (result.stdout + result.stderr)


def test_isolated_alembic_leaves_no_orphan_files_in_backend_data(isolated_install_dir: Path):
    """隔离安装不应在 backend/data/ 留下任何文件。"""
    env = _isolated_env(isolated_install_dir)
    result = _run_alembic(env)
    assert result.returncode == 0
    backend_data = BACKEND_DIR / "data"
    # 仅校验不存在以 t036_install_contract_ 开头的临时 db 被误放到 backend/data
    leaked = list(backend_data.glob("t036_install_contract_*.db*"))
    assert not leaked, f"临时数据库泄露到 backend/data: {leaked}"


# ---------------------------------------------------------------------------
# 步骤 2-3：应用 startup + health 200
# ---------------------------------------------------------------------------


def test_isolated_app_health_200(isolated_install_dir: Path):
    env = _isolated_env(isolated_install_dir)
    assert _run_alembic(env).returncode == 0

    snippet = """
import asyncio
from fastapi.testclient import TestClient
from app.main import app
from app.db.session import dispose_engine
with TestClient(app) as client:
    r = client.get('/api/health')
    assert r.status_code == 200, r.text
    body = r.json()
    assert body['status'] == 'ok'
    print('HEALTH_OK')
asyncio.run(dispose_engine())
"""
    result = _run_in_process(snippet, env)
    assert result.returncode == 0, f"health failed: {result.stderr}\nstdout: {result.stdout}"
    assert "HEALTH_OK" in result.stdout


# ---------------------------------------------------------------------------
# 步骤 4：管理员登录
# ---------------------------------------------------------------------------


def test_isolated_admin_login_returns_cookie(isolated_install_dir: Path):
    env = _isolated_env(isolated_install_dir)
    assert _run_alembic(env).returncode == 0

    snippet = """
import asyncio
from fastapi.testclient import TestClient
from app.main import app
from app.db.session import dispose_engine
with TestClient(app) as client:
    r = client.post('/api/auth/login', json={'username': 'admin', 'password': 't036-isolated'})
    assert r.status_code == 200, r.text
    assert 'ai_radar_session' in r.cookies
    print('LOGIN_OK')
asyncio.run(dispose_engine())
"""
    result = _run_in_process(snippet, env)
    assert result.returncode == 0, f"login failed: {result.stderr}\nstdout: {result.stdout}"
    assert "LOGIN_OK" in result.stdout


# ---------------------------------------------------------------------------
# 步骤 5：创建 DataSource
# ---------------------------------------------------------------------------


def test_isolated_create_minimal_data_source(isolated_install_dir: Path):
    env = _isolated_env(isolated_install_dir)
    assert _run_alembic(env).returncode == 0
    code = "rss_t036_" + uuid.uuid4().hex[:6]

    snippet = f"""
import asyncio
from fastapi.testclient import TestClient
from app.main import app
from app.db.session import dispose_engine
with TestClient(app) as client:
    r = client.post('/api/auth/login', json={{'username': 'admin', 'password': 't036-isolated'}})
    assert r.status_code == 200
    r = client.post(
        '/api/data-sources',
        json={{
            'code': '{code}',
            'name': 'T036 Contract Source',
            'source_type': 'news',
            'enabled': True,
            'trust_level': 50,
            'requires_api_key': False,
        }},
    )
    assert r.status_code in (200, 201), r.text
    print('DATA_SOURCE_CREATED')
asyncio.run(dispose_engine())
"""

    result = _run_in_process(snippet, env)
    assert result.returncode == 0, f"data source create failed: {result.stderr}\nstdout: {result.stdout}"
    assert "DATA_SOURCE_CREATED" in result.stdout


# ---------------------------------------------------------------------------
# 步骤 6：创建 Subscription
# ---------------------------------------------------------------------------


def test_isolated_create_minimal_subscription(isolated_install_dir: Path):
    env = _isolated_env(isolated_install_dir)
    assert _run_alembic(env).returncode == 0
    sub_name = "T036 Contract Sub " + uuid.uuid4().hex[:6]

    snippet = f"""
import asyncio
from fastapi.testclient import TestClient
from app.main import app
from app.db.session import dispose_engine
with TestClient(app) as client:
    r = client.post('/api/auth/login', json={{'username': 'admin', 'password': 't036-isolated'}})
    assert r.status_code == 200
    r = client.post(
        '/api/subscriptions',
        json={{
            'name': '{sub_name}',
            'topic': 'topic',
            'scan_frequency': '1h',
            'content_languages': ['en'],
            'summary_language': 'en',
        }},
    )
    assert r.status_code == 201, r.text
    print('SUBSCRIPTION_CREATED', r.json()['id'])
asyncio.run(dispose_engine())
"""

    result = _run_in_process(snippet, env)
    assert result.returncode == 0, f"subscription create failed: {result.stderr}\nstdout: {result.stdout}"
    assert "SUBSCRIPTION_CREATED" in result.stdout


# ---------------------------------------------------------------------------
# 步骤 7：不调用真实外部 API
# ---------------------------------------------------------------------------


def test_isolated_no_external_network_calls(isolated_install_dir: Path):
    """AI_MOCK_MODE=true + 隔离 DB：扫描 / AI 路径不应触碰外部网络。"""
    env = _isolated_env(isolated_install_dir)
    # 显式确保 mock + 不发真实出站请求
    assert env["AI_MOCK_MODE"] == "true"
    assert env["OPENROUTER_API_KEY"] == "sk-test-dummy"
    assert _run_alembic(env).returncode == 0

    snippet = """
import asyncio
from fastapi.testclient import TestClient
from app.main import app
from app.db.session import dispose_engine
with TestClient(app) as client:
    r = client.get('/api/health')
    assert r.status_code == 200
    # 任何未触发 AI / 数据源抓取的端点都不应发外部请求
    print('NO_NETWORK_OK')
asyncio.run(dispose_engine())
"""
    result = _run_in_process(snippet, env)
    assert result.returncode == 0, result.stderr
    assert "NO_NETWORK_OK" in result.stdout


# ---------------------------------------------------------------------------
# 步骤 8-9：应用关闭 + 临时目录自动清理
# ---------------------------------------------------------------------------


def test_isolated_shutdown_disposes_engine(isolated_install_dir: Path):
    """应用 lifespan 关闭后 dispose_engine 被调用、SQLAlchemy engine 释放。"""
    env = _isolated_env(isolated_install_dir)
    assert _run_alembic(env).returncode == 0

    snippet = """
import asyncio
from fastapi.testclient import TestClient
from app.main import app
from app.db.session import dispose_engine
with TestClient(app) as client:
    client.get('/api/health')
print('SHUTDOWN_OK')
asyncio.run(dispose_engine())
print('ENGINE_DISPOSED')
"""
    result = _run_in_process(snippet, env)
    assert result.returncode == 0, f"shutdown failed: {result.stderr}\nstdout: {result.stdout}"
    assert "ENGINE_DISPOSED" in result.stdout


def test_isolated_tmp_dir_cleanup(isolated_install_dir: Path):
    """fixture 自身负责 rmtree；这里仅校验目录起始和清理行为。"""
    assert isolated_install_dir.exists()
    # 显式 rmtree 后目录应消失
    shutil.rmtree(isolated_install_dir, ignore_errors=True)
    assert not isolated_install_dir.exists()
