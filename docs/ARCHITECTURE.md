# Architecture: ownership, not ceremony

```text
browser -> Caddy HTTPS -> nginx web container (static Vite React)
                           /api/* -> private FastAPI api container
                                       app/main.py (composition only)
                                       app/features/* (owning feature)
```

- **Backend owns domain rules and HTTP contracts.** Add a focused module under `backend/app/features/` when features grow. Keep `app/main.py` for wiring only, not parallel endpoint implementations.
- **Frontend owns interaction, not backend domain logic.** Add features under `frontend/src/features/`. Keep the `App.tsx` root a composition point, not a second implementation of each workflow. Don't invent feature frameworks until reuse is real.
- **One API contract:** FastAPI's Pydantic models produce OpenAPI, which generates `frontend/src/api/generated/schema.d.ts`. `frontend/src/api/client.ts` is the shared `openapi-fetch` entrypoint. Use inferred response/request types from that client; do not hand-maintain mirror TypeScript DTOs. `npm run dev`, `npm run build` and `npm run check` generate the current contract before TypeScript runs; `npm run generate:api` is available after backend edits during an active dev server. The generated schema is ignored, never modified by hand or checked in.
- **Separate semantic states.** The health feature illustrates explicit `loading`, `ready`, and `error`, including honest error text and retry. Real applications should distinguish saved vs draft data, observations vs inferences, and missing vs zero values when those distinctions matter. Do not invent defaults for meaningful missing inputs.
- **Single origin:** React calls relative `/api/...`; Vite proxies those paths for development and nginx proxies them in production. Do not embed server URLs or secrets in frontend bundles.
- **Runtime simplicity:** `docker-compose.yaml` pulls matched GHCR web/API images onto an existing Caddy network without host port exposure. `compose.dev.yaml` builds locally. No database, auth, queue, worker service, or extra proxy in the current milestone; do not expose the dashboard until authentication is implemented and verified.

Keep domain complexity in the appropriate feature rather than hiding it in a generic helper, a global hook, or duplicated frontend/backend logic. For stateful functionality, design persistence, migration, authorization, backup and restore based on that project's data and trust boundaries; the starter intentionally implements none of these.

## Target media and observation boundaries (accepted direction; not deployed)

```text
Fixed camera OR replay publisher
    -> private encrypted transport (local isolated network for replay)
    -> Frigate / go2rtc -> continuous original-quality recording archive
          |                     |
          | events/live         | time-range clips or read-only segments
          v                     v
       YA-WAMF             Perch experimental worker
       reference provider  independent replay / research
          |                     |
          +---- provider adapters ----+
                                      v
BirdNET-Go (separate audio) ---> Perch observation API/store
                                      |
                             Perch React gift UI
```

Frigate is the intended recording owner: ingest once, record continuously independently of AI triggers, manage retention, provide live view and historical time-range retrieval. Validate this choice in the next integration milestone. go2rtc is the restreaming layer; prefer one upstream stream rather than multiple remote consumers. Test actual audio, timestamps, reconnections and gaps. MQTT is private and authenticated. Perch's bounded FFmpeg capture is retained as a useful experimental tool, not the planned production recorder.

YA-WAMF (YetAnother-WhosAtMyFeeder) is a provisional recognition/reference application, not the committed gift UI. Evaluate it end-to-end, including event dependencies, latency, North American species coverage, squirrel support and resource use. Prefer an API adapter, or small licensed reusable modules, over an immediate fork. Verify API contracts, authentication, version stability and license obligations before implementation. If no adequate adapter exists, revisit the choice rather than coupling to its private DB. BirdNET-Go is the selected acoustic provider after successful continuous V3.0 lab inference. Perch owns imported raw revisions, independent sound records, owner annotations and saved audio. No audio-visual association yet.

Perch owns the gift frontend and typed observation API, with interchangeable production observation providers. Initially import verified YA-WAMF observations if feasible; later switch to validated Perch results without changing recipient workflows. Keep research runs isolated from recording and production recognition, with CPU/RAM limits, explicit version promotion and rollback. Avoid counting observations from two providers as two visits. Do not automatically publish experimental results to the gift.

## Storage and retrieval

Follow the host convention, separate compose config from persistent data:
- docker/compose/{frigate,yawamf,birdnet-go,perch}/: service configuration and ignored secrets; determine exact deployment layout during integration.
- docker/data/frigate/config/: configuration and recording index; media/recordings/: single continuous archive (dedicated disk mount when available); exports/: intentionally protected clips.
- docker/data/yawamf/ and docker/data/birdnet-go/: each service's own supported databases, config, models and necessary derived media.
- docker/data/perch/: existing prototype recordings, comparison runs and caches; future database/, datasets/, models/, artifacts/ for research metadata and derivatives. Do not migrate existing files without a deliberate plan.

Exact third-party mount paths must be verified against pinned versions. Perch queries Frigate's time-range clip API (see [HTTP API](https://docs.frigate.video/integrations/api/)) or reads original recording segments read-only for bulk work. Verify timestamp, gap and codec handling; never mutate Frigate's index directly. YA-WAMF may retain small derived event media; avoid a second continuous archive. Perch does not write other services' databases. Preserve selected research clips with checksums and provenance before rolling retention expires.

Core records: recording/coverage interval (camera, UTC timestamps, gaps, media locator/hash); encounter hypothesis (zone, interval, trajectory, species alternatives, observed versus inferred portions); evidence (raw boxes/scores, crops, embeddings, acoustic events); human annotation (including negatives, uncertain labels and revision); analysis run (code/model/weight versions, settings, source IDs, timing, resources). Distinguish provider IDs, clip-local tracks, visits and persistent identity hypotheses. Separate raw evidence, human labels and versioned inference. A production selection points to a chosen provider/run, never silently overwrites historical results. Database choice is open; add migrations, backup/restore and authorization when implementing.

## Trust and operational boundaries

Camera accessible only through a private network/VPN or equivalent secure transport. Frigate administration stays private; its unauthenticated internal API (commonly port 5000, verify installed version) is never routed through public Caddy. Keep restreaming ports, MQTT and provider APIs internal. Only authenticated Perch HTTPS through Caddy for the recipient; enforce media authorization server-side, not just in React. No raw storage exposure or arbitrary proxy paths. Pin tested images, track upstream security advisories, test upgrades and access denial. Frigate's maturity does not prove security of our deployment.

See [requirements](REQUIREMENTS.md), [operations](OPERATIONS.md) and [roadmap](ROADMAP.md).

### Native species inference

Frigate candidate ingestion is independent of YA-WAMF. The opt-in CPU classifier
uses the same private recording/track boundary and journal as the API, with a
leased SQLite job per observation and fingerprints of the model artifacts and
classification policy. The worker does not consume RTSP, run another detector,
or contact YA-WAMF. It uses measured boxes for bounded full-resolution snapshot
crops and adaptive RoPE / Binocular NA agreement on a single frame; it does not
average bad frames into good ones. Raw top-five scores and frame digests, requested
timestamps, rejection reasons and outcomes are journal revisions. Shadow leaves
all species untouched; active mode only fills unreviewed unknown species,
transactionally respecting human review. Unknowns are never removed. The
classifier is an optional pull-only image, not a replacement for Frigate,
BirdNET-Go, the media API or the existing UI; see OPERATIONS.md for cutover.
