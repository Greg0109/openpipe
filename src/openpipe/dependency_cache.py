"""Keep package-manager download caches between jobs (every job starts in a fresh container and reinstalls)."""

VOLUME_PREFIX = "openpipe-cache"

# docker named volume suffix -> cache directory of root in the job container. Only download caches: a shared
# virtualenv or node_modules would race when jobs run at the same time.
CACHE_DIRECTORIES = {
    "pip": "/root/.cache/pip",
    "uv": "/root/.cache/uv",
    "poetry-cache": "/root/.cache/pypoetry/cache",
    "poetry-artifacts": "/root/.cache/pypoetry/artifacts",
    "npm": "/root/.npm",
    "pnpm": "/root/.local/share/pnpm/store",
}


def cache_mounts() -> list[str]:
    """Return the ``-v volume:path`` docker flags that mount the dependency caches."""
    return [f"-v {VOLUME_PREFIX}-{name}:{path}" for name, path in CACHE_DIRECTORIES.items()]
