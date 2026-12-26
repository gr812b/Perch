# Operations

**Current scope:** private Frigate/YA-WAMF/virtual-camera lab validated. Perch observation core is implemented for integration validation; do not publish through Caddy until actual authentication and media authorization tests pass. Use [the stateful setup and backup runbook](OBSERVATION_CORE.md) for the new application. The analysis image remains experimental.

## Release

Once the manual workflows are on the default branch, dispatch Build and publish matching containers on main in GitHub Actions. It validates the full stack, smoke-tests the web/API pair and analysis image, and publishes SHA-addressed images and latest if the selected commit is still current main. An ordinary merge alone does not publish; an explicit change to .github/release-request on main is the sole push-based release trigger. Prefer the SHA tag of a successful release.

## Server baseline

Place `docker-compose.yaml` and a filled `.env` together in `~/docker/compose/PROJECT/`. With `WEB_NETWORK=web`, Caddy and the app's `web` service must be on the same external Docker network. For app slug `demo`, point Caddy's reverse proxy to `demo-web:80`; do not point Caddy to the API container.

- `docker compose -f docker-compose.yaml config --quiet`: validate interpolation and YAML.
- `docker compose -f docker-compose.yaml pull`: fetch both images.
- `docker compose -f docker-compose.yaml up -d`: recreate when required.
- `docker compose -f docker-compose.yaml ps` and `logs --tail=100`: check health and startup.
- `docker compose exec web wget -qO- http://127.0.0.1/api/health`: health check through Nginx without exposing a host port.

Use `.env` alongside Compose, never committed. For private GHCR packages, first sign in with a registry credential outside `.env`.

## Roll forward and back

Prefer `IMAGE_TAG=sha-<40-hex-main-commit-sha>` over `latest`, changing only one `.env` value to update both app images together. Use the preceding known-good SHA tag to roll back after a bad release. This recipe does **not** roll back DB schema or persistent data; back up and restore the corresponding schema snapshot if necessary.

## Backups and data policy

The API now owns a versioned SQLite database in the perch_state named volume, including bounded protected media. See OBSERVATION_CORE.md for online backup and non-destructive restore. Analysis separately bind-mounts PERCH_DATA_DIR (default ../../data/perch relative to docker/compose/perch) with model caches and recordings. Create this directory as your host user before running the test; Compose will not silently create a root-owned directory. Back up recordings and provenance separately; never publish them. If a project adds DB/uploads/credentials, explicitly document volume paths, backup commands, and an actual restore test before production. Never use `docker compose down -v` as an ordinary restart.

## Common issues

- `pull access denied`: authenticate to GHCR with read:packages access if images are private; check package visibility.
- `network web declared as external, but could not be found`: create or use your pre-existing Caddy Docker network.
- `502` from Caddy: check `APP_SLUG-web:80` alias, attached network, and `docker compose ps`.

## Planned recording and deployment practices (not deployed)

See ARCHITECTURE.md for service ownership. Keep replay and experiment workloads isolated from production. Store continuous compressed source once with Frigate; record independent of inference. Pin third-party image versions/digests after verifying compatibility and upstream security status. No unauthenticated endpoints routed to Caddy; isolate MQTT, RTSP, go2rtc and admin/API ports, configure credentials and use least-privilege mounts. Test unauthorized access, media proxy authorization, reconnects, timestamp gaps, disk-full handling, backups/restore and service restarts. Validate actual audio packet counts and duration, not only stream metadata. Check Intel iGPU availability and drivers before enabling acceleration.

Initial rolling archive target 60–90 days, subject to owner consent and measured bitrate. Decimal GB/day = Mbps * hours/day * 0.45 (10.8 * Mbps at 24h). At 8 Mbps, 86.4 GB/day, 2.592 TB/30 days, about 74 days on an 8 TB disk or 111 days on 12 TB with 20% reserve. Remote upstream demand roughly average stream bitrate plus protocol overhead, peaks matter; measure actual site upload and outages. 8–12 TB candidate, no purchase approved; reserve free space, monitor drive health and confirm dedicated mount exists before recording. Do not silently fill root disk. Protect favorites and selected benchmark clips before expiry, back up annotations/DB/config separately, and test restore. Retain metadata beyond raw footage only per agreed policy. Do not send private footage to rented compute without owner's consent and appropriate privacy controls.


## Live camera startup

The API keeps one private, receive-only go2rtc MSE consumer warm per configured quality stream. It retains the initialization movie and fragments starting at the newest video keyframe, bounded to 16 MiB, 15 seconds and 2048 fragments; up to four authenticated viewers share it, each with an 8 MiB live queue. Slow consumers reconnect rather than blocking the camera. Upstream disconnects invalidate the cache and viewers reconnect. No extra recordings, services, or continuous re-encoding are introduced. The separate HLS fallback remains on demand.

For startup diagnosis, inspect API logs for "Warm MSE", "subscriber warm start" and "initial burst sent", and the browser console for "Perch camera preview" and "Perch live MSE" timings (websocket open, codec negotiation, first media bytes, first buffered video, playing). A fresh API or camera reconnection must still wait for the next keyframe before the cache is warm. Large GOPs can exceed the cache budget, and the first picture can be older than the live edge; the player catches up. Prefer a camera GOP near one second where supported, but never re-encode source media just to satisfy this test.

Acceptance: with the existing unmodified replay, open the camera repeatedly after warming, verify the snapshot and moving video latency, open two viewers, disconnect and reconnect the source, and check that the recovered video is current. Compare API CPU/RAM with the previous deployment. Synthetic compressed-media websocket tests do not establish actual browser startup or real-camera latency.


## Playback performance and quality

Original footage remains untouched. Opening an observation suspends the browser's live subscription; the server's warm stream remains ready for returning to Home. The filmstrip requests eight small JPEGs and cadence metadata from the API instead of decoding a second full video on the client. Completed observations generate derivatives on first request, with a persistent, disposable 64 MiB filmstrip cache and 256 MiB reduced-quality video cache under the existing state volume. One bounded FFmpeg job runs at a time; clips over two minutes are not eligible for derivative generation. HD and SD playback copies are limited to 720p/480p and 1.8/0.7 Mbps video respectively. First preparation can take longer than playing the original; subsequent requests reuse the copy. Switch back to Original for full-resolution frame capture. Original video download remains independent of playback quality. Finalized observations request five seconds before detection and three seconds after it from retained recordings; the recorder may align the start to an earlier keyframe. Filmstrips, quality copies, and newly kept clips use the same context HLS source. Tracking offsets are mapped from Frigate's VOD segment list (including keyframe offsets and collapsed recording gaps), and measured snapshot boxes may supplement sparse timeline data. Existing kept MP4s and saved photographs remain untouched; old event-relative photo offsets are not silently applied to a longer context clip. Gallery lightboxes display the stored full-resolution image; new covers captured from Original playback retain native resolution.

For live quality selection, optionally set PERCH_LIVE_HD_STREAM and/or PERCH_LIVE_SD_STREAM to **existing private go2rtc stream names** in .env, and use the updated compose file. These should be camera-native substreams configured for the intended resolutions. No live transcode is started by Perch. With only the original stream configured, only Original is offered. The native camera bitrate and actual Wi-Fi/uplink throughput need field validation after installation.

Acceptance: compare cold/warm filmstrip load times and transferred bytes, verify one browser video element during an observation, measure dropped frames and stalls on live playback, and verify quality switching and original-frame saving. 

The live player exposes a rolling rewind bar using actual available browser media (approximately 60 seconds of MSE history after warming; native HLS and browser eviction can provide less). Rewind and pause disable automatic edge chasing until Return to live is selected. This is session-local, not arbitrary archive seeking: a reload, reconnection, or quality change can reset the available window. Verify click/Space playback, typing in notes without triggering playback, and return-to-live on actual browsers.


## Accounts and private collections

The existing owner password and cookie remain valid. Dad is the owner; admin and shared guest are optional separate password hashes (PERCH_ADMIN_PASSWORD_HASH and PERCH_GUEST_PASSWORD_HASH). Use the same offline hash-password command for each; never put plaintext credentials into the Compose file or Git. Changing/removing one hash invalidates that account's sessions without invalidating the other accounts. Guests are read-only, cannot access private gallery images, notes, titles, chosen covers, favorites, raw evidence or arbitrary archive intervals, and cannot mutate observations or sounds. Guest sign-in is controlled by the guest password hash, independently of the replay profile. Replay export protections remain in place. Camera viewing, linked observation media, sounds and aggregated statistics are shared; scientific species corrections and original recording preservation are shared. Both writable accounts have separate favorites, notes, titles, covers, photo galleries and sound favorites. Private collections and original media share the existing storage budgets.

Schema v5 preserves existing owner fields and gallery IDs/media, adding separate account-owned collections. Take a verified SQLite backup before first deployment; a v4 binary cannot open the migrated database. Restore only into a fresh volume if rollback requires restoring the pre-migration database. In production, add the two new optional environment entries to the Compose service and .env, then recreate API/web with matching validated images. No new services or volumes. Administration of account passwords is through the server configuration; the Diagnostics tab is restricted to admin. Sign in with usernames dad (or owner), admin, and guest. Use a unique guest password; ensure you have permission to share the footage, including any replay dataset, with the intended viewers.

### Installed-camera review and diagnostics

The journal now keeps qualifying Frigate bird events even when YA-WAMF
abstains. Its separate Frigate cursor initially catches up within the
configured import cutoff and lookback; the existing journal IDs, annotations
and provider revisions survive enrichment. Human review never trains a model
automatically. Reviewed labels can be exported one observation at a time
with an archived clean detector snapshot, immutable source revisions and
annotation history (including an encounter ID and UTC day for grouping train/test
splits). If snapshot retention or the shared frame budget prevents preservation,
the label is still saved, but export explicitly fails. A non-bird review remains
in the owner's journal for reconsideration and does not count as a sighting.
Back up the journal before upgrading to schema 6; an older image cannot open
the upgraded database.

Guest live playback is video-only on both MSE and HLS. The relay negotiates
a separate video-only muxer and validates the media tracks; guest HLS cannot
read sessions issued to other roles. Sounds and recorded observations are
unchanged. Admin-only detection debug uses the recorder's annotated current
frame and effective detection statistics rather than modifying the live 4K feed.
Diagnostics reports capture/processing FPS, inference latency, recording gaps,
import status and recent bird events; unavailable metrics are not zero.
Observation detection boxes use timestamped Frigate timeline/path evidence,
with estimated boxes distinguished from measurements and unavailable intervals
left unmarked. Existing observations may lack this evidence; the player remains
usable with or without the overlay.

Optional optical controls are server-side and use the camera's native Reolink
CGI over the existing private route. Set `PERCH_CAMERA_CONTROL_URL`,
`PERCH_CAMERA_CONTROL_USERNAME`, and `PERCH_CAMERA_CONTROL_PASSWORD` in the
protected production .env and recreate the API using the matching Compose
configuration. Enable the camera's HTTPS API if needed. Certificate
verification defaults to true; if the camera only offers a self-signed
certificate, explicitly opt out using `PERCH_CAMERA_CONTROL_VERIFY_TLS=false`
only on the trusted private route. Never expose the camera's CGI publicly.
Controls report unavailable rather than guessing undocumented lens ranges.
Test readback and small zoom/focus adjustments on the actual firmware before
relying on them. Changes affect everyone and the recorded field of view.
