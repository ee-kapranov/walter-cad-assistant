"""FreeCAD console-mode initialization hook for the W.A.L.T.E.R. addon."""

import sys
from pathlib import Path

import FreeCAD as App

addon_parents = (
    str(Path(App.getUserAppDataDir()) / "Mod"),
    str(Path(App.getResourceDir()) / "Mod"),
)
for addon_parent in addon_parents:
    if addon_parent not in sys.path:
        sys.path.insert(0, addon_parent)

from walter_bridge import __version__  # noqa: E402

App.Console.PrintMessage(
    f"W.A.L.T.E.R. bridge {__version__} installed; activate the Walter workbench to start it.\n"
)
