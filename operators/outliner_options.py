from ..utils.pref_utils import get_keyops_prefs
from ..utils.pref_utils import feature_on
import bpy
from bpy.app.handlers import persistent
from ..utils.utilities import BLENDER_VERSION

# The feature only runs below this version (Blender 5.2 and older)
MAX_VERSION = (5, 3, 0)

previous_selected_objects = []
clicked_in_outliner = False

def register_outliner_click_keymap(register=True):
    wm = bpy.context.window_manager
    km = wm.keyconfigs.addon.keymaps.new(name='Outliner', space_type='OUTLINER')
    kmi = km.keymap_items.new('keyops.outliner_click', 'LEFTMOUSE', 'CLICK')
    kmi = km.keymap_items.new('keyops.outliner_click', 'RIGHTMOUSE', 'CLICK')
    kmi.active = True
    kmi = km.keymap_items.new('keyops.outliner_click', 'LEFTMOUSE', 'CLICK', shift=True)
    kmi = km.keymap_items.new('keyops.outliner_click', 'LEFTMOUSE', 'CLICK', ctrl=True)
    kmi = km.keymap_items.new('keyops.outliner_click', 'LEFTMOUSE', 'CLICK', ctrl=True, shift=True)
    kmi = km.keymap_items.new('keyops.outliner_click', 'A', 'PRESS', alt=True)
    kmi = km.keymap_items.new('keyops.outliner_click', 'A', 'PRESS')
    kmi.active = True

    if not register:
        wm.keyconfigs.addon.keymaps.remove(km)

    return km, kmi

def unregister_outliner_click_keymap():
    wm = bpy.context.window_manager
    for km in wm.keyconfigs.addon.keymaps:
        if km.name == 'Outliner':
            if 'keyops.outliner_click' in [k.idname for k in km.keymap_items]:
                wm.keyconfigs.addon.keymaps.remove(km)
                break

# Register the handler after the add-on has loaded if the option is enabled
@persistent
def register_handler(dummy=None, depsgraph=None):
    def deferred():
        # The add-on may have been disabled before this timer fires
        scene = bpy.context.scene
        if hasattr(scene, "keyops"):
            enabled_selection_options(scene.keyops, bpy.context)
        return None
    bpy.app.timers.register(deferred, first_interval=0.3)

def _get_valid_outliner_override():
    if not bpy.context.window_manager:
        return None

    for window in bpy.context.window_manager.windows:
        if not window.screen:
            continue
        for area in window.screen.areas:
            if area.type != 'OUTLINER':
                continue
            region = next((r for r in area.regions if r.type == 'WINDOW'), None)
            if region is not None:
                return {
                    'window': window,
                    'screen': window.screen,
                    'area': area,
                    'region': region,
                }
    return None


def selection_option_handler():
    global previous_selected_objects, clicked_in_outliner

    if not (bpy.context.scene.keyops.auto_focus_in_outliner or bpy.context.scene.keyops.select_children or bpy.context.scene.keyops.collapse_unselected_collections):
        return None

    current_selected_objects = bpy.context.selected_objects

    if previous_selected_objects != current_selected_objects:
        previous_selected_objects = current_selected_objects

        if bpy.context.scene.keyops.auto_focus_in_outliner or bpy.context.scene.keyops.collapse_unselected_collections:
            if not clicked_in_outliner:
                override = _get_valid_outliner_override()
                if override is None:
                    return 0.1

                with bpy.context.temp_override(**override):
                    if bpy.context.scene.keyops.collapse_unselected_collections:
                        bpy.ops.outliner.expanded_toggle()
                        bpy.ops.outliner.expanded_toggle()
                    bpy.ops.outliner.show_active()

        def walk_children(ob):
            yield ob
            for child in ob.children:
                yield from walk_children(child)

        if bpy.context.scene.keyops.select_children and clicked_in_outliner:
            for obj in current_selected_objects:
                for child in walk_children(obj):
                    child.select_set(True)

    clicked_in_outliner = False
    return 0.1

def draw_options_in_outliner(self, context):
    if not feature_on("outliner_options"):
        return
    layout = self.layout
    layout.label(text="Selection")
    if BLENDER_VERSION < MAX_VERSION:
        row = layout.row()
        row.prop(context.scene.keyops, 'auto_focus_in_outliner')
        row = layout.row()
        row.prop(context.scene.keyops, 'collapse_unselected_collections')
        row = layout.row()
        row.prop(context.scene.keyops, 'select_children')

def enabled_selection_options(self, context):
    active = bool(self.auto_focus_in_outliner or self.select_children or self.collapse_unselected_collections)
    if active and not bpy.app.timers.is_registered(selection_option_handler):
        bpy.app.timers.register(selection_option_handler, first_interval=0.1)
        if not any('keyops.outliner_click' in km.keymap_items for km in bpy.context.window_manager.keyconfigs.addon.keymaps):
            register_outliner_click_keymap()
    elif not active and bpy.app.timers.is_registered(selection_option_handler):
        bpy.app.timers.unregister(selection_option_handler)
        unregister_outliner_click_keymap()

class OutlinerClick(bpy.types.Operator):
    bl_idname = "keyops.outliner_click"
    bl_label = "KeyOps: Outliner Click"
    bl_description = ""
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        return (context.scene.keyops.auto_focus_in_outliner or 
                context.scene.keyops.select_children or 
                context.scene.keyops.collapse_unselected_collections)

    def invoke(self, context, event):
        global clicked_in_outliner
        clicked_in_outliner = True
        return {'PASS_THROUGH'}


def register():
    if BLENDER_VERSION < MAX_VERSION:
        bpy.utils.register_class(OutlinerClick)
        bpy.types.OUTLINER_PT_filter.prepend(draw_options_in_outliner)


def unregister():
    # (the selection options' update can start the timer without the feature switch: stop it whatever started it)
    if bpy.app.timers.is_registered(selection_option_handler):
        bpy.app.timers.unregister(selection_option_handler)
    if register_handler in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(register_handler)
    if BLENDER_VERSION < MAX_VERSION:
        bpy.types.OUTLINER_PT_filter.remove(draw_options_in_outliner)
        bpy.utils.unregister_class(OutlinerClick)


def set_enabled(on):
    """The selection options run from a timer, started again after each file load, while the feature is on."""
    if BLENDER_VERSION >= MAX_VERSION:
        return
    if on:
        bpy.app.timers.register(register_handler)
        if register_handler not in bpy.app.handlers.load_post:
            bpy.app.handlers.load_post.append(register_handler)
        return
    if bpy.app.timers.is_registered(selection_option_handler):
        bpy.app.timers.unregister(selection_option_handler)
    if register_handler in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(register_handler)
    unregister_outliner_click_keymap()
