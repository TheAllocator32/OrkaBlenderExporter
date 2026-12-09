from pathlib import Path

from .whaleml import WhaleMLNode, DEFAULT_EXPORT_OPTIONS, dumps


def write_model_scene_node(path: str | Path, name: str, model_file: str, shader_type: str = "pbr") -> None:
    node = WhaleMLNode()
    node.set("name", name)
    node.set("model.file", model_file)
    node.set("shader.type", shader_type)
    Path(path).write_text(dumps(node, DEFAULT_EXPORT_OPTIONS), encoding="utf-8", newline="\n")


def write_light_scene_node(
    path: str | Path,
    name: str,
    light_type: str,
    color,
    intensity: float,
    range_: float,
    inner_cone: float | None = None,
    outer_cone: float | None = None,
    shadow_enable: bool = True,
    shadow_resolution: int = 1024,
) -> None:
    node = WhaleMLNode()
    node.set("name", name)
    node.set("light.type", light_type)
    node.set("light.color", list(color))
    node.set("light.intensity", intensity)
    node.set("light.range", range_)
    if light_type == "spot":
        if inner_cone is not None:
            node.set("spot.inner_cone", inner_cone)
        if outer_cone is not None:
            node.set("spot.outer_cone", outer_cone)
    node.set("shadow.enable", shadow_enable)
    node.set("shadow.resolution", shadow_resolution)
    Path(path).write_text(dumps(node, DEFAULT_EXPORT_OPTIONS), encoding="utf-8", newline="\n")
