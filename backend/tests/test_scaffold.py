"""Cheap template invariants, including source-vs-deployment separation."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_agent_entrypoints_share_one_source():
    assert (ROOT / "AGENTS.md").is_file()
    assert "@AGENTS.md" in (ROOT / "CLAUDE.md").read_text()
    assert "AGENTS.md" in (ROOT / ".github/copilot-instructions.md").read_text()


def test_deployment_does_not_build_or_expose_ports():
    production = (ROOT / "docker-compose.yaml").read_text()
    assert "ghcr.io/" in production
    assert "build:" not in production
    assert "ports:" not in production
    assert "external: true" in production
    assert (ROOT / "compose.dev.yaml").is_file()


def test_perch_project_identity():
    import json

    package = json.loads((ROOT / "frontend/package.json").read_text())
    lock = json.loads((ROOT / "frontend/package-lock.json").read_text())
    assert package["name"] == "perch-frontend"
    assert lock["name"] == lock["packages"][""]["name"] == package["name"]
    assert 'name = "perch-backend"' in (ROOT / "backend/pyproject.toml").read_text()
    assert 'title="Perch API"' in (ROOT / "backend/app/main.py").read_text()
    assert "<title>Perch</title>" in (ROOT / "frontend/index.html").read_text()


def test_api_contract_is_generated_before_development_and_build():
    import json

    scripts = json.loads((ROOT / "frontend/package.json").read_text())["scripts"]
    assert "generate:api" in scripts["predev"]
    assert "generate:api" in scripts["build"]
    assert "generate:api" in scripts["check"]
    assert "./generated/schema" in (ROOT / "frontend/src/api/client.ts").read_text()
    assert "frontend/src/api/generated/" in (ROOT / ".gitignore").read_text()


def test_frontend_dependencies_are_pinned_and_used_by_ci_and_docker():
    import json

    frontend = ROOT / "frontend"
    package = json.loads((frontend / "package.json").read_text())
    lock = json.loads((frontend / "package-lock.json").read_text())
    assert lock["packages"][""]["dependencies"] == package["dependencies"]
    assert lock["packages"][""]["devDependencies"] == package["devDependencies"]
    assert "npm ci" in (frontend / "Dockerfile").read_text()
    assert "npm ci" in (ROOT / ".github/workflows/ci.yml").read_text()
