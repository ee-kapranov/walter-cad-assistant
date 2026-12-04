"""Create an expression-driven native cantilever snap-fit on a PartDesign body."""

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


def _placement_expression(feature: Any, axis: str, expression: str) -> None:
    feature.setExpression(f"Placement.Base.{axis}", expression)


def run(document: Any, params: dict[str, Any]) -> dict[str, Any]:
    body = _body(document, params["body_name"])
    varset_name = params.get("varset_name", "SnapFitParameters")
    beam_name = params.get("beam_name", "SnapFitBeam")
    hook_name = params.get("hook_name", "SnapFitHook")
    names = (varset_name, beam_name, hook_name)
    existing = [name for name in names if document.getObject(name) is not None]
    if existing:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "Snap-fit object names must not already exist",
            data={"object_names": existing},
        )

    origin = [float(value) for value in params["origin"]]
    beam_length = float(params["beam_length"])
    hook_depth = float(params["hook_depth"])
    if hook_depth > beam_length:
        raise WalterRpcError(
            "INVALID_REQUEST",
            "HookDepth must not exceed BeamLength",
            data={"hook_depth": hook_depth, "beam_length": beam_length},
        )
    varset = document.addObject("App::VarSet", varset_name)
    varset.Label = "Cantilever Snap-Fit Parameters"
    varset.addProperty("App::PropertyLength", "OriginX", "WALTER Snap Fit")
    varset.addProperty("App::PropertyLength", "OriginY", "WALTER Snap Fit")
    varset.addProperty("App::PropertyLength", "OriginZ", "WALTER Snap Fit")
    varset.addProperty("App::PropertyLength", "BeamLength", "WALTER Snap Fit")
    varset.addProperty("App::PropertyLength", "Width", "WALTER Snap Fit")
    varset.addProperty("App::PropertyLength", "BeamThickness", "WALTER Snap Fit")
    varset.addProperty("App::PropertyLength", "HookDepth", "WALTER Snap Fit")
    varset.addProperty("App::PropertyLength", "HookHeight", "WALTER Snap Fit")
    varset.addProperty("App::PropertyLength", "RootOverlap", "WALTER Snap Fit")
    varset.OriginX = origin[0]
    varset.OriginY = origin[1]
    varset.OriginZ = origin[2]
    varset.BeamLength = beam_length
    varset.Width = float(params["width"])
    varset.BeamThickness = float(params["beam_thickness"])
    varset.HookDepth = hook_depth
    varset.HookHeight = float(params["hook_height"])
    varset.RootOverlap = float(params["root_overlap"])

    beam = body.newObject("PartDesign::AdditiveBox", beam_name)
    beam.Label = "Cantilever Snap-Fit Beam"
    beam.setExpression("Length", f"{varset.Name}.BeamLength + {varset.Name}.RootOverlap")
    beam.setExpression("Width", f"{varset.Name}.Width")
    beam.setExpression("Height", f"{varset.Name}.BeamThickness")
    _placement_expression(beam, "x", f"{varset.Name}.OriginX - {varset.Name}.RootOverlap")
    _placement_expression(beam, "y", f"{varset.Name}.OriginY")
    _placement_expression(beam, "z", f"{varset.Name}.OriginZ")

    hook = body.newObject("PartDesign::AdditiveBox", hook_name)
    hook.Label = "Cantilever Snap-Fit Hook"
    hook.setExpression("Length", f"{varset.Name}.HookDepth")
    hook.setExpression("Width", f"{varset.Name}.Width")
    hook.setExpression("Height", f"{varset.Name}.BeamThickness + {varset.Name}.HookHeight")
    _placement_expression(
        hook,
        "x",
        f"{varset.Name}.OriginX + {varset.Name}.BeamLength - {varset.Name}.HookDepth",
    )
    _placement_expression(hook, "y", f"{varset.Name}.OriginY")
    _placement_expression(hook, "z", f"{varset.Name}.OriginZ")
    body.Tip = hook

    document.recompute()
    shape = body.Shape
    if len(shape.Solids) != 1 or not shape.isValid():
        raise WalterRpcError(
            "RECOMPUTE_FAILED",
            "Snap-fit features did not form one valid solid with the target body",
            data={
                "body_name": body.Name,
                "solid_count": len(shape.Solids),
                "valid": shape.isValid(),
            },
        )
    return {
        "body_name": body.Name,
        "varset_name": varset.Name,
        "beam_name": beam.Name,
        "hook_name": hook.Name,
        "native_feature": True,
        "fully_parametric": len(beam.ExpressionEngine) == 6
        and len(hook.ExpressionEngine) == 6,
    }
