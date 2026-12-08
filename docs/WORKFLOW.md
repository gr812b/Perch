# Making reliable changes (human or agent)

Keep this operational, not ceremonial. A small fix doesn't need a new plan document.

1. **Locate the real outcome.** Read the relevant part of `docs/REQUIREMENTS.md` and inspect current source, Git state, tests and active work. Stale notes are navigation, not proof. Resist adjacent scope and hypothetical infrastructure.
2. **Change the owning layer.** Favor a bounded vertical slice and explicit control flow; don't introduce duplicate DTOs, covert hooks, new services, or broad compatibility shims to avoid fixing the source. Prefer known libraries for generic problems and focused domain code for unique problems.
3. **Test the claim, not every implementation detail.** Use temporary focused tests while iterating. Keep a deliberately small permanent suite of meaningful invariants and representative user-flow/integration tests; don't automatically add a unit test for each change. Prefer real browser/API journeys where they provide more confidence than mock-heavy tests. Consolidate or retire redundant coverage. CI exercises a real nginx → API HTTP path before publishing. Synthetic tests do not prove physical validation or production readiness.
4. **Preserve evidence and agency.** Don't silently fabricate missing values, hide errors, change permissions, reset data, rewrite Git history, or mutate production. When adding persistent state, define safe upgrades and tested restore. Request approval for material new scope, privileges and destructive operations—not routine implementation details.
5. **Leave a short useful handoff.** In the PR/issue or brief roadmap: intended outcome, actual changes, commands/results, what isn't verified, and the next action. Update docs only if the source of truth changes. Don't paste a chronological transcript into the root or create competing current-status documents.

## Test suite maintenance

A new test is not automatically a lifetime commitment. Retain it if it protects a high-impact regression, a difficult algorithm/invariant, or a user journey the suite doesn't already cover. Merge overlapping cases; delete fragile implementation-coupled tests once a better user-flow check supersedes them. Browser E2E is usually slower and can be flaky, so cover a few critical journeys rather than every permutation. GitHub Actions is on-demand only (a deliberate change to .github/release-request on main is an explicit alternate release trigger). Formatting is advisory in Actions; lint, tests and release smoke checks are required. Run local checks during iteration, dispatch backend-only CI for a meaningful backend checkpoint or full CI for cross-layer changes, and dispatch publishing on main only when a release is wanted. Never dispatch both full CI and publishing unnecessarily: publishing already calls full CI. No model downloads, training or dataset benchmarks on hosted Actions.

For Docker-only build-and-serve checks, `docker compose -f compose.dev.yaml up --build` provides the entire application at `http://localhost:8080`, with no host Python or Node required. For rapid source hot reload use the two local terminals in `README.md`; the current Docker development stack is intentionally production-like rather than a hot-reload environment.

## Commands that constitute the normal local feedback loop

```sh
python -m pip install -e './backend[dev]'
ruff check backend && ruff format --check backend && pytest backend/tests
cd frontend && npm ci && npm run check
# from repo root:
docker compose --env-file .env.example -f docker-compose.yaml config --quiet
docker compose -f compose.dev.yaml config --quiet
```

For UI changes, additionally try the journey in a browser when possible. Report exactly what was and wasn't exercised; a green CI run is not a claim of end-user, security, migration or physical-world validation.
