"""FreeCAD console-mode initialization hook for the W.A.L.T.E.R. addon."""

import FreeCAD as App


def _addon_root():
    pathlib = __import__("pathlib")
    Path = pathlib.Path
    source_file = globals().get("__file__")
    if isinstance(source_file, str):
        return Path(source_file).resolve().parent
    for candidate in (
        Path(App.getUserAppDataDir()) / "Mod" / "WalterBridge",
        Path(App.getResourceDir()) / "Mod" / "WalterBridge",
        Path(App.getUserAppDataDir()) / "Mod" / "walter_bridge",
    ):
        if candidate.exists():
            return candidate.resolve()
    raise RuntimeError("Cannot resolve the installed W.A.L.T.E.R. addon directory")


repository_root = str(_addon_root().parent)
sys = __import__("sys")
if repository_root not in sys.path:
    sys.path.insert(0, repository_root)

from walter_bridge import __version__  # noqa: E402

App.Console.PrintMessage(
    f"W.A.L.T.E.R. bridge {__version__} installed; activate the Walter workbench to start it.\n"
)
