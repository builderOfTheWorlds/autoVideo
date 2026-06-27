"""Centralized logging configuration for autoVideo.

Provides a single ``get_logger`` helper so every module logs in a consistent
structured-ish format. Adds a custom TRACE level (below DEBUG) per project
logging conventions.
"""
from __future__ import annotations

import io
import logging
import sys

TRACE_LEVEL = 5
logging.addLevelName(TRACE_LEVEL, "TRACE")


def _trace(self: logging.Logger, message: str, *args, **kwargs) -> None:
    if self.isEnabledFor(TRACE_LEVEL):
        self._log(TRACE_LEVEL, message, args, **kwargs)


logging.Logger.trace = _trace  # type: ignore[attr-defined]

_CONFIGURED = False
_FORMATTER = logging.Formatter(
    "%(asctime)s %(levelname)-5s [%(name)s] %(message)s",
    datefmt="%H:%M:%S",
)


def configure(level: str = "INFO") -> None:
    """Configure root logging once. Safe to call multiple times."""
    global _CONFIGURED
    if _CONFIGURED:
        return
    numeric = TRACE_LEVEL if level.upper() == "TRACE" else getattr(
        logging, level.upper(), logging.INFO
    )
    # Wrap stdout in a UTF-8 stream so filenames/text with emoji don't crash
    # the handler on Windows terminals that default to cp1252.
    if hasattr(sys.stdout, "buffer"):
        stream = io.TextIOWrapper(
            sys.stdout.buffer, encoding="utf-8", errors="backslashreplace",
            line_buffering=True,
        )
    else:
        stream = sys.stdout
    handler = logging.StreamHandler(stream)
    handler.setFormatter(_FORMATTER)
    root = logging.getLogger()
    root.setLevel(numeric)
    root.addHandler(handler)
    _CONFIGURED = True


def add_file_handler(path) -> logging.Handler:
    """Tee logging to a file (e.g. the per-run output folder).

    Args:
        path: destination log file path.

    Returns:
        The handler that was added (so callers can remove it when the run ends).
    """
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(_FORMATTER)
    logging.getLogger().addHandler(handler)
    return handler


def remove_handler(handler: logging.Handler) -> None:
    """Detach and close a handler previously added with ``add_file_handler``."""
    logging.getLogger().removeHandler(handler)
    handler.close()


def get_logger(name: str) -> logging.Logger:
    """Return a module logger. Call ``configure`` once at startup first."""
    return logging.getLogger(name)
