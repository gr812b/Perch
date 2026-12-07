"""Initialize new repo identity while leaving the template reusable.

Uses git origin by default, or `--owner` and `--repo`. Does not create a repo,
store secrets, push commits, or mutate source files beyond local .env + title.
"""

import argparse
import json
from html import escape
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def discover_origin() -> tuple[str | None, str | None]:
    try:
        remote = subprocess.check_output(
            ["git", "remote", "get-url", "origin"], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (FileNotFoundError, subprocess.CalledProcessError):
        return None, None
    match = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?$", remote)
    return (match.group(1), match.group(2)) if match else (None, None)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner", help="GitHub owner; inferred from git origin by default")
    parser.add_argument("--repo", help="GitHub repository; inferred from git origin by default")
    parser.add_argument("--title", help="Visible project name (default: repo name)")
    args = parser.parse_args()
    found_owner, found_repo = discover_origin()
    owner = args.owner or found_owner
    repo = args.repo or found_repo
    if not owner or not repo:
        parser.error("Could not detect GitHub origin; supply --owner and --repo")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*", owner):
        parser.error("Invalid GitHub owner")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", repo):
        parser.error("Invalid GitHub repo")
    slug = re.sub(r"[^a-z0-9-]+", "-", repo.lower().replace("_", "-").replace(".", "-"))
    if repo.lower() == "fullstack-template" and owner.lower() == "gr812b":
        parser.error("This is the template repository; initialize a new repo created from it")
    raw_title = args.title or repo.replace("-", " ").replace("_", " ").title()
    title = escape(raw_title)
    env_path = ROOT / ".env"
    if env_path.exists():
        parser.error(".env already exists: refusing to overwrite local settings")
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    for key, value in {
        "COMPOSE_PROJECT_NAME": slug,
        "APP_SLUG": slug,
        "GHCR_OWNER": owner.lower(),
        "GHCR_REPO": repo.lower(),
    }.items():
        example = re.sub(rf"(?m)^{key}=.*$", f"{key}={value}", example)
    env_path.write_text(example, encoding="utf-8")
    index = ROOT / "frontend/index.html"
    index.write_text(index.read_text(encoding="utf-8").replace("<title>New Project</title>", f"<title>{title}</title>"), encoding="utf-8")
    app = ROOT / "frontend/src/App.tsx"
    app.write_text(app.read_text(encoding="utf-8").replace("<Title order={1}>New Project</Title>", f"<Title order={{1}}>{{{json.dumps(raw_title)}}}</Title>"), encoding="utf-8")
    # New repositories inherit a reproducible lockfile without retaining starter package names.
    frontend_pkg = ROOT / "frontend/package.json"
    lockfile = ROOT / "frontend/package-lock.json"
    package_data = json.loads(frontend_pkg.read_text(encoding="utf-8"))
    lock_data = json.loads(lockfile.read_text(encoding="utf-8"))
    package_name = f"{slug}-frontend"
    package_data["name"] = package_name
    lock_data["name"] = package_name
    lock_data["packages"][""]["name"] = package_name
    frontend_pkg.write_text(json.dumps(package_data, indent=2) + "\n", encoding="utf-8")
    lockfile.write_text(json.dumps(lock_data, indent=2) + "\n", encoding="utf-8")
    backend_pkg = ROOT / "backend/pyproject.toml"
    backend_pkg.write_text(
        backend_pkg.read_text(encoding="utf-8").replace(
            'name = "starter-backend"', f'name = "{slug}-backend"'
        ), encoding="utf-8"
    )
    api = ROOT / "backend/app/main.py"
    api.write_text(
        api.read_text(encoding="utf-8").replace(
            'title="Starter API"', f"title={json.dumps(raw_title + ' API')}"
        ),
        encoding="utf-8",
    )
    print(f"Configured {owner}/{repo}; created ignored .env, updated title. Review .env.")
    print("Next: cd frontend && npm ci && npm run check; commit initializer changes")


if __name__ == "__main__":
    main()
