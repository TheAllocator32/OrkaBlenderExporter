import math

import bpy


_SYNCING_LIGHT_DISPLAY = False
_LIGHT_DISPLAY_SIGNATURES = {}
_LIGHT_DISPLAY_MSG_OWNER = object()
_LIGHT_DISPLAY_TIMER_ACTIVE = False


def tag_viewport_redraw() -> None:
    for window in bpy.context.window_manager.windows:
        screen = window.screen
        if screen is None:
            continue
        for area in screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def _resolved_light_type(obj) -> str:
    configured_type = getattr(obj, "orka_light_type", "auto")
    if configured_type in {"point", "spot"}:
        return configured_type
    return "spot" if getattr(obj.data, "type", "") == "SPOT" else "point"


def sync_light_editor_display(obj) -> None:
    global _SYNCING_LIGHT_DISPLAY
    if obj is None or getattr(obj, "type", None) != "LIGHT":
        return
    if _SYNCING_LIGHT_DISPLAY:
        tag_viewport_redraw()
        return

    _SYNCING_LIGHT_DISPLAY = True
    try:
        light = obj.data
        if hasattr(light, "use_custom_distance"):
            light.use_custom_distance = True
        if hasattr(light, "cutoff_distance"):
            light.cutoff_distance = max(0.001, float(obj.orka_light_range))

        if _resolved_light_type(obj) == "spot" and hasattr(light, "spot_size"):
            outer_cone = max(0.001, float(obj.orka_light_outer_cone))
            inner_cone = min(max(0.001, float(obj.orka_light_inner_cone)), outer_cone)
            light.spot_size = math.radians(outer_cone)
            if hasattr(light, "spot_blend"):
                light.spot_blend = max(0.0, min(1.0, 1.0 - (inner_cone / outer_cone)))
        _LIGHT_DISPLAY_SIGNATURES[obj.name_full] = _light_display_signature(obj)
    finally:
        _SYNCING_LIGHT_DISPLAY = False


def _sync_light_editor_display(self, context):
    sync_light_editor_display(self)
    tag_viewport_redraw()


def _tag_viewport_redraw(self, context):
    tag_viewport_redraw()


def sync_orka_fields_from_light_display(scene=None, depsgraph=None) -> None:
    if _SYNCING_LIGHT_DISPLAY:
        return

    for obj in bpy.context.scene.objects:
        if obj.type != "LIGHT":
            continue
        signature = _light_display_signature(obj)
        if _LIGHT_DISPLAY_SIGNATURES.get(obj.name_full) == signature:
            continue

        _LIGHT_DISPLAY_SIGNATURES[obj.name_full] = signature
        _sync_object_from_light_display(obj)


def _sync_object_from_light_display(obj) -> None:
    global _SYNCING_LIGHT_DISPLAY
    if not hasattr(obj, "orka_light_range"):
        return

    light = obj.data
    _SYNCING_LIGHT_DISPLAY = True
    try:
        if hasattr(light, "cutoff_distance") and light.cutoff_distance > 0.0:
            _set_property_if_changed(obj, "orka_light_range", light.cutoff_distance)

        if _resolved_light_type(obj) == "spot" and hasattr(light, "spot_size"):
            outer_cone = max(0.001, math.degrees(light.spot_size))
            blend = getattr(light, "spot_blend", 0.0)
            inner_cone = max(0.001, outer_cone * (1.0 - max(0.0, min(1.0, blend))))
            _set_property_if_changed(obj, "orka_light_outer_cone", outer_cone)
            _set_property_if_changed(obj, "orka_light_inner_cone", inner_cone)
    finally:
        _SYNCING_LIGHT_DISPLAY = False


def _set_property_if_changed(obj, name: str, value: float) -> None:
    current = float(getattr(obj, name))
    if abs(current - value) > 0.0001:
        setattr(obj, name, value)


def _light_display_signature(obj) -> tuple:
    light = obj.data
    return (
        round(float(getattr(light, "cutoff_distance", 0.0)), 6),
        round(float(getattr(light, "spot_size", 0.0)), 6),
        round(float(getattr(light, "spot_blend", 0.0)), 6),
    )


def _register_light_display_handler() -> None:
    handlers = bpy.app.handlers.depsgraph_update_post
    if sync_orka_fields_from_light_display not in handlers:
        handlers.append(sync_orka_fields_from_light_display)
    _register_light_display_msgbus()
    _register_light_display_timer()


def _unregister_light_display_handler() -> None:
    global _LIGHT_DISPLAY_TIMER_ACTIVE
    _LIGHT_DISPLAY_TIMER_ACTIVE = False
    handlers = bpy.app.handlers.depsgraph_update_post
    while sync_orka_fields_from_light_display in handlers:
        handlers.remove(sync_orka_fields_from_light_display)
    bpy.msgbus.clear_by_owner(_LIGHT_DISPLAY_MSG_OWNER)


def _register_light_display_msgbus() -> None:
    bpy.msgbus.clear_by_owner(_LIGHT_DISPLAY_MSG_OWNER)
    for light_type_name, property_names in (
        ("PointLight", ("cutoff_distance",)),
        ("SpotLight", ("cutoff_distance", "spot_size", "spot_blend")),
    ):
        light_type = getattr(bpy.types, light_type_name, None)
        if light_type is None:
            continue
        for property_name in property_names:
            if property_name not in light_type.bl_rna.properties:
                continue
            bpy.msgbus.subscribe_rna(
                key=(light_type, property_name),
                owner=_LIGHT_DISPLAY_MSG_OWNER,
                args=(),
                notify=sync_orka_fields_from_light_display,
            )


def _register_light_display_timer() -> None:
    global _LIGHT_DISPLAY_TIMER_ACTIVE
    if _LIGHT_DISPLAY_TIMER_ACTIVE:
        return
    _LIGHT_DISPLAY_TIMER_ACTIVE = True
    bpy.app.timers.register(_light_display_timer, first_interval=0.2)


def _light_display_timer():
    if not _LIGHT_DISPLAY_TIMER_ACTIVE:
        return None
    sync_orka_fields_from_light_display()
    return 0.2


def register():
    bpy.types.Object.orka_object_id = bpy.props.StringProperty(
        name="Object ID",
        description="Optional stable id used for scene object and exported filenames",
        default="",
    )
    bpy.types.Object.orka_export_model = bpy.props.BoolProperty(
        name="Export Model",
        description="Include this mesh object in Orka world export",
        default=True,
    )
    bpy.types.Object.orka_reference_in_scene = bpy.props.BoolProperty(
        name="Reference In Scene",
        description="Add this exported object as an entry in the .scene.whaleml file",
        default=True,
    )
    bpy.types.Object.orka_export_light = bpy.props.BoolProperty(
        name="Export Light",
        description="Include this light object in Orka world export",
        default=True,
    )
    bpy.types.Object.orka_light_type = bpy.props.EnumProperty(
        name="Orka Light Type",
        description="Light type written to the .light.whaleml file",
        items=[
            ("auto", "Auto", "Use Spot for Blender spot lights and Point for other light objects"),
            ("point", "Point", "Export as an Orka point light"),
            ("spot", "Spot", "Export as an Orka spot light"),
        ],
        default="auto",
        update=_sync_light_editor_display,
    )
    bpy.types.Object.orka_light_intensity = bpy.props.FloatProperty(
        name="Intensity",
        description="Orka light intensity multiplier",
        default=1.0,
        min=0.0,
    )
    bpy.types.Object.orka_light_range = bpy.props.FloatProperty(
        name="Range",
        description="Maximum distance this Orka light can reach",
        default=25.0,
        min=0.001,
        update=_sync_light_editor_display,
    )
    bpy.types.Object.orka_light_show_editor_display = bpy.props.BoolProperty(
        name="Show In Viewport",
        description="Draw Orka light range and spot cones in Blender's 3D View",
        default=True,
        update=_tag_viewport_redraw,
    )
    bpy.types.Object.orka_light_inner_cone = bpy.props.FloatProperty(
        name="Inner Cone",
        description="Spot cone angle that remains fully lit, in degrees",
        default=25.0,
        min=0.001,
        update=_sync_light_editor_display,
    )
    bpy.types.Object.orka_light_outer_cone = bpy.props.FloatProperty(
        name="Outer Cone",
        description="Spot cone angle where the light fades to zero, in degrees",
        default=40.0,
        min=0.001,
        update=_sync_light_editor_display,
    )
    bpy.types.Object.orka_light_shadow_enable = bpy.props.BoolProperty(
        name="Enable Shadows",
        description="Enable shadow rendering for this Orka light",
        default=True,
    )
    bpy.types.Object.orka_light_shadow_resolution = bpy.props.IntProperty(
        name="Shadow Resolution",
        description="Shadow map resolution written to the .light.whaleml file",
        default=1024,
        min=1,
    )
    bpy.types.Object.orka_bake_scale = bpy.props.BoolProperty(
        name="Bake Scale",
        description="Bake object scale into the exported .glb and write scene scale as 1,1,1",
        default=False,
    )
    bpy.types.Object.orka_physics_body = bpy.props.EnumProperty(
        name="Physics Body",
        description="Physics body written to the .scenenode.whaleml file",
        items=[
            ("none", "None", "No explicit physics body"),
            ("ghost", "Ghost", "Trigger/query object"),
            ("rigid", "Rigid", "Rigid body with mass and collision settings"),
            ("soft", "Soft", "Soft body settings"),
        ],
        default="none",
    )
    bpy.types.Object.orka_collision_shape = bpy.props.EnumProperty(
        name="Collision Shape",
        description="Collision shape written to the physics settings file",
        items=[
            ("box", "Box", "Box collision shape"),
            ("sphere", "Sphere", "Sphere collision shape"),
            ("capsule", "Capsule", "Capsule collision shape"),
            ("convexhull", "Convex Hull", "Convex hull from mesh"),
            ("convexdecomposition", "Convex Decomposition", "Compound shape built from decomposed convex hulls"),
            ("mesh", "Mesh", "Dynamic mesh shape"),
            ("staticmesh", "Static Mesh", "Static triangle mesh shape"),
            ("trimesh", "Triangle Mesh", "Triangle mesh shape"),
        ],
        default="convexhull",
    )
    bpy.types.Object.orka_mass = bpy.props.FloatProperty(
        name="Mass",
        description="Rigid or soft body mass",
        default=1.0,
        min=0.0,
    )
    bpy.types.Object.orka_friction = bpy.props.FloatProperty(
        name="Friction",
        description="Physics surface friction",
        default=0.5,
        min=0.0,
    )
    bpy.types.Object.orka_restitution = bpy.props.FloatProperty(
        name="Restitution",
        description="Rigid body bounce",
        default=0.0,
        min=0.0,
    )
    bpy.types.Object.orka_linear_damping = bpy.props.FloatProperty(
        name="Linear Damping",
        description="Rigid body linear damping",
        default=0.01,
        min=0.0,
    )
    bpy.types.Object.orka_angular_damping = bpy.props.FloatProperty(
        name="Angular Damping",
        description="Rigid body angular damping",
        default=0.02,
        min=0.0,
    )
    bpy.types.Object.orka_kinematic = bpy.props.BoolProperty(
        name="Kinematic",
        description="Write rigid body as kinematic",
        default=False,
    )
    bpy.types.Object.orka_rolling_friction = bpy.props.FloatProperty(
        name="Rolling Friction",
        description="Rigid body rolling friction",
        default=0.0,
        min=0.0,
    )
    bpy.types.Object.orka_spinning_friction = bpy.props.FloatProperty(
        name="Spinning Friction",
        description="Rigid body spinning friction",
        default=0.0,
        min=0.0,
    )
    bpy.types.Object.orka_ccd = bpy.props.BoolProperty(
        name="CCD",
        description="Enable continuous collision detection",
        default=False,
    )
    bpy.types.Object.orka_ccd_motion_threshold = bpy.props.FloatProperty(
        name="CCD Threshold",
        description="Continuous collision detection motion threshold",
        default=0.0000001,
        min=0.0,
    )
    bpy.types.Object.orka_ccd_swept_sphere_radius = bpy.props.FloatProperty(
        name="CCD Radius",
        description="Continuous collision detection swept sphere radius",
        default=0.2,
        min=0.0,
    )
    bpy.types.Object.orka_box_size = bpy.props.FloatVectorProperty(
        name="Box Size",
        description="Explicit box collision size",
        size=3,
        default=(1.0, 1.0, 1.0),
        min=0.0,
    )
    bpy.types.Object.orka_auto_bounds = bpy.props.BoolProperty(
        name="Auto Bounds",
        description="Let Orka infer box, sphere, or capsule dimensions from the exported mesh",
        default=True,
    )
    bpy.types.Object.orka_sphere_radius = bpy.props.FloatProperty(
        name="Sphere Radius",
        description="Explicit sphere collision radius",
        default=0.75,
        min=0.0,
    )
    bpy.types.Object.orka_capsule_radius = bpy.props.FloatProperty(
        name="Capsule Radius",
        description="Explicit capsule collision radius",
        default=0.5,
        min=0.0,
    )
    bpy.types.Object.orka_capsule_height = bpy.props.FloatProperty(
        name="Capsule Height",
        description="Explicit capsule collision height",
        default=1.0,
        min=0.0,
    )
    bpy.types.Object.orka_soft_linear_stiffness = bpy.props.FloatProperty(
        name="Linear Stiffness",
        description="Soft body linear stiffness",
        default=0.5,
        min=0.0,
    )
    bpy.types.Object.orka_soft_angular_stiffness = bpy.props.FloatProperty(
        name="Angular Stiffness",
        description="Soft body angular stiffness",
        default=1.0,
        min=0.0,
    )
    bpy.types.Object.orka_soft_volume_stiffness = bpy.props.FloatProperty(
        name="Volume Stiffness",
        description="Soft body volume stiffness",
        default=1.0,
        min=0.0,
    )
    bpy.types.Object.orka_soft_damping = bpy.props.FloatProperty(
        name="Damping",
        description="Soft body damping",
        default=0.01,
        min=0.0,
    )
    bpy.types.Object.orka_soft_pose_matching = bpy.props.FloatProperty(
        name="Pose Matching",
        description="Soft body pose matching",
        default=0.0,
        min=0.0,
    )
    bpy.types.Object.orka_soft_pressure = bpy.props.FloatProperty(
        name="Pressure",
        description="Soft body pressure",
        default=0.0,
    )
    bpy.types.Object.orka_soft_bending_constraints = bpy.props.IntProperty(
        name="Bending Constraints",
        description="Soft body bending constraints",
        default=2,
        min=0,
    )
    bpy.types.Object.orka_shader_type = bpy.props.EnumProperty(
        name="Shader",
        description="Model shading mode",
        items=[
            ("pbr", "PBR", "Physically based shading"),
            ("basic", "Basic", "Basic shading"),
            ("unlit", "Unlit", "Unlit material"),
            ("toon", "Toon", "Toon shading"),
            ("custom", "Custom", "Custom shader path"),
        ],
        default="pbr",
    )
    bpy.types.Object.orka_shader_file = bpy.props.StringProperty(
        name="Shader File",
        description="Custom shader path without extension",
        default="",
        subtype="FILE_PATH",
    )
    bpy.types.Object.orka_script_language = bpy.props.EnumProperty(
        name="Script Language",
        description="Language for the generated object script",
        items=[
            ("lua", "Lua", "Create/export a Lua script"),
            ("as", "AngelScript", "Create/export an AngelScript script"),
        ],
        default="lua",
    )
    bpy.types.Object.orka_script_text = bpy.props.PointerProperty(
        name="Script Text",
        description="Blender text datablock used as this object's script",
        type=bpy.types.Text,
    )
    bpy.types.Object.orka_script_file = bpy.props.StringProperty(
        name="Script File",
        description="Optional manual script path; generated script text overrides this during export",
        default="",
        subtype="FILE_PATH",
    )
    bpy.types.Object.orka_script_instance = bpy.props.BoolProperty(
        name="Instance Script",
        description="Whether Orka should instance this script for the SceneNode",
        default=True,
    )
    bpy.types.Object.orka_user_data = bpy.props.StringProperty(
        name="User Data",
        description="Optional userdata.string written to the scene node",
        default="",
    )
    bpy.types.Object.orka_user_data_file = bpy.props.StringProperty(
        name="User Data File",
        description="Optional userdata.file path written to the scene node",
        default="",
        subtype="FILE_PATH",
    )
    _register_light_display_handler()


def unregister():
    _unregister_light_display_handler()
    _LIGHT_DISPLAY_SIGNATURES.clear()
    for prop in (
        "orka_object_id",
        "orka_export_model",
        "orka_reference_in_scene",
        "orka_export_light",
        "orka_light_type",
        "orka_light_intensity",
        "orka_light_range",
        "orka_light_show_editor_display",
        "orka_light_inner_cone",
        "orka_light_outer_cone",
        "orka_light_shadow_enable",
        "orka_light_shadow_resolution",
        "orka_bake_scale",
        "orka_physics_body",
        "orka_collision_shape",
        "orka_mass",
        "orka_friction",
        "orka_restitution",
        "orka_linear_damping",
        "orka_angular_damping",
        "orka_kinematic",
        "orka_rolling_friction",
        "orka_spinning_friction",
        "orka_ccd",
        "orka_ccd_motion_threshold",
        "orka_ccd_swept_sphere_radius",
        "orka_auto_bounds",
        "orka_box_size",
        "orka_sphere_radius",
        "orka_capsule_radius",
        "orka_capsule_height",
        "orka_soft_linear_stiffness",
        "orka_soft_angular_stiffness",
        "orka_soft_volume_stiffness",
        "orka_soft_damping",
        "orka_soft_pose_matching",
        "orka_soft_pressure",
        "orka_soft_bending_constraints",
        "orka_shader_type",
        "orka_shader_file",
        "orka_script_language",
        "orka_script_text",
        "orka_script_file",
        "orka_script_instance",
        "orka_user_data",
        "orka_user_data_file",
    ):
        if hasattr(bpy.types.Object, prop):
            delattr(bpy.types.Object, prop)
