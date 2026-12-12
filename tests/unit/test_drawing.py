from types import SimpleNamespace

import pytest

from walter_bridge.drawing import _resolve_projection_views
from walter_bridge.protocol import WalterRpcError


class _ProjectionGroup:
    def __init__(self) -> None:
        self.views = {
            "Front": SimpleNamespace(Label="Front"),
            "Top": SimpleNamespace(Label="Top"),
            "Right": SimpleNamespace(Label="Right"),
        }

    def getItemByLabel(self, label: str) -> SimpleNamespace | None:
        return self.views.get(label)


def test_resolve_projection_views_all_labels() -> None:
    front, top, right = _resolve_projection_views(_ProjectionGroup())
    assert (front.Label, top.Label, right.Label) == ("Front", "Top", "Right")


def test_resolve_projection_views_missing_label() -> None:
    group = _ProjectionGroup()
    del group.views["Top"]
    with pytest.raises(WalterRpcError, match="did not expose"):
        _resolve_projection_views(group)
