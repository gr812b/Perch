# CPU detector smoke benchmark

Target: i5-8600K (six cores, AVX2), around 7 GiB available RAM, shared host. No confirmed accelerator. Start with two PyTorch threads, run one process at a time; this is not a hard CPU cap. No ML packages added to production.

## Setup

Use a separate Python 3.12 virtual environment on a development machine or server. Install CPU PyTorch first and then the optional detector packages. Ultralytics is AGPL/commercial; this is a local evaluation, not a license determination for shipping a product. RF-DETR Nano is a second candidate. Check exact package and checkpoint licenses before redistributing. Do not run unknown checkpoints from untrusted sources.

```sh
mkdir -p data
python3.12 -m venv data/.venv-bench
source data/.venv-bench/bin/activate
python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
python -m pip install -e ./backend ultralytics pillow
# Optional, separate comparison:
python -m pip install rfdetr openvino
python -m pip freeze > data/benchmark-environment.txt
```

On a fresh Ubuntu 24.04 system python3.12-venv may need installing. Package compatibility and model downloads have not yet been exercised in this environment. Keep generated weights, exports and reports inside ignored data/ or models/. Run model commands from data/ to avoid writing downloaded weights into the repo root.

## Data

For an initial engineering smoke test, download official COCO 2017 validation images and annotations: https://cocodataset.org/#download . Images have individual licenses, annotations have their own terms; do not republish the assets. Use instances_val2017.json and the val2017 directory. A fixed seed selects up to 40 images containing bird boxes and 40 without annotated birds, excluding bird crowd images. These negatives may contain unannotated birds. This is not a novel independent accuracy benchmark (COCO pretraining, possible overlap and domain shift) and not a surveillance dataset. Use FBD-SV and independently annotated yard footage subsequently, converting annotations to COCO format.

```sh
mkdir -p data
cd data
# Download/extract the official validation and annotations archives here.
# Both paths below must already exist.
python -m app.features.benchmark --annotations annotations/instances_val2017.json --images val2017 --output yolo-full.json --model yolov8n.pt --threads 2
python -m app.features.benchmark --annotations annotations/instances_val2017.json --images val2017 --output yolo-tiled.json --model yolov8n.pt --threads 2 --tile 320
python -m app.features.benchmark --annotations annotations/instances_val2017.json --images val2017 --output rfdetr-full.json --model rfdetr-nano --threads 2
python -m app.features.benchmark --annotations annotations/instances_val2017.json --images val2017 --output yolo-ov.json --model yolov8n.pt --threads 2 --export-openvino
```

Run one command at a time; repeat with threads 1 and 4 if appropriate. For memory/CPU measurement prefix with /usr/bin/time -v; optional taskset can constrain cores. OpenVINO can manage its own thread pool; the PyTorch thread setting is not an OpenVINO CPU limit. The RF-DETR adapter uses its default native input size and COCO sparse bird category ID; verify against a known labeled bird image before trusting comparisons. Each report includes individual ground truth and predicted boxes, fixed-threshold precision and recall, max-box-extent recall, negative-image alert rate, serial processing time, versions and tile counts. Warm-up and setup excluded from per-frame timing; image load, video decode, concurrent services and tracking not included. Not mAP, nor a visit-level benchmark. Confidence thresholds should be swept on separate development data. No automatic selection based on these smoke results.

## Status

Image-level COCO benchmark harness not yet run on the annotated dataset. Separate real-video runs with YOLOv8n, YOLO11n and YOLO11s succeeded on the server; see [EXPERIMENTS.md](EXPERIMENTS.md) for measured results. RF-DETR, tiled/OpenVINO comparisons and representative annotated evaluation remain pending.
