# Configure and use this GitHub template

The source repository is `gr812b/fullstack-template`. Its code has been pushed, but enabling GitHub's template flag is a separate repository setting.

## One-time source repository setting

Open **Settings → General → Template repository** in the source repository and enable it. GitHub will show **Use this template** on the repository's main page.

## Each new project

1. Choose **Use this template → Create a new repository** and clone the new repository.
2. Run `python scripts/init_project.py` (it detects the GitHub `origin`), or supply `--owner` and `--repo`. Review the generated, Git-ignored `.env`.
3. Run `cd frontend && npm ci`; the template includes a lockfile and the initializer adjusts both package and lockfile names. Commit the initializer changes.
4. Let PR CI validate changes. A push to the new repo's `main` validates, builds, smoke-tests, and publishes paired API/web images to GHCR.
5. On the server, place only `docker-compose.yaml` and `.env` in the project's Compose folder, authorize GHCR pulls if the images are private, and use the existing Caddy network.

## Important boundaries

Template copies don't inherit future source-template changes, repository secrets, branch protection, or settings automatically. Configure the new project's protections and GHCR package permissions. Keep long-lived shared code in versioned packages only when justified by real reuse; see [REUSE.md](REUSE.md).
