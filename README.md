# Full-stack starter

A GitHub repository template for small, extensible applications: React + Vite + TypeScript + Mantine, a FastAPI service, generated OpenAPI types, automated checks and GHCR container releases.

**Design rule:** the source checkout is for development; production only needs `docker-compose.yaml` and `.env`, plus access to its GHCR images and your existing Caddy network. Database, login, queues, workers, and cloud infrastructure are opt-in rather than fake requirements for every project.

## Create a project

1. In GitHub, enable **Settings → General → Template repository** on the repository containing these files.
2. Click **Use this template → Create a new repository**, choose a name, then clone it.
3. Run `python scripts/init_project.py` in the cloned repo (automatically detects a GitHub `origin`), or supply `--owner ACCOUNT --repo REPO`. This writes an ignored `.env` and fills the project display name. Review `.env` before sharing or deployment.
4. Run `cd frontend && npm ci`. The template already includes its tested lockfile; the initializer updates package identities consistently in `package.json` and `package-lock.json`. Commit the initializer changes to your new repo.
5. Start development as below. When your changes merge into `main`, GitHub Actions validates, builds, smoke-tests and publishes two matching images to GHCR.

## Develop locally (fast refresh)

Terminal A:

```sh
python -m venv .venv
. .venv/bin/activate          # Windows: .venv\\Scripts\\activate
python -m pip install -e './backend[dev]'
uvicorn app.main:app --app-dir backend --reload --port 8000
```

Terminal B:

```sh
cd frontend
npm ci                       # exact dependencies from the included lockfile
npm run dev                  # auto-generates API types, then serves http://localhost:5173
```

The Vite dev proxy forwards `/api/*` to FastAPI. The browser uses **same-origin relative API URLs** in production, so neither CORS workarounds nor frontend rebuilds for each hostname are needed.

**Docker-only local build and integration smoke check:** run `docker compose -f compose.dev.yaml up --build` from the repository root, then visit `http://localhost:8080` and exercise the real `/api/health` route through the web container. No host Python or Node installation is necessary for this mode. It builds and runs the same application images used for production; it does **not** hot reload code edits, and the full local lint/unit-test commands below still use Python and Node (GitHub CI runs those automatically). To run several projects simultaneously, change `DEV_PORT` in your ignored `.env`, or override the Compose project name with `--project-name`. This mode doesn't use Caddy or publish packages.

## Deploy: only two files

On your Linux server, make a folder such as `~/docker/compose/PROJECT/` containing just:

- `docker-compose.yaml` (the copy from this repo)
- `.env` (generated locally and edited for production; never commit it)

Create your existing shared Caddy network once, if not already present: `docker network create web`. Configure Caddy to reverse-proxy the `APP_SLUG-web` alias on that network at port `80` (example: `demo-web:80`). Then:

```sh
docker compose --env-file .env -f docker-compose.yaml pull
docker compose --env-file .env -f docker-compose.yaml up -d
docker compose --env-file .env -f docker-compose.yaml ps
```

The default `.env` uses `IMAGE_TAG=latest`; for reproducibility, set `IMAGE_TAG=sha-<full-main-commit-sha>` to deploy a matched immutable release. GitHub packages are sometimes private initially: use a **one-time `docker login ghcr.io` on the host with a read:packages credential** if pull fails. Never add this token to `.env`.

`web` joins the existing reverse-proxy network using a unique `APP_SLUG-web` alias. The API is only on the project's private Compose network, and the production stack binds **no** host ports: Caddy alone exposes the app. Host firewall and Caddy TLS remain the operator's responsibility.

## Repository map

```text
frontend/src/features/     React interaction features; API client imports generated types
backend/app/features/      FastAPI routes, schemas and domain-owning feature modules
.github/workflows/         CI and CI-gated publish-to-GHCR
AGENTS.md                  Canonical short coding-agent entrypoint
CLAUDE.md                  Claude Code import of AGENTS.md
.github/copilot-instructions.md   Copilot compatibility pointer
docs/                      Product, architecture, ADRs, operations, roadmap
scripts/init_project.py    Fill project identity and ignored .env
docker-compose.yaml        Production: prebuilt GHCR images only
compose.dev.yaml           Local: build from sources
.env.example               Nonsecret server configuration example
```

## Rules worth keeping

- Keep `main` deployable. PR CI runs a small baseline of backend contracts, frontend interaction checks/types/build and Compose validation. The publication workflow reuses that same CI before publishing. **Do not grow permanent unit tests by default:** prefer a few meaningful end-to-end user journeys, with focused unit/invariant tests only where they protect something important. Consolidate and retire low-value tests.
- API contracts come **from the FastAPI OpenAPI schema**. `npm run check` and `npm run dev` regenerate `src/api/generated/schema.d.ts` from the backend before typechecking or serving; do not manually copy response interfaces between languages. Test failures and API errors are visible, not converted to fake success.
- Keep docs brief but current. `AGENTS.md` points agents at the authoritative pages, and project-specific decisions belong in `docs/DECISIONS.md`.
- Publish a commit-addressed tag and a moving `latest`; pin the same `IMAGE_TAG` for frontend and backend. Rolling forward a pair of tags is not a globally atomic operation, so prefer SHA pins for production.
- No automatic GHCR-to-server deployment or automatic destructive migrations. Your server pulls when *you* decide.

**Feedback loop:** after `npm ci`, run `pytest backend/tests` and `cd frontend && npm run check`; `check` regenerates API types, runs interaction tests, then typechecks/builds. For ongoing human/agent maintenance practices, see [docs/WORKFLOW.md](docs/WORKFLOW.md).

See [PUBLISH_TO_GITHUB.md](PUBLISH_TO_GITHUB.md) to turn this folder into a GitHub template, [docs/OPERATIONS.md](docs/OPERATIONS.md) for deployment/rollback, and [docs/REUSE.md](docs/REUSE.md) for template-versus-shared-library decisions.
