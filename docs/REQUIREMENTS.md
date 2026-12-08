# Product requirements

## The gift

Perch is a private, subscription-free backyard wildlife observatory for a nontechnical recipient. It must be enjoyable and useful even if the research stops tomorrow. The owner should open a responsive website, sign in and enjoy their wildlife, without managing Docker, VPNs, cameras, models or storage. Administrative and experimental tools are separate from everyday use.

The initial product:
- Live high-quality camera video and sound, obvious offline/reconnecting state.
- A wildlife journal with real photos, playable encounter clips, species, arrival time and estimated duration; birds first, squirrels also desired.
- Browse by date and species, favorites, species information and new-species notifications (opt-in).
- Daily and longer-term activity, frequent visitors, species diversity and time spent visiting, with observation effort and gaps visible.
- Separate heard-bird journal from acoustic recognition. A call is not proof of a visible visit or a particular caller.
- Simple mobile-first navigation (Today, Live, Journal, Explore as a design starting point). Nature-journal aesthetic rather than security-camera dashboard; use actual encounter media, not stock photos masquerading as evidence. Straightforward settings and a correction/unknown workflow.
- Secure private access, sensible retention, clear errors and no maintenance burden for the recipient.

Personal identity across visits, spatial heatmaps, advanced behavior and ecological inference are valuable extensions, not release blockers.

## Provisional acceptance criteria

These are engineering objectives, not demonstrated performance or guarantees. Agree the observation zone, visibility/size threshold, minimum visit duration and matching rules before scoring. Report results stratified by size, illumination, species, occlusion and visit length; do not silently exclude hard cases.

| Metric | Initial objective |
|---|---|
| Recording availability | >=99% of scheduled observation time |
| Recovery after network returns | <=60 seconds |
| Visual encounter recall | >=90% (95% research stretch) |
| Visual encounter precision | >=95% |
| Accepted species identification precision | >=95% |
| Correctly identified fraction of detected true visits | >=80% (report unknowns separately) |
| Journal delay after encounter ends | <=60 seconds desirable |
| Absolute visit duration error | median <=2 seconds desirable; also report bias and tails |
| Recipient experience | complete live view, journal, clip playback, search and favorites on phone without technical intervention |

Test on labeled representative video, including random negative intervals, and report sample sizes and uncertainty. Simulated footage establishes integration, not field accuracy. Verify installation and field performance before claiming readiness against these targets.

## Constraints

One powered outdoor 4K optical-zoom fixed camera with microphone, remote self-hosted processing. Real camera unavailable before gifting; rehearse everything practical using licensed replay footage. Select weather-rated hardware, verify cold-weather specification, optics and network at commissioning. No mandatory paid inference service. Private encrypted remote transport, no public camera endpoints, authenticated and authorized media access. Obtain recording owner's consent, minimize neighboring property and incidental speech, never publish private footage or exact site details in Git. Preserve evidence within agreed retention and distinguish missing data from zero observations.
