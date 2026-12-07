"""Verify real HTTP responses and the schema consumed by frontend code generation."""

from fastapi.testclient import TestClient

from app.main import app


def test_health_http_contract():
    response = TestClient(app).get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "api"}


def test_health_openapi_is_defined_in_backend():
    operation = app.openapi()["paths"]["/api/health"]["get"]
    schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    assert schema["$ref"] == "#/components/schemas/HealthResponse"
