# Product requirements

Perch is a self-hosted observatory for a private backyard: review bird activity and learn which species visit, when and how often, without paying for mandatory cloud inference.

## First useful journey

Capture a bounded recording from a local video or private RTSP source with native video and optional audio. Review the recording and metadata locally. Clearly report failures; do not publish partial captures as successful.

## Subsequent journeys

- Live/recorded video with camera uptime, gaps and observation zones.
- Visual detection and within-visit tracking; species candidates with model/version/confidence.
- Separate BirdNET acoustic events (location unknown unless separately established). Coincident species detections are supporting evidence, not proof of identity or a backyard visit.
- Reviewable source clips, species profiles and statistics normalized by observation effort.
- Manual review of detections AND sampled non-detections; document precision, recall and species/conditions.
- Experimental persistent identities with unknown/new candidate and correction; never equate identities with population counts without validation.

## Constraints

One powered outdoor 4K optical-zoom Wi-Fi camera initially; remote self-hosted processing. No mandatory paid service. Choose secure remote transport after network tests. Authentication required before any remote dashboard access. Do not publish raw ambient audio by default; minimize incidental speech and avoid neighbouring property in the field of view. No credentials, private recordings or exact site details in Git. Preserve original evidence for reprocessing within an explicit retention policy; do not silently fabricate timestamps, gaps or counts.
