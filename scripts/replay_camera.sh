#!/usr/bin/env bash
# Run from the ignored data/ directory with the vision environment active.
# Owns only its disposable loopback RTSP server and publisher.
set -euo pipefail
if [[ $# -lt 1 ]]; then
  echo "Usage: replay_camera.sh FILE [analysis arguments]" >&2
  exit 2
fi
source_file="$(realpath "$1")"
shift
test -f "$source_file"
port="${PERCH_SIM_PORT:-8554}"
url="rtsp://127.0.0.1:$port/camera"
server=""
publisher=""
cleanup() {
  if [[ -n "$publisher" ]]; then
    kill "$publisher" 2>/dev/null || true
    wait "$publisher" 2>/dev/null || true
  fi
  if [[ -n "$server" ]]; then docker rm -f "$server" >/dev/null 2>&1 || true; fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
server="$(docker run -d --rm -p "127.0.0.1:$port:8554" "${PERCH_SIM_IMAGE:-bluenviron/mediamtx:latest}")"
# Wait for listener before publishing. Check only the local test server.
ready=0
for _ in {1..20}; do
  if (echo >"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then ready=1; break; fi
  sleep 1
done
[[ "$ready" = 1 ]] || { echo "Simulator did not start" >&2; exit 1; }
ffmpeg -nostdin -v warning -re -stream_loop -1 -i "$source_file" \
  -map 0:v:0 -map '0:a:0?' -c:v libx264 -preset ultrafast -pix_fmt yuv420p -g 30 \
  -c:a aac -f rtsp -rtsp_transport tcp "$url" &
publisher=$!
ready=0
for _ in {1..5}; do
  kill -0 "$publisher" || { echo "Simulator publisher stopped" >&2; exit 1; }
  if timeout 10 ffprobe -v error -rtsp_transport tcp -select_streams v:0 \
      -show_entries stream=codec_name -of csv=p=0 "$url" | grep -q h264; then
    ready=1
    break
  fi
  sleep 1
done
[[ "$ready" = 1 ]] || { echo "Simulated RTSP stream not readable" >&2; exit 1; }
PERCH_RTSP_URL="$url" python -m app.features.analyze --rtsp "$@"
