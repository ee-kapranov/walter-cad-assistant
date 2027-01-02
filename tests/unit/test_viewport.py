from __future__ import annotations

import sys
from types import SimpleNamespace
from typing import Any

import pytest

from walter_bridge.protocol import WalterRpcError
from walter_bridge.viewport import (
    _frame_calibrated_plane,
    _normalize_clip_plane,
    _publish_viewport_batch,
    capture_viewport,
)


class _View:
    def __init__(self) -> None:
        self.active_clip = False
        self.clip_calls: list[int] = []
        self.animation_enabled = True
        self.restored_redraws = 0
        self.save_error: BaseException | None = None
        self.camera_type = "Perspective"
        self.camera = SimpleNamespace(
            position=SimpleNamespace(
                getValue=lambda: (0.0, 0.0, 100.0),
                setValue=lambda *_values: None,
            ),
            height=SimpleNamespace(setValue=lambda _value: None),
            touch=lambda: None,
        )

    def setCameraType(self, value: str) -> None:
        self.camera_type = value

    def getCameraNode(self) -> Any:
        return self.camera

    def hasClippingPlane(self) -> bool:
        return self.active_clip

    def toggleClippingPlane(
        self,
        toggle: int,
        before_editing: bool,
        no_manip: bool,
        placement: Any = None,
    ) -> None:
        del before_editing, no_manip, placement
        self.clip_calls.append(toggle)
        self.active_clip = bool(toggle)

    def isAnimationEnabled(self) -> bool:
        return self.animation_enabled

    def stopAnimating(self) -> None:
        return None

    def setAnimationEnabled(self, enabled: bool) -> None:
        self.animation_enabled = enabled

    def redraw(self) -> None:
        self.restored_redraws += 1

    def viewAxonometric(self) -> None:
        return None

    def viewFront(self) -> None:
        return None

    def viewTop(self) -> None:
        return None

    def viewRight(self) -> None:
        return None

    def fitAll(self) -> None:
        return None

    def saveImage(self, path: str, width: int, height: int, background: str) -> None:
        del width, height, background
        if self.save_error is not None:
            raise self.save_error
        with open(path, "wb") as stream:
            stream.write(b"png")


class _ViewObject:
    def __init__(self) -> None:
        self.Visibility = True
        self.DisplayMode = "Flat Lines"

    def listDisplayModes(self) -> list[str]:
        return ["Flat Lines", "Wireframe"]


class _FailingRestoreViewObject(_ViewObject):
    def __setattr__(self, name: str, value: Any) -> None:
        if name == "DisplayMode" and hasattr(self, "DisplayMode"):
            raise RuntimeError("display restore failed")
        super().__setattr__(name, value)


class _Document:
    def __init__(self, view: _View) -> None:
        self.Name = "Document"
        self.Objects = [SimpleNamespace(ViewObject=_ViewObject())]
        self.ActiveView = view


class _Gui:
    def __init__(self, view: _View) -> None:
        self.target = SimpleNamespace(Document=_Document(view), ActiveView=view)
        self.ActiveDocument = self.target
        self.active_name = self.target.Document.Name

    def getDocument(self, name: str) -> Any:
        assert name == self.target.Document.Name
        return self.target

    def setActiveDocument(self, name: str) -> None:
        self.active_name = name


@pytest.fixture(autouse=True)
def mock_gui_dependencies(monkeypatch: pytest.MonkeyPatch) -> None:
    qtcore = SimpleNamespace(
        QCoreApplication=SimpleNamespace(instance=lambda: None),
    )
    monkeypatch.setitem(sys.modules, "PySide", SimpleNamespace(QtCore=qtcore))


def _mock_camera(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    restored: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "walter_bridge.viewport._snapshot_camera",
        lambda _view: {"camera": "original"},
    )
    monkeypatch.setattr(
        "walter_bridge.viewport._restore_camera",
        lambda _view, state: restored.append(state),
    )
    return restored


def test_normalize_clip_plane_normalizes_normal() -> None:
    assert _normalize_clip_plane(
        {"point": [1, 2, 3], "normal": [0, 0, 2]}
    ) == {
        "point": [1.0, 2.0, 3.0],
        "normal": [0.0, 0.0, 1.0],
    }


@pytest.mark.parametrize(
    "clip_plane",
    [
        None,
        [],
        {},
        {"point": [0, 0, 0]},
        {"point": [0, 0, 0], "normal": [0, 0, 0]},
        {"point": [0, 0], "normal": [0, 0, 1]},
        {"point": [0, False, 0], "normal": [0, 0, 1]},
        {"point": [0, 0, 0], "normal": [0, float("inf"), 1]},
        {
            "point": [0, 0, 0],
            "normal": [0, 0, 1],
            "unexpected": True,
        },
    ],
)
def test_normalize_clip_plane_rejects_invalid_values(clip_plane: Any) -> None:
    with pytest.raises(WalterRpcError) as exc_info:
        _normalize_clip_plane(clip_plane)
    assert exc_info.value.error_code == "INVALID_REQUEST"


def test_capture_viewport_enables_and_removes_temporary_plane(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    restored = _mock_camera(monkeypatch)
    view = _View()
    gui = _Gui(view)
    monkeypatch.setattr(
        "walter_bridge.viewport._enable_clip_plane",
        lambda active_view, _clip: (
            active_view.clip_calls.append(1),
            setattr(active_view, "active_clip", True),
        ),
    )

    result = capture_viewport(
        gui,
        views=["front"],
        display_mode="rendered",
        clip_plane={"point": [5, 2, 0], "normal": [2, 0, 0]},
        resolution=[4, 3],
    )

    assert view.clip_calls == [1, 0]
    assert view.active_clip is False
    assert result["clip_plane"] == {
        "point": [5.0, 2.0, 0.0],
        "normal": [1.0, 0.0, 0.0],
    }
    assert result["images"][0]["width"] == 4
    assert restored == [{"camera": "original"}]


def test_capture_viewport_refuses_to_replace_active_plane(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_camera(monkeypatch)
    view = _View()
    view.active_clip = True

    with pytest.raises(WalterRpcError) as exc_info:
        capture_viewport(
            _Gui(view),
            clip_plane={"point": [0, 0, 0], "normal": [0, 0, 1]},
        )

    assert exc_info.value.error_code == "INVALID_REQUEST"
    assert view.active_clip is True
    assert view.clip_calls == []


def test_capture_viewport_publishes_readable_asset(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    _mock_camera(monkeypatch)
    result = capture_viewport(
        _Gui(_View()),
        views=["top"],
        display_mode="wireframe",
        resolution=[2100, 2970],
        output_dir=str(tmp_path),
        overwrite=False,
    )

    output_path = tmp_path / "Document-wireframe-top.png"
    assert result["images"][0]["output_path"] == str(output_path)
    assert "data_base64" not in result["images"][0]
    assert output_path.read_bytes() == b"png"

    with pytest.raises(WalterRpcError, match="already exists"):
        capture_viewport(
            _Gui(_View()),
            views=["top"],
            display_mode="wireframe",
            resolution=[2100, 2970],
            output_dir=str(tmp_path),
        )


def test_calibrated_frame_uses_exact_object_scale(monkeypatch: pytest.MonkeyPatch) -> None:
    height_values: list[float] = []
    position_values: list[tuple[float, ...]] = []
    view = _View()
    view.camera.height.setValue = height_values.append
    view.camera.position.setValue = lambda *values: position_values.append(values)
    placement = SimpleNamespace(
        multVec=lambda vector: SimpleNamespace(
            x=vector.x + 105.0,
            y=vector.y + 148.5,
            z=vector.z,
        )
    )
    frame = SimpleNamespace(
        TypeId="Image::ImagePlane",
        XSize=SimpleNamespace(Value=210.0),
        YSize=SimpleNamespace(Value=297.0),
        Placement=placement,
    )
    document = SimpleNamespace(getObject=lambda _name: frame)
    monkeypatch.setitem(
        sys.modules,
        "FreeCAD",
        SimpleNamespace(Vector=lambda x, y, z: SimpleNamespace(x=x, y=y, z=z)),
    )

    scale = _frame_calibrated_plane(
        view,
        document,
        "OscarReferenceImage",
        "top",
        [2100, 2970],
    )

    assert view.camera_type == "Orthographic"
    assert height_values == [297.0]
    assert position_values == [(105.0, 148.5, 100.0)]
    assert scale == pytest.approx(0.1)


def test_viewport_batch_rolls_back_partial_publication(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    first = tmp_path / "first.png"
    second = tmp_path / "second.png"
    second.write_bytes(b"old-second")
    calls = 0
    original_replace = __import__("os").replace

    def replace(source: Any, destination: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("publish failed")
        original_replace(source, destination)

    monkeypatch.setattr("walter_bridge.viewport.os.replace", replace)

    with pytest.raises(OSError, match="publish failed"):
        _publish_viewport_batch(
            [(first, b"new-first"), (second, b"new-second")],
            overwrite=True,
        )

    assert not first.exists()
    assert second.read_bytes() == b"old-second"


def test_capture_viewport_restores_plane_after_image_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    restored = _mock_camera(monkeypatch)
    view = _View()
    view.save_error = RuntimeError("save failed")
    monkeypatch.setattr(
        "walter_bridge.viewport._enable_clip_plane",
        lambda active_view, _clip: setattr(active_view, "active_clip", True),
    )

    with pytest.raises(
        WalterRpcError,
        match="All viewport capture methods failed|fallback is unavailable",
    ) as exc_info:
        capture_viewport(
            _Gui(view),
            clip_plane={"point": [0, 0, 0], "normal": [0, 0, 1]},
        )

    assert exc_info.value.error_code == "EXPORT_FAILED"
    assert any(
        attempt.get("exception_message") == "save failed"
        for attempt in exc_info.value.data["attempts"]
    )
    assert view.active_clip is False
    assert view.clip_calls == [0]
    assert restored == [{"camera": "original"}]


def test_capture_viewport_restores_camera_after_display_restore_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    restored = _mock_camera(monkeypatch)
    view = _View()
    view.setAnimationEnabled(False)
    gui = _Gui(view)
    gui.target.Document.Objects = [
        SimpleNamespace(ViewObject=_FailingRestoreViewObject())
    ]

    with pytest.raises(RuntimeError, match="display restore failed"):
        capture_viewport(gui)

    assert restored == [{"camera": "original"}]
    assert view.animation_enabled is False


def test_capture_viewport_preset_qa_ortho(monkeypatch: pytest.MonkeyPatch) -> None:
    restored = _mock_camera(monkeypatch)
    view = _View()
    gui = _Gui(view)

    result = capture_viewport(gui, preset="qa_ortho", resolution=[8, 6])

    assert result["preset"] == "qa_ortho"
    assert [img["view"] for img in result["images"]] == ["iso", "front", "top", "right"]
    assert view.clip_calls == []
    assert restored == [{"camera": "original"}]


def test_capture_viewport_preset_qa_assembly_section_computes_com_and_restores(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    restored = _mock_camera(monkeypatch)
    enabled_planes: list[dict[str, list[float]]] = []
    view = _View()
    gui = _Gui(view)

    def fake_enable(active_view: Any, clip: dict[str, list[float]]) -> None:
        enabled_planes.append(clip)
        active_view.clip_calls.append(1)
        active_view.active_clip = True

    monkeypatch.setattr("walter_bridge.viewport._enable_clip_plane", fake_enable)

    def _solid_obj(
        type_id: str,
        volume: float,
        com: tuple[float, float, float],
        visible: bool = True,
    ) -> Any:
        vo = _ViewObject()
        vo.Visibility = visible
        shape = SimpleNamespace(
            isNull=lambda: False,
            Volume=volume,
            CenterOfMass=SimpleNamespace(x=com[0], y=com[1], z=com[2]),
            BoundBox=None,
        )
        return SimpleNamespace(TypeId=type_id, Shape=shape, ViewObject=vo)

    gui.target.Document.Objects = [
        _solid_obj("PartDesign::Body", 10.0, (10.0, 20.0, 30.0)),
        _solid_obj("PartDesign::Body", 30.0, (50.0, 60.0, 70.0)),
        # Ignored: PartDesign child feature and hidden body
        _solid_obj("PartDesign::Pad", 1000.0, (999.0, 999.0, 999.0)),
        _solid_obj("PartDesign::Body", 1000.0, (-999.0, -999.0, -999.0), visible=False),
    ]

    result = capture_viewport(gui, preset="qa_assembly_section", resolution=[8, 6])

    assert result["preset"] == "qa_assembly_section"
    assert result["section_center"] == [40.0, 50.0, 60.0]
    assert [img["view"] for img in result["images"]] == ["iso", "section_x", "section_y"]
    assert enabled_planes == [
        {"point": [40.0, 50.0, 60.0], "normal": [1.0, 0.0, 0.0]},
        {"point": [40.0, 50.0, 60.0], "normal": [0.0, 1.0, 0.0]},
    ]
    assert view.clip_calls == [1, 0, 1, 0]
    assert view.active_clip is False
    assert restored == [{"camera": "original"}]


def test_capture_viewport_preset_qa_assembly_section_single_axis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_camera(monkeypatch)
    enabled_planes: list[dict[str, list[float]]] = []
    view = _View()
    gui = _Gui(view)

    def fake_enable(active_view: Any, clip: dict[str, list[float]]) -> None:
        enabled_planes.append(clip)
        active_view.clip_calls.append(1)
        active_view.active_clip = True

    monkeypatch.setattr("walter_bridge.viewport._enable_clip_plane", fake_enable)

    result = capture_viewport(
        gui,
        preset="qa_assembly_section",
        section_axis="z",
        resolution=[8, 6],
    )

    assert [img["view"] for img in result["images"]] == ["iso", "section_z"]
    assert result["section_center"] == [0.0, 0.0, 0.0]
    assert enabled_planes == [{"point": [0.0, 0.0, 0.0], "normal": [0.0, 0.0, 1.0]}]
    assert view.clip_calls == [1, 0]
    assert view.active_clip is False


def test_capture_viewport_preset_qa_assembly_section_restores_on_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    restored = _mock_camera(monkeypatch)
    view = _View()
    gui = _Gui(view)
    save_calls = 0
    original_save = view.saveImage

    def flaky_save(path: str, width: int, height: int, background: str) -> None:
        nonlocal save_calls
        save_calls += 1
        if save_calls == 2:
            raise RuntimeError("mid-batch failure")
        original_save(path, width, height, background)

    view.saveImage = flaky_save  # type: ignore[method-assign]
    monkeypatch.setattr(
        "walter_bridge.viewport._enable_clip_plane",
        lambda active_view, _clip: (
            active_view.clip_calls.append(1),
            setattr(active_view, "active_clip", True),
        ),
    )

    with pytest.raises(WalterRpcError) as exc_info:
        capture_viewport(gui, preset="qa_assembly_section", resolution=[8, 6])

    assert exc_info.value.error_code == "EXPORT_FAILED"
    assert view.active_clip is False
    assert view.clip_calls == [1, 0]
    assert restored == [{"camera": "original"}]


def test_capture_viewport_preset_qa_assembly_section_refuses_active_plane(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_camera(monkeypatch)
    view = _View()
    view.active_clip = True

    with pytest.raises(WalterRpcError) as exc_info:
        capture_viewport(_Gui(view), preset="qa_assembly_section")

    assert exc_info.value.error_code == "INVALID_REQUEST"
    assert view.active_clip is True
    assert view.clip_calls == []


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"preset": "bogus"}, "preset must be one of"),
        ({"preset": "custom", "section_axis": "x"}, "only valid with preset='qa_assembly_section'"),
        (
            {"preset": "qa_ortho", "section_axis": "y"},
            "only valid with preset='qa_assembly_section'",
        ),
        ({"preset": "qa_assembly_section", "section_axis": "w"}, "section_axis must be one of"),
    ],
)
def test_capture_viewport_preset_validation_errors(
    kwargs: dict[str, Any],
    match: str,
) -> None:
    with pytest.raises(WalterRpcError, match=match) as exc_info:
        capture_viewport(_Gui(_View()), **kwargs)

    assert exc_info.value.error_code == "INVALID_REQUEST"
