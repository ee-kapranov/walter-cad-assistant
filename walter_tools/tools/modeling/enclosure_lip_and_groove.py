"""Create native additive and subtractive enclosure mating boxes."""

from __future__ import annotations

from typing import Any

from walter_bridge.protocol import WalterRpcError


def _body(document: Any, name: str) -> Any:
    body = document.getObject(name)
    if body is None or body.TypeId != "PartDesign::Body":
        raise WalterRpcError(
            "INVALID_REQUEST",
            f"Object {name!r} must be a PartDesign Body",
            data={"object_name": name},
        )
    return body


def _place(feature: Any, position: list[float], application: Any) -> None:
    feature.Placement = application.Placement(
        application.Vector(*position),
        application.Rotation(),
    )


def run(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    import FreeCAD as App

    lip_body = _body(document, params["lip_body_name"])
    groove_body = _body(document, params["groove_body_name"])
    lip_name = params.get("lip_name", "EnclosureLip")
    groove_name = params.get("groove_name", "EnclosureGroove")
    if document.getObject(lip_name) is not None or document.getObject(groove_name) is not None:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Lip and groove object names must not already exist",
        )
    position = [float(value) for value in params["position"]]
    clearance = float(params["clearance"])
    lip = lip_body.newObject("PartDesign::AdditiveBox", lip_name)
    lip.Label = "Enclosure Lip"
    lip.Length = float(params["length"])
    lip.Width = float(params["width"])
    lip.Height = float(params["height"])
    _place(lip, position, App)
    lip_body.Tip = lip

    groove_position = [
        position[0] - clearance,
        position[1] - clearance,
        position[2] - clearance,
    ]
    groove = groove_body.newObject("PartDesign::SubtractiveBox", groove_name)
    groove.Label = "Enclosure Groove"
    groove.Length = float(params["length"]) + clearance * 2
    groove.Width = float(params["width"]) + clearance * 2
    groove.Height = float(params["height"]) + clearance * 2
    _place(groove, groove_position, App)
    groove_body.Tip = groove
    return {
        "lip_name": lip.Name,
        "groove_name": groove.Name,
        "clearance": clearance,
        "native_objects_created": [
            "PartDesign::AdditiveBox",
            "PartDesign::SubtractiveBox",
        ],
    }
