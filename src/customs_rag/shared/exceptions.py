"""Domain exceptions raised by services and mapped to HTTP responses in routers."""

from __future__ import annotations


class CustomsRagError(Exception):
    """Base class for every domain exception in this project."""


class DependencyUnavailableError(CustomsRagError):
    """A hard dependency (database, Redis) did not answer within the probe timeout."""


class NotFoundError(CustomsRagError):
    """A requested resource does not exist."""


class QueryTooShortError(CustomsRagError):
    """The normalized query has fewer visible characters than the minimum."""

    def __init__(self, min_chars: int = 10) -> None:
        self.min_chars = min_chars
        super().__init__(f"query must have at least {min_chars} visible characters")


class OutOfScopeError(CustomsRagError):
    """The request is not a customs product-classification request (plan §4.14)."""

    def __init__(self, reason_code: str = "other_domain") -> None:
        self.reason_code = reason_code
        super().__init__("request is out of scope")


class LLMUnavailableError(CustomsRagError):
    """No LLM provider could answer (primary and fallback both failed)."""


class EmbedderError(CustomsRagError):
    """The embedding provider failed."""


class ValidationFailedError(CustomsRagError):
    """A pipeline validation gate rejected the input."""


class RetrievalUnavailableError(CustomsRagError):
    """The vector store or searcher failed."""
