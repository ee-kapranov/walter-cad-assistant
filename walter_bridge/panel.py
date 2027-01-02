"""Dockable FreeCAD controls for the local W.A.L.T.E.R. bridge."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

try:
    import FreeCAD as App
except ImportError:
    from types import SimpleNamespace

    App = SimpleNamespace(GuiUp=False)

WORKFLOW_PROMPT_PRESETS: tuple[tuple[str, str], ...] = (
    (
        "Design Alignment (Grill -> Build)",
        "Use walter-design-alignment: inspect the live DAG, grill me with "
        "proposed defaults, run the Design Sanity Check / engineering pushback step, "
        "then present a compact plan and wait for Go before mutation.",
    ),
    (
        "Quick Edit (Selected Face/VarSet)",
        "Inspect the active document and selection, identify the selected face or "
        "VarSet parameter by internal Name, and plan the smallest native edit.",
    ),
    (
        "Blind QA & DFM Audit (Fresh Agent)",
        "Delegate a fresh-agent blind native geometry and process DFM audit; return "
        "only evidence, affected sub-elements, limitations, and recommended next actions.",
    ),
    (
        "FEM & Reinforcement",
        "Check FEM capabilities, audit geometry, define explicit loads and "
        "constraints, then plan a native parametric reinforcement before simulation.",
    ),
    (
        "Production Export",
        "Run process-appropriate DFM checks, then export the requested manufacturing "
        "format only with round-trip verification and a complete report.",
    ),
)


def build_handoff_note(
    doc_name: str | None,
    state_revision: int,
    active_body: str | None = None,
    last_transaction: str | None = None,
    next_goal: str = "<NEXT GOAL>",
) -> str:
    """Build a compact, clipboard-safe handoff without importing Qt."""
    document = doc_name or "No active document"
    body = active_body or "none"
    transaction = last_transaction or "None yet"
    return (
        f"[W.A.L.T.E.R. Handoff] Doc: {document} "
        f"(rev: {state_revision}, Body: {body})\n"
        f"Last milestone: {transaction}\n"
        f"Next goal: {next_goal} — run inspect_document() first to verify live state."
    )


if getattr(App, "GuiUp", False):
    import FreeCADGui as Gui
    from PySide import QtCore, QtGui, QtWidgets

    from walter_bridge.runtime import (
        available_ai_clis,
        format_active_ai_activity,
        format_selected_ai_agent,
        launch_spec,
        load_config,
        mcp_command,
        read_preferences,
        recent_ai_activity,
        register_mcp,
        rotate_bridge_token,
        sanitize_launch_environment,
        workspace_path,
        write_preferences,
    )
    from walter_bridge.server import active_bridge, start_bridge, stop_bridge
    from walter_mcp.cli import build_lmstudio_deeplink, lmstudio_server_config


if getattr(App, "GuiUp", False):

    class WalterDockPanel(QtWidgets.QDockWidget):
        """Live status and launch controls owned entirely by FreeCAD's Qt thread."""

        def __init__(self, parent: Any) -> None:
            super().__init__("W.A.L.T.E.R.", parent)
            self.setObjectName("WalterControlPanel")
            root = QtWidgets.QWidget(self)
            layout = QtWidgets.QVBoxLayout(root)
            layout.setContentsMargins(12, 12, 12, 12)
            layout.setSpacing(6)

            self.status_label = QtWidgets.QLabel("Bridge: Stopped")
            layout.addWidget(self.status_label)
            hud_layout = QtWidgets.QHBoxLayout()
            self.agent_hud_dot = QtWidgets.QLabel("●")
            self.agent_hud_dot.setObjectName("WalterAgentStatusDot")
            self.agent_hud_state = QtWidgets.QLabel("Idle")
            self.agent_hud_state.setObjectName("WalterAgentStatusState")
            self.agent_hud_agent = QtWidgets.QLabel("")
            self.agent_hud_agent.setObjectName("WalterAgentStatusAgent")
            self.agent_hud_agent.setVisible(False)
            self.agent_hud_stage = QtWidgets.QLabel("")
            self.agent_hud_stage.setObjectName("WalterAgentStatusStage")
            self.agent_hud_elapsed = QtWidgets.QLabel("")
            self.cancel_job_button = QtWidgets.QPushButton("Cancel")
            self.cancel_job_button.setVisible(False)
            hud_layout.addWidget(self.agent_hud_dot)
            hud_layout.addWidget(self.agent_hud_state)
            hud_layout.addWidget(self.agent_hud_agent)
            hud_layout.addWidget(self.agent_hud_stage, 1)
            hud_layout.addWidget(self.agent_hud_elapsed)
            hud_layout.addWidget(self.cancel_job_button)
            layout.addLayout(hud_layout)
            selected_preferences = read_preferences(App)
            selected_text, selected_tooltip = format_selected_ai_agent(
                str(selected_preferences["ai_cli_command"])
            )
            self.selected_ai_label = QtWidgets.QLabel(selected_text)
            self.selected_ai_label.setToolTip(selected_tooltip)
            layout.addWidget(self.selected_ai_label)
            self.ai_status_label = QtWidgets.QLabel("AI agent: Disconnected")
            layout.addWidget(self.ai_status_label)

            controls = QtWidgets.QHBoxLayout()
            self.start_button = QtWidgets.QPushButton("Start")
            self.stop_button = QtWidgets.QPushButton("Stop")
            controls.addWidget(self.start_button)
            controls.addWidget(self.stop_button)
            layout.addLayout(controls)

            self.rotate_token_button = QtWidgets.QPushButton("Rotate Pairing Token")
            layout.addWidget(self.rotate_token_button)

            self.copy_handoff_button = QtWidgets.QPushButton(
                "Copy 3-Line Handoff"
            )
            layout.addWidget(self.copy_handoff_button)

            self.transactions = QtWidgets.QListWidget()
            self.transactions.setMinimumHeight(90)
            self.transactions.setMaximumHeight(150)
            activity_label = QtWidgets.QLabel("Recent AI changes")
            activity_help = QtWidgets.QLabel(
                "Each applied action is one Ctrl+Z step. "
                "Not-applied actions changed nothing."
            )
            activity_help.setWordWrap(True)
            layout.addWidget(activity_label)
            layout.addWidget(activity_help)
            layout.addWidget(self.transactions)

            prompts_label = QtWidgets.QLabel("Workflow Prompts")
            layout.addWidget(prompts_label)
            prompt_controls = QtWidgets.QHBoxLayout()
            self.workflow_prompt_selector = QtWidgets.QComboBox()
            for label, prompt in WORKFLOW_PROMPT_PRESETS:
                self.workflow_prompt_selector.addItem(label, prompt)
            self.copy_prompt_button = QtWidgets.QPushButton("Copy")
            prompt_controls.addWidget(self.workflow_prompt_selector, 1)
            prompt_controls.addWidget(self.copy_prompt_button)
            layout.addLayout(prompt_controls)

            mcp_config_controls = QtWidgets.QHBoxLayout()
            self.copy_mcp_config_button = QtWidgets.QPushButton("Copy MCP Config")
            self.add_lmstudio_button = QtWidgets.QPushButton("Add to LM Studio")
            mcp_config_controls.addWidget(self.copy_mcp_config_button)
            mcp_config_controls.addWidget(self.add_lmstudio_button)
            layout.addLayout(mcp_config_controls)
            self.integration_status_label = QtWidgets.QLabel("")
            self.integration_status_label.setWordWrap(True)
            layout.addWidget(self.integration_status_label)

            layout.addStretch(1)

            self.connect_button = QtWidgets.QPushButton("Connect AI")
            self.launch_button = self.connect_button
            layout.addWidget(self.connect_button)

            self.start_button.clicked.connect(self.start_clicked)
            self.stop_button.clicked.connect(self.stop_clicked)
            self.rotate_token_button.clicked.connect(self.rotate_pairing_token)
            self.cancel_job_button.clicked.connect(self.cancel_background_job)
            self.copy_handoff_button.clicked.connect(self.copy_handoff)
            self.connect_button.clicked.connect(self.connect_ai)
            self.workflow_prompt_selector.activated.connect(
                lambda _index: self.copy_workflow_prompt()
            )
            self.copy_prompt_button.clicked.connect(self.copy_workflow_prompt)
            self.copy_mcp_config_button.clicked.connect(self.copy_mcp_config)
            self.add_lmstudio_button.clicked.connect(self.add_to_lmstudio)
            self.setWidget(root)

            self._timer = QtCore.QTimer(self)
            self._timer.setInterval(500)
            self._timer.timeout.connect(self.refresh)
            self._timer.start()
            self.refresh()

        def start_clicked(self) -> None:
            try:
                preferences = read_preferences(App)
                server = start_bridge(App, Gui, port=preferences["port"])
                self.status_label.setText(f"Bridge: Running ({server.bound_port})")
            except Exception as exc:
                App.Console.PrintError(f"W.A.L.T.E.R. bridge startup failed: {exc}\n")
                self.status_label.setText(f"Bridge: Error — {exc}")
            self.refresh()

        def stop_clicked(self) -> None:
            stop_bridge()
            self.refresh()

        def rotate_pairing_token(self) -> None:
            answer = QtWidgets.QMessageBox.question(
                self,
                "Rotate W.A.L.T.E.R. pairing token",
                "Rotate the pairing token and restart the local bridge?",
            )
            if answer != QtWidgets.QMessageBox.Yes:
                return
            try:
                token = rotate_bridge_token()
                was_running = active_bridge() is not None
                if was_running:
                    preferences = read_preferences(App)
                    stop_bridge()
                    start_bridge(App, Gui, port=preferences["port"], auth_token=token)
                self.status_label.setText("Pairing token rotated")
            except Exception as exc:
                App.Console.PrintError(
                    f"W.A.L.T.E.R. pairing token rotation failed: {exc}\n"
                )
                self.status_label.setText(f"Pairing: Error — {exc}")
            self.refresh()

        def copy_workflow_prompt(self) -> None:
            prompt = self.workflow_prompt_selector.currentData()
            if not isinstance(prompt, str) or not prompt:
                self.status_label.setText("Workflow prompt unavailable")
                return
            QtWidgets.QApplication.clipboard().setText(prompt)
            self.status_label.setText("Workflow prompt copied to clipboard")

        def copy_handoff(self) -> None:
            document = App.ActiveDocument
            bridge = active_bridge()
            state_revision = 0
            active_body = None
            last_transaction = None
            if document is not None:
                if bridge is not None:
                    state_revision = bridge.dispatcher.revisions.revision(document)
                bodies = [
                    obj
                    for obj in getattr(document, "Objects", [])
                    if getattr(obj, "TypeId", None) == "PartDesign::Body"
                ]
                if bodies:
                    active_body = getattr(bodies[-1], "Name", None)
            if bridge is not None:
                transactions = bridge.status()["recent_transactions"]
                for transaction in reversed(transactions):
                    summary = transaction.get("summary")
                    method = transaction.get("method")
                    status = transaction.get("status")
                    if isinstance(summary, str) and summary:
                        last_transaction = summary
                    elif isinstance(method, str) and method:
                        last_transaction = (
                            f"{method} ({status})"
                            if isinstance(status, str)
                            else method
                        )
                    if last_transaction:
                        break
            note = build_handoff_note(
                getattr(document, "Name", None),
                state_revision,
                active_body,
                last_transaction,
            )
            QtWidgets.QApplication.clipboard().setText(note)
            self.status_label.setText("3-line handoff copied to clipboard")

        def _local_mcp_config(self) -> dict[str, object]:
            command = mcp_command(load_config()).resolve()
            return lmstudio_server_config(command=str(command))

        def copy_mcp_config(self) -> None:
            try:
                config = {"mcpServers": {"walter": self._local_mcp_config()}}
                QtWidgets.QApplication.clipboard().setText(
                    json.dumps(config, indent=2)
                )
                self.integration_status_label.setText(
                    "MCP config copied to clipboard"
                )
            except Exception as exc:
                self.integration_status_label.setText(f"MCP config error — {exc}")
                App.Console.PrintError(
                    f"W.A.L.T.E.R. MCP config copy failed: {exc}\n"
                )

        def add_to_lmstudio(self) -> None:
            try:
                config = self._local_mcp_config()
                deeplink = build_lmstudio_deeplink(
                    str(config["command"]),
                    list(config["args"]),
                    dict(config["env"]),
                )
                if not QtGui.QDesktopServices.openUrl(QtCore.QUrl(deeplink)):
                    self.integration_status_label.setText(
                        "LM Studio link could not be opened. "
                        "Install LM Studio 0.4+ or run "
                        "walter mcp configure lmstudio."
                    )
                    return
                self.integration_status_label.setText(
                    "LM Studio add-server request opened"
                )
            except Exception as exc:
                self.integration_status_label.setText(
                    f"LM Studio link error — {exc}"
                )
                App.Console.PrintError(
                    f"W.A.L.T.E.R. LM Studio link failed: {exc}\n"
                )

        def refresh(self) -> None:
            try:
                preferences = read_preferences(App)
                selected_text, selected_tooltip = format_selected_ai_agent(
                    str(preferences["ai_cli_command"])
                )
                self.selected_ai_label.setText(selected_text)
                self.selected_ai_label.setToolTip(selected_tooltip)
            except Exception as exc:
                self.selected_ai_label.setText("Selected AI agent: Unknown")
                self.selected_ai_label.setToolTip(str(exc))
            bridge = active_bridge()
            if bridge is None:
                self.status_label.setText("Bridge: Stopped")
                self.ai_status_label.setText("AI agent: Disconnected")
                self.ai_status_label.setToolTip("Start the W.A.L.T.E.R. bridge.")
                self._refresh_transactions([])
                self._refresh_agent_hud(None)
            else:
                status = bridge.status()
                self.status_label.setText("Bridge: Running")
                ai_text, ai_tooltip = format_active_ai_activity(
                    status["active_ai_requests"]
                )
                self.ai_status_label.setText(ai_text)
                self.ai_status_label.setToolTip(ai_tooltip)
                self._refresh_transactions(status["recent_transactions"])
                self._refresh_agent_hud(status.get("agent_status"))

        def _refresh_agent_hud(self, status: dict[str, Any] | None) -> None:
            state = str((status or {}).get("state") or "idle")
            stage = str((status or {}).get("stage_label") or "")
            elapsed = float((status or {}).get("elapsed_seconds") or 0.0)
            active_job_id = (status or {}).get("active_job_id")
            colors = {
                "idle": "#7f8c8d",
                "inspecting": "#3498db",
                "thinking": "#9b59b6",
                "proposing": "#e67e22",
                "modeling": "#2980b9",
                "auditing": "#16a085",
                "solving": "#d35400",
                "exporting": "#8e44ad",
                "paused_edit_mode": "#c0392b",
            }
            color = colors.get(state, colors["idle"])
            self.agent_hud_dot.setStyleSheet(f"color: {color};")
            self.agent_hud_state.setText(state.replace("_", " ").title())
            agent = (status or {}).get("agent_name") or (status or {}).get("agent_role")
            role = (status or {}).get("agent_role")
            last_agent = (status or {}).get("last_agent_name") or (status or {}).get(
                "last_agent_role"
            )
            last_role = (status or {}).get("last_agent_role")
            if state != "idle" and isinstance(agent, str) and agent:
                tooltip = f"Active agent: {agent}"
                if isinstance(role, str) and role and role != agent:
                    tooltip += f" (role: {role})"
                self.agent_hud_agent.setText(f"[{agent}]")
                self.agent_hud_agent.setToolTip(tooltip)
                self.agent_hud_agent.setVisible(True)
            elif isinstance(last_agent, str) and last_agent:
                tooltip = f"Last active agent: {last_agent}"
                if isinstance(last_role, str) and last_role and last_role != last_agent:
                    tooltip += f" (role: {last_role})"
                self.agent_hud_agent.setText(f"Last: {last_agent}")
                self.agent_hud_agent.setToolTip(tooltip)
                self.agent_hud_agent.setVisible(True)
            else:
                self.agent_hud_agent.setText("")
                self.agent_hud_agent.setToolTip("")
                self.agent_hud_agent.setVisible(False)
            self.agent_hud_stage.setText(stage or "Ready for the next tool call")
            self.agent_hud_elapsed.setText(
                f"{int(elapsed)}s" if state != "idle" else ""
            )
            self.cancel_job_button.setVisible(isinstance(active_job_id, str))
            self.cancel_job_button.setProperty("walter_job_id", active_job_id)

        def cancel_background_job(self) -> None:
            job_id = self.cancel_job_button.property("walter_job_id")
            bridge = active_bridge()
            if bridge is None or not isinstance(job_id, str):
                return
            try:
                bridge.dispatcher.cancel_background_job(job_id)
                self.status_label.setText("Background job cancellation requested")
            except Exception as exc:
                self.status_label.setText(f"Cancel error — {exc}")

        def _refresh_transactions(self, transactions: list[dict[str, Any]]) -> None:
            entries = recent_ai_activity(transactions)
            if not entries:
                entries = [
                    ("No AI changes yet", "Only model-changing actions appear here.")
                ]
            current = [
                (
                    self.transactions.item(index).text(),
                    self.transactions.item(index).toolTip(),
                )
                for index in range(self.transactions.count())
            ]
            if current != entries:
                self.transactions.clear()
                for text, tooltip in entries:
                    item = QtWidgets.QListWidgetItem(text)
                    item.setToolTip(tooltip)
                    self.transactions.addItem(item)

        def connect_ai(self) -> None:
            try:
                config = load_config()
                preferences = read_preferences(App)
                port = int(preferences["port"])
                bridge = active_bridge()
                if bridge is not None and bridge.bound_port != port:
                    stop_bridge()
                    bridge = None
                if bridge is None:
                    start_bridge(App, Gui, port=port)
                register_mcp(
                    ai_cli_command=preferences["ai_cli_command"],
                    config=config,
                    port=port,
                )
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
                    show_banner=True,
                    banner_port=port,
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
                self.status_label.setText("AI connected — fresh CLI session requested")
            except Exception as exc:
                self.status_label.setText(f"AI connection error — {exc}")
                App.Console.PrintError(
                    f"W.A.L.T.E.R. AI connection failed: {exc}\n"
                )

        def launch_ai_cli(self) -> None:
            self.connect_ai()


    class WalterConnectionSettingsDialog(QtWidgets.QDialog):
        """Advanced bridge and AI CLI connection settings."""

        def __init__(self, parent: Any) -> None:
            super().__init__(parent)
            self.setObjectName("WalterConnectionSettings")
            self.setWindowTitle("W.A.L.T.E.R. AI Connection Settings")
            layout = QtWidgets.QVBoxLayout(self)

            preferences = read_preferences(App)
            port_row = QtWidgets.QHBoxLayout()
            port_row.addWidget(QtWidgets.QLabel("Port"))
            self.port_input = QtWidgets.QSpinBox()
            self.port_input.setRange(1, 65535)
            self.port_input.setValue(int(preferences["port"]))
            port_row.addWidget(self.port_input)
            layout.addLayout(port_row)

            ai_cli_row = QtWidgets.QHBoxLayout()
            ai_cli_row.addWidget(QtWidgets.QLabel("AI CLI"))
            self.ai_cli_selector = QtWidgets.QComboBox()
            self.ai_cli_selector.setEditable(True)
            self.ai_cli_selector.addItems(available_ai_clis())
            configured_cli = preferences["ai_cli_command"]
            configured_index = self.ai_cli_selector.findText(configured_cli)
            if configured_index >= 0:
                self.ai_cli_selector.setCurrentIndex(configured_index)
            else:
                self.ai_cli_selector.setEditText(configured_cli)
            ai_cli_row.addWidget(self.ai_cli_selector)
            layout.addLayout(ai_cli_row)

            self.status_label = QtWidgets.QLabel(
                "Save advanced settings, register MCP, then open a fresh AI CLI session."
            )
            self.status_label.setWordWrap(True)
            layout.addWidget(self.status_label)
            self.connect_button = QtWidgets.QPushButton("Save and Connect AI")
            layout.addWidget(self.connect_button)
            self.connect_button.clicked.connect(self.setup_ai_connection)

        def setup_ai_connection(self) -> None:
            try:
                config = load_config()
                preferences = read_preferences(App)
                command = self.ai_cli_selector.currentText().strip()
                if not command:
                    raise ValueError("AI CLI command cannot be empty")
                port = self.port_input.value()
                preferences["ai_cli_command"] = command
                preferences["port"] = port
                write_preferences(App, preferences)
                bridge = active_bridge()
                if bridge is not None and bridge.bound_port != port:
                    stop_bridge()
                    bridge = None
                if bridge is None:
                    start_bridge(App, Gui, port=port)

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
                register_mcp(
                    ai_cli_command=command,
                    config=config,
                    port=port,
                )
                program, arguments, working_dir = launch_spec(
                    terminal_command=preferences["terminal_command"],
                    ai_cli_command=command,
                    working_directory=working_directory,
                    show_banner=True,
                    banner_port=port,
                )
                environment = QtCore.QProcessEnvironment()
                for name, value in sanitize_launch_environment(os.environ).items():
                    environment.insert(name, value)
                process = QtCore.QProcess(self)
                process.setProgram(program)
                process.setArguments(arguments)
                process.setWorkingDirectory(working_dir)
                process.setProcessEnvironment(environment)
                if not process.startDetached():
                    raise RuntimeError(f"QProcess could not start {program!r}")
                self.status_label.setText(
                    "AI connected. Continue in the fresh AI CLI session."
                )
            except Exception as exc:
                self.status_label.setText(f"Setup error — {exc}")
                App.Console.PrintError(
                    f"W.A.L.T.E.R. AI connection setup failed: {exc}\n"
                )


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


    def show_connection_settings(app: Any = App, gui: Any = Gui) -> Any | None:
        main_window = gui.getMainWindow()
        if main_window is None:
            raise RuntimeError("FreeCAD main window is not available")
        dialog = main_window.findChild(
            WalterConnectionSettingsDialog,
            "WalterConnectionSettings",
        )
        if dialog is None:
            dialog = WalterConnectionSettingsDialog(main_window)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

else:
    class WalterDockPanel:  # type: ignore[no-redef]
        """Headless placeholder so addon imports do not require Qt."""

    def show_panel(app: Any = None, gui: Any = None) -> None:
        raise RuntimeError("The W.A.L.T.E.R. panel requires a running FreeCAD GUI")

    def show_connection_settings(app: Any = None, gui: Any = None) -> None:
        raise RuntimeError(
            "W.A.L.T.E.R. connection settings require a running FreeCAD GUI"
        )
