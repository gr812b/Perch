# Agent entrypoint (also for humans)

Build the **requested outcome**, not adjacent infrastructure. Inspect current source, tests, Git state and relevant PRs before trusting an old plan. Read only the docs needed for this task: `docs/REQUIREMENTS.md` (outcome), `docs/ARCHITECTURE.md` (ownership), `docs/OPERATIONS.md` (deployment), `docs/DECISIONS.md` (lasting tradeoffs). `README.md` is the human quickstart.

## Non-negotiable boundaries

- Deliver the smallest coherent working change, then verify the user-facing path. Don't invent frameworks, distributed services, compatibility shims, mandatory documents, or extra review gates without a real need. Continue through routine implementation decisions.
- Keep each concern in its owning feature/layer: FastAPI owns the API and domain rules; the frontend owns interactions. **Never hand-copy backend DTOs to TypeScript:** the typed client consumes automatically generated OpenAPI types via `npm run generate:api` / `npm run check`.
- Don't hide failures, fabricate missing data, silently promote an inference into fact, or overclaim what tests established. Model meaningful draft/saved, observed/inferred, valid/invalid, loading/error states explicitly when relevant.
- Preserve valuable Git history, source evidence and user data. Never force-push, discard unrelated work, reset production volumes or rewrite deployed migrations without explicit authorization. Keep credentials out of Git; permissions belong to enforcing services/OS, not agent prose.
- Production remains **two files**, `docker-compose.yaml` (pull-only GHCR images) and `.env`, attached to an existing Caddy network. Development builds are separate. DB/auth/workers are opt-in with real migration, backup and access guarantees if added.
- Keep UI task-oriented and responsive; meaningful feedback beats decorative copy or extra screens. Prefer direct, locally understandable code over implicit side effects. Update only docs whose facts changed; leave short verifiable handoffs for multi-session work.

## Tests that earn their place

Prefer a **small, durable suite** covering actual user journeys and consequential integration boundaries. Write focused tests freely while developing, but do not automatically retain one permanent unit test per feature, helper or bug. Keep a test when it guards a meaningful failure mode not cheaply covered elsewhere; consolidate or retire redundant, brittle or low-value tests. Prefer a few representative end-to-end flows over large mock-heavy suites, while using small unit/contract tests for difficult algorithms and critical invariants. Keep routine CI fast; expensive or infrequent checks should be separately runnable. GitHub Actions is manual-only: batch meaningful changes, prefer local checks, dispatch backend-only or full CI selectively, and publish containers explicitly from main. Ordinary pushes and PRs must not trigger CI. The sole push exception is an intentional change to .github/release-request on main, used as an explicit release request when workflow dispatch is unavailable. Never update that marker casually or dispatch a release just to check formatting. Do not download ML models/datasets in CI.

## Normal verification

- Backend: `ruff check backend && ruff format --check backend && pytest backend/tests` (install `./backend[dev]` first).
- Frontend: `cd frontend && npm run check` (install dependencies with `npm ci`; generated contracts are untracked).
- Compose: `docker compose --env-file .env.example -f docker-compose.yaml config --quiet` and `docker compose -f compose.dev.yaml config --quiet`.
- For consequential behavior, run the applicable real integration/E2E check. Report which checks ran, what failed, and what wasn't tested. Green CI is not proof of field validation.

For brief handoff expectations see `docs/WORKFLOW.md`. These instructions are guardrails, not permission to expand scope or take unapproved destructive actions.
