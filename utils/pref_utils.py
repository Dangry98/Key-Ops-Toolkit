import bpy
import rna_keymap_ui
import os
from bpy.utils import previews
from .. import __package__ as base_package

def get_addon_name():
    return base_package

def get_keyops_prefs():
    """Key Ops' add-on preferences, or None while they don't exist yet (enabled from the command line,
    before Blender has finished starting)."""
    addon = bpy.context.preferences.addons.get(base_package)
    return addon.preferences if addon else None


def feature_on(feature_id):
    """Whether a feature's switch is on. Without preferences everything counts as on, so tools,
    panels and menus never disappear because the preferences weren't there yet."""
    prefs = get_keyops_prefs()
    if prefs is None:
        return True
    from .. import features as F
    f = F.FEATURE_BY_ID.get(feature_id)
    if f is not None and f.experimental and not getattr(prefs, "experimental", False):
        return False  # (experimental: only with Experimental Features on)
    return getattr(prefs, f"enable_{feature_id}")

def unregister_keymaps(keymaps):
    for km, kmi in keymaps:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass


def clear_registered_keymaps(registered_keymaps):
    unregister_keymaps(registered_keymaps)
    registered_keymaps.clear()


def _keymap_item_to_display_item(km, kmi):
    item = {
        "label": getattr(kmi, "name", ""),
        "keymap": getattr(km, "name", ""),
        "idname": getattr(kmi, "idname", ""),
        "type": getattr(kmi, "type", "NONE"),
        "value": getattr(kmi, "value", "PRESS"),
    }

    for attr in ("ctrl", "shift", "alt", "oskey", "repeat"):
        value = getattr(kmi, attr, False)
        if value:
            item[attr] = value

    properties = []
    props = getattr(kmi, "properties", None)
    if props and hasattr(props, "bl_rna") and hasattr(props, "is_property_set"):
        for prop in props.bl_rna.properties:
            identifier = getattr(prop, "identifier", None)
            if not identifier or identifier == "rna_type":
                continue
            if props.is_property_set(identifier):
                properties.append((identifier, getattr(props, identifier)))

    if properties:
        item["properties"] = properties

    return item


# The following code is based on the MACHIN3 addon: MACHIN3tools
def draw_keymap(key_config, name, key_list, layout):
    drawn = []
    index = 0

    for item in key_list:
        is_drawn = False

        if item.get("keymap"):
            key_map = key_config.keymaps.get(item.get("keymap"))

            key_map_item = None
            if key_map:
                id_name = item.get("idname")
                for km_item in key_map.keymap_items:
                    if km_item.idname == id_name:
                        properties = item.get("properties")
                        if properties:
                            if all([getattr(km_item.properties, name, None) == value for name, value in properties]):
                                key_map_item = km_item
                                break
                        else:
                            key_map_item = km_item
                            break
            if key_map_item:
                if index == 0:
                    box = layout.box()

                if len(key_list) == 1:
                    label = name.title().replace("_", " ")
                else:
                    if index == 0:
                        box.label(text=name.title().replace("_", " "))

                    label = item.get("label")

                row = box.split(factor=0.15)
                row.label(text=label)

                rna_keymap_ui.draw_kmi(["ADDON", "USER", "DEFAULT"], key_config, key_map, key_map_item, row, 0)

                is_drawn = True
                index += 1

        drawn.append(is_drawn)
    return drawn

icons_collection = None
icons_directory = os.path.join(os.path.dirname(__file__), "..", "icons")


def register_icons():
    global icons_collection
    if icons_collection is None:
        icons_collection = bpy.utils.previews.new()  # hack needed for Blender 5.2 + for some reason we can not do it in register() anymore, gives errors
    return icons_collection


def unregister_icons(collection=None):
    global icons_collection
    if collection is None:
        collection = icons_collection

    if collection is None:
        return

    try:
        bpy.utils.previews.remove(collection)
    except KeyError:
        pass
    finally:
        if icons_collection is collection:
            icons_collection = None


def get_icon(name):
    return get_icon_data(name).icon_id


def get_icon_data(name):
    global icons_collection
    if icons_collection is None:
        register_icons()

    if name in icons_collection:
        return icons_collection[name]

    icon = icons_collection.load(name, os.path.join(icons_directory, name + ".png"), "IMAGE")
    if _starting:
        _load_icons_after_startup()
    else:
        load_icon_now(icon)
    return icon


# While the add-on starts, icons are only registered, not read: the first image read sets up Blender's
# image loading, which takes about 0.15 s before the window is up but almost nothing once it is. A timer
# reads them all a moment later, when Blender is running.
_starting = True


def _load_icons_after_startup():
    if not bpy.app.timers.is_registered(_finish_starting):
        bpy.app.timers.register(_finish_starting, first_interval=0.5)


def _finish_starting():
    global _starting
    _starting = False
    refresh_icons()
    return None


def load_icon_now(icon):
    """Previews load their image later, the first time they are drawn. An icon first drawn while a
    file is loading can stay empty. Reading its pixels loads the image straight away, so it always shows."""
    icon.icon_pixels[0:1]


def refresh_icons():
    """After a file loads: make sure every Key Ops icon still has its image (reload the empty ones) and
    redraw, so icons never go missing when a file is opened while the mouse is over Key Ops' UI."""
    from ..ui import branding
    for col in (icons_collection, getattr(branding, "_previews", None)):
        if col is None:
            continue
        for icon in list(col.values()):
            try:
                if not icon.icon_size[0] or not icon.image_size[0]:
                    icon.reload()
                load_icon_now(icon)
                icon.image_pixels[0:1]
            except (ReferenceError, AttributeError):
                pass
    wm = getattr(bpy.context, "window_manager", None)
    for window in (wm.windows if wm else ()):
        for area in window.screen.areas:
            area.tag_redraw()


@bpy.app.handlers.persistent
def refresh_icons_after_load(_dummy=None):
    # one tick later: the new file's screens exist then, and drawing them picks up the icons
    bpy.app.timers.register(lambda: refresh_icons() and None, first_interval=0.05)


def register_icon_refresh():
    if refresh_icons_after_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(refresh_icons_after_load)


def unregister_icon_refresh():
    if refresh_icons_after_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(refresh_icons_after_load)
    if bpy.app.timers.is_registered(_finish_starting):
        bpy.app.timers.unregister(_finish_starting)

