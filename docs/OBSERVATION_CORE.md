# Perch observation core: implementation and server acceptance

The owner-facing integration is deployed in the private lab; real camera field validation remains. It consumes the actual YA-WAMF 2.26.4 / Frigate 0.18.4 contracts observed in the private lab. No media or API keys are in Git.

## Decisions

- Frigate/go2rtc own recording, stream fanout and rolling retention. Perch never reads or writes their databases. Original recording time-range clips and full recording frames are retrieved through fixed, authenticated Perch routes; no arbitrary upstream proxy. A full frame is a JPEG extracted from the original archive at the requested observation time, not the exact classifier crop or a guarantee of the precise source frame. The original stream remains in Frigate.
- YA-WAMF is a read-only provisional provider. The adapter consumes its paginated /api/events with a server-side API key, resolves linked Frigate track start/end and preserves the original provider and event JSON in content-hashed revisions. A generic Capture record is the store boundary. Provider corrections never overwrite Perch owner labels, notes, favorites, custom titles or chosen photographs. Acoustic sources are deliberately excluded from the visual import.
- One SQLite database on a persistent Docker volume, schema version 4 (automatic additive migrations from v1–v3), WAL, foreign keys and an explicit backup/restore command. This is a single-camera, single-operator installation; a separate database service, task broker and model service are unnecessary for this slice. The API process owns a bounded polling worker; one Uvicorn process is required. Use a future migration when schema changes, not an automatic destructive reset.
- Provider/site/source IDs deduplicate retries. Polling uses bounded closed time windows, pagination, durable watermark and overlap; failed runs do not advance the watermark. Backfill a missed range in <=1-hour chunks via authenticated POST /api/sync. Very late or changed old provider records outside overlap need explicit backfill. A provider DB reset requires a new site namespace. Current sync status is visible, not interpreted as proof that all detections were imported.
- Observations are captures, not visits or individuals. Track boundaries come from Frigate, not a fixed gap heuristic or assumed presence. Counts are labeled captures; no mixing results from multiple providers as independent birds. Unknown species stays unknown; provider scores are not calibrated probabilities. Explicit owner corrections are append-only annotation history with a current materialized selection.
- Separate real sites and replay data, ideally separate project/volume and recorder/provider databases at commissioning. PERCH_IMPORT_FROM is an optional UTC cutoff and PERCH_REPLAY_PROFILE is a declared provenance label, not measured frame alignment. If the virtual profile changes, stop Perch ingestion or change to a fresh site and cutoff before restarting; do not label mixed footage as a single dataset. Repeated loops are not independent observations. CHIRP license requires sole-user private access; do not expose its data to the gift recipient.
- Media preservation is explicit: retain selected full frames and completed event clips inside the state DB, with SHA-256 metadata and separate configurable byte budgets (512 MiB frames, 1024 MiB clips by default; individual frames <=16 MiB and clips <=64 MiB). Multiple hearted Gallery photographs are stored independently of observation favorites, chosen cover photos and original frames. Gallery exports are authenticated and use actual media files, not public links; multi-photo ZIP exports are limited to 20 images and 64 MiB. Native sharing is disabled for declared replay profiles; CHIRP copies must remain private even when downloaded. User-selected cover photographs are stored separately from original frames, with a clip-relative offset, content digest and small thumbnail; they share the frame byte budget with gallery photographs. Their pixels come from the owner's browser decoding the clip and are not independent detector evidence. Optional automatic frame preservation is off by default; enable only after measuring extraction load. Favorites do not implicitly guarantee media retention. Protected media is served independently of Frigate rolling retention; protected clips support byte ranges without reading the entire BLOB per playback. Budget counts logical payload bytes, not SQLite/WAL/backup overhead. Do not leave insufficient disk space. There is no automatic deletion of protected evidence.
- Recipient API is fail closed if owner password hash absent. One owner password (scrypt) and revocable, hashed, 12-hour sessions, strict same-site HttpOnly cookies, non-simple mutation header, global login attempt bound, no CORS. Secure cookies by default. Only API attaches to private recorder network; web remains the only Caddy-facing service. Live WebSocket requires same-origin authenticated session, uses a fixed camera name and fixed MSE request, never relays browser commands, limits concurrent connections/queues and rechecks the session. No public Frigate/go2rtc ports. Do not publish until the actual denial/playback tests pass.
- React consumes generated OpenAPI contracts. Home has immediate camera playback, range-based summaries and photo previews; Observations is a chronological, paginated, date-grouped list; Statistics includes a clickable species timeline and local-day/hour activity counts. Historical recording coverage is not yet persisted. All observation entry points share a video-first dialog with a snapshot poster, native playback controls, direct frame saving and an explicit cover-photo editor. Unsaved recordings use authenticated, event-scoped HLS playlists and segments from Frigate; preserved MP4s use actual HTTP byte ranges. No entire-clip browser download is needed for playback. Gallery offers a full-viewport viewer with previous/next navigation, keyboard and swipe. HLS and MP4 photo offsets have separate source keys. Small completed-event snapshots are cached in memory for at most 120 seconds. The detection box belongs only to the recorder's own annotated snapshot, not an arbitrary selected clip frame. Browser playback and frame selection require lab acceptance.

## First validation on a checkout (no hosted minutes)

From the branch root, install backend dev dependencies and frontend lockfile:

~~~sh
python -m pip install -e './backend[dev]'
ruff check backend
pytest backend/tests
python backend/scripts/export_openapi.py /tmp/perch-openapi.json
(cd frontend && npm ci --no-audit --no-fund && npm run check)
docker compose --env-file .env.example -f docker-compose.yaml config --quiet
docker compose -f compose.dev.yaml config --quiet
~~~

Tests exercise HTTP authorization, CSRF, logout, observation reimport/corrections, raw revisions, pagination, ordering, coverage union, protected frame/clip, scoped HLS and range delivery, backup/restore. The optional real-browser acceptance test (after building the frontend, with Playwright, Chrome and FFmpeg installed) is `python frontend/tests/browser_media.py`; it uses generated HLS footage, a local recorder fixture and the real API to verify a seek beyond the initial buffer, saved pixels, cover editing and gallery navigation. They use synthetic fixtures, not restricted footage. Once green, merge and run the existing explicit publication workflow once; no automatic CI or publication on ordinary pushes. Docker daemon/remote lab are unavailable to the implementation environment, so these checks and actual provider integration remain required.

## Configure the private lab after a successful release

Do not use a moving tag to mix the API and web images. Copy the root docker-compose.yaml and .env.example to ~/docker/compose/perch (preserve existing .env and analysis data). Set IMAGE_TAG to the successful matching SHA release. Ensure external networks web and perch-frigate_default exist; API is attached to the latter, which also contains Frigate and YA-WAMF. Verify service DNS names if customized.

Set in .env, using your actual API key privately:

~~~dotenv
PERCH_SITE=lab-chirp
PERCH_REPLAY_PROFILE=chirp-native
# Use an actual known post-switch UTC boundary, not an invented earlier timestamp.
PERCH_IMPORT_FROM=2026-12-10T06:41:11Z
PERCH_CAMERA=backyard
PERCH_RECORDER_NETWORK=perch-frigate_default
PERCH_FRIGATE_URL=http://frigate:5000
PERCH_GO2RTC_URL=http://frigate:1984
PERCH_YAWAMF_URL=http://yawamf:8080
PERCH_YAWAMF_API_KEY=
PERCH_OWNER_PASSWORD_HASH=
PERCH_COOKIE_SECURE=true
PERCH_PRESERVE_FRAMES=false
~~~

The cutoff above corresponds to the known successful CHIRP verification interval, not the exact switch or source timestamp. Change it if the active profile has changed. Do not reuse a production site label or archive. Get the owner-scope API key through YA-WAMF's supported settings; never paste the key in chat or commit it. Generate the hash interactively using the new image:

~~~sh
chmod 600 .env
docker compose config --quiet
docker compose pull api web
docker compose run --rm --no-deps api python -m app.features.observation_admin hash-password
~~~

Copy only the printed scrypt hash into PERCH_OWNER_PASSWORD_HASH locally. For a private HTTP SSH-tunnel test ONLY, set PERCH_COOKIE_SECURE=false before starting. Restore true before HTTPS/Caddy use. No public Caddy route is required for the lab.

~~~sh
docker compose up -d api web
docker compose ps
docker compose logs --tail=50 api
docker compose exec web wget -qO- http://127.0.0.1/api/health
docker compose exec web wget -S -O /dev/null http://127.0.0.1/api/journal
~~~

The health call should succeed, anonymous journal must return 401. For local browser access, identify the web container IP on the Perch project's private default network using docker inspect (not the shared Caddy IP), then SSH tunnel local port 8080 to that IP:80. The tunnel is encrypted; do not bind it to all interfaces. For eventual deployment use HTTPS Caddy to perch-web:80 with secure cookies. No direct proxy to api, Frigate, YA-WAMF or go2rtc.

Acceptance checklist:
1. Sign in as owner; invalid login, unsigned private journal/frame/clip/coverage and missing mutation header denied. Browser incognito must not access any evidence. Verify logout and session revocation (including live connection).
2. Provider sync state reports successful window; compare several actual event IDs, timestamps, labels and scores to YA-WAMF. Check that ongoing track end becomes available and repeated import does not duplicate or undo corrections.
3. Open a capture and confirm full-resolution original recording frame and actual event clip with audio; seek within video. Expired/missing media is visibly unavailable. Preserve a frame and completed clip; verify after app restart, then after the rolling recorder expires them.
4. Open Home, verify visible movement and sound in the actual recipient browser, test loss/recovery by interrupting only the virtual publisher. Verify the startup poster and disconnected state; do not treat a healthy HTTP response as live playback.
5. Compare coverage with Frigate's verifier. Coverage reports archive availability for the requested interval, not historical uptime after expiry. Check resource usage and disk. Enable automatic frame preservation only if reasonable.
6. Back up and restore to a fresh project/volume; verify corrections, favorites, media and original evidence. The backup contains private data and must be stored securely.

## Backup / recovery

Use the SQLite online backup API, not copying a live WAL database file:

~~~sh
mkdir -p ~/docker/backups/perch
umask 077
docker compose exec -T api python -m app.features.observation_admin backup \
  > ~/docker/backups/perch/journal-$(date -u +%Y%m%dT%H%M%SZ).sqlite3
~~~

Check command succeeded and file nonempty. Backup includes protected media and evidence, not Frigate's rolling archive, provider DB or .env. Keep separately secured backups of those if required. Restore only to a fresh project/volume, not the live volume:

~~~sh
docker compose -p perch-restore run --rm --no-deps -T api \
  python -m app.features.observation_admin restore < /path/to/backup.sqlite3
~~~

This verifies integrity/schema, refuses overwrite and revokes old login sessions. Do not start a restored API alongside live ingestion using the same site unless intentionally testing against isolated upstreams; never expose the restored lab publicly. Preserve old volumes, no down -v. A schema rollback requires a compatible DB snapshot; simply changing the image tag is insufficient if a later migration has occurred.

## Remaining product/research scope

True encounter association across fragmented tracks, observation-effort history beyond rolling retention, audio-visual association, species information and notifications, protected-media deletion/retention policy, exact replay frame-to-wall-clock alignment, research run/model artifact registry and independent model pipeline are not finished. The core captures and raw evidence make these extensions possible without replacing the store. Owner/admin/guest roles and account-specific collections are implemented in the gift edition; see [operations](OPERATIONS.md). Real camera commissioning, network/weather, long soak, recipient-device playback, authorization review and backup rehearsal are still field acceptance gates. See the updated [roadmap](ROADMAP.md) for deferred work and [research backlog](MODEL_EVALUATION.md#post-gift-research-backlog-2026-12-14) for experimental directions.
