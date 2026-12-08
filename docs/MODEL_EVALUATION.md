# Model and data evaluation (research plan, 2026-12-07)

These are candidates, not measured Perch results. All inference must run locally without per-call fees. Keep heavy ML dependencies optional and out of the API/UI until validated. First deliver reproducible CLI experiments; do not train or build UI around unverified capabilities.

## Candidates and rationale

- FFmpeg/FFprobe: existing native-quality capture prototype. Ensure CI installs FFmpeg and actually exercises the integration test.
- RF-DETR Small (Apache-2.0): https://rfdetr.roboflow.com/latest/learn/pretrained/ ; COCO baseline, compare with a generic YOLO model (check AGPL obligations) and bird-feeder-specific weights https://huggingface.co/axe-homeautomation/bird-feeder-birds (mostly automatically labeled; not independent ground truth).
- SAHI: https://obss.github.io/sahi/ ; compare full-frame resize, higher resolution and overlapping tiles at equal compute or report compute explicitly. A 150 px bird in a 3840 px wide image becomes 25 px at 640 px width.
- ByteTrack: https://github.com/FoundationVision/ByteTrack ; compare simple within-video tracks and association errors; no persistent identity claims.
- BioCLIP 2 (MIT): https://huggingface.co/imageomics/bioclip-2 ; reported zero-shot NABirds result 74.9%, vs 58.8% BioCLIP and 75.8% BioCLIP 2.5 Huge (https://huggingface.co/imageomics/bioclip-2.5-vith14). These are published image results, not yard performance. Classify original-resolution crops; compare broad and regional candidate lists, allow unknown/ambiguous labels, aggregate multiple clear frames.
- BirdNET 3.0: https://birdnet.cornell.edu/analyzer/ and https://github.com/birdnet-team/birdnet ; local audio recognition. 3.0 model Apache-2.0 with acceptable-use policy; 2.4 CC BY-NC-SA 4.0. Compare local audio-only outputs with no inferred physical location. Preserve timestamps and avoid exporting incidental speech.
- Later, MegaDescriptor/WildFusion (https://wildlifedatasets.github.io/wildlife-tools/) for cross-visit identity experiments; known-identity evaluation and reject option essential. CHIRP uses color-ring information in CORVID; not evidence of reliable unmarked identification.

## Candidate datasets (verify terms and download manifests before use; no raw assets in Git)

- FBD-SV-2024: https://pmc.ncbi.nlm.nih.gov/articles/PMC11954963/ and https://github.com/Ziwei89/FBD-SV-2024_github ; 483 surveillance clips, 28,694 annotated or empty frames, fixed published 83-clip test split; flying birds rather than backyard perches.
- SMOT4SB: https://github.com/IIM-TTIJ/MVA2025-SMOT4SB ; UAV footage with tracking annotations, useful small-bird stress test, not representative fixed camera.
- NABirds: https://dl.allaboutbirds.org/nabirds ; labeled images, restricted terms https://dl.allaboutbirds.org/merlin-computer-vision-terms-of-use ; classification only, not a camera benchmark; possible training overlap with foundation models must be checked.
- CHIRP: https://github.com/alexhang212/CHIRP_Dataset ; wild Siberian jays, 182 known individuals and 16,110 re-ID clips, with application-specific ecological metrics. Color-ring ground truth and different species limit transfer.
- Sapsucker Woods audio: https://zenodo.org/records/7079380 ; 285 hours, 81 species, 50,760 expert boxes, geographically relevant to eastern Ontario. Possible training overlap with BirdNET. Seek independent held-out local audio as well.
- Local field data: eventual primary benchmark. Sample random windows including empty scenes, wind, snow, obscuration, squirrels, day/night and multiple simultaneous birds. Label a small set manually first, then expand. Separate clips/days/sites across development and test; no adjacent-frame leakage. Keep negative and uncertain labels, data provenance and license.

## First experiments

1. Install and pin detector/model versions; benchmark a small stratified set of annotated frames and videos on CPU and target GPU if available. Record actual input dimensions, original bounding boxes, inference settings, model version, time, memory, failures.
2. Compare full-frame versus tiled detection. Report precision/recall by original box size, false positives per camera-hour, FPS and latency. Use both annotated positives and genuinely empty footage.
3. Classify ground-truth crops first, then predicted crops, separating detection and classification error. Report per-species confusion, top-k, abstention coverage vs accuracy, performance by size/occlusion, calibration where data permits. Include out-of-list species.
4. Add tracking on annotated sequences. Report ID switches, fragmented tracks, duration and visit count error. Define encounter/zone and gap rules before estimating ecological statistics.
5. Run audio on annotated recordings: species-level event precision/recall, false alerts per hour, window overlap and bout aggregation. Audio-only records cannot count as visual visits; coincident calls may be from another bird.
6. End-to-end CLI: source clip -> versioned JSON/JSONL with timestamps and boxes, tracks, species candidates, acoustic events -> optional annotated preview and measured benchmark report. Unknown, missing and unprocessed intervals explicit. Validate on actual yard footage before asserting reliability.

Report throughput vs sustained capture requirement, not just individual model FPS. At one sampled frame per second, 24 tiles require 24 detector evaluations per second. Avoid arbitrary frame-rate/threshold claims before field measurement. Collect server CPU/RAM/GPU/VRAM and disk headroom; separate expensive inference from capture. No final model selection, measured Perch accuracy or remote camera performance yet.
