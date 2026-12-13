# Sounds: BirdNET-Go provider

The acoustic journal is independent of visual captures. BirdNET-Go listens to the camera and produces detections and FLAC clips. Perch periodically imports the provider records, stores raw revisions and owner annotations, and accesses audio and spectrograms through its authenticated API. Favorites copy the original FLAC into the Perch SQLite database (with a spectrogram when available), under the independent PERCH_SOUND_BUDGET_MB budget. Removing a star does not delete preserved evidence. An audio file without a cached spectrogram remains playable after provider loss, but its spectrogram may be unavailable. The journal currently assumes the configured FLAC export format; changing the provider to another format needs a matching adapter update.

## Existing lab setup

Use the existing standalone BirdNET-Go service, connected to perch-frigate_default, with its HTTP port bound to loopback only. Keep the current downloaded V3.0 model and settings. The tracked [sidecar Compose file](../deploy/birdnet-go/docker-compose.yaml) records the arrangement. Set BIRDNET_IMAGE to the exact running image digest, PERCH_UID/GID to the host user, and retain the existing config and data mounts; never reinstall the downloaded model just for an app release. No changes to Frigate, the virtual camera or YA-WAMF are needed. No BirdNET-Go public reverse proxy, external reporting or public sharing of restricted replay media.

In the Perch deployment .env:

    PERCH_BIRDNET_URL=http://birdnet-go:8080
    PERCH_BIRDNET_SOURCE=rtsp://simulator:8554/camera
    PERCH_BIRDNET_IMPORT_FROM=2026-12-13T00:52:44Z
    PERCH_SOUND_BUDGET_MB=512

The cutoff is the first persisted V3.0 detection in the validated December 12 lab run; use a new site, database and cutoff for the real camera. PERCH_REPLAY_PROFILE must be set for restricted research replay so the app hides export controls.

Back up the current Perch database before upgrading. Schema 4 adds independent tables without altering existing visual records. Use the updated production docker-compose.yaml, not the research Compose file. Keep the previous app version and schema-3 backup together for rollback.

## Acceptance

- Open Sounds, refresh, check provider status and verify a new V3.0 item appears.
- Compare recorded timestamps and model provenance with BirdNET-Go. Time fields are provider evidence, not proof of exact synchronization with video.
- Play a clip and seek through the spectrogram, favorite it, correct its label, and test species/date/confidence/favorites filters.
- Stop only BirdNET-Go briefly and verify a favorite still plays; restart it and verify new detections resume.
- Measure CPU and memory after a complete stream loop. Validate actual camera audio, recovery and retention before real deployment.

The lab validated V3.0 continuous inference and persisted detections; actual provider media playback and reconnection still require the field test. The sync uses bounded paginated date queries with a one-hour overlap plus a day for timezone boundaries; extreme catch-up (>20,000 records in one scan) reports an error. No audio-visual association, no claim that confidence is calibrated probability, and no retraining.
