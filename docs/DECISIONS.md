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

## ADR-0008: Gift first; science independent (accepted, 2026-12-08)

Deliver a useful, low-friction private wildlife journal and live camera. Research must not block or destabilize the gift. Acceptance criteria live in REQUIREMENTS.md; advanced identity/behavior are optional. Perch owns its eventual user-facing experience because the existing YA-WAMF UI was not sufficiently appealing or easy to customize in an initial user review.

## ADR-0009: Reuse Frigate for production recording (accepted direction, integration pending)

Supersedes the production recorder portion of ADR-0005, not its evidence-first principle. Prefer Frigate/go2rtc for recording, live streams, retrieval and retention rather than building our own NVR. Retain bounded capture as a research utility. One continuous archive, recording independent of detection, shared read access for production and research. Validate audio, security, recovery and resources before committing to deployment.

## ADR-0010: YA-WAMF baseline, no immediate fork (accepted)

Evaluate YA-WAMF and BirdNET-Go against simulated footage. Use an adapter to Perch's API if supported; copy appropriately licensed components only with attribution/compliance; reconsider a fork only if demonstrated constraints justify its ongoing cost. Perch is both gift application and separately isolated experimental engine, not a second permanent recorder. No claim of YA-WAMF accuracy or API compatibility until tested.

## ADR-0011: Encounter-level measurement and compute-aware research (accepted)

Object detectors supply noisy frame observations, not visits. Evaluate visit recall/precision, duration, counts, occupancy and species coverage/precision alongside conventional detection and tracking metrics and compute. Compare weaker detectors plus temporal processing against stronger independent-frame baselines. Preserve all evidence and versioned results; research novelty is a question, not an assumption. YOLO11 Small is a provisional experimental baseline based on one clip, not a final model selection.

## ADR-0012: Continuous research archive and replay (accepted direction; purchase pending)

Maintain deterministic licensed replay with expected events and disconnect cases. With owner's permission, retain a rolling continuous archive initially (60–90 days proposed), including empty and missed-visit footage, plus protected evaluation clips and long-lived metadata. Size disk from measured bitrate, network and retention; 8–12 TB is a candidate, no purchase decision. Record once; no inference-dependent deletion during the research period. Preserve randomized ground-truth samples, not only detections. See OPERATIONS.md.

## ADR: Evidence-first observation core (implemented, pending acceptance)

Use Frigate as the single continuous archive; YA-WAMF as a read-only replaceable provider; SQLite as the single-node Perch state database, with provider revisions distinct from owner annotations, explicit protected media budgets, site/source boundaries and no implicit visit/individual inference. Use server-side revocable owner sessions and a fixed-source live/media relay, not arbitrary upstream proxy paths. See [observation core](OBSERVATION_CORE.md) for tradeoffs and required validation. This deliberately activates the persistence exception in ADR-0003; no separate DB/broker is needed yet.
