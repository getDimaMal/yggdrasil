"""Compatibility constructor for owner commands; use compose_owner for new callers."""

from pipeline_composition import compose_owner as OwnerController

__all__ = ["OwnerController"]
