"""Pluggable decision strategies for clip selection.

``segment_decider`` chooses WHERE to cut within each source video.
``order_decider`` chooses the ORDER clips appear in the final video.
"""
from .clip_spec import ClipSpec
from .order_decider import order_clips
from .segment_decider import select_segments

__all__ = ["ClipSpec", "select_segments", "order_clips"]
