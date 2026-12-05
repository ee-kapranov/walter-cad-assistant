"""Dockable FreeCAD controls for the local W.A.L.T.E.R. bridge."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import FreeCAD as App

if getattr(App, "GuiUp", False):
    import FreeCADGui as Gui
    from PySide import QtCore, QtWidgets

    from walter_bridge.runtime import (
        available_ai_clis,
        launch_spec,
        load_config,
        mcp_config,
        read_preferences,
        sanitize_launch_environment,
        workspace_path,
        write_preferences,
    )
    from walter_bridge.server import active_bridge, start_bridge, stop_bridge


if getattr(App, "GuiUp", False):

    class WalterDockPanel(QtWidgets.QDockWidget):
        """Live status and launch controls owned entirely by FreeCAD's Qt thread."""

        def __init__(self, parent: Any) -> None:
            super().__init__("W.A.L.T.E.R.", parent)
            self.setObjectName("WalterControlPanel")
            root = QtWidgets.QWidget(self)
            layout = QtWidgets.QVBoxLayout(root)

            self.status_label = QtWidgets.QLabel("Bridge: Stopped")
            self.address_label = QtWidgets.QLabel("Address: 127.0.0.1:43871")
            self.document_label = QtWidgets.QLabel("Document: none")
            self.revision_label = QtWidgets.QLabel("state_revision: 0")
            self.edit_label = QtWidgets.QLabel("Edit mode: Ready")
            layout.addWidget(self.status_label)
            layout.addWidget(self.address_label)
            layout.addWidget(self.document_label)
            layout.addWidget(self.revision_label)
            layout.addWidget(self.edit_label)

            controls = QtWidgets.QHBoxLayout()
            self.start_button = QtWidgets.QPushButton("Start")
            self.stop_button = QtWidgets.QPushButton("Stop")
            controls.addWidget(self.start_button)
            controls.addWidget(self.stop_button)
            layout.addLayout(controls)

            self.port_input = QtWidgets.QSpinBox()
            self.port_input.setRange(1, 65535)
            self.port_input.setValue(int(read_preferences(App)["port"]))
            port_row = QtWidgets.QHBoxLayout()
            port_row.addWidget(QtWidgets.QLabel("Port"))
            port_row.addWidget(self.port_input)
            layout.addLayout(port_row)

            ai_cli_row = QtWidgets.QHBoxLayout()
            ai_cli_row.addWidget(QtWidgets.QLabel("AI CLI"))
            self.ai_cli_selector = QtWidgets.QComboBox()
            self.ai_cli_selector.setEditable(True)
            self.ai_cli_selector.addItems(available_ai_clis())
            configured_cli = read_preferences(App)["ai_cli_command"]
            configured_index = self.ai_cli_selector.findText(configured_cli)
            if configured_index >= 0:
                self.ai_cli_selector.setCurrentIndex(configured_index)
            else:
                self.ai_cli_selector.setEditText(configured_cli)
            ai_cli_row.addWidget(self.ai_cli_selector)
            layout.addLayout(ai_cli_row)

            self.transactions = QtWidgets.QListWidget()
            self.transactions.setMinimumHeight(120)
            layout.addWidget(QtWidgets.QLabel("Recent W.A.L.T.E.R. transactions"))
            layout.addWidget(self.transactions)

            launch_row = QtWidgets.QHBoxLayout()
            self.copy_button = QtWidgets.QPushButton("Copy MCP Config")
            self.launch_button = QtWidgets.QPushButton("Launch AI CLI")
            launch_row.addWidget(self.copy_button)
            launch_row.addWidget(self.launch_button)
            layout.addLayout(launch_row)

            self.start_button.clicked.connect(self.start_clicked)
            self.stop_button.clicked.connect(self.stop_clicked)
            self.port_input.valueChanged.connect(self.port_changed)
            self.ai_cli_selector.activated.connect(self.ai_cli_changed)
            self.ai_cli_selector.lineEdit().editingFinished.connect(
                self.ai_cli_changed
            )
            self.copy_button.clicked.connect(self.copy_mcp_config)
            self.launch_button.clicked.connect(self.launch_ai_cli)
            self.setWidget(root)

            self._timer = QtCore.QTimer(self)
            self._timer.setInterval(500)
            self._timer.timeout.connect(self.refresh)
            self._timer.start()
            self.refresh()

        def start_clicked(self) -> None:
            try:
                preferences = read_preferences(App)
                preferences["port"] = self.port_input.value()
                write_preferences(App, preferences)
                server = start_bridge(App, Gui, port=self.port_input.value())
                self.status_label.setText(f"Bridge: Running ({server.bound_port})")
            except Exception as exc:
                App.Console.PrintError(f"W.A.L.T.E.R. bridge startup failed: {exc}\n")
                self.status_label.setText(f"Bridge: Error — {exc}")
            self.refresh()

        def stop_clicked(self) -> None:
            stop_bridge()
            self.refresh()

        def port_changed(self, value: int) -> None:
            preferences = read_preferences(App)
            preferences["port"] = int(value)
            write_preferences(App, preferences)

        def ai_cli_changed(self, *_args: Any) -> None:
            command = self.ai_cli_selector.currentText().strip()
            if not command:
                self.status_label.setText("AI CLI command cannot be empty")
                return
            preferences = read_preferences(App)
            preferences["ai_cli_command"] = command
            write_preferences(App, preferences)
            self.status_label.setText(f"AI CLI saved: {command}")

        def refresh(self) -> None:
            bridge = active_bridge()
            if bridge is None:
                self.status_label.setText("Bridge: Stopped")
                self.address_label.setText(f"Address: 127.0.0.1:{self.port_input.value()}")
            else:
                status = bridge.status()
                self.status_label.setText("Bridge: Running")
                self.address_label.setText(
                    f"Address: {status['host']}:{status['port']}"
                )
                self._refresh_transactions(status["recent_transactions"])

            document = App.ActiveDocument
            if document is None:
                self.document_label.setText("Document: none")
                self.revision_label.setText("state_revision: 0")
            else:
                self.document_label.setText(f"Document: {document.Label} ({document.Name})")
                revision = (
                    bridge.dispatcher.revisions.revision(document)
                    if bridge is not None
                    else 0
                )
                self.revision_label.setText(f"state_revision: {revision}")

            active_document = Gui.ActiveDocument
            editor = active_document.getInEdit() if active_document is not None else None
            self.edit_label.setText(
                "Edit mode: BUSY_IN_EDIT_MODE" if editor is not None else "Edit mode: Ready"
            )

        def _refresh_transactions(self, transactions: list[dict[str, Any]]) -> None:
            entries = [
                (
                    f"{item['status']}  {item['method']}  "
                    f"{item['duration_ms']:.3f} ms"
                )
                for item in reversed(transactions)
            ]
            current = [
                self.transactions.item(index).text()
                for index in range(self.transactions.count())
            ]
            if current != entries:
                self.transactions.clear()
                self.transactions.addItems(entries)

        def copy_mcp_config(self) -> None:
            try:
                payload = mcp_config(load_config(), port=self.port_input.value())
                QtWidgets.QApplication.clipboard().setText(payload)
                self.status_label.setText("MCP config copied")
            except Exception as exc:
                self.status_label.setText(f"MCP config error — {exc}")
                App.Console.PrintError(f"W.A.L.T.E.R. MCP config failed: {exc}\n")

        def launch_ai_cli(self) -> None:
            try:
                config = load_config()
                preferences = read_preferences(App)
                document = App.ActiveDocument
                document_file = (
                    Path(document.FileName)
                    if document is not None and document.FileName
                    else None
                )
                working_directory = (
                    document_file.parent
                    if document_file is not None
                    else workspace_path(config)
                )
                program, arguments, working_dir = launch_spec(
                    terminal_command=preferences["terminal_command"],
                    ai_cli_command=preferences["ai_cli_command"],
                    working_directory=working_directory,
                )
                environment = QtCore.QProcessEnvironment()
                for name, value in sanitize_launch_environment(os.environ).items():
                    environment.insert(name, value)
                process = QtCore.QProcess(self)
                process.setProgram(program)
                process.setArguments(arguments)
                process.setWorkingDirectory(working_dir)
                process.setProcessEnvironment(environment)
                started = process.startDetached()
                if not started:
                    raise RuntimeError(f"QProcess could not start {program!r}")
                self.status_label.setText("AI CLI launch requested")
            except Exception as exc:
                self.status_label.setText(f"AI CLI launch error — {exc}")
                App.Console.PrintError(f"W.A.L.T.E.R. AI CLI launch failed: {exc}\n")


    def show_panel(app: Any = App, gui: Any = Gui) -> Any | None:
        main_window = gui.getMainWindow()
        if main_window is None:
            raise RuntimeError("FreeCAD main window is not available")
        panel = main_window.findChild(WalterDockPanel, "WalterControlPanel")
        if panel is None:
            panel = WalterDockPanel(main_window)
            main_window.addDockWidget(QtCore.Qt.RightDockWidgetArea, panel)
        panel.show()
        panel.raise_()
        return panel

else:
    class WalterDockPanel:  # type: ignore[no-redef]
        """Headless placeholder so addon imports do not require Qt."""

    def show_panel(app: Any = None, gui: Any = None) -> None:
        raise RuntimeError("The W.A.L.T.E.R. panel requires a running FreeCAD GUI")
