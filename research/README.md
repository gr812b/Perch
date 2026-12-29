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
