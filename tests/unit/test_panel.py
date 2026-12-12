from walter_bridge.panel import build_handoff_note


def test_build_handoff_note_full_state() -> None:
    note = build_handoff_note(
        "Bracket",
        12,
        "MainBody",
        "Created native reinforcement",
        "Run DFM audit",
    )
    assert note == (
        "[W.A.L.T.E.R. Handoff] Doc: Bracket "
        "(rev: 12, Body: MainBody)\n"
        "Last milestone: Created native reinforcement\n"
        "Next goal: Run DFM audit — "
        "run inspect_document() first to verify live state."
    )


def test_build_handoff_note_unsaved_without_body() -> None:
    note = build_handoff_note(None, 3)
    assert note == (
        "[W.A.L.T.E.R. Handoff] Doc: No active document "
        "(rev: 3, Body: none)\n"
        "Last milestone: None yet\n"
        "Next goal: <NEXT GOAL> — "
        "run inspect_document() first to verify live state."
    )


def test_build_handoff_note_no_active_document() -> None:
    note = build_handoff_note(None, 0, None, None, "Reconnect the bridge")
    assert note.splitlines()[0] == (
        "[W.A.L.T.E.R. Handoff] Doc: No active document "
        "(rev: 0, Body: none)"
    )
    assert len(note.splitlines()) == 3
