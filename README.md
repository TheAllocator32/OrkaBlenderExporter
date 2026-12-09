# OrkaBlenderExporter

Blender 5.x addon for exporting worlds to Orka Engine using WhaleML and glTF.

## Features

- Mesh and light export
- Automatic reuse of identical model assets
- Rigid, ghost and soft body configuration
- Automatic collider bounds
- Point and spot lights with viewport previews
- Lua and AngelScript integration through Blender's Text Editor
- Custom shaders, user data and stable object IDs
- Asset-only export for runtime spawning
- Automatic coordinate system conversion and optional scale baking

## Usage

Select an object and open **Object Properties > Orka Export** to configure its export, physics, lighting and scripting settings.

Disable `Scene` to export an asset without placing it in the world.

Export the world through **File > Export > Orka World (.scene.whaleml)**.

## Output structure

```text
world/
  world.scene.whaleml
  models/
    Object.glb
  scenenodes/
    Object.scenenode.whaleml
    Lamp.light.whaleml
  physics/
    Object.rigidbody.whaleml
  scripts/
    Object.lua
```

## Planned and unavailable features

- Export is limited to meshes and point or spot lights. Blender animation, armatures, cameras, and 3D audio are unavailable.
- Chunked scenes and custom per-model LOD meshes are unavailable in the add-on.
- Particle emitters, billboards, and dedicated trigger areas are planned in Orka.

Yep, I made this addon with the help of AI.
