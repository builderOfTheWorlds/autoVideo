"""Pluggable text-to-speech backends."""
from .narrator import Narration, synthesize

__all__ = ["Narration", "synthesize"]
