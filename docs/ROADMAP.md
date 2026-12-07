# Current status / next work

This is a *small snapshot*, not a second issue tracker. Check actual code, PRs and workflow results for current reality.

## Template baseline

- [x] Backend-owned OpenAPI, frontend-generated types, and typed API call
- [x] Feature-oriented sample in both layers with visible success/failure/retry
- [x] Python tests, frontend interaction tests and production HTTP smoke gate
- [x] Pull-only matched GHCR release Compose; no required stateful services
- [x] Concise agent entrypoint, requirements/architecture/operations/decision docs

## Project creation checklist

- [ ] Run `scripts/init_project.py` and review ignored `.env`.
- [ ] Replace the placeholder outcome in `docs/REQUIREMENTS.md`.
- [ ] Run actual tests and GitHub Actions for the new repository.
- [ ] If deploying: pin matching SHA images, connect Caddy, verify the real endpoint.

If the project spans many sessions, track active work in its issue/PR. Add a brief next step here only when that genuinely helps continuation.
