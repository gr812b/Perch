"""Cheap template invariants, including source-vs-deployment separation."""

import shutil
import subprocess
import sys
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


def test_project_initializer_creates_local_env_without_mutating_template(tmp_path):
    paths = [
        "scripts/init_project.py",
        ".env.example",
        "frontend/index.html",
        "frontend/src/App.tsx",
        "backend/app/main.py",
        "frontend/package.json",
        "frontend/package-lock.json",
        "backend/pyproject.toml",
    ]
    for name in paths:
        dest = tmp_path / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, dest)

    script = tmp_path / "scripts/init_project.py"
    result = subprocess.run(
        [sys.executable, str(script), "--owner", "example", "--repo", "a-b", "--title", "A & B"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Configured example/a-b" in result.stdout
    env = (tmp_path / ".env").read_text()
    assert "GHCR_OWNER=example" in env
    assert "GHCR_REPO=a-b" in env
    assert "APP_SLUG=a-b" in env
    assert "<title>A &amp; B</title>" in (tmp_path / "frontend/index.html").read_text()
    assert '<Title order={1}>{"A & B"}</Title>' in (tmp_path / "frontend/src/App.tsx").read_text()
    assert 'title="A & B API"' in (tmp_path / "backend/app/main.py").read_text()
    import json

    package = json.loads((tmp_path / "frontend/package.json").read_text())
    lock = json.loads((tmp_path / "frontend/package-lock.json").read_text())
    assert package["name"] == "a-b-frontend"
    assert lock["name"] == lock["packages"][""]["name"] == "a-b-frontend"
    assert 'name = "a-b-backend"' in (tmp_path / "backend/pyproject.toml").read_text()

    repeat = subprocess.run(
        [sys.executable, str(script), "--owner", "example", "--repo", "a-b"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert repeat.returncode != 0
    assert "refusing to overwrite" in repeat.stderr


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
