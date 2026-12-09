from __future__ import annotations

import re
import hashlib
import json
from contextlib import contextmanager
from pathlib import Path

import bpy
from mathutils import Matrix, Quaternion

from .whaleml import WhaleMLNode, WPO_TRIM_QUOTES, dumps


WORLD_FOLDERS = ("scenenodes", "models", "physics", "scripts")
SUPPORTED_MODEL_TYPES = {"MESH"}
SUPPORTED_LIGHT_TYPES = {"LIGHT"}
SUPPORTED_EXPORT_TYPES = SUPPORTED_MODEL_TYPES | SUPPORTED_LIGHT_TYPES
FLAT_WHALEML_OPTIONS = WPO_TRIM_QUOTES
EXPORT_MANIFEST_FILE = ".orka_export_manifest.json"


class OrkaExporter(bpy.types.Operator):
    bl_idname = "export_scene.orka_export"
    bl_label = "Orka World"
    bl_description = "Export an Orka WhaleML world folder"
    bl_options = {"PRESET"}

    directory: bpy.props.StringProperty(
        name="World Folder",
        description="Folder that will receive the Orka world structure",
        subtype="DIR_PATH",
    )
    world_name: bpy.props.StringProperty(
        name="World Name",
        description="Base name for the exported .scene.whaleml file",
        default="world",
    )
    scene_name: bpy.props.StringProperty(
        name="Scene Name",
        description="Display name written into scene.name",
        default="Blender Scene",
    )
    use_selection: bpy.props.BoolProperty(
        name="Selected Only",
        description="Export only selected mesh and light objects",
        default=False,
    )
    export_disabled: bpy.props.BoolProperty(
        name="Include Disabled",
        description="Export objects hidden or disabled in the current view layer",
        default=False,
    )
    export_physics: bpy.props.BoolProperty(
        name="Export Physics",
        description="Write physics.body keys and physics settings files for objects that use a body",
        default=True,
    )
    apply_modifiers: bpy.props.BoolProperty(
        name="Apply Modifiers",
        description="Bake evaluated mesh modifiers into exported GLB model files",
        default=True,
    )
    export_materials: bpy.props.BoolProperty(
        name="Export Materials",
        description="Keep Blender material slots on exported GLB model files",
        default=True,
    )
    deduplicate_assets: bpy.props.BoolProperty(
        name="Reuse Identical Assets",
        description="Write one model and SceneNode file for identical exported assets, then instance it from the scene",
        default=True,
    )
    lod_distance: bpy.props.FloatVectorProperty(
        name="LOD Distances",
        description="Scene LOD distance thresholds",
        size=3,
        default=(300.0, 400.0, 800.0),
        min=0.0,
    )

    def execute(self, context):
        output_dir = Path(bpy.path.abspath(self.directory)).expanduser()
        if not str(output_dir).strip():
            self.report({"ERROR"}, "Choose an output folder")
            return {"CANCELLED"}

        output_dir.mkdir(parents=True, exist_ok=True)
        for folder in WORLD_FOLDERS:
            (output_dir / folder).mkdir(exist_ok=True)

        export_objects = self._collect_export_objects(context)
        if not export_objects:
            self.report({"ERROR"}, "No exportable mesh or light objects found")
            return {"CANCELLED"}

        scene_names: set[str] = set()
        asset_names: set[str] = set()
        asset_cache: dict[tuple, tuple[str, str]] = {}
        manifest = _load_export_manifest(output_dir)
        next_manifest = dict(manifest)
        scene_file = WhaleMLNode()
        scene_file.set("scene.name", self.scene_name or context.scene.name or "Blender Scene")
        lod_distances = [float(v) for v in self.lod_distance if v > 0.0]
        if len(lod_distances) < 2:
            lod_distances = [300.0, 400.0, 800.0]
        scene_file.set("scene.lod.distance", lod_distances)

        exported_object_count = 0
        exported_scene_count = 0
        exported_asset_count = 0
        skipped_count = 0

        for obj in export_objects:
            if not self._is_exportable_object(obj):
                skipped_count += 1
                continue

            try:
                if obj.type in SUPPORTED_MODEL_TYPES:
                    did_export, did_scene, did_asset = self._export_mesh_object(
                        context,
                        output_dir,
                        manifest,
                        next_manifest,
                        scene_file,
                        scene_names,
                        asset_names,
                        asset_cache,
                        obj,
                    )
                elif obj.type in SUPPORTED_LIGHT_TYPES:
                    did_export, did_scene, did_asset = self._export_light_object(
                        output_dir,
                        scene_file,
                        scene_names,
                        asset_names,
                        obj,
                    )
                else:
                    did_export = did_scene = did_asset = 0

                exported_object_count += did_export
                exported_scene_count += did_scene
                exported_asset_count += did_asset
            except Exception as exc:
                skipped_count += 1
                self.report({"WARNING"}, f"Skipped {obj.name}: {exc}")

        if exported_object_count == 0:
            self.report({"ERROR"}, "Export failed: no model or light files were written")
            return {"CANCELLED"}

        world_file_name = f"{_sanitize_name(self.world_name or 'world')}.scene.whaleml"
        world_file_path = output_dir / world_file_name
        _write_text(world_file_path, _dump_scene_file(scene_file))
        _write_export_manifest(output_dir, next_manifest)

        message = f"Exported {exported_scene_count} scene object(s), {exported_asset_count} asset(s) to {output_dir}"
        if skipped_count:
            message += f"; skipped {skipped_count}"
        self.report({"INFO"}, message)
        return {"FINISHED"}

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "world_name")
        layout.prop(self, "scene_name")
        layout.prop(self, "lod_distance")
        layout.separator()
        row = layout.row(align=True)
        row.prop(self, "use_selection")
        row.prop(self, "export_disabled")
        layout.separator()
        row = layout.row(align=True)
        row.prop(self, "apply_modifiers")
        row.prop(self, "export_materials")
        row.prop(self, "export_physics")
        layout.prop(self, "deduplicate_assets")

    def _collect_export_objects(self, context):
        source = context.selected_objects if self.use_selection else context.scene.objects
        return [obj for obj in source if obj.type in SUPPORTED_EXPORT_TYPES]

    def _is_exportable_object(self, obj) -> bool:
        if obj.type == "MESH" and not getattr(obj, "orka_export_model", True):
            return False
        if obj.type == "LIGHT" and not getattr(obj, "orka_export_light", True):
            return False
        if not getattr(obj, "orka_reference_in_scene", True):
            return True
        if self.export_disabled:
            return True
        return not obj.hide_get() and not obj.hide_viewport

    def _export_mesh_object(
        self,
        context,
        output_dir: Path,
        manifest: dict[str, str],
        next_manifest: dict[str, str],
        scene_file: WhaleMLNode,
        scene_names: set[str],
        asset_names: set[str],
        asset_cache: dict[tuple, tuple[str, str]],
        obj,
    ) -> tuple[int, int, int]:
        reference_in_scene = getattr(obj, "orka_reference_in_scene", True)
        bake_scale = _bake_scale_enabled(obj, reference_in_scene)
        base_name = _sanitize_name(obj.orka_object_id or obj.name)
        scene_object_name = base_name
        if reference_in_scene:
            scene_object_name = _unique_name(base_name, scene_names)

        model_key = _model_signature(
            context,
            obj,
            self.apply_modifiers,
            self.export_materials,
            bake_scale,
        )
        asset_key = None
        if self.deduplicate_assets:
            asset_key = _asset_signature(
                context,
                obj,
                self.export_physics,
                bake_scale,
                model_key,
            )

        cached_asset = asset_cache.get(asset_key) if asset_key is not None and reference_in_scene else None
        did_asset = 0
        if cached_asset:
            scenenode_filename = cached_asset[1]
        else:
            asset_name = _unique_name(_asset_base_name(obj, scene_object_name), asset_names)
            model_filename = f"{asset_name}.glb"
            scenenode_filename = f"{asset_name}.scenenode.whaleml"

            model_path = output_dir / "models" / model_filename
            scenenode_path = output_dir / "scenenodes" / scenenode_filename

            if self._export_model_if_stale(context, obj, model_path, bake_scale, model_key, manifest):
                next_manifest[_manifest_model_key(model_filename)] = _signature_digest(model_key)
            else:
                next_manifest[_manifest_model_key(model_filename)] = manifest[_manifest_model_key(model_filename)]
            self._write_scenenode(obj, asset_name, model_filename, scenenode_path, output_dir)
            did_asset = 1
            if asset_key is not None:
                asset_cache[asset_key] = (model_filename, scenenode_filename)

        did_scene = 0
        if reference_in_scene:
            self._add_model_scene_object(scene_file, obj, scene_object_name, scenenode_filename, bake_scale)
            did_scene = 1
        return 1, did_scene, did_asset

    def _export_light_object(
        self,
        output_dir: Path,
        scene_file: WhaleMLNode,
        scene_names: set[str],
        asset_names: set[str],
        obj,
    ) -> tuple[int, int, int]:
        reference_in_scene = getattr(obj, "orka_reference_in_scene", True)
        base_name = _sanitize_name(obj.orka_object_id or obj.name)
        scene_object_name = base_name
        if reference_in_scene:
            scene_object_name = _unique_name(base_name, scene_names)

        asset_name = _unique_name(_asset_base_name(obj, scene_object_name), asset_names)
        light_filename = f"{asset_name}.light.whaleml"
        light_path = output_dir / "scenenodes" / light_filename
        self._write_light(obj, asset_name, light_path, output_dir)

        did_scene = 0
        if reference_in_scene:
            self._add_light_scene_object(scene_file, obj, scene_object_name, light_filename)
            did_scene = 1
        return 1, did_scene, 1

    def _write_scenenode(self, obj, safe_name: str, model_filename: str, path: Path, output_dir: Path) -> None:
        node = WhaleMLNode()
        node.set("name", safe_name)
        node.set("model.file", f"../models/{model_filename}")
        node.set("shader.type", obj.orka_shader_type)
        if obj.orka_shader_type == "custom" and obj.orka_shader_file:
            node.set("shader.file", obj.orka_shader_file)

        script_path = self._export_object_script(obj, safe_name, output_dir)
        if script_path:
            node.set("script.file", script_path)
            node.set("script.instance", obj.orka_script_instance)

        physics_body = obj.orka_physics_body
        if self.export_physics and physics_body != "none":
            settings_filename = _physics_settings_filename(safe_name, physics_body)
            node.set("physics.body.type", physics_body)
            node.set("physics.body.settings", f"../physics/{settings_filename}")
            self._write_physics_settings(obj, path.parent.parent / "physics" / settings_filename, physics_body)

        if obj.orka_user_data:
            node.set("userdata.string", obj.orka_user_data)
        if obj.orka_user_data_file:
            node.set("userdata.file", obj.orka_user_data_file)

        _write_text(path, dumps(node, FLAT_WHALEML_OPTIONS))

    def _write_light(self, obj, safe_name: str, path: Path, output_dir: Path) -> None:
        light_type = _resolved_light_type(obj)
        node = WhaleMLNode()
        node.set("name", safe_name)
        node.set("light.type", light_type)
        node.set("light.color", _light_color(obj))
        node.set("light.intensity", obj.orka_light_intensity)
        node.set("light.range", obj.orka_light_range)

        if light_type == "spot":
            node.set("spot.inner_cone", obj.orka_light_inner_cone)
            node.set("spot.outer_cone", obj.orka_light_outer_cone)

        node.set("shadow.enable", obj.orka_light_shadow_enable)
        node.set("shadow.resolution", obj.orka_light_shadow_resolution)

        script_path = self._export_object_script(obj, safe_name, output_dir)
        if script_path:
            node.set("script.file", script_path)
            node.set("script.instance", obj.orka_script_instance)

        _write_text(path, dumps(node, FLAT_WHALEML_OPTIONS))

    def _export_object_script(self, obj, safe_name: str, output_dir: Path) -> str:
        if obj.orka_script_text:
            extension = "lua" if obj.orka_script_language == "lua" else "as"
            script_file = output_dir / "scripts" / f"{safe_name}.{extension}"
            _write_text(script_file, obj.orka_script_text.as_string())
            return f"../scripts/{script_file.name}"
        return obj.orka_script_file

    def _write_physics_settings(self, obj, path: Path, physics_body: str) -> None:
        settings = WhaleMLNode()
        shape = obj.orka_collision_shape
        if physics_body == "rigid":
            settings.set("mass", obj.orka_mass)
            settings.set("friction", obj.orka_friction)
            settings.set("restitution", obj.orka_restitution)
            settings.set("collision_shape", shape)
            _write_collision_shape_details(settings, obj, shape)
            settings.set("linear_damping", obj.orka_linear_damping)
            settings.set("angular_damping", obj.orka_angular_damping)
            settings.set("rolling_friction", obj.orka_rolling_friction)
            settings.set("spinning_friction", obj.orka_spinning_friction)
            settings.set("ccd", obj.orka_ccd)
            settings.set("ccd_motion_threshold", obj.orka_ccd_motion_threshold)
            settings.set("ccd_swept_sphere_radius", obj.orka_ccd_swept_sphere_radius)
            settings.set("kinematic", obj.orka_kinematic)
        elif physics_body == "ghost":
            settings.set("collision_shape", shape)
            _write_collision_shape_details(settings, obj, shape)
        elif physics_body == "soft":
            settings.set("mass", obj.orka_mass)
            settings.set("linear_stiffness", obj.orka_soft_linear_stiffness)
            settings.set("angular_stiffness", obj.orka_soft_angular_stiffness)
            settings.set("volume_stiffness", obj.orka_soft_volume_stiffness)
            settings.set("damping", obj.orka_soft_damping)
            settings.set("friction", obj.orka_friction)
            settings.set("pose_matching", obj.orka_soft_pose_matching)
            settings.set("pressure", obj.orka_soft_pressure)
            settings.set("bending_constraints", obj.orka_soft_bending_constraints)

        _write_text(path, dumps(settings, FLAT_WHALEML_OPTIONS))

    def _add_model_scene_object(self, scene_file: WhaleMLNode, obj, safe_name: str, scenenode_filename: str, bake_scale: bool) -> None:
        prefix = f"scene.objects.{safe_name}"
        scene_file.set(f"{prefix}.type", "model")
        scene_file.set(f"{prefix}.file", f"scenenodes/{scenenode_filename}")
        scene_file.set(f"{prefix}.position", _scene_vector3(obj.location))
        scene_file.set(f"{prefix}.rotation", _scene_quaternion(_object_rotation_quaternion(obj)))
        scene_file.set(f"{prefix}.scale", [1.0, 1.0, 1.0] if bake_scale else _scene_scale(obj.scale))

    def _add_light_scene_object(self, scene_file: WhaleMLNode, obj, safe_name: str, light_filename: str) -> None:
        prefix = f"scene.objects.{safe_name}"
        scene_file.set(f"{prefix}.type", "light")
        scene_file.set(f"{prefix}.file", f"scenenodes/{light_filename}")
        scene_file.set(f"{prefix}.position", _scene_vector3(obj.location))
        scene_file.set(f"{prefix}.rotation", _scene_quaternion(_object_rotation_quaternion(obj)))

    def _export_model_glb(self, context, obj, model_path: Path, bake_scale: bool) -> None:
        with _single_local_mesh_selection(context, obj, self.apply_modifiers, self.export_materials, bake_scale):
            _export_gltf_with_compatible_args(
                filepath=str(model_path),
                use_selection=True,
                export_format="GLB",
                export_yup=True,
                export_apply=False,
                export_animations=False,
            )

    def _export_model_if_stale(self, context, obj, model_path: Path, bake_scale: bool, model_key: tuple, manifest: dict[str, str]) -> bool:
        manifest_key = _manifest_model_key(model_path.name)
        current_digest = _signature_digest(model_key)
        if model_path.exists() and manifest.get(manifest_key) == current_digest:
            return False
        self._export_model_glb(context, obj, model_path, bake_scale)
        return True

    def invoke(self, context, event):
        if not self.directory:
            self.directory = bpy.path.abspath("//orka_world")
        if not self.scene_name:
            self.scene_name = context.scene.name or "Blender Scene"
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}


@contextmanager
def _single_local_mesh_selection(context, obj, apply_modifiers: bool, export_materials: bool, bake_scale: bool):
    view_layer = context.view_layer
    original_active = view_layer.objects.active
    selected = list(context.selected_objects)

    depsgraph = context.evaluated_depsgraph_get()
    if apply_modifiers:
        evaluated = obj.evaluated_get(depsgraph)
        mesh = bpy.data.meshes.new_from_object(evaluated, depsgraph=depsgraph)
    else:
        mesh = obj.data.copy()
    if bake_scale:
        _bake_object_scale(mesh, obj.scale)
    temp = bpy.data.objects.new(f"{obj.name}_OrkaExport", mesh)
    # Transform lives in .scene.whaleml. Keep the temporary glTF node identity so
    # Blender's Y-up export conversion cannot rotate non-uniform scale axes.
    temp.location = (0.0, 0.0, 0.0)
    temp.rotation_euler = (0.0, 0.0, 0.0)
    temp.scale = (1.0, 1.0, 1.0)
    if export_materials:
        _copy_material_slots(obj, temp)
    else:
        temp.data.materials.clear()

    context.collection.objects.link(temp)
    try:
        bpy.ops.object.select_all(action="DESELECT")
        temp.select_set(True)
        view_layer.objects.active = temp
        yield temp
    finally:
        bpy.ops.object.select_all(action="DESELECT")
        for selected_obj in selected:
            if selected_obj.name in bpy.data.objects:
                selected_obj.select_set(True)
        if original_active and original_active.name in bpy.data.objects:
            view_layer.objects.active = original_active
        bpy.data.objects.remove(temp, do_unlink=True)
        bpy.data.meshes.remove(mesh)


def _copy_material_slots(source, target) -> None:
    target.data.materials.clear()
    for material in source.data.materials:
        target.data.materials.append(material)


def _bake_object_scale(mesh, scale) -> None:
    mesh.transform(Matrix.Diagonal((float(scale[0]), float(scale[1]), float(scale[2]), 1.0)))
    mesh.update()


def _bake_scale_enabled(obj, reference_in_scene: bool) -> bool:
    return not reference_in_scene or bool(getattr(obj, "orka_bake_scale", False))


def _asset_base_name(obj, fallback: str) -> str:
    name = obj.orka_object_id or getattr(obj.data, "name", "") or obj.name or fallback
    return _sanitize_name(name)


def _asset_signature(context, obj, export_physics: bool, bake_scale: bool, model_key: tuple) -> tuple:
    return (
        "orka_asset_v3",
        model_key,
        _scene_node_property_signature(obj, export_physics),
    )


def _model_signature(context, obj, apply_modifiers: bool, export_materials: bool, bake_scale: bool) -> tuple:
    return (
        "orka_model_v1",
        _mesh_content_signature(context, obj, apply_modifiers, export_materials),
        ("bake_scale", bool(bake_scale), _rounded_vector(obj.scale) if bake_scale else None),
    )


def _mesh_content_signature(context, obj, apply_modifiers: bool, export_materials: bool) -> tuple:
    mesh = None
    remove_mesh = False
    if apply_modifiers and obj.modifiers:
        depsgraph = context.evaluated_depsgraph_get()
        evaluated = obj.evaluated_get(depsgraph)
        mesh = bpy.data.meshes.new_from_object(evaluated, depsgraph=depsgraph)
        remove_mesh = True
    else:
        mesh = obj.data

    try:
        return (
            bool(apply_modifiers),
            bool(export_materials),
            _hash_mesh(mesh, export_materials),
        )
    finally:
        if remove_mesh:
            bpy.data.meshes.remove(mesh)


def _hash_mesh(mesh, export_materials: bool) -> str:
    digest = hashlib.sha1()
    digest.update(f"verts:{len(mesh.vertices)};polys:{len(mesh.polygons)};loops:{len(mesh.loops)}".encode())
    for vertex in mesh.vertices:
        _update_vector_hash(digest, vertex.co)
    for polygon in mesh.polygons:
        digest.update(f"poly:{polygon.material_index}:".encode())
        digest.update(",".join(str(index) for index in polygon.vertices).encode())
        digest.update(b";")
    for uv_layer in mesh.uv_layers:
        digest.update(f"uv:{uv_layer.name}:".encode())
        for data in uv_layer.data:
            _update_vector_hash(digest, data.uv)
    for color_attribute in mesh.color_attributes:
        digest.update(f"color:{color_attribute.name}:{color_attribute.data_type}:".encode())
        for data in color_attribute.data:
            color = getattr(data, "color", None)
            if color is not None:
                _update_vector_hash(digest, color)
    if export_materials:
        for material in mesh.materials:
            _update_material_hash(digest, material)
    return digest.hexdigest()


def _update_material_hash(digest, material) -> None:
    if material is None:
        digest.update(b"mat:none;")
        return
    digest.update(f"mat:{material.name_full}:".encode())
    _update_vector_hash(digest, getattr(material, "diffuse_color", ()))
    digest.update(f"use_nodes:{bool(material.use_nodes)};".encode())
    node_tree = getattr(material, "node_tree", None)
    if not node_tree:
        return
    for node in sorted(node_tree.nodes, key=lambda item: item.name):
        digest.update(f"node:{node.name}:{node.bl_idname}:".encode())
        image = getattr(node, "image", None)
        if image is not None:
            digest.update(f"image:{image.name}:{bpy.path.abspath(image.filepath)};".encode())
        for input_socket in node.inputs:
            if hasattr(input_socket, "default_value"):
                digest.update(f"in:{input_socket.name}:".encode())
                _update_hash_value(digest, input_socket.default_value)


def _scene_node_property_signature(obj, export_physics: bool) -> tuple:
    shader_file = obj.orka_shader_file if obj.orka_shader_type == "custom" else ""
    return (
        ("shader", obj.orka_shader_type, shader_file),
        _script_signature(obj),
        _physics_signature(obj, export_physics),
        ("userdata", obj.orka_user_data, obj.orka_user_data_file),
    )


def _script_signature(obj) -> tuple:
    if obj.orka_script_text:
        return (
            "script_text",
            obj.orka_script_language,
            obj.orka_script_text.as_string(),
            bool(obj.orka_script_instance),
        )
    if not obj.orka_script_file:
        return ("script", "none")
    return (
        "script_file",
        obj.orka_script_file,
        bool(obj.orka_script_instance),
    )


def _physics_signature(obj, export_physics: bool) -> tuple:
    body = obj.orka_physics_body
    if not export_physics or body == "none":
        return ("physics", "none")

    shape = obj.orka_collision_shape
    shape_settings = ("auto_bounds", bool(obj.orka_auto_bounds))
    if not obj.orka_auto_bounds:
        if shape == "box":
            shape_settings = ("box_size", _rounded_vector(obj.orka_box_size))
        elif shape == "sphere":
            shape_settings = ("sphere_radius", _rounded_float(obj.orka_sphere_radius))
        elif shape == "capsule":
            shape_settings = (
                "capsule",
                _rounded_float(obj.orka_capsule_radius),
                _rounded_float(obj.orka_capsule_height),
            )

    if body == "rigid":
        return (
            "physics",
            "rigid",
            shape,
            shape_settings,
            _rounded_float(obj.orka_mass),
            _rounded_float(obj.orka_friction),
            _rounded_float(obj.orka_restitution),
            _rounded_float(obj.orka_linear_damping),
            _rounded_float(obj.orka_angular_damping),
            _rounded_float(obj.orka_rolling_friction),
            _rounded_float(obj.orka_spinning_friction),
            bool(obj.orka_ccd),
            _rounded_float(obj.orka_ccd_motion_threshold),
            _rounded_float(obj.orka_ccd_swept_sphere_radius),
            bool(obj.orka_kinematic),
        )
    if body == "ghost":
        return ("physics", "ghost", shape, shape_settings)
    if body == "soft":
        return (
            "physics",
            "soft",
            _rounded_float(obj.orka_mass),
            _rounded_float(obj.orka_soft_linear_stiffness),
            _rounded_float(obj.orka_soft_angular_stiffness),
            _rounded_float(obj.orka_soft_volume_stiffness),
            _rounded_float(obj.orka_soft_damping),
            _rounded_float(obj.orka_friction),
            _rounded_float(obj.orka_soft_pose_matching),
            _rounded_float(obj.orka_soft_pressure),
            int(obj.orka_soft_bending_constraints),
        )
    return ("physics", body)


def _update_vector_hash(digest, value) -> None:
    digest.update(",".join(str(_rounded_float(component)) for component in value).encode())
    digest.update(b";")


def _update_hash_value(digest, value) -> None:
    if isinstance(value, (int, float, bool)):
        digest.update(str(_rounded_float(value) if not isinstance(value, bool) else bool(value)).encode())
    elif isinstance(value, str):
        digest.update(value.encode())
    else:
        try:
            _update_vector_hash(digest, value)
        except TypeError:
            digest.update(repr(value).encode())
    digest.update(b";")


def _rounded_vector(value) -> tuple[float, ...]:
    return tuple(_rounded_float(component) for component in value)


def _rounded_float(value) -> float:
    return round(float(value), 6)


def _load_export_manifest(output_dir: Path) -> dict[str, str]:
    path = output_dir / EXPORT_MANIFEST_FILE
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    models = data.get("models", {})
    if not isinstance(models, dict):
        return {}
    return {str(key): str(value) for key, value in models.items() if isinstance(value, str)}


def _write_export_manifest(output_dir: Path, models: dict[str, str]) -> None:
    payload = {
        "version": 1,
        "models": dict(sorted(models.items())),
    }
    _write_text(output_dir / EXPORT_MANIFEST_FILE, json.dumps(payload, indent=2, sort_keys=True) + "\n")


def _manifest_model_key(model_filename: str) -> str:
    return f"models/{model_filename}"


def _signature_digest(signature: tuple) -> str:
    encoded = json.dumps(signature, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha1(encoded.encode("utf-8")).hexdigest()


def _dump_scene_file(scene_file: WhaleMLNode) -> str:
    lines: list[str] = []
    lines.append(_dump_flat_value("scene.name", scene_file.get_value("scene.name", "Unnamed Scene")))

    lod_distances = scene_file.get_values("scene.lod.distance")
    if lod_distances:
        lines.append(_dump_flat_value("scene.lod.distance", lod_distances))

    lines.append("scene.objects")
    objects = scene_file.get("scene.objects")
    if objects:
        for object_name, object_node in objects.children.items():
            lines.append(f"    {object_name}")
            for key in ("type", "file", "position", "rotation", "scale"):
                child = object_node.children.get(key)
                if child is not None:
                    lines.append(_dump_child_entry(key, child, 2))

    return "\n".join(lines) + "\n"


def _dump_flat_value(path: str, value) -> str:
    node = WhaleMLNode()
    node.set(path, value)
    return dumps(node, FLAT_WHALEML_OPTIONS).strip()


def _dump_child_entry(key: str, child: WhaleMLNode, indent_level: int) -> str:
    node = WhaleMLNode()
    node.children[key] = child
    return f"{' ' * (indent_level * 4)}{dumps(node, FLAT_WHALEML_OPTIONS).strip()}"


def _write_collision_shape_details(settings: WhaleMLNode, obj, shape: str) -> None:
    if obj.orka_auto_bounds:
        return

    if shape == "box":
        settings.set("box_size", _vector3(obj.orka_box_size))
    elif shape == "sphere":
        settings.set("sphere_radius", obj.orka_sphere_radius)
    elif shape == "capsule":
        settings.set("capsule_radius", obj.orka_capsule_radius)
        settings.set("capsule_height", obj.orka_capsule_height)


def _export_gltf_with_compatible_args(**kwargs) -> None:
    args = dict(kwargs)
    for attempt in range(8):
        try:
            bpy.ops.export_scene.gltf(**args)
            return
        except TypeError as exc:
            message = str(exc)
            match = re.search(r"keyword \"([^\"]+)\" unrecognized", message)
            if not match:
                match = re.search(r"Converting py args to operator properties:.*?\"([^\"]+)\"", message)
            if not match:
                raise
            args.pop(match.group(1), None)
    bpy.ops.export_scene.gltf(**args)


def _physics_settings_filename(name: str, physics_body: str) -> str:
    if physics_body == "rigid":
        return f"{name}.rigidbody.whaleml"
    if physics_body == "soft":
        return f"{name}.softbody.whaleml"
    return f"{name}.ghostobject.whaleml"


def _resolved_light_type(obj) -> str:
    configured_type = getattr(obj, "orka_light_type", "auto")
    if configured_type in {"point", "spot"}:
        return configured_type
    return "spot" if getattr(obj.data, "type", "") == "SPOT" else "point"


def _light_color(obj) -> list[float]:
    color = getattr(obj.data, "color", (1.0, 1.0, 1.0))
    return [_clamp_float(color[index], 0.0, 1.0) for index in range(3)]


def _clamp_float(value, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, float(value)))


def _vector3(value) -> list[float]:
    return [float(value[0]), float(value[1]), float(value[2])]


def _scene_vector3(value) -> list[float]:
    # Blender is Z-up, while Orka scene transforms are Y-up.
    return [float(value[0]), float(value[2]), float(value[1])]


def _scene_scale(value) -> list[float]:
    return _scene_vector3(value)


def _object_rotation_quaternion(obj):
    if obj.rotation_mode == "QUATERNION":
        return obj.rotation_quaternion
    if obj.rotation_mode == "AXIS_ANGLE":
        angle, x, y, z = obj.rotation_axis_angle
        return Quaternion((x, y, z), angle)
    return obj.rotation_euler.to_quaternion()


def _scene_quaternion(value) -> list[float]:
    conversion = Matrix(((1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, 1.0, 0.0)))
    rotation = value.to_matrix().to_3x3()
    converted = conversion @ rotation @ conversion.inverted()
    return _quaternion_wxyz(converted.to_quaternion())


def _quaternion_wxyz(value) -> list[float]:
    return [float(value.w), float(value.x), float(value.y), float(value.z)]


def _sanitize_name(name: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip())
    safe = safe.strip("_")
    return safe or "object"


def _unique_name(name: str, used: set[str]) -> str:
    candidate = name
    index = 2
    while candidate in used:
        candidate = f"{name}_{index}"
        index += 1
    used.add(candidate)
    return candidate


def _write_text(path: Path, data: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data, encoding="utf-8", newline="\n")


def menu_func_export(self, context):
    self.layout.operator(OrkaExporter.bl_idname, text="Orka World (.scene.whaleml)")


def register():
    bpy.utils.register_class(OrkaExporter)
    bpy.types.TOPBAR_MT_file_export.append(menu_func_export)


def unregister():
    bpy.types.TOPBAR_MT_file_export.remove(menu_func_export)
    bpy.utils.unregister_class(OrkaExporter)
