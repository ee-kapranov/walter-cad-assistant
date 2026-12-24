"""Shared formatting for W.A.L.T.E.R. command-line help."""

from __future__ import annotations

import argparse


class WalterHelpFormatter(argparse.RawDescriptionHelpFormatter):
    """Preserve multiline descriptions and examples in --help output."""
