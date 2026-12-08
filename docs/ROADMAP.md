# Current status / next work

- [x] Template copied; Perch identity and project requirements.
- [x] Bounded local/RTSP capture CLI and media metadata (implementation).
- [x] Model/dataset research and CPU benchmark harness (actual ML runs pending).
- [x] Add opt-in containerized CPU analysis and simulated camera profile; build/runtime verification tracked separately.
- [ ] Validate baseline locally or in a deliberate manual CI run; exercise real FFmpeg tests.
- [x] Implement bounded file/RTSP analysis CLI, clip-local tracking, optional BioCLIP and BirdNET adapters, review artifacts, and simulator recipe (actual model and RTSP runs pending).
- [ ] Run small annotated detector experiments on existing footage; compare full-frame/tiled and CPU runtimes.
- [ ] Implement visual tracking/classification and separate BirdNET acoustic events; measure errors.
- [ ] Implement continuous recording, gap tracking, retention, reconnects, and private transport.
- [ ] Rehearse integration with replayed files and a local RTSP simulator, including interruptions and audio/no-audio inputs.
- [ ] Implement persistence, review, authenticated playback and statistics once inference outputs are established.
- [ ] Prepare recipient-friendly commissioning: camera setup instructions, secure network setup, diagnostic checks, remote configuration and visible disconnected/unverified states.
- [ ] First physical installation at recipient site: verify actual focus, field of view, weather suitability, Wi-Fi, RTSP/audio and secure transport; run a soak test and annotate real footage.
- [ ] Evaluate real-world accuracy; individual recognition remains experimental.

The camera will not be available for physical testing before gifting. Develop and rehearse with existing licensed footage and simulated streams first; keep first-install validation explicit and do not require the recipient to debug the software. No production exposure before authentication and storage safeguards exist. Synthetic tests and public datasets do not establish actual yard performance.
