# Contributing

Thanks for helping improve Andiamo. This guide covers how to set up, what to run
before you open a pull request, and the few constraints that are specific to
this repository.

## A note on how this repo is published

This public repository is **generated from a private development repo through a
sanitized export pipeline**. Two practical consequences:

- Accepted changes are reconciled back into the private source by the
  maintainer, so keep pull requests focused and easy to port.
- The public surface must stay free of private data. CI enforces this (see
  [Privacy and secrets](#privacy-and-secrets)), and so will review.

## Development setup

Follow the [Quickstart](docs/quickstart.md). For contribution work you usually
do **not** need provider keys or a deploy — the no-key path builds the backend
and app and runs the full test suite locally.

## Checks to run before a PR

Mirror what CI runs (`.github/workflows/ci.yml`); all of it must pass.

**Backend (Python 3.13):**

```bash
pip install -r translation_helper/requirements-dev.txt
pytest translation_helper -q
```

**App (Node 22):**

```bash
cd app
npm ci
npm test -- --runInBand
npm audit --audit-level high
```

**Lint / format (ruff):** the lint job checks a specific set of files; match its
style if you touch them:

```bash
pip install ruff
ruff check  translation_helper/test_public_quickstart.py translation_helper/server_auth.py translation_helper/server_request_policy.py
ruff format --check  translation_helper/test_public_quickstart.py translation_helper/server_auth.py translation_helper/server_request_policy.py
```

New Python code should carry type hints and pass `ruff format`; new tests use
`pytest` with descriptive `test_<what>_<condition>` names.

## Privacy and secrets

CI runs a **privacy scan** and **gitleaks**, and they will fail the build. Never
commit:

- Secrets or API keys of any kind.
- A real deployed backend host (`*.fly.dev`) — use `localhost:8080` or a
  `<your-app>.fly.dev` placeholder in docs and examples.
- Personal learner data, real email addresses, private bundle identifiers, or
  absolute home paths.

Public examples should always point at `http://localhost:8080` or example
domains.

## Branches and commits

- Branch names: `feature/*`, `fix/*`, `docs/*`, `refactor/*`, `test/*`.
- Commit subjects: `type(scope): subject` — `feat`, `fix`, `docs`, `style`,
  `refactor`, `test`, `chore`.
- One topic per pull request.

## Submitting

1. Open or reference a GitHub Issue describing the bug or proposal.
2. Push your branch and open a PR against `main` with a clear description and
   green CI.
3. Be ready to iterate — and remember the change may be ported into the private
   source, so smaller and well-scoped is better.

Use GitHub Issues for bug reports and feature proposals.
