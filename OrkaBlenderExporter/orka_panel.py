import re

import bpy


LUA_DEFAULT_SCRIPT = """function create(self)
    -- Called on creation
end

function update(self, delta)
    -- Called every frame
end

function destroy(self)
    -- Called before destruction
end
"""


ANGELSCRIPT_MODEL_DEFAULT_SCRIPT = """void create(ModelSceneNode@ self) {
    
}

void update(ModelSceneNode@ self, float delta) {
    
}

void destroy(ModelSceneNode@ self) {
}
"""


ANGELSCRIPT_SCENENODE_DEFAULT_SCRIPT = """void create(SceneNode@ self) {

}

void update(SceneNode@ self, float delta) {

}

void destroy(SceneNode@ self) {
}
"""


class ORKA_OT_CreateObjectScript(bpy.types.Operator):
    bl_idname = "orka.create_object_script"
    bl_label = "New Script"
    bl_description = "Create or reset the selected object's Orka script text"
    bl_options = {"REGISTER", "UNDO"}

    reset: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        obj = context.object
        if obj is None or obj.type not in {"MESH", "LIGHT"}:
            self.report({"ERROR"}, "Select a mesh or light object")
            return {"CANCELLED"}

        text = obj.orka_script_text
        if text is None or self.reset:
            name = _script_text_name(obj)
            text = bpy.data.texts.get(name) or bpy.data.texts.new(name)
            text.clear()
            text.write(_default_script(obj, obj.orka_script_language))
            obj.orka_script_text = text

        _open_text_in_editor(context, text)
        return {"FINISHED"}


class ORKA_OT_OpenObjectScript(bpy.types.Operator):
    bl_idname = "orka.open_object_script"
    bl_label = "Open Script"
    bl_description = "Open the selected object's Orka script text"
    bl_options = {"REGISTER"}

    def execute(self, context):
        obj = context.object
        if obj is None or obj.type not in {"MESH", "LIGHT"}:
            self.report({"ERROR"}, "Select a mesh or light object")
            return {"CANCELLED"}

        if obj.orka_script_text is None:
            bpy.ops.orka.create_object_script(reset=False)
            return {"FINISHED"}

        _open_text_in_editor(context, obj.orka_script_text)
        return {"FINISHED"}


class OBJECT_PT_OrkaEnginePanel(bpy.types.Panel):
    bl_label = "Orka Export"
    bl_idname = "OBJECT_PT_orka_engine"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "object"

    @classmethod
    def poll(cls, context):
        return context.object is not None

    def draw(self, context):
        layout = self.layout
        obj = context.object

        if obj.type == "MESH":
            self._draw_mesh(layout, obj)
        elif obj.type == "LIGHT":
            self._draw_light(layout, obj)
        else:
            box = layout.box()
            box.label(text="Unsupported object type", icon="INFO")
            box.label(text="Only mesh model and light export is currently enabled.")

    def _draw_mesh(self, layout, obj):
        header = layout.row(align=True)
        header.prop(obj, "orka_export_model", text="Export")
        header.prop(obj, "orka_reference_in_scene", text="Scene")
        header.label(text="Model", icon="MESH_DATA")

        model_box = layout.box()
        model_box.prop(obj, "orka_object_id")
        row = model_box.row(align=True)
        row.enabled = obj.orka_reference_in_scene
        row.prop(obj, "orka_bake_scale")
        if not obj.orka_reference_in_scene:
            model_box.label(text="Bake Scale is automatic when Scene is off", icon="INFO")
        model_box.prop(obj, "orka_shader_type")
        if obj.orka_shader_type == "custom":
            model_box.prop(obj, "orka_shader_file")

        script_box = layout.box()
        script_box.label(text="Script", icon="TEXT")
        script_box.prop(obj, "orka_script_language", expand=True)
        script_box.prop(obj, "orka_script_text")
        row = script_box.row(align=True)
        row.operator("orka.create_object_script", text="New", icon="ADD").reset = False
        row.operator("orka.create_object_script", text="Reset", icon="FILE_REFRESH").reset = True
        row.operator("orka.open_object_script", text="Open", icon="TEXT")
        script_box.prop(obj, "orka_script_file")
        script_box.prop(obj, "orka_script_instance")

        data_box = layout.box()
        data_box.label(text="User Data", icon="DOCUMENTS")
        data_box.prop(obj, "orka_user_data")
        data_box.prop(obj, "orka_user_data_file")

        physics_box = layout.box()
        physics_box.label(text="Physics Body", icon="PHYSICS")
        physics_box.prop(obj, "orka_physics_body", expand=True)
        if obj.orka_physics_body != "none":
            physics_box.prop(obj, "orka_collision_shape")
            _draw_collision_shape(physics_box, obj)
        if obj.orka_physics_body in {"rigid", "soft"}:
            row = physics_box.row(align=True)
            row.prop(obj, "orka_mass")
            row.prop(obj, "orka_friction")
        if obj.orka_physics_body == "rigid":
            _draw_rigid_body(physics_box, obj)
        elif obj.orka_physics_body == "soft":
            _draw_soft_body(physics_box, obj)

    def _draw_light(self, layout, obj):
        _draw_light_export_controls(layout, obj, show_script=True)


def _draw_collision_shape(layout, obj):
    if obj.orka_collision_shape not in {"box", "sphere", "capsule"}:
        return

    layout.prop(obj, "orka_auto_bounds")
    if obj.orka_auto_bounds:
        return

    if obj.orka_collision_shape == "box":
        layout.prop(obj, "orka_box_size")
    elif obj.orka_collision_shape == "sphere":
        layout.prop(obj, "orka_sphere_radius")
    elif obj.orka_collision_shape == "capsule":
        row = layout.row(align=True)
        row.prop(obj, "orka_capsule_radius")
        row.prop(obj, "orka_capsule_height")


def _draw_rigid_body(layout, obj):
    row = layout.row(align=True)
    row.prop(obj, "orka_restitution")
    row.prop(obj, "orka_kinematic")
    row = layout.row(align=True)
    row.prop(obj, "orka_linear_damping")
    row.prop(obj, "orka_angular_damping")
    row = layout.row(align=True)
    row.prop(obj, "orka_rolling_friction")
    row.prop(obj, "orka_spinning_friction")
    layout.prop(obj, "orka_ccd")
    if obj.orka_ccd:
        row = layout.row(align=True)
        row.prop(obj, "orka_ccd_motion_threshold")
        row.prop(obj, "orka_ccd_swept_sphere_radius")


def _draw_soft_body(layout, obj):
    row = layout.row(align=True)
    row.prop(obj, "orka_soft_linear_stiffness")
    row.prop(obj, "orka_soft_angular_stiffness")
    row = layout.row(align=True)
    row.prop(obj, "orka_soft_volume_stiffness")
    row.prop(obj, "orka_soft_damping")
    row = layout.row(align=True)
    row.prop(obj, "orka_soft_pose_matching")
    row.prop(obj, "orka_soft_pressure")
    layout.prop(obj, "orka_soft_bending_constraints")


def _draw_light_export_controls(layout, obj, show_script: bool) -> None:
    header = layout.row(align=True)
    header.prop(obj, "orka_export_light", text="Export")
    header.prop(obj, "orka_reference_in_scene", text="Scene")
    header.label(text="Light", icon="LIGHT")

    light_box = layout.box()
    light_box.prop(obj, "orka_object_id")
    light_box.prop(obj.data, "color")
    light_box.prop(obj, "orka_light_type")
    row = light_box.row(align=True)
    row.prop(obj, "orka_light_intensity")
    row.prop(obj, "orka_light_range", text="Range" if _resolved_light_type(obj) == "point" else "Cone Range")

    if _resolved_light_type(obj) == "spot":
        row = light_box.row(align=True)
        row.prop(obj, "orka_light_inner_cone", text="Inner Cone deg")
        row.prop(obj, "orka_light_outer_cone", text="Outer Cone deg")
    light_box.prop(obj, "orka_light_show_editor_display")

    shadow_box = layout.box()
    shadow_box.label(text="Shadow", icon="SHADING_RENDERED")
    shadow_box.prop(obj, "orka_light_shadow_enable")
    row = shadow_box.row(align=True)
    row.enabled = obj.orka_light_shadow_enable
    row.prop(obj, "orka_light_shadow_resolution")

    if not show_script:
        return

    script_box = layout.box()
    script_box.label(text="Script", icon="TEXT")
    script_box.prop(obj, "orka_script_language", expand=True)
    script_box.prop(obj, "orka_script_text")
    row = script_box.row(align=True)
    row.operator("orka.create_object_script", text="New", icon="ADD").reset = False
    row.operator("orka.create_object_script", text="Reset", icon="FILE_REFRESH").reset = True
    row.operator("orka.open_object_script", text="Open", icon="TEXT")
    script_box.prop(obj, "orka_script_file")
    script_box.prop(obj, "orka_script_instance")


def _resolved_light_type(obj) -> str:
    configured_type = getattr(obj, "orka_light_type", "auto")
    if configured_type in {"point", "spot"}:
        return configured_type
    return "spot" if getattr(obj.data, "type", "") == "SPOT" else "point"


def _default_script(obj, language: str) -> str:
    if language != "as":
        return LUA_DEFAULT_SCRIPT
    return ANGELSCRIPT_MODEL_DEFAULT_SCRIPT if obj.type == "MESH" else ANGELSCRIPT_SCENENODE_DEFAULT_SCRIPT


def _script_text_name(obj) -> str:
    extension = "as" if obj.orka_script_language == "as" else "lua"
    return f"{_safe_name(obj.name)}.{extension}"


def _safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip()).strip("_") or "object"


def _open_text_in_editor(context, text):
    screen = context.window.screen if context.window else None
    if screen:
        for area in screen.areas:
            if area.type == "TEXT_EDITOR":
                area.spaces.active.text = text
                return

    if context.area:
        context.area.ui_type = "TEXT_EDITOR"
        context.area.spaces.active.text = text


CLASSES = (
    ORKA_OT_CreateObjectScript,
    ORKA_OT_OpenObjectScript,
    OBJECT_PT_OrkaEnginePanel,
)

STALE_CLASS_NAMES = (
    "ORKA_OT_SyncLightToEditor",
    "ORKA_OT_ReadLightFromEditor",
    "VIEW3D_PT_OrkaLightPanel",
)


def register():
    _unregister_stale_classes()
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
    _unregister_stale_classes()


def _unregister_stale_classes():
    for class_name in STALE_CLASS_NAMES:
        cls = getattr(bpy.types, class_name, None)
        if cls is None:
            continue
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
