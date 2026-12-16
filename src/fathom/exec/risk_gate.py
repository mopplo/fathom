"""Backward-compatible re-export. New code should import fathom.portfolio.risk."""

from fathom.portfolio.risk import MAX_QUOTE_AGE_S, check

__all__ = ["MAX_QUOTE_AGE_S", "check"]
