---
name: openpipe-api
description: Add or change HTTP endpoints of OpenPipe (FastAPI) - routing, settings, logging, OpenAPI design-first docs and BDD tests.
---

# API development

- App: `src/openpipe/app.py`. Routes live on the `api` router (prefix `/api`, so the frontend can proxy and Nix/Docker can serve the SPA from `/`); `GET /alive` is the health check.
- Settings: `src/openpipe/config/settings.yml` (Dynaconf). Override with `OPENPIPE_SECTION__KEY` env vars; environment switch `OPENPIPE_ENV`.
- Design first: describe the endpoint in `docs/references/design/api/openapi-design.yml`, implement, then `just docs` regenerates the implemented spec.
- Tests: write a Gherkin scenario in `tests/medium/*.feature`, steps in the matching `test_*.py` (pytest-bdd), unit logic in `tests/small`.
- Logging: `logger = logging.getLogger(__name__)`; `logger.info("event_name", extra={...})`.

## Checklist for a new endpoint

1. Design in OpenAPI -> 2. feature file -> 3. implementation -> 4. `just test` -> 5. `just lint` -> 6. `just docs` -> 7. `just skills-check`.
