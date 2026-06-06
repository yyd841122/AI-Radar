"""健康检查接口测试"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_check_returns_200():
    """验证健康检查返回 HTTP 200"""
    response = client.get("/api/health")
    assert response.status_code == 200


def test_health_check_status_is_ok():
    """验证健康检查返回 status=ok"""
    response = client.get("/api/health")
    data = response.json()
    assert data["status"] == "ok"


def test_health_check_has_service_info():
    """验证健康检查包含服务基本信息"""
    response = client.get("/api/health")
    data = response.json()
    assert "service" in data
    assert "version" in data
    assert "environment" in data
    assert data["service"] == "ai-hot-radar-backend"
    assert data["version"] == "0.1.0"


def test_health_check_no_sensitive_fields():
    """验证健康检查不包含敏感字段"""
    response = client.get("/api/health")
    data = response.json()
    sensitive_keys = [
        "api_key",
        "database_url",
        "password",
        "secret",
        "token",
        "webhook",
        "authorization",
    ]
    for key in sensitive_keys:
        assert key not in data, f"健康检查响应不应包含敏感字段: {key}"
        assert key not in str(data).lower(), f"健康检查响应不应泄露敏感信息: {key}"
