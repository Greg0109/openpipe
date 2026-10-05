# syntax=docker/dockerfile:1
# Portable build of the OpenPipe image: needs only Docker on the host (Linux or macOS, x86_64 or arm64).
# Nix does the real work inside the first stage, so the result has the same contents and runtime behaviour as the
# Nix-built image (`just nix-docker-load`): server, CLI, act, gitlab-ci-local, git, docker engine, entrypoint.

# Stage 1: build the root file system closure with Nix (flakes enabled)
FROM nixos/nix:2.31.2 AS build
RUN printf 'experimental-features = nix-command flakes\nsandbox = false\nfilter-syscalls = false\n' >> /etc/nix/nix.conf
WORKDIR /src
COPY . .
# Flakes only see git-tracked files: inside the build context there is no .git, so Nix treats the directory as a plain path.
# hadolint ignore=SC2046
RUN nix build .#rootfs --out-link /rootfs --print-build-logs \
 && mkdir -p /out/nix/store /out/etc /out/usr \
 && cp -a $(nix-store --query --requisites /rootfs) /out/nix/store/ \
 && target="$(readlink -f /rootfs)" \
 && ln -s "$target/bin" /out/bin \
 && cp -a "$target/etc/." /out/etc/ \
 && ln -s "$target/usr/bin" /out/usr/bin \
 && mkdir -p /out/tmp && chmod 1777 /out/tmp \
 && mkdir -p /out/var/run /out/var/lib/docker /out/data/state /out/data/workspace /out/data/home /out/projects /out/root

# Stage 2: nothing but the closure
FROM scratch AS runtime
COPY --from=build /out/ /

ARG VERSION=dev
ARG REVISION=unknown
ARG BUILD_DATE=unknown

ENV PATH=/bin:/usr/bin \
    HOME=/data/home \
    SSL_CERT_FILE=/etc/ssl/certs/ca-bundle.crt \
    NIX_SSL_CERT_FILE=/etc/ssl/certs/ca-bundle.crt \
    GIT_SSL_CAINFO=/etc/ssl/certs/ca-bundle.crt \
    OPENPIPE_ENV=prod \
    OPENPIPE_PATHS__DATA_DIR=/data

# dockerd needs root (and a privileged container); socket mode works as root too.
# hadolint ignore=DL3002
USER 0:0
WORKDIR /data
VOLUME ["/data", "/var/lib/docker", "/projects"]
EXPOSE 1234/tcp
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD ["curl", "-fsS", "http://localhost:1234/alive"]
ENTRYPOINT ["/bin/openpipe-entrypoint"]

LABEL org.opencontainers.image.created="${BUILD_DATE}" \
  org.opencontainers.image.authors='greg0109 <greg.rabago@gmail.com>' \
  org.opencontainers.image.version="${VERSION}" \
  org.opencontainers.image.revision="${REVISION}" \
  org.opencontainers.image.title='openpipe' \
  org.opencontainers.image.description='Run your Github/Gitlab CI/CD Pipelines locally with ease!'
