"""Domain errors, mapped to HTTP status codes by the API layer."""


class OpenPipeError(Exception):
    """Base class for every expected, user-facing error."""

    status_code = 400

    def __init__(self, message: str) -> None:
        """Keep the human readable ``message`` as ``detail``."""
        super().__init__(message)
        self.detail = message


class NotFoundError(OpenPipeError):
    """The requested resource does not exist."""

    status_code = 404


class ConflictError(OpenPipeError):
    """The request conflicts with the current state (locked setting, finished run...)."""

    status_code = 409


class ValidationFailedError(OpenPipeError):
    """The request body is well formed but semantically invalid."""

    status_code = 422


class SourceError(OpenPipeError):
    """A repository or local path could not be fetched, validated or read."""

    status_code = 422


class PathNotAllowedError(SourceError):
    """A local path lies outside the configured ``paths.local_roots``."""

    status_code = 403
