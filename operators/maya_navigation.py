import bpy.types
from ..utils.pref_utils import get_keyops_prefs
from ..utils.pref_utils import clear_registered_keymaps
registered_maya_navigation_keymaps = []
registered_optional_keymaps = []  # the Tablet and Sculpt extras: Key Ops' own items, never Blender's

def register_maya_navigation_keymaps():
    global registered_maya_navigation_keymaps
    wm = bpy.context.window_manager

    km = wm.keyconfigs.addon.keymaps.new(name='3D View Generic', space_type='VIEW_3D')
    kmi = km.keymap_items.new('view3d.rotate', 'LEFTMOUSE', 'CLICK_DRAG', alt=True)
    registered_maya_navigation_keymaps.append((km, kmi))
    kmi = km.keymap_items.new('view3d.move', 'MIDDLEMOUSE', 'CLICK_DRAG', alt=True)
    registered_maya_navigation_keymaps.append((km, kmi))
    kmi = km.keymap_items.new('view3d.zoom', 'RIGHTMOUSE', 'CLICK_DRAG', alt=True)
    registered_maya_navigation_keymaps.append((km, kmi))

    km = wm.keyconfigs.addon.keymaps.new(name='Image', space_type='IMAGE_EDITOR')
    kmi = km.keymap_items.new('image.view_pan', 'MIDDLEMOUSE', 'CLICK_DRAG', alt=True)
    registered_maya_navigation_keymaps.append((km, kmi))
    kmi = km.keymap_items.new('image.view_zoom', 'RIGHTMOUSE', 'CLICK_DRAG', alt=True)
    registered_maya_navigation_keymaps.append((km, kmi))

    km = wm.keyconfigs.addon.keymaps.new(name='View2D', space_type='EMPTY')
    kmi = km.keymap_items.new('view2d.pan', 'MIDDLEMOUSE', 'CLICK_DRAG', alt=True)
    registered_maya_navigation_keymaps.append((km, kmi))
    kmi = km.keymap_items.new('view2d.zoom', 'RIGHTMOUSE', 'CLICK_DRAG', alt=True)
    registered_maya_navigation_keymaps.append((km, kmi))

# On press, so they come before Blender's own Alt click mask stroke: add-on items are checked first,
# and the operator itself starts the mask stroke when the mouse is over the model.
sculpt_navigation = [
    ('Sculpt', 'keyops.maya_navigation', 'LEFTMOUSE', 'PRESS', {'alt': True}),
    ('Sculpt', 'keyops.maya_navigation', 'LEFTMOUSE', 'PRESS',{'ctrl': True, 'alt': True}),]

tablet_keymap_config = [
    ('3D View', 'view3d.zoom', 'LEFTMOUSE', 'CLICK_DRAG', {'ctrl': True, 'alt': True}),
    ('3D View', 'view3d.move', 'LEFTMOUSE', 'CLICK_DRAG', {'alt': True, 'shift': True}),
    ('View2D', 'view2d.pan', 'LEFTMOUSE', 'CLICK_DRAG', {'alt': True}),
    ('View2D', 'view2d.zoom', 'LEFTMOUSE', 'CLICK_DRAG', {'ctrl': True, 'alt': True}),
    ('View2D', 'view2d.pan', 'LEFTMOUSE', 'PRESS', {'alt': True, 'shift': True}),
    ('View2D Buttons List', 'view2d.pan', 'LEFTMOUSE', 'PRESS', {'alt': True}),
    ('Image', 'image.view_zoom', 'LEFTMOUSE', 'PRESS', {'ctrl': True, 'alt': True}),
    ('Image', 'image.view_pan', 'LEFTMOUSE', 'PRESS', {'alt': True, 'shift': True}),
    ('Image', 'image.view_pan', 'LEFTMOUSE', 'PRESS', {'alt': True}),
]

def _add_own_shortcuts(items):
    """Add items to Key Ops' own keymaps (keyconfigs.addon), so turning the option off or disabling the
    add-on removes them and Blender's keymap is never edited. Keymaps a Blender version lacks are skipped."""
    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon
    if kc is None:
        return
    for keymap_name, idname, key, value, modifiers in items:
        ref = wm.keyconfigs.default.keymaps.get(keymap_name)
        if ref is None:
            continue
        km = kc.keymaps.new(name=keymap_name, space_type=ref.space_type, region_type=ref.region_type)
        kmi = km.keymap_items.new(idname, key, value, **modifiers)
        registered_optional_keymaps.append((km, kmi))


mask_keymap = None

class MayaNavigation(bpy.types.Operator):
    bl_idname = "keyops.maya_navigation"
    bl_label = "KeyOps: Maya Navigation Sculpt"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        prefs = get_keyops_prefs()
        return bpy.app.version >= (5, 1, 0) and context.mode == "SCULPT" and prefs.maya_navigation_sculpt_navigation

    def invoke(self, context, event):
        mask_keymap = None
        for km in bpy.context.window_manager.keyconfigs.user.keymaps:
            for kmi in km.keymap_items:
                if kmi.name == "Sculpt":
                    if kmi.idname == "sculpt.brush_stroke" and kmi.alt == True and kmi.ctrl == False:
                        mask_keymap = kmi
                        break

        if mask_keymap:
            from bpy_extras import view3d_utils 
            scene = context.scene
            region = context.region
            rv3d = context.region_data
            coord = event.mouse_region_x, event.mouse_region_y
            viewlayer = context.view_layer.depsgraph
            # get the ray from the viewport and mouse
            view_vector = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)
            ray_origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)

            hit, location, normal, index, object, matrix = scene.ray_cast(viewlayer, ray_origin, view_vector)

            if hit and object and object == context.object:
                if not event.ctrl:
                    result = bpy.ops.sculpt.brush_stroke('INVOKE_DEFAULT', brush_toggle="MASK")
                else:
                    result = bpy.ops.sculpt.brush_stroke('INVOKE_DEFAULT', mode="INVERT", brush_toggle="MASK")
                if result == {'RUNNING_MODAL'}:
                    return {'RUNNING_MODAL'}
                return {'FINISHED'}
            else:
                if not event.ctrl:
                    result = bpy.ops.view3d.rotate('INVOKE_DEFAULT')
                else:
                    result = bpy.ops.view3d.zoom('INVOKE_DEFAULT')
                if result == {'RUNNING_MODAL'}:
                    return {'RUNNING_MODAL'}
                return {'FINISHED'}
        return self.execute(context)
    
    def execute(self, context):
        pass
        return {"PASS_THROUGH"}

def register():
    bpy.utils.register_class(MayaNavigation)
    register_maya_navigation_keymaps()


def set_enabled(on):
    """The optional tablet and sculpt navigation keys follow the feature."""
    prefs = get_keyops_prefs()
    clear_registered_keymaps(registered_optional_keymaps)  # never add them twice
    if on and prefs.maya_navigation_tablet_navigation:
        _add_own_shortcuts(tablet_keymap_config)
    if on and prefs.maya_navigation_sculpt_navigation:
        _add_own_shortcuts(sculpt_navigation)


def unregister():
    clear_registered_keymaps(registered_optional_keymaps)
    clear_registered_keymaps(registered_maya_navigation_keymaps)
    bpy.utils.unregister_class(MayaNavigation)

        