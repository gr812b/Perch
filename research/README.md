# Visual evidence research

Independent, offline experiments. The eventual production target is the existing CPU server; CUDA is a research accelerator, not a production requirement. No production database, camera, classifier or Compose configuration is changed by this code.

## Windows workstation

Clone the research branch into your preferred project directory. Install Python 3.12 if needed. From the repository root in Command Prompt:

```cmd
research\setup.cmd
```

The setup creates a virtual environment in `research/.venv`, installs PyTorch 2.7.1/TorchVision 0.22.1 with CUDA 12.6 (matching the CPU baseline's library versions and supporting Pascal), installs Ultralytics, and verifies real GPU execution. The CUDA driver must already be installed; no driver or system Python configuration is changed by the script. Resolved dependencies are recorded locally in `research/data/environment.txt`. A CUDA failure is explicit; it does not silently run on CPU.

```cmd
cd research
.venv\Scripts\python.exe check_device.py
.venv\Scripts\python.exe baseline_spike.py --self-test
```

## Private data and reproducible baseline

Keep the frozen audit directory (including its manifest and relative video files) under `research/data/`, copied directly from the production server over an authorized connection. Keep the original directory name if recovering legacy annotations. All recordings, annotations, weights, environment snapshots and outputs stay in the ignored data directory; never commit them, even on this branch.

Example with `data/source` as the frozen audit directory:

```cmd
.venv\Scripts\python.exe baseline_spike.py --prepare
.venv\Scripts\python.exe baseline_spike.py --source data\source --device cuda --hours 6 --stage2-clips 36
```

Use the actual directory name or path if different. Model preparation only downloads official Ultralytics and TorchVision checkpoints. To exactly match the earlier run, copy its official model files into `data/models` before preparing, and compare SHA-256 hashes in the old and new settings files. Only use trusted checkpoints; third-party checkpoints are not loaded on this workstation by default. Never copy the production environment or credentials.

The portable baseline preserves the earlier spatial search (full frames, tiling, motion, background, history, cascade and hybrid) and tracking replay methods. GPU mode uses FP32 and synchronizes measured inference; `--device cpu` runs the same algorithms on CPU. It records resolved settings, model hashes, input manifest hash, completed clip sets, cached proposals, measured/estimated boxes and per-method timing in a new run directory. It does not overwrite earlier runs. Frame decode and tracker costs are separate from inference estimates. Time limits may yield partial runs; compare only overlap in completed clip IDs. The default clip duration cap remains 18 seconds for baseline parity.

Optional approximate pilot labels: on the workstation, use `export_legacy_labels.py` with the original CPU spike Python script, the original audit manifest (in its original named directory) and an output JSON path under `data/`. It extracts literal annotations without executing the prior script. Pass `--pilot-labels data\pilot.json` to the benchmark. The labels must match the manifest hash; missing labels are not negatives. Do not interpret provisional box matches as verified detection accuracy or track identity accuracy.

## What the CPU pilot established

On 30 approximate labelled bird instances across five selected clips, full-frame YOLO at 960 pixels recovered 14 with no pilot false positives; SSD with low-threshold tiled search and simple tracking recovered 18 with no pilot false positives; SSD hybrid search and template propagation recovered 25 with 13 pilot false positives. These small, selected counts are useful for designing experiments, not reliable generalization claims. The earlier CPU spike's limits on clip count and runtime were deliberate. Preserve the previous raw outputs and labels privately for regression checks.

Next research: larger mixed and held-out datasets (including footage without Frigate triggers), more powerful/reference detectors, spatial proposal strategies, robust association and occlusion handling, dense native-resolution evidence, and comparative CPU cost. Measure visit recall, track completeness, fragmentation/identity switches and crop usability once independent labels are available. Don't choose a production algorithm on detection F1 alone. The current runner is a reproducible first baseline, not the next expanded experiment or a deployable tracking module.

## Expanded corpus experiment (GPU)

After transferring the previous audit directory, the archive (`events.jsonl` and its original `recordings/` hierarchy), and the previous spike, index them in-place. No copying or recoding is performed. The resulting manifest contains source hashes, approximate archive clocks, event intervals, and the exact legacy pilot annotations, and stays private under `data/`.

```cmd
cd research
.venv\Scripts\python.exe build_corpus.py --audit data\AUDIT_RUN --archive data\round-1 --spike data\PREVIOUS_SPIKE --out data\corpus-v2.json
.venv\Scripts\python.exe expanded_spike.py --manifest data\corpus-v2.json --out data\expanded-v2 --previous-spike data\PREVIOUS_SPIKE --hours 12 --plan
.venv\Scripts\python.exe expanded_spike.py --manifest data\corpus-v2.json --out data\expanded-v2 --previous-spike data\PREVIOUS_SPIKE --hours 12
```

Replace the two directory names with the transferred runs. The default screening and adaptive/replay candidate sets include every indexed source. The expensive every-frame reference includes the labelled audit clips plus 24 deterministically sampled archive segments (`--reference-archive` can increase this). The reference is still a detector proxy, not a ground-truth annotation. Frame strides 25/5/1 correspond approximately to 1/5/25 Hz at 25fps. All footage is read at native resolution, and the archive files are processed once per detector phase, not once per overlapping event. Tracking resets at each segment or detected major scene change: this is not yet a cross-segment identity reconstruction.

The screen includes YOLO11n/s/m, TorchVision SSD and Faster R-CNN, and official RT-DETR-l. The dense stage compares SSD, YOLO11n, and YOLO11m with global, tiled, motion, background, history, cascade, hybrid and rotating search, at multiple score thresholds. A separately computed, per-frame SSD/YOLO11m agreement reference on common frames allows measuring coverage of agreed bounding boxes (not actual recall or precision). Tracking replays six spatial policies with hold, bidirectional-checked sparse optical flow, template propagation, and a custom global assignment method combining motion, IoU and HSV appearance cues, at two measurement cadences. Short offline interpolation remains explicitly estimated. Individual identity is not inferred from color similarity alone. Detailed causal trajectories and region proposals are retained; native-resolution measured crop samples from selected tracks include quality indicators and provenance.

The runner uses FP32, reuses only official legacy model weights with matching hashes, and downloads missing official weights. It does not load third-party specialist checkpoints on the workstation. Model download and input verification occur before the compute-hour budget. The budget is apportioned across phases and detector families so a long screening run cannot starve every tracking experiment. This is a scheduled candidate set, not a promise every job will fit within 12 hours. Completed model/clip caches are retained atomically, with no silent CPU fallback. Run the identical command again to fill in additional work. An incompatible source hash, model hash, code hash or environment is rejected; choose a new run directory in that case. `--phases screen dense reference replay` may select a phase subset; `--skip-rtdetr` is an alternate configuration if that model cannot run (use a different output directory if the previous settings already exist). Estimates from replaying sparse cadence on cached dense search are not a live, end-to-end CPU benchmark. Compare on shared completed clips, not simply overall scores from runs with unequal coverage.

Output: `data/expanded-v2/report.txt` (compact progress and pilot results), `summary.json` (method/threshold metrics and completed clip IDs), `errors.json` (failed tasks), per-model/clip `screen/`, `dense/`, and `reference/` JSONL region/detection caches, `replay/` compressed framewise trajectories, and `evidence/` selected measured crops. Replaying a clip refreshes reference comparisons if its two reference caches subsequently become available. There is **no independent validation set yet**; the frozen archive is event-biased, the pilot is approximate, and the audit may overlap archive recordings. Outside-known-event proposals are discoveries to inspect, not counted as false positives. A later run on separately sampled continuous footage and independent labelled tracks is necessary before publishing claims about visit recall, identity switches, or production CPU cost.

Local lightweight tests: `.venv\Scripts\python.exe test_expanded_spike.py`. These exercise corpus hashes, cache completion, reference matching, scheduling, and appearance association using synthetic inputs. They do not establish CUDA model compatibility or field accuracy.
