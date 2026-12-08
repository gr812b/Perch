#!/bin/sh
set -eu
# The host bind mount hides directories created in the image, so initialize
# all caches as the configured host user before importing any model libraries.
mkdir -p "$BIRDNET_APP_DATA" "$HF_HOME" "$TORCH_HOME" "$YOLO_CONFIG_DIR"
exec "$@"
