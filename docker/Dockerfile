# syntax=docker/dockerfile:1
# Portable production image. An equivalent, bit-reproducible image is built by Nix: `just nix-docker-build`.

# Frontend build stage (npm, versions pinned by frontend/package-lock.json)
# hadolint ignore=DL3006
FROM node:24-bookworm-slim AS frontend
WORKDIR /opt/openpipe/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Python build stage
# hadolint ignore=DL3006
FROM ghcr.io/astral-sh/uv:0.8 AS uv
FROM python:3.13-bookworm AS builder

# Install UV
COPY --from=uv /uv /bin/uv

# Set environment variables for UV
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /opt/openpipe

COPY ./pyproject.toml ./uv.lock* ./
RUN touch README.md
COPY ./LICENSE ./
COPY ./src ./src/

# Install dependencies and the project using UV
RUN uv sync --frozen --no-group dev --no-group docs

# Final stage
FROM astral/uv:python3.13-trixie AS runtime

RUN groupadd -r openpipe -g 1000 && \
    useradd -u 1000 -r -m -g openpipe openpipe && \
    mkdir /opt/openpipe && chown openpipe:openpipe /opt/openpipe
WORKDIR /opt/openpipe

ENV VIRTUAL_ENV=/opt/openpipe/.venv \
    PATH="/opt/openpipe/.venv/bin:$PATH" \
    OPENPIPE_ENV=prod \
    OPENPIPE_SERVICE__FRONTEND_DIR=/opt/openpipe/frontend

COPY --from=builder --chown=openpipe:openpipe ${VIRTUAL_ENV} ${VIRTUAL_ENV}
COPY --from=builder --chown=openpipe:openpipe /opt/openpipe/src ./src
COPY --from=frontend --chown=openpipe:openpipe /opt/openpipe/frontend/dist ./frontend

EXPOSE 1234/tcp
USER openpipe
ENTRYPOINT ["/bin/bash", "-c"]

CMD ["uvicorn --host=0.0.0.0 --port=1234 openpipe.app:app"]

ARG VERSION
ARG REVISION
ARG BUILD_DATE

LABEL org.opencontainers.image.created="${BUILD_DATE}" \
  org.opencontainers.image.authors='greg0109 <greg.rabago@gmail.com>' \
  org.opencontainers.image.version="${VERSION}" \
  org.opencontainers.image.revision="${REVISION}" \
  org.opencontainers.image.title='openpipe' \
  org.opencontainers.image.description='Run your Github/Gitlab CI/CD Pipelines locally with ease!'
