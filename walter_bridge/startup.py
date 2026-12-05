"""Startup helpers for FreeCAD's transient InitGui execution namespace."""

from __future__ import annotations

from typing import Any


def start_bridge_from_ui(app: Any, gui: Any) -> Any:
    """Start the bridge with actionable GUI and console status reporting."""
    from walter_bridge.runtime import read_preferences
    from walter_bridge.server import start_bridge

    preferences = read_preferences(app)
    try:
        server = start_bridge(app, gui, port=int(preferences["port"]))
        main_window = gui.getMainWindow()
        if main_window is not None:
            main_window.statusBar().showMessage(
                f"W.A.L.T.E.R. bridge listening on 127.0.0.1:{server.bound_port}",
                5000,
            )
        return server
    except Exception as exc:
        app.Console.PrintError(f"W.A.L.T.E.R. bridge startup failed: {exc}\n")
        main_window = gui.getMainWindow()
        if main_window is not None:
            main_window.statusBar().showMessage(
                f"W.A.L.T.E.R. startup failed: {exc}",
                5000,
            )
        return None


def auto_start_bridge(app: Any, gui: Any) -> Any | None:
    from walter_bridge.runtime import read_preferences

    if not read_preferences(app)["auto_start"]:
        return None
    return start_bridge_from_ui(app, gui)
