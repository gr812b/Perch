# Perch

Self-hosted bird observatory. Start with one outdoor camera and microphone, preserve source evidence, and build reliable visual encounters and separate acoustic observations.

Current milestone (2026-12-14): Christmas gift edition is feature-complete in the replay lab, with live view/rewind, observations, sounds, statistics, galleries and separate owner/admin/guest accounts. The [published gift release](https://github.com/gr812b/Perch/actions/runs/49217701761) passed automated checks; actual camera installation and field acceptance remain pending. Frigate/go2rtc owns recording, YA-WAMF is the provisional visual provider and BirdNET-Go V3.0 owns acoustic recognition. See the [roadmap](docs/ROADMAP.md) for commissioning and the planned replacement of YA-WAMF, [research agenda](docs/MODEL_EVALUATION.md) for experiments and the future admin lab, [observation core](docs/OBSERVATION_CORE.md), [acoustic setup](docs/SOUNDS.md), [gift requirements](docs/REQUIREMENTS.md) and [architecture](docs/ARCHITECTURE.md). The bounded capture commands below remain experimental, not the continuous recorder.

Copy .env.example to .env for Compose configuration. Never commit camera credentials, recordings or secrets.

## Capture a recording (development)

Install FFmpeg and FFprobe on the host, then install the backend as described below. Run:

```sh
python -m app.features.ingest --file /path/to/bird-video.mp4 --output ./recordings --seconds 30
```

For a camera accessible over a private network, set the environment variable PERCH_RTSP_URL locally and run:

```sh
python -m app.features.ingest --rtsp --output ./recordings --seconds 30
```

This makes one bounded recording, remuxes without re-encoding, checks that it contains video, and publishes a directory containing recording.mkv and metadata.json. Audio is retained if present. Play the MKV in VLC or inspect it with ffprobe. This is not a continuous recorder: connection failures are explicit, with no retry or outage recovery yet. A private VPN or other secure transport is required for remote RTSP; never expose the camera directly to the internet. Do not deploy the dashboard publicly until access control is configured and verified.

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

**Docker-only local build and integration smoke check:** run `docker compose -f compose.dev.yaml up --build` from the repository root, then visit `http://localhost:8080` and exercise the real `/api/health` route through the web container. No host Python or Node installation is necessary for this mode. It builds and runs the same application images used for production; it does **not** hot reload code edits, and the full local lint/unit-test commands below still use Python and Node (GitHub CI can run them on demand). To run several projects simultaneously, change `DEV_PORT` in your ignored `.env`, or override the Compose project name with `--project-name`. This mode doesn't use Caddy or publish packages.

## Actions: on demand only

After these workflow changes are merged into the default branch, use GitHub Actions → CI (manual) → Run workflow, choose the branch and backend or full. Prefer local checks and batch changes. For a deployable release, manually run Build and publish matching containers on main; that runs full validation and the container smoke test, then publishes matched GHCR tags. Ordinary merges do not publish; a deliberate change to `.github/release-request` on main is an alternate explicit release trigger. Model weights, datasets and performance benchmarks stay outside hosted CI.

## Containerized analysis experiment

Copy compose.research.yaml and .env.example (as .env) from main into a separate research directory. The analysis image defaults to the validated research SHA; use PERCH_RESEARCH_TAG to select a different published research build, set PERCH_UID and PERCH_GID to your host user IDs, and create ../../data/perch as your normal user (or set PERCH_DATA_DIR to an absolute path). Do not start the web service or Caddy until authentication exists.

```sh
mkdir -p ../../data/perch
docker compose -f compose.research.yaml pull analysis simulator
docker compose -f compose.research.yaml run --rm analysis
docker compose -f compose.research.yaml stop simulator
```

The first run downloads attributed demo clips and model weights, captures the simulated camera and runs YOLO, BioCLIP and BirdNET. Results and caches persist under docker/data/perch/ by default, separate from docker/compose/perch/. CPU/memory limits default to two cores and 5 GiB (first-run model initialization may need adjustment). No published host ports, no database, no model training and no automatic startup. The analysis image includes YOLO and OpenVINO, not RF-DETR; use the separate host experiment for that comparison. The demo uses MediaMTX 1.22.1 and is separate from the continuous recorder. The output is provisional and no model accuracy is implied.

## Deploy: only two files

On your Linux server, make a folder such as `~/docker/compose/PROJECT/` containing just:

- `docker-compose.yaml` (the copy from this repo)
- `.env` (generated locally and edited for production; never commit it)

Create the private recorder network via the Frigate deployment first, and configure the stateful owner settings using the [observation core runbook](docs/OBSERVATION_CORE.md). Create your existing shared Caddy network once, if not already present: `docker network create web`. Only after authentication/media denial and recipient playback are tested, configure Caddy to reverse-proxy the `APP_SLUG-web` alias on that network at port `80` (example: `demo-web:80`). Then:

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
scripts/init_project.py    Inherited template initializer (not needed for Perch)
docker-compose.yaml        Production: prebuilt GHCR images only
compose.dev.yaml           Local: build from sources
.env.example               Nonsecret server configuration example
```

## Rules worth keeping

- Keep `main` deployable. CI is manual-only; ordinary commits, PR updates and merges do not launch builds. The default manual CI scope is backend-only; select full for frontend and Compose checks. The publication workflow reuses full CI before publishing. **Do not grow permanent unit tests by default:** prefer a few meaningful end-to-end user journeys, with focused unit/invariant tests only where they protect something important. Consolidate and retire low-value tests.
- API contracts come **from the FastAPI OpenAPI schema**. `npm run check` and `npm run dev` regenerate `src/api/generated/schema.d.ts` from the backend before typechecking or serving; do not manually copy response interfaces between languages. Test failures and API errors are visible, not converted to fake success.
- Keep docs brief but current. `AGENTS.md` points agents at the authoritative pages, and project-specific decisions belong in `docs/DECISIONS.md`.
- Publish a commit-addressed tag and a moving `latest`; pin the same `IMAGE_TAG` for frontend and backend. Rolling forward a pair of tags is not a globally atomic operation, so prefer SHA pins for production.
- No automatic GHCR-to-server deployment or automatic destructive migrations. Your server pulls when *you* decide.

**Feedback loop:** after `npm ci`, run `pytest backend/tests` and `cd frontend && npm run check`; `check` regenerates API types, runs interaction tests, then typechecks/builds. For ongoing human/agent maintenance practices, see [docs/WORKFLOW.md](docs/WORKFLOW.md).

See [docs/OPERATIONS.md](docs/OPERATIONS.md) for deployment/rollback and [docs/ROADMAP.md](docs/ROADMAP.md) for current work.
