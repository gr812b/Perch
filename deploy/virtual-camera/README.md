# Perch virtual camera

A standalone test component: MediaMTX serves RTSP, FFmpeg publishes a selected cached recording at real-time speed indefinitely. No custom image build, no model inference, no Caddy/public ports. Frigate and YA-WAMF are ordinary camera consumers. This is a replay emulator, not a full ONVIF/PTZ or sensor emulator.

## Install and migrate the running lab

First confirm the existing network and data locations (commands assume the standard Perch layout):
```sh
docker network inspect perch-frigate_default --format '{{.Name}}'
mkdir -p ~/docker/compose/virtual-camera
cd ~/docker/compose/virtual-camera
# Copy docker-compose.yaml, camera.py, camera.sh, fetch_chirp.py and .env.example from deploy/virtual-camera in the repository.
test -e .env || cp .env.example .env
# Edit PERCH_UID and PERCH_GID to match id -u / id -g, and paths if customized.
docker compose config --quiet
docker compose pull
docker compose run --rm prepare list
docker compose run --rm prepare verify current
```
The existing current fixture is reused, not copied. For a fresh setup without current, prepare a local or dataset profile first, set CAMERA_PROFILE in .env and verify that profile instead.

The original embedded Frigate publisher/simulator have been retired. On an existing installation, if they still exist, run the following before replacing the old Frigate Compose file:

```sh
(cd ../frigate && docker compose --profile replay stop publisher simulator && docker compose --profile replay rm -f publisher simulator)
```

Then copy the updated Frigate docker-compose.yaml and lab.py from deploy/frigate without changing .env or persistent config. Frigate and MQTT stay running; do not use down or remove volumes.

```sh
docker compose up -d
docker compose logs --tail=50 publisher simulator
(cd ../frigate && docker compose --profile tools run --rm --no-deps tools verify)
```

The RTSP URL remains rtsp://simulator:8554/camera for existing Frigate consumers and its verifier. New consumers can use rtsp://virtual-camera:8554/camera on the private network. The Frigate network must exist before starting this stack. Keep all old archives.

## Sources and profiles

Download the desired subset from the official repositories, check the source's reuse terms, extract the chosen media and annotations under ~/docker/data/perch/datasets/<dataset>/ using the publisher's UID/GID. No dataset downloads occur automatically, on startup or in CI. Video and original annotations remain outside Git; preparation works offline.
 
| Dataset | Acquisition | Notes |
|---|---|---|
| current | Existing lab fixture | Two short clips and synthetic gaps; smoke tests only |
| Cornell | https://doi.org/10.7298/f18v-s618 and https://doi.org/10.7298/fxqt-zw38 | CC BY 4.0 video; select Battling Birds archive. Short clips, explicit order; do not assume adjacent filenames are contiguous. Keep the biological data and README. |
| CHIRP | https://doi.org/10.17617/3.GVO4LG and https://github.com/alexhang212/CHIRP_Dataset | Select actual application benchmark videos and corresponding ground truth; don't confuse inference outputs or re-ID snippets with ground truth. Archive layout and restricted single-user license checked against upstream documentation; selective fetching supported below. |
| Kagu | https://doi.org/10.5061/dryad.kh18932bb | 20.24 GB zip, continuous nest monitoring; select a continuous interval containing relevant events, preserve temporal and spatial annotations. Confirm source terms. |
| local | Any authorized local video | Prefer unedited camera recordings, with audio if available. |

Import a profile once, using the actual extracted filenames (examples only, not upstream filenames):
```sh
docker compose run --rm prepare import cornell --dataset cornell \
  --video datasets/cornell/clip01.mp4 datasets/cornell/clip02.mp4 \
  --annotation datasets/cornell/labels.csv --license 'CC BY 4.0' \
  --notes 'Ordered clips; continuity unverified' --allow-silence
docker compose run --rm prepare import chirp --dataset chirp \
  --video datasets/chirp/session.mp4 --annotation datasets/chirp/labels.csv \
  --license 'REPLACE with verified source terms' --allow-silence
docker compose run --rm prepare import kagu --dataset kagu \
  --video datasets/kagu/session.mp4 --annotation datasets/kagu/labels.csv \
  --license 'REPLACE with verified source terms' --start 0 --duration 3600 --allow-silence
```
Replace all example paths and placeholder reuse terms before running. For any single recording use --start/--duration (seconds) to select an interval. Multiple input files play in explicit command order, without invented intermediate footage. Use --width 1920 --height 1080 or 3840/2160 when needed; defaults match the current 720p/25fps lab. For compatible single full MP4 recordings matching requested dimensions/frame rate, preparation copies the original file byte-for-byte and checks its SHA-256; otherwise it transcodes to H264/AAC with visible progress (including explicit synthetic silence if allowed). Streaming uses cheap packet copy. Large sources require enough temporary and final disk space. No audio means acoustic benchmarks are invalid; source audio may be padded to align with video. Verify source audio separately for acoustic tests.

```sh
sh camera.sh list
sh camera.sh switch kagu
sh camera.sh status
```
Switching restarts playback from the beginning and produces a short outage, like a reconnecting camera. Old profiles remain intact. Use a separate Frigate test camera/database or record the switch time and exclude transition intervals from comparisons. Real installation must not share the synthetic journal/archive.

## Provenance and research boundaries

Each prepared profile lives in data/perch/replay/<name> with immutable loop.mp4 and manifest.json. Manifest records input hashes, original dimensions/frame rate/time base, source intervals, replay intervals, dataset DOI, license, audio status, annotation paths/hashes and final checksum. Source annotations are preserved, NOT automatically converted to normalized ground truth. Frame indices/boxes may require timestamp and scale/pad mapping; clip joins and loop boundaries are synthetic. Repeated cycles are not independent observations. Exact wall-clock alignment, automatic dataset-specific annotation ingestion, uninterrupted source sequence reconstruction for Cornell, and benchmark scoring are future work. Do not score visits from a concatenated set as if all gaps were observed. Profile selection affects the stream only, not old YA-WAMF records.

## Acceptance check

Run list and verify; confirm publisher logs show selected profile, Frigate live view changes, existing lab verifier retrieves actual decodable historical audio/video, and new YA-WAMF records are produced. Switch back to current and verify recovery. Record resource usage; no hosted CI or new images required. Actual container execution and dataset imports must be verified on the server.

## Selective CHIRP acquisition

Read https://edmond.mpg.de/api/access/datafile/345213 first. CHIRP is single-user, noncommercial research/education/art only; no third-party distribution or access without permission. Ensure the entire downstream lab (including YA-WAMF, clips, recordings, screenshots and any Caddy route) is private to the licensee before switching. Do not use CHIRP footage in a recipient-facing gift demonstration. Keep restricted media out of Git and shared backups.

Run from the virtual-camera Compose directory with Python 3 on the host:

```sh
sh camera.sh fetch chirp --list --accept-license
sh camera.sh fetch chirp --accept-license
sh camera.sh switch chirp
```
The fetcher reads ZIP metadata using HTTP ranges, selects the smallest compressed session with both matching ground truth files by default, downloads only that session and its annotations, and prepares a complete 1080p/25fps replay. For a different session, use --session EXACT_NAME --profile chirp-other. It stores the license, original raw source, CRC metadata and annotations locally. Explicit synthetic silence is recorded if needed. The source annotations are not remapped or scored yet. No full-archive fallback. Server archive discovery and selective download verified for all 12 listed sessions and one downloaded session respectively. Cornell and Kagu still use manual imports.

## Lab validation (2026-12-10)

On the existing Linux server: original demo profile verified, standalone camera migration passed direct RTSP/restream/recording checks with 25 seconds indexed and zero gaps. CHIRP discovery found 12 matching sessions; selective download of 20211018_WS3GWi (895.3 MiB compressed video plus labels and metadata) succeeded. Source is H264/AAC, 1920x1080 at 25fps, 1827.36 seconds, 45684 video frames. Native profile import and switch to chirp-native reported successful by operator. Subsequent Frigate verifier passed direct source and restream at 1080p with audio, 25/25 seconds indexed with no gaps, and 34.16 seconds of decodable historical A/V. YA-WAMF displayed a new CHIRP bird observation with uncertain species match. These are transport/integration results, not classifier accuracy, exact annotation alignment, sustained uptime, or field validation. Full interruption/recovery soak, automated ground-truth conversion and Cornell/Kagu fetch remain outstanding. No restricted source imagery or annotations are committed.
