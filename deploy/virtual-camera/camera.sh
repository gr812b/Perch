#!/bin/sh
# Run from the virtual-camera directory. No secret values are printed.
set -eu
test "$#" -ge 1 || { echo "Usage: sh camera.sh {list|status|switch PROFILE|fetch chirp [OPTIONS]}" >&2; exit 2; }
case "$1" in
  fetch)
    shift
    test "$#" -ge 1 && test "$1" = chirp || { echo "Currently automated fetching supports chirp only" >&2; exit 2; }
    shift
    exec python3 fetch_chirp.py "$@"
    ;;
  list) exec docker compose run --rm prepare list ;;
  status) docker compose ps; exec docker compose logs --tail=15 publisher ;;
  switch)
    test "$#" -eq 2 || { echo "Usage: sh camera.sh switch PROFILE" >&2; exit 2; }
    name="$2"
    docker compose run --rm prepare verify "$name"
    test -f .env || { echo "Create .env from .env.example first" >&2; exit 1; }
    tmp=$(mktemp .env.XXXXXX)
    trap 'rm -f "$tmp"' EXIT HUP INT TERM
    awk -v name="$name" '!/^[[:space:]]*CAMERA_PROFILE[[:space:]]*=/ {print} END {print "CAMERA_PROFILE=" name}' .env > "$tmp"
    mv "$tmp" .env
    unset CAMERA_PROFILE
    docker compose up -d --no-deps --force-recreate publisher
    ;;
  *) echo "Usage: sh camera.sh {list|status|switch PROFILE|fetch chirp [OPTIONS]}" >&2; exit 2 ;;
esac
