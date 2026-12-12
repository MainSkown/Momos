# Contributing to Momos

Thanks for your interest in contributing to Momos. This document covers how to set up a development environment, how the test suites work, and what to expect from the review process.

Momos is a self-hosted, AI-assisted penetration testing platform: a Python/FastAPI/LangGraph backend under `backend/` and a Vue 3 dashboard under `dashboard/`. Please also read the [legal notice in the README](README.md#legal-notice) — Momos drives real tools against real targets, so authorized-use-only applies to development and testing as much as to normal use.

## Before you start: plan non-trivial changes first

A one-line fix or a typo can go straight to a pull request. Anything bigger — a new endpoint, agent tool, or dashboard component, a schema change, or a design choice that isn't already settled — should start as a GitHub issue or a discussion on an existing one, describing the approach, *before* you put significant work into it. This avoids a large PR landing that conflicts with an approach a maintainer already has in mind, or duplicates work someone else is doing.

If you're not sure whether your change counts as "non-trivial," err on the side of opening an issue first; it's cheaper than reworking a finished PR.

## Development environment

Setup is covered in the README's [Development section](README.md#development). In short:

```bash
sudo docker compose -f docker-compose.yml -f docker-compose.dev.yml up --watch
```

This starts the full stack with hot-reloading for both the dashboard and the backend, and exposes:

- Dashboard (Vite dev server): `http://localhost:5173`
- Backend API: `http://localhost:8000`
- PostgreSQL: `localhost:5432`

The `backend/` directory uses [uv](https://github.com/astral-sh/uv) for Python dependency management; `dashboard/` uses Yarn. See the README for prerequisites (Docker, Docker Compose, and an `.env` file copied from `.env.example`).

## Tests before implementation

Every unit of behavior gets a test *before* the code that implements it: a new endpoint, agent tool, LangGraph node, Pinia store action, composable, or component. Write the test against the interface you want, watch it fail for the right reason, then write the minimum code to pass it. A bug fix starts the same way, with a regression test that reproduces the bug and fails before you touch the fix.

A test has to be able to fail, or it isn't proving anything. Avoid:

- asserting a mock's own scripted return value,
- catching and swallowing an exception the test should be failing on,
- mocking the very thing the test is meant to exercise.

Pick the cheapest test that would actually catch the bug — a unit test over an integration test when a unit test proves the same thing.

### Running the backend tests

From `backend/`:

```bash
uv run pytest
```

Tests marked `live_tools` need Docker and real tool containers and are **excluded by default**. Only run them explicitly, and only when your change touches real tool execution (nmap, hydra, gobuster, etc.):

```bash
uv run pytest -m live_tools
```

See [docs/testing-plan.md](docs/testing-plan.md) for how the suite is laid out (unit vs. integration, fixtures, markers).

### Running the dashboard tests

From `dashboard/`:

```bash
yarn test
yarn type-check
```

Both must pass for any change that touches store/composable/component code.

## Code style: self-documenting over commented

Favor clear naming and small, single-purpose functions over comments that restate what the code does. A comment is worth adding only when the code itself can't express the reason: a workaround for a library or Docker quirk, a non-obvious ordering requirement, or a deliberately skipped edge case. Don't leave commented-out code in a PR — git history already has it.

## No duplication

Before adding a new helper, component, composable, or CSS class, check whether one already exists that does this (or almost does). Shared concepts — status enums, model catalogues, tool lists, settings — should be defined once and referenced everywhere, not hand-copied between the backend and the dashboard or between components.

## Visual review for dashboard changes

Any change to the dashboard that affects layout, spacing, color, or interaction state (not a pure logic change with no visual effect) should include screenshots in the pull request description, covering the states the change touches: default, hover/focus where relevant, loading, empty, and error. This lets reviewers see the actual result rather than just the diff.

## Workflow

1. Fork the repository (or create a feature branch if you have write access).
2. Make your change in small, descriptive commits.
3. Make sure `uv run pytest` (backend) and `yarn test` + `yarn type-check` (dashboard) pass for anything you touched.
4. Open a pull request against `main`, describing what changed and why, linking the issue/discussion from the planning step if there was one, and including screenshots for any visual change.
5. Respond to review. Reviewers will be checking for the points above: was this planned for non-trivial changes, do tests exist and actually exercise the behavior (not just pass trivially), is the code readable without needing comments to explain what it does, is there duplicated logic that should be shared, and — for UI changes — do the screenshots show the affected states cleanly.

## Reporting security issues

Security vulnerabilities in Momos itself (not findings about a target you scanned) should go through [SECURITY.md](SECURITY.md), not a public issue or PR.
