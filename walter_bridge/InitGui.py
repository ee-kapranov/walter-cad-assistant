"""FreeCAD GUI workbench registration and bridge lifecycle controls."""

from __future__ import annotations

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


_repository_root = str(_addon_root().parent)
sys = __import__("sys")
if _repository_root not in sys.path:
    sys.path.insert(0, _repository_root)

if getattr(App, "GuiUp", False):
    import FreeCADGui as Gui
    from PySide import QtCore

if getattr(App, "GuiUp", False):

    class WalterStartBridgeCommand:
        def GetResources(self) -> dict[str, str]:
            return {
                "MenuText": "Start W.A.L.T.E.R. Bridge",
                "ToolTip": "Start or restart the localhost live W.A.L.T.E.R. bridge",
            }

        def Activated(self) -> None:
            import FreeCAD as local_app
            import FreeCADGui as local_gui

            from walter_bridge.startup import start_bridge_from_ui

            start_bridge_from_ui(local_app, local_gui)

        def IsActive(self) -> bool:
            return True


    class WalterStopBridgeCommand:
        def GetResources(self) -> dict[str, str]:
            return {
                "MenuText": "Stop W.A.L.T.E.R. Bridge",
                "ToolTip": "Stop the localhost W.A.L.T.E.R. bridge",
            }

        def Activated(self) -> None:
            import FreeCADGui as Gui

            from walter_bridge.server import stop_bridge

            stop_bridge()
            main_window = Gui.getMainWindow()
            if main_window is not None:
                main_window.statusBar().showMessage("W.A.L.T.E.R. bridge stopped", 5000)

        def IsActive(self) -> bool:
            return True


    class WalterShowPanelCommand:
        def GetResources(self) -> dict[str, str]:
            return {
                "MenuText": "Show W.A.L.T.E.R. Control Panel",
                "ToolTip": "Show live bridge controls, status, and AI launch actions",
            }

        def Activated(self) -> None:
            from walter_bridge.panel import show_panel

            show_panel()

        def IsActive(self) -> bool:
            import FreeCADGui as local_gui

            return local_gui.getMainWindow() is not None


    class WalterConnectionSettingsCommand:
        def GetResources(self) -> dict[str, str]:
            return {
                "MenuText": "AI Connection Settings...",
                "ToolTip": "Configure the MCP port and AI CLI connection",
            }

        def Activated(self) -> None:
            from walter_bridge.panel import show_connection_settings

            show_connection_settings()

        def IsActive(self) -> bool:
            import FreeCADGui as local_gui

            return local_gui.getMainWindow() is not None


    Gui.addCommand("WalterStartBridge", WalterStartBridgeCommand())
    Gui.addCommand("WalterStopBridge", WalterStopBridgeCommand())
    Gui.addCommand("WalterShowPanel", WalterShowPanelCommand())
    Gui.addCommand(
        "WalterConnectionSettings",
        WalterConnectionSettingsCommand(),
    )


    class WalterWorkbench(Gui.Workbench):
        MenuText = "W.A.L.T.E.R."
        ToolTip = "Live co-editing bridge for native FreeCAD models"

        def Initialize(self) -> None:
            commands = ["WalterStartBridge", "WalterStopBridge", "WalterShowPanel"]
            self.appendToolbar("W.A.L.T.E.R.", commands)
            self.appendMenu(
                "W.A.L.T.E.R.",
                [*commands, "WalterConnectionSettings"],
            )

        def Activated(self) -> None:
            import FreeCAD as local_app
            import FreeCADGui as local_gui

            from walter_bridge.panel import show_panel
            from walter_bridge.startup import start_bridge_from_ui

            start_bridge_from_ui(local_app, local_gui)
            show_panel()

        def GetClassName(self) -> str:
            return "Gui::PythonWorkbench"


    Gui.addWorkbench(WalterWorkbench())


    def _auto_start() -> None:
        import FreeCAD as local_app
        import FreeCADGui as local_gui

        from walter_bridge.panel import show_panel
        from walter_bridge.startup import auto_start_bridge

        auto_start_bridge(local_app, local_gui)
        show_panel(local_app, local_gui)


    QtCore.QTimer.singleShot(0, _auto_start)
