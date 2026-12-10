# YA-WAMF reference deployment (2026-12-09)

Independent Compose project on existing perch-frigate_default network; Frigate and MQTT remain unchanged. Pin v2.26.4-cpu (upstream release and CPU tag publishing logic checked; actual pull and startup not yet verified). [Release](https://github.com/Jellman86/YetAnother-WhosAtMyFeeder/releases/tag/v2.26.4), [environment reference](https://github.com/Jellman86/YetAnother-WhosAtMyFeeder/blob/v2.26.4/docs/setup/environment-variables.md).

Match existing MQTT prefix perch-frigate and copy the broker password locally without printing it. CPU-only, 2 cores and 4 GiB hard limit, 2 GiB ordinary media budget (not models/favorites), automatic video classification off, no species write-back to Frigate for independent comparisons. BirdNET-Go deferred. Back up separate config/data mounts.

## Start privately

Fresh deployment only. Preserve existing configs and secrets.

```sh
mkdir -p ~/docker/compose/yawamf ~/docker/data/yawamf/{config,data}
cd ~/docker/compose/yawamf
base=https://raw.githubusercontent.com/gr812b/Perch/main/deploy/yawamf
for f in docker-compose.yaml compose.caddy.yaml; do
  if [ ! -e "$f" ]; then curl -fsSLo "$f" "$base/$f"; fi
done
if [ ! -e .env ]; then
  (
    umask 077
    password=$(sed -n 's/^FRIGATE_MQTT_PASSWORD=//p' ../frigate/.env)
    test -n "$password" || exit 1
    printf 'PUID=%s\nPGID=%s\nMQTT_PASSWORD=%s\n' "$(id -u)" "$(id -g)" "$password" > .env
  )
fi
docker compose config --quiet && docker compose pull && docker compose up -d
docker compose ps
```

On Windows: ssh -N -L 9852:127.0.0.1:9852 gr812b@kaiscoolserver. Open http://localhost:9852. Complete first-run wizard locally; create owner password, disable guest/public access. Use local CPU model suitable for North American birds. Do not expose before access checks. Inspect status, detection journal, and sanitized logs; confirm Frigate event ingestion and media playback, inspect resource usage. If Frigate stops recording or memory/CPU pressure appears, stop only YA-WAMF. No accuracy claim until real annotated data. Replay observations are synthetic test activity and must be separated from production data at commissioning.

## Optional Caddy access (after authentication verified)

Use existing DNS and Caddy conventions. Proposed hostname yawamf.kaiarseneau.dev. Verify unauthenticated access to journal, images, clips, APIs and settings is denied, including incognito checks. For defense in depth prefer Caddy authentication or existing private-access gateway as an additional boundary if publicly reachable. Attach only YA-WAMF to the existing web network:
```sh
docker compose -f docker-compose.yaml -f compose.caddy.yaml up -d
```
Caddy upstream perch-yawamf-web:8080. Verify hostname/DNS and existing Caddy config before changing anything; validate then reload Caddy. Never attach Frigate's internal API or MQTT to web; do not proxy port 5000. Frigate admin stays on SSH tunnel for now. No Caddy configuration changed by this deployment. HTTPS/public access and application authorization remain unverified.
