"""Discovery source adapters. Each returns a list of JobIn; none uses Claude."""
from .ats import AshbySource, GreenhouseSource, LeverSource, SmartRecruitersSource
from .base import Source, build_sources

__all__ = ["Source", "build_sources", "GreenhouseSource", "LeverSource", "AshbySource", "SmartRecruitersSource"]
