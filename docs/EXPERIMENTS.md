# Experiment log

## 2026-12-08: first real simulated-camera inference

Evidence: operator terminal output and reviewed capture bundle from the test host; raw footage, full JSON and model files remain off Git. Capture ID 95527937dccf4071afff052762bc014b. Release sha-eca59a3b1aaa28e246b3953bd25b85bd07306181; [successful build](https://github.com/gr812b/Perch/actions/runs/47989257483). Host i5-8600K, CPU analysis container limited to 2 cores / 5 GiB, sampling 2 FPS, input size 640, confidence 0.25, full frame, IoU association threshold 0.2, max gap 2. Ultralytics 8.4.230, Torch 2.7.1+cpu. Image pull reported 1.715 GB; model weights fetched separately. Demo clips downloaded with attribution and SHA-256. See scripts/fetch_demo_media.py for sources.

- One visible Northern Cardinal in all 28 sampled frames (visual review). 23 frames with detections, three frames with duplicate boxes, four clip-local tracks.
- First visual pass 6.182 s (4.53 sampled frames/s), excluding model initialization, species and audio; not sustained 4K throughput. BioCLIP 2 ranked Northern Cardinal first for all four crops against six supplied species. Cosine scores ~0.676–0.721; not calibrated probabilities and no accepted label. This is one animal, not four independent species trials.
- Tracking: at 5.0–5.5 s, about 78 px horizontal movement reduced IoU to 0.127 below threshold. Additional tracks from nested part-box detections. Offline coordinate replay in prior investigation reportedly reduced 4 tracks to 2 with containment suppression and to 1 with center-displacement matching (23 associated detections). Not committed; requires multi-bird testing to rule out merging distinct animals.
- Audio failure: extracted WAV 78 bytes, BirdNET initialized but reported zero duration and zero detections. Source cardinal.webm ffprobe counted 562 VP8 video and 1,022 Vorbis audio packets; captured recording.mkv contained 349 H.264 video packets and zero AAC packets despite declared stream. Video starts at 1.043 s. Audio lost somewhere in simulation/transcode/transport/capture, not established exactly where. Do not interpret absent audio as silence or a negative acoustic observation. Validate actual packets/duration and coverage in new recorder. Standalone diagnostic container hit permission denied; use configured Compose UID/GID rather than weakening access permissions.

## 2026-12-08: controlled same-clip model comparison

Operator reran bounded file analysis from the captured MKV with same sampling settings and no acoustic/species inference. Summary from observations.json and frames.jsonl:

| Model | Frames with any detection | Frames with multiple boxes | Mean raw score | Tracks | Visual wall seconds | Sampled FPS |
|---|---:|---:|---:|---:|---:|---:|
| YOLOv8n | 23/28 | 3 | .395 | 4 | 4.09 | 6.85 |
| YOLO11n | 28/28 | 1 | .509 | 3 | 4.03 | 6.95 |
| YOLO11s | 28/28 | 0 | .852 | 3 | 5.54 | 5.05 |

Local run IDs under comparison/{model}/: yolov8n 66366e0c15414adcab15016b87a4d27a; yolo11n 5bd827d3c6bf4efa8713457102e4e47a; yolo11s ee32db595e4b47adb42f05b35696a247. Use original JSON for further analysis. Do not compare raw confidence as a calibrated cross-model accuracy measure. Frame coverage is not verified box-level precision/recall; newer model outputs have not been manually matched to ground truth boxes. YOLO11s is encouraging (no duplicate frames, 100% frame coverage, >2x nominal sample rate), but three tracks despite full coverage exposes association as a separate failure mode. One easy clip is insufficient to select a production model. No peak memory, sustained mixed-service throughput, 4K or GPU tests yet.

## Evidence standard for subsequent runs

Record source manifest and hash, annotated split, environment/image/weight hashes, thresholds, actual time base and coverage, repeated wall/CPU/RAM/energy measurements where feasible, errors and raw outputs. Report sample counts and uncertainty; hold out by encounter/day/site. Preserve failures and negatives. A changed setting is a new run, not an overwritten result. See MODEL_EVALUATION.md.

## 2026-12-08: replay preparation media check

New standalone Frigate lab authored (see FRIGATE_LAB.md). Local environment had FFmpeg 7.1.5 but no Docker and could not reach GitHub raw files. Exercised the equivalent media commands on the earlier cardinal capture (video-only) with an explicitly synthetic 1 kHz tone added, not original birdsong. Initial one-pass normalization using apad/shortest produced video duration 13.920s and audio 17.557s, exposing a boundary bug. Changed to normalize video first, then trim/pad audio to its measured duration; decoded both streams successfully (348 H264 packets, 654 AAC packets, both 13.920s). Concatenated two normalized copies with 8s gray/silent gaps: 43.840s video, 43.861s audio, 1,096 video packets, 2,060 audio packets, decoded both successfully. Original licensed source replay, actual MediaMTX publication, Frigate schema/container, indexed historical clips, MQTT, browser playback and recovery remain untested until server run. This is a media-command check, not end-to-end verification.

## 2026-12-09: Frigate lab server checkpoint

All four pinned images pulled; Compose and Frigate config validation passed; all services started and Frigate connected to authenticated MQTT. Replay prepared with both original wildlife clips and synthetic silent separators: 65.787333 s, SHA-256 7582977967cb85c0b7b8d63662d8eca691e1ec4759da9d80f5b116d53173ea68, 1,644 video and 3,087 audio packets. Initial verify failed at source MKV (zero audio packets). Direct 15 s RTSP packet probe found 368 video/704 audio packets; alternative RTMP publication to RTSP also produced 375/704. FFmpeg 7.1.6 stream copy with -copyinkf:a produced 83 KiB audio and 1,653 KiB video in a 15 s MKV, supporting the hypothesis that initial non-keyframe audio was discarded by the capture client. Frigate go2rtc direct probe found 374 video/706 audio packets. Added -copyinkf:a to lab capture only; no transport/config change. Historical recording audio, full verification, recovery and browser checks still pending. Root cause not independently established beyond this successful workaround.

### First full recording verification passed (2026-12-09)

Server report /data/replay/checks/20261209T235008Z-105236/report.json, lab revision c9fa8ae1d78016ed505a89362171175f5d58fca7. Simulated source: 180 H264 video and 370 AAC audio packets, 8.224s container duration. Frigate restream: 191 video and 376 audio packets, 8.120s. Historical API retrieval for UTC epoch interval [1796860227,1796860252]: 612 video packets and 1150 audio packets; stream durations 24.488322s and 24.488333s respectively; container duration 24.568322s. Both streams decoded successfully. Indexed coverage 24.4829668999 of 25s (97.93%), one 0.5170331s gap [1796860241.482967,1796860242]. Gap cause not yet established; one short passing interval is not sustained availability evidence. Recovery, restart persistence, browser playback/access denial, resource usage, and real camera commissioning still pending. No recognition accuracy claims.

### Camera interruption rehearsal (2026-12-09)

Operator stopped publisher, waited 35s, then restarted publisher without restarting Frigate. Second verification passed: source 192 video/376 audio packets, restream 156/374, historical 689/1295, historical container duration 27.661644s; indexed interval [1796860609,1796860634] had full 25s coverage. Clip retrieval can exceed requested duration, so do not use clip duration as exact indexed coverage. Audit [1796860554,1796860834] reported initial 45s gap until first recorded interval at 1796860599, consistent with roughly 10s recovery after the intended 35s stop (exact publisher-ready timestamp not logged). Two interior gaps of 0.695633s and 0.517033s. Last indexed end 1796860820.482967, leaving 13.517033s trailing unindexed/unverified time at query; probable indexing lag, not established. Between first and last indexed timestamps, 220.270301/221.482967s coverage (99.45%). Whole audit coverage includes deliberate outage and trailing unverified time. Recovery successful in this trial, not a sustained availability guarantee. Resource/disk checks, restart persistence and browser authentication/playback remain pending.

### Initial resource snapshot (2026-12-09)

After successful publisher interruption/recovery, docker stats --no-stream reported Frigate 93.67% CPU and 856.8 MiB/4 GiB RAM; MQTT 0.03% and 9.312 MiB; publisher 3.18% and 15.19 MiB; MediaMTX 4.99% and 24.91 MiB. Total 101.87% Docker CPU (about 1.02 of six logical cores) and 906.212 MiB RAM. Media directory du -sh: 351M; filesystem df -h: 936G total, 787G available, 13% used. These are a single snapshot on repeated 720p footage, not sustained averages, real 4K measurements, or combined recognition-stack benchmarks. Sufficient initial free space for a supervised one-day-retention replay soak. Browser access, restart persistence, long-window recording coverage and retention behavior remain to be verified.
