"""FreeCAD GUI workbench registration and bridge lifecycle controls."""

from __future__ import annotations

from __future__ import annotations

import sys
from pathlib import Path

import FreeCAD as App
import FreeCADGui as Gui

addon_parents = (
    str(Path(App.getUserAppDataDir()) / "Mod"),
    str(Path(App.getResourceDir()) / "Mod"),
)
for addon_parent in addon_parents:
    if addon_parent not in sys.path:
        sys.path.insert(0, addon_parent)

class WalterStartBridgeCommand:
    def GetResources(self) -> dict[str, str]:
        return {
            "MenuText": "Start W.A.L.T.E.R. Bridge",
            "ToolTip": "Start or restart the localhost live W.A.L.T.E.R. bridge",
        }

    def Activated(self) -> None:
        from walter_bridge.server import start_bridge

        try:
            server = start_bridge(App, Gui)
            main_window = Gui.getMainWindow()
            if main_window is not None:
                main_window.statusBar().showMessage(
                    f"W.A.L.T.E.R. bridge listening on 127.0.0.1:{server.bound_port}",
                    5000,
                )
        except Exception as exc:
            App.Console.PrintError(f"W.A.L.T.E.R. bridge startup failed: {exc}\n")
            main_window = Gui.getMainWindow()
            if main_window is not None:
                main_window.statusBar().showMessage(
                    "W.A.L.T.E.R. bridge startup failed; inspect console",
                    5000,
                )

    def IsActive(self) -> bool:
        return True


class WalterStopBridgeCommand:
    def GetResources(self) -> dict[str, str]:
        return {
            "MenuText": "Stop W.A.L.T.E.R. Bridge",
            "ToolTip": "Stop the localhost W.A.L.T.E.R. bridge",
        }

    def Activated(self) -> None:
        from walter_bridge.server import stop_bridge

        stop_bridge()
        main_window = Gui.getMainWindow()
        if main_window is not None:
            main_window.statusBar().showMessage("W.A.L.T.E.R. bridge stopped", 5000)

    def IsActive(self) -> bool:
        return True


Gui.addCommand("WalterStartBridge", WalterStartBridgeCommand())
Gui.addCommand("WalterStopBridge", WalterStopBridgeCommand())


class WalterWorkbench(Gui.Workbench):
    MenuText = "W.A.L.T.E.R."
    ToolTip = "Live co-editing bridge for native FreeCAD models"

    def Initialize(self) -> None:
        self.appendToolbar("W.A.L.T.E.R.", ["WalterStartBridge", "WalterStopBridge"])
        self.appendMenu("W.A.L.T.E.R.", ["WalterStartBridge", "WalterStopBridge"])

    def Activated(self) -> None:
        from walter_bridge.server import start_bridge

        try:
            server = start_bridge(App, Gui)
            main_window = Gui.getMainWindow()
            if main_window is not None:
                main_window.statusBar().showMessage(
                    f"W.A.L.T.E.R. bridge listening on 127.0.0.1:{server.bound_port}",
                    5000,
                )
        except Exception as exc:
            App.Console.PrintError(f"W.A.L.T.E.R. bridge startup failed: {exc}\n")

    def GetClassName(self) -> str:
        return "Gui::PythonWorkbench"


Gui.addWorkbench(WalterWorkbench())
