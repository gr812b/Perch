# First vertical slice: file or simulated live camera to evidence

This is an offline bounded experiment, not yet the production service. No physical camera needed. The regular web/API image does not install models. Source media stays private; model scores are not scientific validation.

## Setup (Linux, Python 3.12 recommended)

From repository root, install FFmpeg and FFprobe on the host if absent. Use isolated environments; do not modify production services.

```sh
mkdir -p data
python3.12 -m venv data/.venv-vision
source data/.venv-vision/bin/activate
python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
python -m pip install -e './backend[dev]' ultralytics opencv-python-headless pillow open-clip-torch
python -m pip freeze > data/vision-environment.txt
deactivate
python3.12 -m venv data/.venv-audio
data/.venv-audio/bin/python -m pip install birdnet-analyzer
data/.venv-audio/bin/python -m pip freeze > data/audio-environment.txt
source data/.venv-vision/bin/activate
```

Reference: https://huggingface.co/imageomics/bioclip-2 and https://birdnet-team.github.io/BirdNET-Analyzer/stable/usage/cli.html . Installations and weights have not been executed in the coding environment. BirdNET 3.0 has an acceptable-use policy; YOLO weights/software licensing must be reviewed before shipping. Model downloads happen on first run; store downloaded assets in ignored directories. Set HF_HOME and TORCH_HOME in data if desired. Do not use random third-party checkpoints.

## Data first

Use an appropriately licensed local wildlife clip containing birds and ambient audio. Record its URL, license and annotation provenance locally. For detector evaluation rather than pipeline playback see CPU_BENCHMARK.md and MODEL_EVALUATION.md. A short COCO image smoke test does not establish surveillance accuracy; FBD-SV provides annotated video. No licensed asset is bundled. Download two CC BY 2.0 smoke clips (singing cardinal and feeder blue jay) with source attribution and hashes using `python scripts/fetch_demo_media.py data/demo`. Retain sources.json alongside any modified/annotated outputs you share; the source names are clip-level expectations, not frame labels or independent accuracy evidence.

Create a local candidate list, one common/scientific name per line, based on the clip. Include plausible alternatives; the output is a closed-list cosine ranking, not accepted identity or a calibrated probability. The example list below is just a demonstration, not an Ottawa checklist.

```sh
printf '%s\n' 'Northern Cardinal' 'Black-capped Chickadee' 'Blue Jay' 'American Robin' 'House Sparrow' 'American Crow' > data/species.txt
```

## Run the file slice

Run from data/ so downloaded weights and outputs are ignored:

```sh
cd data
python -m app.features.analyze --file demo/cardinal.webm --seconds 20 \
  --output recordings --threads 2 --fps 2 --species species.txt \
  --birdnet "$PWD/.venv-audio/bin/birdnet-analyze"
```

First run can instead omit --species and --birdnet to isolate detection and tracking. An actual model import failure is a failure, not a synthetic fallback. Add --tile 640 to compare tiled inference; install openvino and use --export-openvino to compare the exported YOLO model. Use CPU_BENCHMARK.md for ground-truth metrics.

## Simulate RTSP

For a one-command rehearsal from data/ with the vision environment active, use:

```sh
bash ../scripts/replay_camera.sh demo/cardinal.webm --seconds 20 --output recordings --threads 2 --fps 2 \
  --species species.txt --birdnet "$PWD/.venv-audio/bin/birdnet-analyze"
```

This starts and cleans up its own loopback server and FFmpeg publisher; it does not change the production stack. It has not been executed in the coding environment. For manual control and disconnect tests, in a second terminal, with Docker on the development machine, run a loopback-only MediaMTX test server (official image; pin a tested version/digest when known):

```sh
docker run --rm --name perch-simulator -p 127.0.0.1:8554:8554 bluenviron/mediamtx:latest
```

In a third terminal publish your own or licensed clip, transcoding to camera-like codecs for compatibility. Repeat with a video-only clip.

```sh
ffmpeg -re -stream_loop -1 -i /absolute/path/birds.mp4 \
  -c:v libx264 -pix_fmt yuv420p -g 30 -c:a aac -f rtsp -rtsp_transport tcp \
  rtsp://127.0.0.1:8554/camera
```

Then in the vision environment from data/:

```sh
PERCH_RTSP_URL=rtsp://127.0.0.1:8554/camera \
python -m app.features.analyze --rtsp --seconds 30 --output recordings --threads 2 --fps 2 \
  --species species.txt --birdnet "$PWD/.venv-audio/bin/birdnet-analyze"
```

Keep ports loopback-only. Stop the publisher mid-capture to exercise failure; start it again and rerun to exercise manual recovery. Automatic reconnection, gapless continuous segmentation and retention are next steps, not implemented by this command.

## Review

Each successful capture contains recording.mkv, metadata.json, analysis/annotated.mp4 (sampled video, no audio), analysis/frames.jsonl (all sampled frames including negatives), analysis/bird_crops/, analysis/observations.json (track candidates, model identifiers, settings, timing and separate acoustic windows), and raw BirdNET CSVs when requested. If analysis fails, the original capture is preserved; re-run with --recording <capture-dir>. The analysis folder is only published on success. Inspect output in VLC, JSON or a notebook, rather than building a dashboard first.

Use `/usr/bin/time -v` around runs to measure peak RAM and CPU; the reported visual processing includes decode and preview encoding but not model initialization or acoustic inference. Two threads is a starting point, not a resource limit. Fixed-grid visual timestamps and extracted audio timestamps are relative to their own streams; no temporal fusion or cross-visit identity is asserted.

Run local focused tests with `pytest backend/tests/test_analysis.py backend/tests/test_ingest.py backend/tests/test_benchmark.py` from repository root with FFmpeg, CV2 and Pillow installed. The integration fixture explicitly injects a fake detector and only exercises wiring, never model accuracy. No GitHub Actions dispatch required. Real model, real dataset, and actual RTSP checks must be reported separately.

## Verification checkpoint

A local standalone smoke test of the media commands and visual core (with explicitly injected fixed boxes, not real model predictions) passed: 3 seconds of synthetic video and PCM audio, lossless remux, six sampled frames at 2 fps, one clip-local track, six frame records, a saved crop, FFmpeg-decodable preview and extracted 48 kHz mono WAV. The coding environment cannot download pretrained models or run Docker/MediaMTX. It did not execute the complete checked-out repository test suite, actual wildlife models or the RTSP rehearsal. Do not infer accuracy, performance on the server, or CI status from that smoke test. Run the commands above on a network-enabled development host next.

### Server checkpoint (2026-12-08)

The published analysis image ran on the target server. Both demo clips downloaded; simulated RTSP video capture, real YOLO and BioCLIP inference succeeded. BirdNET weights and runtime initialized, but the captured audio stream contained no packets and the WAV was header-only. Three same-clip detector comparisons completed. See [EXPERIMENTS.md](EXPERIMENTS.md) for results and limits. This is the experimental pipeline, not the intended continuous recorder; next milestone is Frigate integration, including audio and recovery checks.
