"""Optional headless Blender studio render and turntable renderer."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any


def run(params: dict[str, Any]) -> dict[str, Any]:
    input_path = params.get("input_path")
    output_path = params.get("output_path")
    if not isinstance(input_path, str) or not input_path.strip():
        raise ValueError("input_path must be a non-empty string")
    if not isinstance(output_path, str) or not output_path.strip():
        raise ValueError("output_path must be a non-empty string")
    source = Path(input_path).expanduser().resolve()
    target = Path(output_path).expanduser().resolve()
    if not source.is_file():
        raise ValueError(f"input_path not found: {source}")
    if not target.parent.is_dir():
        raise ValueError("output_path parent directory does not exist")
    if target.suffix.lower() not in {".png", ".jpg", ".jpeg", ".mp4"}:
        raise ValueError("output_path must use .png, .jpg, .jpeg, or .mp4")
    binary = params.get("blender_binary") or shutil.which("blender")
    if not binary:
        return {
            "binary": None,
            "input_path": str(source),
            "output_path": str(target),
            "rendered": False,
            "status": "blender_unavailable",
        }

    mode = params.get("mode", "still")
    samples = int(params.get("samples", 16))
    timeout_seconds = float(params.get("timeout_seconds", 55.0))
    script = Path(tempfile.mkstemp(prefix="walter-blender-", suffix=".py")[1])
    script.write_text(
        """
import bpy, os, sys
source, target, mode, samples = sys.argv[-4:]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=source)
bpy.ops.object.select_all(action='SELECT')
for obj in bpy.context.selected_objects:
    if obj.type == 'MESH':
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.shade_smooth()
world = bpy.context.scene.world
if world is None:
    world = bpy.data.worlds.new('WALTER World')
    bpy.context.scene.world = world
world.use_nodes = True
bpy.context.scene.render.engine = 'BLENDER_EEVEE'
bpy.context.scene.eevee.taa_render_samples = int(samples)
bpy.context.scene.render.resolution_x = 960
bpy.context.scene.render.resolution_y = 540
bpy.context.scene.render.resolution_percentage = 100
bpy.context.scene.render.image_settings.file_format = 'PNG'
bpy.context.scene.render.filepath = target
if mode == 'turntable':
    bpy.context.scene.render.image_settings.file_format = 'FFMPEG'
    bpy.context.scene.render.ffmpeg.format = 'MPEG4'
bpy.ops.render.render(write_still=(mode != 'turntable'))
""",
        encoding="utf-8",
    )
    completed = subprocess.run(
        [
            binary,
            "--background",
            "--python",
            str(script),
            "--",
            str(source),
            str(target),
            mode,
            str(samples),
        ],
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        check=False,
    )
    script.unlink(missing_ok=True)
    return {
        "binary": binary,
        "input_path": str(source),
        "output_path": str(target),
        "mode": mode,
        "samples": samples,
        "rendered": completed.returncode == 0 and target.exists(),
        "exit_code": completed.returncode,
        "stdout": completed.stdout[-4000:],
        "stderr": completed.stderr[-4000:],
    }
