# Model and data evaluation (research plan, 2026-12-07)

Candidate models and research plan; measured Perch results are in [EXPERIMENTS.md](EXPERIMENTS.md). All inference must run locally without per-call fees. Keep heavy ML dependencies optional and out of the API/UI until validated. First deliver reproducible CLI experiments; do not train or build UI around unverified capabilities.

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

Report throughput vs sustained capture requirement, not just individual model FPS. At one sampled frame per second, 24 tiles require 24 detector evaluations per second. Avoid arbitrary frame-rate/threshold claims before field measurement. Collect server CPU/RAM/GPU/VRAM and disk headroom; separate expensive inference from capture. No final model selection, representative measured Perch accuracy or remote camera performance yet.

## Updated research agenda (2026-12-08)

The core question: how much can temporal inference, adaptive compute and site-specific learning reduce continuous fixed-camera monitoring cost while preserving ecological measurement accuracy? This is a research question, not a novelty claim. YOLO11 is a single-image, general-purpose COCO detector (backbone, multi-scale neck, box/class head); it detects birds but not species or dedicated squirrel class. Small is the provisional experiment baseline, not the final product model. See [YOLO11 docs](https://docs.ultralytics.com/models/yolo11/). Native-resolution crops feed BioCLIP or other classifiers. Compare YOLO11n/s/m/l, RF-DETR, [MegaDetector](https://github.com/agentmorris/MegaDetector), bird-specific weights and full/tiled/ROI input at measured compute. Check licenses and regional coverage.

### Prior art and relevance

References below are the literature reviewed in the project discussion; numerical results are notes from that review, not new replications. Reopen primary sources and confirm splits/configurations before formal research claims.

| Source | What it establishes / limitation |
|---|---|
| [The Motion Picture (2025)](https://doi.org/10.1002/ece3.71996) | YOLOv8 Large with optical flow, background subtraction, frame differences and tracking; evaluates box mAP50/75/50–95. Optical flow helped Deepfish (62.2 to 77.9 mAP50), little/negative elsewhere; ByteTrack mAP50 declined 94.0 to 90.6 on Kakadu Fish and 71.8 to 64.2 on Tassie BRUV. Does not directly answer whether weaker detectors + tracking achieve equivalent visit/duration/occupancy at lower cost. Do not dismiss negative results: tracking can propagate mistakes. |
| [Paying attention to other animal detections (2026)](https://doi.org/10.1111/2041-210x.70260) | Multi-crop transformer attention for camera-trap classification; calibration needed when combining evidence. Multi-frame classification is not novel. |
| [FBD-SV-2024](https://doi.org/10.1038/s41597-025-04872-6) | Bird surveillance detection, small/flying birds, overlap association difficulties. Domain differs from stationary feeder. |
| [ByteTrack](https://arxiv.org/abs/2110.06864) | Low-score boxes can maintain established tracks without initiating new tracks. Compare BoT-SORT, simple geometric baseline and optical flow. |
| [SAM 2](https://arxiv.org/abs/2408.00714) | Memory-based video segmentation; possible offline annotation aid, not assumed CPU viable. |
| [NoScope](https://arxiv.org/abs/1703.02529) | Specialized models and temporal redundancy on fixed cameras; reported orders-of-magnitude acceleration for binary video queries, not equivalent to multi-bird tracking. |
| [Detect or Track](https://arxiv.org/abs/1811.05340), [Objects Do Not Disappear](https://arxiv.org/abs/2308.04770) | Adaptive detection/tracking and temporal feature reuse are established directions. |
| [Seabird Surveillance](https://doi.org/10.1002/rse2.329), [From Video to Behaviour](https://doi.org/10.1111/2041-210x.70325) | Ecological attendance/behavior and temporal modeling already studied. |
| [Removing Human Bottlenecks (2023)](https://www.mdpi.com/2072-4292/15/10/2638) | Feeder classification study; reported 96.71% accuracy, 88.79% sensitivity and 75.32% precision. Overall accuracy can obscure false positives; not our expected performance. |
| [Individual recognition in small birds (2020)](https://doi.org/10.1111/2041-210X.13436), [CHIRP](https://arxiv.org/abs/2603.25524) | Known-individual recognition feasible in specific labeled populations; marks/RFID/rings provide truth. Unmarked backyard identity remains unvalidated. |
| [Deep active learning for camera traps](https://doi.org/10.1111/2041-210X.13504) | Active learning can reduce labeling cost; still need randomly sampled negatives for unbiased auditing. |

### Hypotheses and experiments

1. Detection vs temporal reconstruction: distinguish raw detector coverage, track continuity and actual presence. Estimate hidden position, velocity, existence, size and species; explicitly mark inferred gaps and uncertainty. Test low-score association, center distance, appearance, motion/optical flow, retrospective smoothing using future frames. Never create certainty from predictions alone. Test overlapping birds, brief arrivals, stationary animals and repeated exits/reentries.
2. Compute frontier: compare independent-frame n/s/m/l baselines, n/s + ByteTrack/BoT-SORT, inexpensive higher-frequency tracking between sparse detector calls, adaptive larger fallback and site-trained model. Repeat on identical clips at several sampling rates, matched compute or matched accuracy. Optimize CPU-seconds per recorded hour subject to encounter recall/precision and duration-error targets, not only FPS. A weak model that misses an entire visit cannot be rescued by tracking alone.
3. Species: compare single best crop, voting, quality/diversity-weighted scores, embedding pooling and learned attention; evaluate calibrated abstention and out-of-list species. Adjacent frames are correlated, not independent votes. Region/season priors soft, not exclusion rules. Compare ground-truth and detected crops; separate BirdNET calls from visible encounters absent validated localization.
4. Site-specific learning: spatial priors (branches/feeder, occlusion, apparent size), background/motion cues (not mandatory gates), uncertainty-driven compute and active annotation; sample both disagreement cases and random windows. Occasional consented GPU training rental is possible, CPU inference remains default. Validate on held-out days/seasons before promotion.
5. Identity: distinguish within-visit track, short occlusion re-ID and persistent cross-visit identity. Explore appearance embeddings and gallery/unknown rejection only after reliable tracking; without independent individual labels, clusters are hypotheses, not animal population counts.

### Measurement definitions

Define observation zone, visible size/occlusion, entry/exit, maximum gap and interval matching before evaluation. Report missed visits and false alerts per observed hour; one-to-one interval match with overlap threshold and sensitivity analysis; arrival/departure absolute error, duration MAE/median/bias and tail errors; simultaneous count error; track fragmentation, ID switches, IDF1/HOTA; box mAP and recall by size; encounter-level accepted species precision, correctly identified fraction and abstention; acoustic precision/recall separately. Report coverage (observed/expected time) and avoid treating outages as absence. Image-space occupancy heatmap integrates animal presence over time (animal-seconds per bin), not number of inference calls; compare against labeled maps with explicit gap handling. No 3D claims without calibration. Measure CPU time/hour, peak RSS, backlog/latency, storage and energy when possible. Product scorecard in REQUIREMENTS.md.

Potential contribution: evaluating resource-aware temporal inference against ecological endpoints, or allocation of inference by expected reduction in measurement uncertainty, on a carefully documented site dataset. Existing building blocks are not novel; further systematic literature review and controlled experiments required before asserting any gap. Why a particular combination is underexplored is unknown; differences between CV benchmark goals and ecological goals are a plausible hypothesis only.

## Existing software evaluation

- [Frigate](https://github.com/blakeblackshear/frigate), [docs](https://docs.frigate.video/): established NVR, live/recording, zones, motion, stationary object tracking, local classifiers and Intel acceleration. Security advisories exist: [review](https://github.com/blakeblackshear/frigate/security/advisories); pin patched versions, no direct public exposure. Community maturity is not proof of our reliability.
- [YA-WAMF](https://github.com/Jellman86/YetAnother-WhosAtMyFeeder), [demo](https://yetanotherwhosatmyfeeder.pownet.uk/): documented multi-frame consensus/abstention, corrections, model comparisons, historical event reanalysis, BirdNET-Go, retention, mobile UI. Small active community; installation count and independent visit recall not established. User's initial UI review: functional but not ideal or easily customized. Reported March 2026 benchmark only 60 iNaturalist images, best ~68% raw top-1. October 2026 developer-selected 42-bird evaluation reported DINOv2 with location 41 correct raw rankings, 38 accepted correct and 4 abstentions, zero accepted wrong; selected feeder images are not continuous unbiased evidence. Recheck exact upstream benchmark/revision before reproducing. Investigate DINOv2, not assume transfer. YA-WAMF depends on Frigate events, so auditing missed events requires continuous footage.
- [BirdLense Hub](https://github.com/Gfermoto/BirdLense-Hub): documented ByteTrack, trajectory, individual embeddings, GPU/Jetson-oriented and European classifier; accuracy, CPU and local species transfer unverified. Reference for research, not initial dependency.
- [Backyard Birds](https://github.com/philoking/backyard-birds): acoustic analytics reference.
- [BirdNET-Go](https://github.com/tphakala/birdnet-go): candidate acoustic production provider; validate model, license, timestamps and resource requirements.

Use Frigate as recording foundation, YA-WAMF as provisional reference/provider, Perch as gift application and independent research. No third-party deployment or API integration tested yet.
