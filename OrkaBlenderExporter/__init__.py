bl_info = {
    "name": "Orka Level Exporter",
    "blender": (5, 0, 0),
    "category": "Import-Export",
    "description": "Exports Orka WhaleML world folders with model and light scene nodes",
}

from . import exporter, orka_panel, orka_properties, viewport_draw

def register():
    orka_properties.register()
    orka_panel.register()
    viewport_draw.register()
    exporter.register()

def unregister():
    exporter.unregister()
    viewport_draw.unregister()
    orka_panel.unregister()
    orka_properties.unregister()

if __name__ == "__main__":
    register()
