"""Domain exceptions raised by services and mapped to HTTP responses in routers."""

from __future__ import annotations


class CustomsRagError(Exception):
    """Base class for every domain exception in this project."""


class DependencyUnavailableError(CustomsRagError):
    """A hard dependency (database, Redis) did not answer within the probe timeout."""
