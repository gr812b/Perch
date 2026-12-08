# Frigate recording and replay lab

This is a private standalone deployment; no Caddy, public media ports, custom image build or changes to the existing Perch containers. Frigate owns continuous recording; the same replay stream and archive will later support YA-WAMF and BirdNET-Go. No claim that recognition works yet. One-day test retention deliberately limits disk use. Reference: [Frigate 0.18.4 release](https://github.com/blakeblackshear/frigate/releases/tag/v0.18.4), [recording](https://docs.frigate.video/configuration/record/), [presets](https://docs.frigate.video/configuration/ffmpeg_presets/), [installation](https://docs.frigate.video/frigate/installation/), [MediaMTX](https://mediamtx.org/docs/publish/rtsp-clients).

## Fresh setup on Linux (as normal Docker user)

Use the committed deployment files. Do not overwrite existing configs/secrets. If the directories already contain a Frigate instance, stop and inspect it first.

~~~sh
mkdir -p ~/docker/compose/frigate ~/docker/data/frigate/{config,media} ~/docker/data/perch
cd ~/docker/compose/frigate
base=https://raw.githubusercontent.com/gr812b/Perch/main/deploy/frigate
for f in docker-compose.yaml lab.py; do
  test ! -e "$f" && curl -fsSLo "$f" "$base/$f"
done
test ! -e ../../data/frigate/config/config.yml && curl -fsSLo ../../data/frigate/config/config.yml "$base/config.yml"
if [ ! -e .env ]; then
  (umask 077; curl -fsSLo .env "$base/.env.example" &&
    printf '\nPERCH_UID=%s\nPERCH_GID=%s\nFRIGATE_MQTT_PASSWORD=%s\n' "$(id -u)" "$(id -g)" "$(openssl rand -hex 24)" >> .env)
fi
chmod 600 .env
docker compose --profile replay --profile tools config --quiet
docker compose --profile replay --profile tools pull
~~~

Check every command succeeds. Don't paste .env or logs containing credentials. Check free space with df -h ../../data/frigate/media. The analysis image is the exact previously successful release; used only for FFmpeg and Python, no model downloads. No privileged mode or GPU passthrough. Frigate runs at most 3 CPUs/4 GiB plus temporary cache; adjust after measurements, not before. MQTT is authenticated on the project network. Docker administration is a trusted boundary.

Validate actual Frigate schema before starting (official CLI):
~~~sh
docker compose run --rm --no-deps --entrypoint python3 frigate -u -m frigate --validate-config
docker compose --profile tools run --rm --no-deps tools prepare
docker compose --profile replay up -d mqtt simulator publisher frigate
docker compose --profile replay ps
docker compose logs --tail=80 publisher simulator
~~~

The preparation step reuses already downloaded CC BY 2.0 cardinal and blue jay footage, verifies checksums, creates 720p H264/AAC clips with eight-second synthetic gray/silent separators, publishes a continuous loop by stream copy, and retains a manifest with source attribution and expected species. It refuses to overwrite a corrupt existing replay. Gray screens are test fixtures, not natural empty-backyard negatives. No individual arrival/departure ground truth inferred from clip boundaries.

## Verify recording, not just startup

~~~sh
docker compose --profile tools run --rm --no-deps tools verify
~~~

This checks direct RTSP and go2rtc packets and decoding (both H264/AAC), then polls a fresh 25-second interval in Frigate's recording index, downloads a historical clip from the internal API, checks at least 24 seconds indexed coverage and >=23 seconds of decodable A/V media. Fails nonzero on errors; partial evidence and report saved under ~/docker/data/perch/replay/checks/. It tests one short interval, not sustained uptime. Check actual disk and utilization:
~~~sh
find ../../data/frigate/media/recordings -type f -name '*.mp4' | head
du -sh ../../data/frigate/media
docker stats --no-stream
~~~

On Windows PowerShell (separate from server SSH), create a local-only tunnel:
~~~powershell
ssh -N -L 8971:127.0.0.1:8971 gr812b@kaiscoolserver
~~~
Open http://localhost:8971. First startup creates an admin password; retrieve it privately on the server with docker compose logs frigate | grep -i -E 'password|admin', sign in, change it, and do not share that output. If host name doesn't resolve use your usual SSH host. Verify live video and unmuted audible cardinal, review timeline and play a historical recording with audio. Use MSE/live player over tunnel; WebRTC ports intentionally unpublished. Confirm incognito session cannot access authenticated media without login. Only port 8971 mapped to host loopback; no shared web network. Do not expose Frigate publicly.

## Recovery rehearsal

Keep Frigate running, disconnect only publisher, wait 35 seconds, restart publisher, verify a new recorded interval. On server:
~~~sh
start=$(date +%s)
docker compose --profile replay stop publisher
sleep 35
docker compose --profile replay start publisher
docker compose --profile tools run --rm --no-deps tools verify
end=$(date +%s)
docker compose --profile tools run --rm --no-deps tools audit "$start" "$end"
~~~
Expected: recorded coverage resumes without restarting Frigate, outage represented by a gap (allow segment boundary effects); verify report timestamps and compare restart time to first new recorded interval. Target <=60s from returning stream, not yet measured. If coverage falsely bridges outage, investigate rather than accept. Then restart Frigate, repeat verify, and confirm older footage still plays. For longer soak record 30–60 minutes and audit the interval, check resources and disk. The verify helper expects H264/AAC with audio; video-only tests need a different expectation, not fabricated silence.

Check Frigate's Review/Explore for actual bird events; recording success does not depend on them. CPU detector is a provisional baseline, not accuracy validated. Repeated clips/gray cuts may produce artificial events. Subsequent YA-WAMF should consume this project's Frigate API/MQTT over a deliberate private network; do not publish unauthenticated API.

## Switch to a real camera (only after lab checks)

Stop publisher and simulator, keep persistent archive. Ideally make a separate camera name and media directory for real recordings so synthetic footage never contaminates real statistics; the helper currently checks camera name backyard. To use the exact same helper, create a fresh separate Frigate data/media location (stop stack first, copy config into fresh config directory, update .env; never delete lab media), keep camera name backyard. Replace the go2rtc stream source with your private camera RTSP address in persistent config.yml or validated UI. Prefer H264/AAC main stream, stable keyframes, actual microphone enabled; set detect dimensions/fps to an appropriate low-resolution stream if needed. Keep video stream copy; if source audio not AAC use the documented AAC record preset and adjust the restream verification accordingly. Use private site-to-site VPN or equivalent with an authorized camera account; never port-forward RTSP. Remote camera reachability from Docker, encryption, bandwidth, power, clock, weather rating and privacy require actual commissioning. Do not expose credentials in logs or Git.

~~~sh
docker compose --profile replay stop publisher simulator
# Edit config.yml privately and validate it; use separate archive for real site.
docker compose run --rm --no-deps --entrypoint python3 frigate -u -m frigate --validate-config
docker compose up -d mqtt frigate
docker compose restart frigate
docker compose --profile tools run --rm --no-deps tools verify --real
~~~
Verify live view, actual audio, historical playback and longer soak; choose retention from measured bitrate/disk and consent before leaving unattended. A real camera and VPN are not configured by this lab. Do not treat synthetic integration tests as proof of remote availability or winter suitability.

## Stop test services

~~~sh
docker compose --profile replay --profile tools down
~~~
No -v, no deletion of media or config. Only this separate project is stopped. If keeping Frigate running for recording, stop just the replay publisher/simulator when switching sources; never leave continuous test recording unattended without checking storage.

## Troubleshooting

- If validation fails, send the schema error with secrets redacted; don't start the stack in safe mode.
- If no source audio: inspect publisher/simulator logs and the source/check output. If source passes but restream fails, isolate go2rtc. If both pass but historical fails, check Frigate recording configuration, ffmpeg logs and index.
- If historical clips are too short, check recording timestamps, gaps and cache/index delay. Verify server clock.
- If live viewing fails but verify passes, use MSE, test browser codec support and tunnel; do not open additional ports just to fix the preview.
- If host resource limits are hit, stop replay and inspect docker stats; don't disable limits blindly. No hardware acceleration until checked.
