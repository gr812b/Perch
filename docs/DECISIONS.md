# Decisions (lightweight ADR log)

## ADR-0001: Compose + GHCR for production (accepted)

**Context:** Multiple projects share a home Linux Docker host and a central Caddy HTTPS proxy. Rebuilding on the server repeats work and requires source checkout.

**Decision:** CI builds immutable commit-tagged web/API images. Root production `docker-compose.yaml` contains image references only; `.env` supplies owner/repo/tag/network, and Caddy connects to a unique service alias.

**Consequences:** Two-file server deployment and reproducible rollbacks; first private-image pull may require a GHCR login. Two moving `latest` tags cannot be updated atomically; production should prefer a pinned commit tag. An application requiring state needs backups and migration sequencing of its own.

## ADR-0002: FastAPI owns API contract (accepted)

**Decision:** Generate TypeScript API schema from FastAPI OpenAPI, use a single typed fetch client and relative `/api` routes.

**Consequences:** Build and CI need Python + Node for contract generation; changes to HTTP schemas are explicit, not duplicated manually.

## ADR-0003: Database is opt-in (accepted)

**Decision:** Do not create PostgreSQL, Alembic revisions or credentials until the product needs durable server data.

**Consequences:** A visualization-only project stays simple. Stateful projects add a documented database migration, backup and restore path deliberately.

## ADR-0004: Short agent entrypoint with focused docs (accepted)

**Decision:** `AGENTS.md` contains only repository navigation, non-negotiable boundaries and verification commands. `CLAUDE.md` imports it, Copilot's compatibility note points to it, and Cursor/Codex can read it directly. The `docs/` index is the canonical path to task-specific detail. Never create competing copies of evolving rules.

**Consequences:** Less prompt overhead and fewer contradictory instructions; future agents must inspect the relevant files rather than trusting a static summary. CI enforces formatting/testing and the production Compose invariant. Multi-session status belongs in issues/PRs or the brief roadmap, not in an infinitely growing agent file.

## ADR-0005: Evidence-first capture (accepted)

Start with one optical-zoom camera and its microphone. Preserve native media and capture metadata before inference. Separate audio-only presence from visual encounters; identity matching is experimental. Validate on representative annotated footage, including non-detections. Remote transport (private VPN vs secure uploads), camera choice and retention limits remain open pending network and field testing. Start with a bounded host CLI rather than an always-on deployment service.

## ADR-0006: Private access (accepted)

No public camera endpoints or unauthenticated media. Authentication and authorization for the dashboard/API are prerequisites to remote deployment. Do not commit private footage or network credentials. PostgreSQL is provisional; no database or worker service is introduced by the capture experiment.

## ADR-0007: Manual Actions to conserve minutes (accepted)

No automatic push or pull-request CI or publish triggers. Use local checks during iteration, manually dispatch backend or full CI for meaningful checkpoints, and dispatch a release on main only when ready. Release calls full CI and preserves the image smoke gate. ML experiments use local compute rather than hosted runners. This supersedes any earlier implied automatic publication policy.

### Explicit release marker exception

Ordinary commits still never trigger CI. A deliberate edit to `.github/release-request` on main may request a release when the connector cannot dispatch workflows. This is equivalent to pressing Run workflow, not continuous integration. The analysis image is opt-in and uses a bind mount; its model weights are fetched on the host, not in hosted CI. Formatting is reported but does not block a release; correctness checks remain required.
