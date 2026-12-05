from __future__ import annotations

import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_gui_entrypoints_are_headless_safe() -> None:
    init_gui = importlib.import_module("walter_bridge.InitGui")
    panel = importlib.import_module("walter_bridge.panel")
    assert init_gui.__name__ == "walter_bridge.InitGui"
    assert panel.WalterDockPanel.__module__ == "walter_bridge.panel"
