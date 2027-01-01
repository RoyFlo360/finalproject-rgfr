"""Dependency resolution helper.

FastAPI 0.168 treats an override ``lambda value=value: value`` as a dependency
with a default parameter and deep-copies the default, so overridden singletons
arrive as copies (losing call counters and in-memory state). ``resolve(factory)``
invokes the registered override (or the factory) directly, keeping identity.
"""

from __future__ import annotations

from typing import Any

from fastapi import Depends, Request


def resolve(factory: Any) -> Any:
    """Return a ``Depends`` that resolves ``factory`` through the app overrides."""

    def _dependency(request: Request) -> Any:
        provider = request.app.dependency_overrides.get(factory, factory)
        return provider()

    _dependency.__name__ = f"resolve_{getattr(factory, '__name__', 'dependency')}"
    return Depends(_dependency)
