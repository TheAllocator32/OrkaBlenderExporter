from __future__ import annotations

import math

import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Vector


_DRAW_HANDLER = None
_SEGMENTS = 96


def register():
    global _DRAW_HANDLER
    if _DRAW_HANDLER is None:
        _DRAW_HANDLER = bpy.types.SpaceView3D.draw_handler_add(
            _draw_orka_light_overlays,
            (),
            "WINDOW",
            "POST_VIEW",
        )


def unregister():
    global _DRAW_HANDLER
    if _DRAW_HANDLER is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_DRAW_HANDLER, "WINDOW")
        _DRAW_HANDLER = None


def _draw_orka_light_overlays():
    context = bpy.context
    objects = _visible_light_objects(context)
    if not objects:
        return

    shader = _line_shader()
    if shader is None:
        return
    gpu.state.blend_set("ALPHA")
    gpu.state.depth_test_set("LESS_EQUAL")
    try:
        for obj in objects:
            _draw_light_overlay(shader, obj)
    finally:
        gpu.state.depth_test_set("NONE")
        gpu.state.blend_set("NONE")


def _visible_light_objects(context) -> list:
    objects = []
    for obj in context.selected_objects:
        if _should_draw_light(obj):
            objects.append(obj)
    return objects


def _should_draw_light(obj) -> bool:
    return (
        obj is not None
        and obj.type == "LIGHT"
        and getattr(obj, "orka_light_show_editor_display", True)
        and not obj.hide_get()
        and not obj.hide_viewport
    )


def _draw_light_overlay(shader, obj) -> None:
    color = _light_color(obj)
    range_ = max(0.001, float(getattr(obj, "orka_light_range", 25.0)))
    if _resolved_light_type(obj) != "spot":
        _draw_range_sphere(shader, obj, range_, (*color, 0.32))
        return

    outer_cone = max(0.001, float(getattr(obj, "orka_light_outer_cone", 40.0)))
    inner_cone = min(max(0.001, float(getattr(obj, "orka_light_inner_cone", 25.0))), outer_cone)
    _draw_spot_cone(shader, obj, range_, outer_cone, (*color, 0.72))
    _draw_spot_cone(shader, obj, range_, inner_cone, (*color, 0.38))


def _draw_range_sphere(shader, obj, radius: float, color) -> None:
    center = obj.matrix_world.translation
    axes = (
        (Vector((1.0, 0.0, 0.0)), Vector((0.0, 1.0, 0.0))),
        (Vector((1.0, 0.0, 0.0)), Vector((0.0, 0.0, 1.0))),
        (Vector((0.0, 1.0, 0.0)), Vector((0.0, 0.0, 1.0))),
    )
    vertices = []
    for axis_a, axis_b in axes:
        vertices.extend(_circle_segments(center, axis_a * radius, axis_b * radius, _SEGMENTS))
    _draw_lines(shader, vertices, color)


def _draw_spot_cone(shader, obj, range_: float, cone_degrees: float, color) -> None:
    matrix = obj.matrix_world
    rotation = matrix.to_3x3()

    radius = math.tan(math.radians(cone_degrees) * 0.5) * range_
    center = matrix @ Vector((0.0, 0.0, -range_))
    x_axis = (rotation @ Vector((1.0, 0.0, 0.0))).normalized() * radius
    y_axis = (rotation @ Vector((0.0, 1.0, 0.0))).normalized() * radius
    vertices = _circle_segments(center, x_axis, y_axis, _SEGMENTS)
    _draw_lines(shader, vertices, color)


def _circle_segments(center: Vector, axis_a: Vector, axis_b: Vector, segments: int) -> list[Vector]:
    vertices = []
    previous = center + axis_a
    for index in range(1, segments + 1):
        angle = (math.tau * index) / segments
        current = center + axis_a * math.cos(angle) + axis_b * math.sin(angle)
        vertices.extend((previous, current))
        previous = current
    return vertices


def _draw_lines(shader, vertices: list[Vector], color) -> None:
    if not vertices:
        return
    shader.bind()
    shader.uniform_float("color", color)
    batch = batch_for_shader(shader, "LINES", {"pos": [tuple(vertex) for vertex in vertices]})
    batch.draw(shader)


def _line_shader():
    try:
        return gpu.shader.from_builtin("UNIFORM_COLOR")
    except Exception:
        try:
            return gpu.shader.from_builtin("3D_UNIFORM_COLOR")
        except Exception:
            return None


def _resolved_light_type(obj) -> str:
    configured_type = getattr(obj, "orka_light_type", "auto")
    if configured_type in {"point", "spot"}:
        return configured_type
    return "spot" if getattr(obj.data, "type", "") == "SPOT" else "point"


def _light_color(obj) -> tuple[float, float, float]:
    color = getattr(obj.data, "color", (1.0, 0.85, 0.35))
    return (
        max(0.0, min(1.0, float(color[0]))),
        max(0.0, min(1.0, float(color[1]))),
        max(0.0, min(1.0, float(color[2]))),
    )
