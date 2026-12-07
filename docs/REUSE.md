# Template versus shared code

A template answers **how a new repo starts**. It does not provide live sharing of code or propagate fixes to generated repos. Preserve that distinction.

**Good template material:** folder structure; React/Vite/Mantine wiring; typed API client boundary; build and smoke-test workflows; Compose/Caddy plumbing; CI checks; concise requirements and agent guidance.

**Potential shared packages later:** tested, stable generic Python functionality used by more than one app; repeated React controls and hooks; reusable GitHub workflows with well-defined inputs. Package and version those only after two real consumers justify an abstraction; changing a common package then requires explicit updates and tests in each consumer.

**Keep local to each project:** business/domain models, auth choices, data migrations, user workflows, images/design identity, custom infrastructure and security assumptions.

A sensible sequence: first, standardize the template. After you have created two or three new repos from it, audit what was actually duplicated, and extract only the parts that genuinely evolve together. Don't publish a universal kitchen-sink library prematurely.
