from .whaleml import WhaleMLNode


def add_model(scene_file: WhaleMLNode, object_id: str, file_path: str, position, rotation, scale) -> None:
    prefix = f"scene.objects.{object_id}"
    scene_file.set(f"{prefix}.type", "model")
    scene_file.set(f"{prefix}.file", file_path)
    scene_file.set(f"{prefix}.position", list(position))
    scene_file.set(f"{prefix}.rotation", list(rotation))
    scene_file.set(f"{prefix}.scale", list(scale))


def add_light(scene_file: WhaleMLNode, object_id: str, file_path: str, position, rotation) -> None:
    prefix = f"scene.objects.{object_id}"
    scene_file.set(f"{prefix}.type", "light")
    scene_file.set(f"{prefix}.file", file_path)
    scene_file.set(f"{prefix}.position", list(position))
    scene_file.set(f"{prefix}.rotation", list(rotation))
