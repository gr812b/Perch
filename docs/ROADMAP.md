# Roadmap: gift edition and future work

Updated 2026-12-14. The Christmas gift is feature-complete in the replay lab, not yet commissioned at the real backyard. Keep the recipient experience stable; experiments must not jeopardize recording or the gift. This is the current prioritization and handoff, not an instruction to implement the entire backlog at once.

See [requirements](REQUIREMENTS.md) for provisional acceptance targets, [architecture](ARCHITECTURE.md) and [decisions](DECISIONS.md) for boundaries, [operations](OPERATIONS.md) for deployment, [experiment log](EXPERIMENTS.md) for measured evidence, and [model evaluation](MODEL_EVALUATION.md) for detailed hypotheses, literature and benchmark protocols.

## Delivered: Christmas gift edition

Validated release: [363406c75c9e1afeb118668d1c3953dc1948b634](https://github.com/gr812b/Perch/actions/runs/49217701761), published after backend/frontend/Compose checks and container smoke checks. User has exercised the lab UI and judged the gift to be in a good spot. Physical camera acceptance remains separate.

- [x] React/FastAPI, generated API contracts, pull-only matched images, manual CI and publication.
- [x] Separate bounded capture and analysis prototype, CPU benchmark harness, replay simulator and evidence outputs. Initial cardinal comparison of YOLOv8n/YOLO11n/YOLO11s and BioCLIP 2; see experiment log for results and limitations.
- [x] Frigate/go2rtc with MQTT, private native-quality continuous recording and retrieval; standalone replay publisher with original demo and CHIRP footage. Short A/V, indexed coverage and simulated interruption recovery checks succeeded.
- [x] YA-WAMF visual reference provider via read-only API adapter; persisted journal with raw evidence, editable labels and original media. Not a validated final recognition model.
- [x] Independent BirdNET-Go V3.0 acoustic provider, sounds journal, audio playback/spectrogram UI and preserved favorite audio. Earlier zero-packet audio issue was investigated; later independent V3.0 stream inference and persisted detections succeeded.
- [x] Recipient-facing home, live view, observations, chronological filtering, statistics, gallery, favorites, selected covers, original media saving and sharing where allowed.
- [x] Fast warm live startup, rolling approximately 60-second browser rewind, return-to-live, player controls and keyboard shortcuts, iPhone Managed Media Source/HLS compatibility, observation filmstrips and cached on-demand lower-resolution copies. Camera-native live quality options configurable when substreams exist. No original footage re-encoding for the live cache.
- [x] Separate Dad (owner), Admin and shared read-only Guest credentials; existing owner records preserved, personal collections isolated, server-side authorization, backup/restore tools. Username sign-in and owner-only Christmas dedication. Admin science views are not implemented yet.
- [x] Gift feature freeze agreed in principle: no further speculative features before commissioning. Fix genuine usability or reliability problems if needed.

## Priority 1: commission and stabilize the real camera

- [ ] Confirm installed hardware, optical zoom/focus, field of view, power, winter rating, Wi-Fi and remote upload at the actual site. Use private encrypted transport; never publish camera, Frigate, MQTT or provider administration endpoints.
- [ ] Verify native 4K recording and audible live/recorded playback, camera-native substreams for lower live quality, timestamps, day/night/low-light behavior, reconnect and power-cycle recovery. Test recipient's actual Android device as well as desktop/iPhone.
- [ ] Create a clean production site/source/database or intentionally migrate only appropriate data. Do not mix lab replay detections with real backyard statistics; preserve lab artifacts separately. Configure correct regional/seasonal context and BirdNET source/import cutoff.
- [ ] Agree privacy, recording consent, access and retention with recipient; check camera framing and incidental speech. Keep credentials private. Verify actual guest authorization and direct media denial.
- [ ] Soak-test the combined services, recording independent of detection, network interruption, restart persistence, disk usage and retention, CPU/RAM/latency under representative 4K conditions and concurrent viewers. Record actual gaps and recovery rather than treating outages as absence.
- [ ] Measure average and peak bitrate before choosing archive capacity. Proposed research retention 60–90 days if consent/storage permit; 8–12 TB is a candidate, not a purchase decision. At 8 Mbps, ~86.4 GB/day or ~7.78 TB/90 days (decimal units, before overhead); preserve selected source samples before expiry. One continuous native archive, not duplicate recording pipelines.
- [ ] Rehearse backup and restore to an isolated fresh volume, monitor storage/health sensibly, pin tested service versions and review upstream security advisories/licensing. Verify the recipient can use the gift without debugging any infrastructure.

## Priority 2: evidence and evaluation framework

- [ ] Establish encounter/visit definitions, observation zones, visibility thresholds, ground-truth annotation protocol, matching rules and held-out splits by day/encounter/site. Include brief arrivals, simultaneous birds, occlusions, snow, darkness, motion, squirrels and randomly sampled empty footage; preserve negative and uncertain labels.
- [ ] Capture reproducible source manifests, checksums, model/weight/config/code versions and raw results. Add independent analysis-run/artifact registry and a read-only archive/replay interface with exact frame-to-wall-clock alignment and gap handling.
- [ ] Build a small comparison harness for full-stream recognition, not just individual positive frames; acquire additional permitted datasets (including BirdBox/ActionRecognition candidates) only after checking provenance/terms. See [detailed evaluation plan](MODEL_EVALUATION.md).
- [ ] Track encounter recall/precision, false alerts per hour, durations/counts, species precision/coverage, tracking/occupancy and cost, not merely model confidence or FPS. Measure CPU-seconds/hour, memory, backlog, latency and optionally energy on the actual six-core host.

## Priority 3: replace YA-WAMF with Perch's own visual engine

**Explicit long-term direction:** keep Frigate/go2rtc as recording and streaming foundation and BirdNET-Go as the independent acoustic provider. Retire YA-WAMF as the production visual provider when Perch has a validated replacement. Do not replace the whole NVR or unnecessarily fork YA-WAMF.

- [ ] Extend the existing separate research engine (bounded capture/analysis, detector/classifier/tracking experiments) to process Frigate recordings or the private restream, then produce versioned detections, tracks, species hypotheses and encounters.
- [ ] Run the new visual provider in shadow mode against YA-WAMF and independently labeled continuous footage. Compare missed visits, duplicates, labels, timing, resource load and stability; include events missed by both.
- [ ] Improve encounter association across fragmented tracks and distinguish provider event IDs, tracks, visits and cross-visit identity. Keep uncertainty and inferred gaps explicit; never double-count events simply because two providers report them.
- [ ] Promote a validated provider explicitly with rollback; preserve old observations, evidence, annotations and account-specific collections. Keep UI/API behavior stable. Retire YA-WAMF service only after acceptance and safe archival of its data/config; do not destructively remove volumes or historical evidence.

## Priority 4: research and the admin laboratory

- [ ] Compare generic and wildlife-specific detectors, YOLO sizes, RF-DETR, MegaDetector, full-frame vs SAHI/ROI/tiled inference, frame rates, OpenVINO and available Intel acceleration.
- [ ] Investigate temporal reconstruction, low-score association, optical flow, Kalman/other motion filters, occlusion recovery, retrospective smoothing, and adaptive inference under equal compute/accuracy constraints.
- [ ] Compare BioCLIP, DINOv2 and multi-frame species recognition with calibrated abstention. Site-specific learning, active annotation, spatial priors and optional fine-tuning.
- [ ] Develop admin-only experimental views: select archived intervals, launch bounded comparisons, browse raw evidence and trajectories, label examples and inspect disagreement, compute/accuracy tradeoffs and occupancy. See [research agenda and lab design](MODEL_EVALUATION.md#post-gift-research-backlog-2026-12-14).
- [ ] Explore individual recognition, behavior, audio-visual association, environmental correlations and rare-event discovery after foundational evaluation. These are hypotheses, not product promises.

## Priority 5: optional recipient improvements

- [ ] Species information pages (identification, facts, calls); verified species content.
- [ ] Opt-in new-species notifications, weekly/monthly summaries, seasonal comparisons and long-term trends, longest visit/most diverse day.
- [ ] True visit grouping, reliable duration and simultaneous bird counts; show observation effort and gaps. Image-space spatial occupancy/time-spent maps where appropriate.
- [ ] Historical archive browsing beyond session-local live rewind; clear retention boundaries and sensible protected-media deletion/retention policy.
- [ ] Future owner-facing settings only as real needs emerge. Account management currently uses independent server-side password hashes; no in-app management screen required for Christmas.

No dates or commitments implied by research ideas. Keep the gift working and promote only evidence-supported changes. No hosted CI for documentation or expensive ML experiments. No physical camera acceptance, representative accuracy, final detector choice or storage purchase is claimed here.
