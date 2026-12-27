"""TTY-safe W.A.L.T.E.R. terminal greeting."""

from __future__ import annotations

import os
import re
from typing import TextIO

BLUE = "\x1b[1;38;2;0;87;183m"
YELLOW = "\x1b[1;38;2;255;215;0m"
RESET = "\x1b[0m"
ANSI_PATTERN = re.compile(r"\x1b\[[0-9;]*m")


def _disabled(environ: dict[str, str] | os._Environ[str]) -> bool:
    return environ.get("WALTER_NO_BANNER") == "1"


def _color_enabled(
    color: bool | None,
    stream: TextIO | None,
    environ: dict[str, str] | os._Environ[str],
) -> bool:
    if stream is not None:
        try:
            if not stream.isatty():
                return False
        except (AttributeError, OSError, ValueError):
            return False
    if not color and color is not None:
        return False
    if "NO_COLOR" in environ or environ.get("TERM") == "dumb":
        return False
    if color is True:
        return True
    return stream is not None


def strip_ansi(value: str) -> str:
    """Remove ANSI Select Graphic Rendition sequences from text."""
    return ANSI_PATTERN.sub("", value)


def render_banner(
    color: bool | None = None,
    port: int = 43871,
    *,
    stream: TextIO | None = None,
    environ: dict[str, str] | os._Environ[str] | None = None,
) -> str:
    """Render the compact ASCII greeting, or an empty string when disabled."""
    environment = os.environ if environ is None else environ
    if _disabled(environment):
        return ""

    blue = BLUE if _color_enabled(color, stream, environment) else ""
    yellow = YELLOW if _color_enabled(color, stream, environment) else ""
    reset = RESET if blue or yellow else ""
    lines = [
        f"    \\\\        {blue}//{reset}   W.A.L.T.E.R.",
        f"     \\\\  /\\  {blue}//{reset}    Engineer-first | Live FreeCAD",
        f"      \\\\//\\\\{yellow}//{reset}     Local MCP | 127.0.0.1:{port}",
        f"       \\/  \\{yellow}/{reset}      Made in Ukraine",
    ]
    return "\n".join(lines)


def write_banner(
    stream: TextIO,
    *,
    enabled: bool = True,
    color: bool | None = None,
    port: int = 43871,
    environ: dict[str, str] | os._Environ[str] | None = None,
) -> bool:
    """Write a banner when enabled and the target is an interactive TTY."""
    if not enabled:
        return False
    environment = os.environ if environ is None else environ
    if _disabled(environment):
        return False
    try:
        if not stream.isatty():
            return False
    except (AttributeError, OSError, ValueError):
        return False
    rendered = render_banner(color, port, stream=stream, environ=environment)
    if not rendered:
        return False
    stream.write(rendered + "\n\n")
    stream.flush()
    return True
