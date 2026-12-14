import bpy.types
from ..utils.pref_utils import clear_registered_keymaps
# old useful leagacy shortcuts that are no longer in Blender but still useful to have. Optional enable in the addon preferences

registered_legacy_shortcuts_keymaps = []
registered_legacy_collection_shortcuts_keymaps = []
registered_legacy_w_context_menu_keymaps = []

def register_legacy_shortcuts_keymaps():
    global registered_legacy_shortcuts_keymaps
    wm = bpy.context.window_manager

    km = wm.keyconfigs.addon.keymaps.new(name='Mesh', space_type='EMPTY')
    kmi = km.keymap_items.new('mesh.poke', 'P', 'PRESS', alt=True)
    registered_legacy_shortcuts_keymaps.append((km, kmi))

    kmi = km.keymap_items.new('mesh.select_more', 'GRLESS', 'PRESS', repeat=True)
    registered_legacy_shortcuts_keymaps.append((km, kmi))

    kmi = km.keymap_items.new('mesh.select_less', 'GRLESS', 'PRESS', shift=True, repeat=True)
    registered_legacy_shortcuts_keymaps.append((km, kmi))

    km = wm.keyconfigs.addon.keymaps.new(name='UV Editor', space_type='EMPTY')
    kmi = km.keymap_items.new('uv.average_islands_scale', 'A', 'PRESS', ctrl=True)
    registered_legacy_shortcuts_keymaps.append((km, kmi))

    kmi = km.keymap_items.new('uv.pack_islands', 'P', 'PRESS', ctrl=True)
    registered_legacy_shortcuts_keymaps.append((km, kmi))

    kmi = km.keymap_items.new('uv.copy', 'C', 'PRESS', ctrl=True)
    registered_legacy_shortcuts_keymaps.append((km, kmi))

    kmi = km.keymap_items.new('uv.paste', 'V', 'PRESS', ctrl=True)
    registered_legacy_shortcuts_keymaps.append((km, kmi))

    kmi = km.keymap_items.new('mesh.select_more', 'GRLESS', 'PRESS', repeat=True)
    registered_legacy_shortcuts_keymaps.append((km, kmi))

    kmi = km.keymap_items.new('mesh.select_less', 'GRLESS', 'PRESS', shift=True, repeat=True)
    registered_legacy_shortcuts_keymaps.append((km, kmi))

NUMBERS_1 = ('ONE', 'TWO', 'THREE', 'FOUR', 'FIVE', 'SIX', 'SEVEN', 'EIGHT', 'NINE', 'ZERO')


def add_legacy_collection_shortcuts():
    global registered_legacy_collection_shortcuts_keymaps

    if bpy.app.version < (5, 0, 0):
        return

    clear_registered_keymaps(registered_legacy_collection_shortcuts_keymaps)

    wm = bpy.context.window_manager
    km = wm.keyconfigs.addon.keymaps.new(
        name='Object Mode',
        space_type='EMPTY',
        region_type='WINDOW',
    )

    for item_name, item_data in _template_object_hide_collection_from_number_keys():
        item_kwargs = {
            key: value
            for key, value in item_data.items()
            if key not in {"type", "value", "properties"}
        }
        kmi = km.keymap_items.new(
            item_name,
            item_data["type"],
            item_data["value"],
            **item_kwargs,
        )

        for prop_name, prop_value in item_data.get("properties", {}).items():
            setattr(kmi.properties, prop_name, prop_value)

        registered_legacy_collection_shortcuts_keymaps.append((km, kmi))


def add_legacy_w_context_menu():
    """W opens the right-click context menu in Object Mode, Edit Mesh and Edit Curve, as in Blender 2.7x.
    Key Ops' own items in keyconfigs.addon: turning it off gives Blender's select tool cycle back untouched."""
    clear_registered_keymaps(registered_legacy_w_context_menu_keymaps)
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc is None:
        return
    for keymap, menu in (("Object Mode", "VIEW3D_MT_object_context_menu"),
                         ("Mesh", "VIEW3D_MT_edit_mesh_context_menu"),
                         ("Curve", "VIEW3D_MT_edit_curve_context_menu")):
        km = kc.keymaps.new(name=keymap, space_type='EMPTY')
        kmi = km.keymap_items.new("wm.call_menu", 'W', 'PRESS')
        kmi.properties.name = menu
        registered_legacy_w_context_menu_keymaps.append((km, kmi))


def _template_object_hide_collection_from_number_keys():
    items = []
    for extend in (False, True):
        for add_10 in (False, True):
            for i in range(10):
                data = {
                    "type": NUMBERS_1[i],
                    "value": 'PRESS',
                    "properties": {
                        "collection_index": i + (11 if add_10 else 1),
                        "extend": extend,
                    },
                }
                if extend:
                    data["shift"] = True
                if add_10:
                    data["alt"] = True
                items.append(("object.hide_collection", data))
    return items


def register():
    register_legacy_shortcuts_keymaps()


def unregister():
    clear_registered_keymaps(registered_legacy_shortcuts_keymaps)
    clear_registered_keymaps(registered_legacy_collection_shortcuts_keymaps)
    clear_registered_keymaps(registered_legacy_w_context_menu_keymaps)


def set_enabled(on):
    """The collection number keys (Blender 5.0+) and the W context menu are extra settings of this feature."""
    from ..utils.pref_utils import get_keyops_prefs
    p = get_keyops_prefs()
    clear_registered_keymaps(registered_legacy_collection_shortcuts_keymaps)
    clear_registered_keymaps(registered_legacy_w_context_menu_keymaps)
    if on and p.enable_legacy_collection_shortcuts:
        add_legacy_collection_shortcuts()
    if on and p.enable_legacy_w_context_menu:
        add_legacy_w_context_menu()

    
