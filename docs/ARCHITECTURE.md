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

## Media and observation boundaries

Current: host CLI (app.features.ingest) -> FFmpeg stream copy -> FFprobe -> local recording directory and capture manifest. Each capture has a unique ID and UTC process start/end, not asserted sensor timestamps. The CLI is not yet an always-on service or included in the app image.

Planned: source adapter (private RTSP or completed uploads) -> bounded recorder -> visual and acoustic inference -> observations/tracks -> reviewed encounters -> optional persistent identities. Keep raw observations and versioned inferences distinct; associate audio and video by time without asserting a common source. Separate visual-zone visit counts from acoustic presence. Store sensor uptime and gaps as first-class data. PostgreSQL and filesystem media are candidate persistence choices; add migrations and tested backup/restore when implementing the observation store. Do not expose raw streams or storage directly to browsers.
