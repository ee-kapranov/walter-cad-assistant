"""Phase 5 GUI smoke test for the dock panel and bridge lifecycle."""

from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT)]

import FreeCAD as App  # noqa: E402
import FreeCADGui as Gui  # noqa: E402
from PySide import QtCore, QtWidgets  # noqa: E402

from walter_bridge.panel import show_connection_settings, show_panel  # noqa: E402
from walter_bridge.runtime import read_preferences, write_preferences  # noqa: E402
from walter_bridge.server import active_bridge, stop_bridge  # noqa: E402


def main() -> None:
    original = read_preferences(App)
    try:
        write_preferences(
            App,
            {
                **original,
                "port": 43991,
                "auto_start": False,
                "terminal_command": "/usr/bin/true",
                "ai_cli_command": "/usr/bin/true",
            },
        )
        Gui.runCommand("WalterStartBridge")
        QtWidgets.QApplication.processEvents()
        if active_bridge() is None:
            raise AssertionError("Registered Start Bridge command did not start the bridge")
        Gui.runCommand("WalterStopBridge")
        QtWidgets.QApplication.processEvents()
        if active_bridge() is not None:
            raise AssertionError("Registered Stop Bridge command did not stop the bridge")
        panel = show_panel()
        if panel is None or not panel.isVisible():
            raise AssertionError("Control panel did not open")
        preferences = read_preferences(App)
        preferences["ai_cli_command"] = "/usr/bin/true"
        write_preferences(App, preferences)
        panel.start_clicked()
        QtWidgets.QApplication.processEvents()
        bridge = active_bridge()
        if bridge is None or bridge.bound_port != 43991:
            raise AssertionError("Control panel did not start the bridge")
        if "stopped" in panel.status_label.text().lower():
            raise AssertionError("Panel status did not refresh")
        panel.refresh()
        if panel.ai_status_label.text() != "AI agent: Ready":
            raise AssertionError("Panel did not report the ready AI state")
        pending = bridge.dispatcher.submit("walter.hello", {})
        panel.refresh()
        if not panel.ai_status_label.text().startswith("AI agent: Working —"):
            raise AssertionError("Panel did not report an active AI request")
        bridge.dispatcher.drain()
        pending.result()
        panel.refresh()
        if panel.ai_status_label.text() != "AI agent: Ready":
            raise AssertionError("Panel did not return to the ready AI state")
        if panel.connect_button.text() != "Connect AI":
            raise AssertionError("Control panel is missing the one-click AI connection")
        if any(
            hasattr(panel, attribute)
            for attribute in ("port_input", "ai_cli_selector", "address_label")
        ):
            raise AssertionError("Technical connection fields leaked into the control panel")
        if panel.transactions.maximumHeight() != 150:
            raise AssertionError("Recent AI activity should remain compact")
        settings = show_connection_settings()
        if settings is None or settings.connect_button.text() != "Save and Connect AI":
            raise AssertionError("Advanced AI connection settings are missing")
        settings.ai_cli_selector.setEditText("/usr/bin/true --manual")
        settings.close()
        panel.stop_clicked()
        if active_bridge() is not None:
            raise AssertionError("Control panel did not stop the bridge")
        panel.close()
    finally:
        stop_bridge()
        write_preferences(App, original)


def finish(exit_code: int) -> None:
    application = QtWidgets.QApplication.instance()
    if application is not None:
        application.exit(exit_code)
    main_window = Gui.getMainWindow()
    if main_window is not None:
        main_window.close()
    QtCore.QTimer.singleShot(100, lambda: os._exit(exit_code))


def run_smoke() -> None:
    exit_code = 0
    try:
        main()
    except BaseException:
        exit_code = 1
        traceback.print_exc()
    finish(exit_code)


QtCore.QTimer.singleShot(0, run_smoke)
