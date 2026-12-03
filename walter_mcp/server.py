"""Strict, thin MCP tools that proxy to the in-process bridge."""

from __future__ import annotations

import base64
from typing import Annotated, Any

from mcp.server.mcpserver import Image, MCPServer
from pydantic import Field

from walter_mcp.client import WalterClient

server = MCPServer(
    "W.A.L.T.E.R.",
    version="0.1.0",
    instructions=(
        "Use live FreeCAD inspections before writes. Every mutation must pass the latest "
        "state_revision as expected_revision and must never assume an internal model cache."
    ),
)
client = WalterClient()


def _params(**kwargs: Any) -> dict[str, Any]:
    return {key: value for key, value in kwargs.items() if value is not None}


@server.tool()
def bridge_hello() -> dict[str, Any]:
    """Check W.A.L.T.E.R. connectivity, protocol compatibility, and active document state."""
    return client.call("walter.hello")


@server.tool()
def inspect_document(
    doc_name: str | None = None,
    depth: Annotated[int, Field(ge=0, le=20)] = 2,
    filter: str | None = None,
) -> dict[str, Any]:
    """Inspect the live FreeCAD DAG, parameter sets, and monotonic state_revision."""
    return client.call(
        "inspect_document",
        _params(doc_name=doc_name, depth=depth, filter=filter),
    )


@server.tool()
def get_selection(doc_name: str | None = None) -> dict[str, Any]:
    """Resolve native FreeCAD selection to object geometry and feature provenance."""
    return client.call("get_selection", _params(doc_name=doc_name))


@server.tool(structured_output=False)
def capture_viewport(
    doc_name: str | None = None,
    views: list[str] | None = None,
    display_mode: str = "rendered",
    resolution: list[int] | None = None,
) -> list[Any]:
    """Capture standard native FreeCAD views as MCP images without moving the final camera."""
    result = client.call(
        "capture_viewport",
        _params(
            doc_name=doc_name,
            views=views if views is not None else ["iso"],
            display_mode=display_mode,
            resolution=resolution if resolution is not None else [1024, 768],
        ),
    )
    images = result.pop("images")
    result["images"] = [
        {key: value for key, value in image.items() if key != "data_base64"} for image in images
    ]
    content: list[Any] = [result]
    content.extend(
        Image(data=base64.b64decode(image["data_base64"]), format="png")
        for image in images
    )
    return content


@server.tool()
def create_box(
    expected_revision: Annotated[int, Field(ge=0)],
    length: Annotated[float, Field(gt=0)] = 10.0,
    width: Annotated[float, Field(gt=0)] = 10.0,
    height: Annotated[float, Field(gt=0)] = 10.0,
    body_name: str = "Body",
    object_name: str = "Box",
    label: str = "WALTER Box",
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Create one native PartDesign AdditiveBox inside a Body as one undoable transaction."""
    return client.call(
        "create_box",
        _params(
            expected_revision=expected_revision,
            length=length,
            width=width,
            height=height,
            body_name=body_name,
            object_name=object_name,
            label=label,
            doc_name=doc_name,
        ),
    )


@server.tool()
def resize_box(
    object_name: str,
    expected_revision: Annotated[int, Field(ge=0)],
    length: Annotated[float | None, Field(gt=0)] = None,
    width: Annotated[float | None, Field(gt=0)] = None,
    height: Annotated[float | None, Field(gt=0)] = None,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Resize one native PartDesign AdditiveBox in a guarded atomic transaction."""
    return client.call(
        "resize_box",
        _params(
            expected_revision=expected_revision,
            length=length,
            width=width,
            height=height,
            object_name=object_name,
            doc_name=doc_name,
        ),
    )


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
