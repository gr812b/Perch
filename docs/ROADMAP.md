# Current status / next work

Updated 2026-12-08. The gift and its infrastructure take precedence over experimental algorithms. See [requirements](REQUIREMENTS.md) for acceptance criteria, [architecture](ARCHITECTURE.md) for boundaries, [decisions](DECISIONS.md) for rationale, [experiment log](EXPERIMENTS.md) for evidence and [model evaluation](MODEL_EVALUATION.md) for research.

## Completed prototype
- [x] React/FastAPI template, typed API, on-demand CI and GHCR release; successful release [47989257483](https://github.com/gr812b/Perch/actions/runs/47989257483).
- [x] Bounded FFmpeg capture, CPU benchmark harness, opt-in analysis image and RTSP simulator, evidence outputs.
- [x] Real server test: video capture, YOLOv8n, BioCLIP 2, BirdNET model initialization; audio FAILED (zero captured packets).
- [x] Same-clip YOLOv8n/YOLO11n/YOLO11s comparison; YOLO11s promising, tracking still fragments.
- [x] Initial literature and existing application review; user evaluated YA-WAMF UI, prefers own gift experience.

## 1. Infrastructure (next implementation milestone)
- [ ] Pin supported Frigate, MQTT, YA-WAMF, BirdNET-Go and simulator versions; review advisories and licenses.
- [x] Deploy isolated Frigate/go2rtc and MQTT on server using existing folder conventions; no public route. Config validation and service startup passed; see [lab runbook](FRIGATE_LAB.md).
- [ ] Validate improved replay injector: licensed real clips, explicit manifest/timestamps, audio, empty/multi-bird/occlusion clips, controlled interruption/restart. Start with known cardinal and blue jay.
- [x] Initial source/restream packet counts, indexed recording and historical clip retrieval with decodable A/V passed (25s interval; see EXPERIMENTS.md).
- [ ] Verify audible browser playback, longer coverage, disconnect/recovery, restart persistence, recording independent of detection, retention and resources.
- [ ] Connect YA-WAMF and BirdNET-Go; run end-to-end real inference and verify visual journal and separate acoustic output. Measure combined CPU/RAM/disk and recovery; investigate Intel iGPU decoding/OpenVINO without assuming compatibility.

## 2. Gift readiness
- [ ] Inspect provider API and available data; decide adapter vs other integration based on evidence, not fork by default.
- [ ] Implement Perch observation store/API and recipient-facing mobile-first nature journal; real live/clip playback, photos, search, species/history, favorites, notifications and statistics.
- [ ] Implement authentication, media authorization, backups/restore and private administration; test unauthorized access, failure states and rollback before Caddy exposure.
- [ ] Annotate public replay sequences and evaluate reference recognition and product acceptance criteria. Unknown labels and observation gaps explicit; no claim of field accuracy.
- [ ] Rehearse recipient workflow, commissioning instructions and a soak test; make the gift useful even if research is suspended.

## 3. Commissioning
- [ ] Confirm camera model, winter rating, aim/focus, real Wi-Fi/upload and secure connection with physical hardware; test camera audio and recovery.
- [ ] Confirm privacy/retention consent, measure actual bitrate, select disk if justified and start continuous archive; preserve research samples before expiry.
- [ ] Validate representative real-world performance and report limitations. Recipient should not debug infrastructure.

## 4. Research (parallel only when it cannot jeopardize gift)
- [ ] Establish encounter definition and held-out annotations including random negatives and simultaneous birds.
- [ ] Evaluate detection/association baselines, larger/wildlife-specific models, OpenVINO, tiling and sampling rates; compare against YA-WAMF/Frigate.
- [ ] Test temporal gap recovery, optical flow, smoothing, multi-frame species inference, calibration and adaptive inference under a fixed compute budget.
- [ ] Investigate site-specific active learning and fine-tuning, spatial occupancy and duration bias, then persistent individual recognition with valid ground truth.
- [ ] Promote only validated improvements to production provider, retaining baseline and rollback.

No hosted CI for documentation or ML experiments. No physical camera or production installation verified yet. No new hardware purchase or final detector commitment required now.
