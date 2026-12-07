# Product requirements (keep this short and current)

## User and outcome

Who is the user, what is the **actual** task, and how will they know it worked? Replace this prompt when the new project begins. Avoid technology as a substitute for a user goal.

## First useful journey (starter example)

Visit the application, see the API health result, and retry after a failed connection. Error and partial states must be visible rather than quietly presented as success.

## Acceptance evidence

- `GET /api/health` returns the documented structured response.
- The web client uses the generated FastAPI contract; TypeScript fails when consumed API fields change incompatibly.
- Browser status visibly distinguishes loading, connected, and failure; retry can recover.
- CI verifies the code, the Compose deployment shape, and container-level nginx-to-API integration before publication.

## Out of scope until an actual feature requires it

Database, authentication, payment, background work, scheduling, cloud-specific hosting, generic component frameworks. If introduced, specify actual user behavior, data/permission semantics, failure cases, and a proportional test before adding infrastructure.
