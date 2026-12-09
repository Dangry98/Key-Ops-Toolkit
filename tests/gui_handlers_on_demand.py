"""GUI test: the depsgraph handlers and polling timers of the trim sheet preview (ui/trim_preview.py), the
Attributes snapshot (operators/atri_view.py), the Polycount List and Fast Loop Cut's mesh cache only exist while they
are in use. Run by scripts/test.sh --gui."""
import math
import sys
import traceback

import addon_utils
import bpy

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
addon_utils.enable(MOD, default_set=True)
_w = sys.modules[MOD + ".ui.welcome"]
if bpy.app.timers.is_registered(_w._show_welcome):
    bpy.app.timers.unregister(_w._show_welcome)  # the first-run welcome would take the key press
pv = sys.modules[MOD + ".ui.trim_preview"]
V = sys.modules[MOD + ".operators.atri_view"]
PC = sys.modules[MOD + ".operators.poly_count_list"]
FLC = sys.modules[MOD + ".tools.fast_loop_cut"]
PC_HANDLER = PC.get_latest_updated_objects_in_depsgraph_poly_count_list


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def keyops_handlers(name="depsgraph_update_post"):
    return [h.__name__ for h in getattr(bpy.app.handlers, name)
            if getattr(h, "__module__", "").startswith(MOD)]


def view3d():
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                return win, area, next(r for r in area.regions if r.type == 'WINDOW')
    return None, None, None


def tag_views():
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            area.tag_redraw()


def later(fn, wait):
    def run():
        try:
            fn()
        except Exception:
            traceback.print_exc()
            finish()
        return None
    bpy.app.timers.register(run, first_interval=wait)


def setup():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    img = bpy.data.images.new("Sheet", 16, 16)
    mat = bpy.data.materials.new("Trim Sheet")
    mat.use_nodes = True
    tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
    tex.image = img
    mat.node_tree.links.new(tex.outputs["Color"], mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
    bpy.ops.mesh.primitive_cube_add(size=2)
    km = bpy.context.window_manager.keyconfigs.addon.keymaps.new("Window", space_type='EMPTY')
    kmi = km.keymap_items.new("keyops.edge_trim_live", 'F7', 'PRESS')
    kmi.properties.material = "Trim Sheet"
    kmi.properties.angle = math.radians(20)
    later(close_splash, 1.0)


def close_splash():
    win, area, region = view3d()
    win.event_simulate(type='ESC', value='PRESS', x=10, y=10)
    win.event_simulate(type='ESC', value='RELEASE', x=10, y=10)
    x, y = region.x + int(region.width * 0.9), region.y + int(region.height * 0.1)
    win.event_simulate(type='MOUSEMOVE', value='NOTHING', x=x, y=y)
    win.event_simulate(type='LEFTMOUSE', value='PRESS', x=x, y=y)
    win.event_simulate(type='LEFTMOUSE', value='RELEASE', x=x, y=y)
    tag_views()
    later(idle_start, 1.0)


def idle_start():
    check("Trim preview setting is on and its draw handler is there", bpy.context.window_manager.keyops.keyops_trim_preview
          and pv.is_on())
    check("Nothing in use: no depsgraph handlers of Key Ops at all", not keyops_handlers(), str(keyops_handlers()))
    check("... no load_post handler of the preview", pv._on_load not in bpy.app.handlers.load_post)
    check("... and no redo panel watcher timer", not bpy.app.timers.is_registered(pv._watch_hud))
    win, area, region = view3d()
    cube = bpy.data.objects["Cube"]
    cube.select_set(True)
    bpy.context.view_layer.objects.active = cube
    x, y = region.x + region.width // 2, region.y + region.height // 2
    win.event_simulate(type='MOUSEMOVE', value='NOTHING', x=x, y=y)
    win.event_simulate(type='F7', value='PRESS', x=x, y=y)
    win.event_simulate(type='F7', value='RELEASE', x=x, y=y)
    later(trim_made, 1.5)


def trim_made():
    trim = bpy.context.active_object
    check("The shortcut made an Edge Trim object", pv.live_mod(trim) is not None, trim.name if trim else "none")
    check("A trim to preview: the preview listens (depsgraph handler)", pv.mark_dirty in
          bpy.app.handlers.depsgraph_update_post)
    check("... and watches the redo panel", bpy.app.timers.is_registered(pv._watch_hud))
    trim_made.trim = trim.name
    # something else active: nothing to preview
    bpy.ops.object.empty_add()
    tag_views()
    later(other_active, 0.8)


def other_active():
    check("Nothing to preview: the depsgraph handler is gone", pv.mark_dirty not in
          bpy.app.handlers.depsgraph_update_post, str(keyops_handlers()))
    check("... the load handler is gone", pv._on_load not in bpy.app.handlers.load_post)
    check("... the watcher timer stopped", not bpy.app.timers.is_registered(pv._watch_hud))
    check("... and the cached image is let go", pv._cache["image"] is None)
    check("... while the draw handler (the setting) stays", pv.is_on())
    trim = bpy.data.objects[trim_made.trim]
    for o in bpy.context.selected_objects:
        o.select_set(False)
    trim.select_set(True)
    bpy.context.view_layer.objects.active = trim
    tag_views()
    later(trim_again, 0.8)


def trim_again():
    check("The trim active again: listening again", pv.mark_dirty in bpy.app.handlers.depsgraph_update_post
          and bpy.app.timers.is_registered(pv._watch_hud))
    bpy.context.window_manager.keyops.keyops_trim_preview = False
    check("Preview turned off: no handler, no timer, no draw handler", not pv.is_on() and pv.mark_dirty not in
          bpy.app.handlers.depsgraph_update_post and not bpy.app.timers.is_registered(pv._watch_hud))
    bpy.context.window_manager.keyops.keyops_trim_preview = True
    # the Attributes snapshot
    bpy.ops.object.select_all(action='DESELECT')
    bpy.ops.mesh.primitive_plane_add()
    obj = bpy.context.active_object
    obj.data.attributes.new("Width", 'FLOAT', 'POINT')
    obj.data.attributes.active = obj.data.attributes["Width"]
    check("Attributes: nothing asked for a snapshot, no depsgraph handler", V._on_depsgraph not in
          bpy.app.handlers.depsgraph_update_post)
    V.snapshot(bpy.context)
    check("Attributes: asking for a snapshot adds the depsgraph handler", V._on_depsgraph in
          bpy.app.handlers.depsgraph_update_post)
    later(snapshot_made, 0.5)


def snapshot_made():
    check("Attributes: the snapshot is made", V._snap["data"] is not None)
    V.snapshot(bpy.context)
    later(snapshot_idle, V.IDLE_DETACH + 0.5)


def snapshot_idle():
    obj = bpy.context.active_object
    obj.location.x += 1.0  # a depsgraph update with nothing using the snapshot
    bpy.context.view_layer.update()
    later(snapshot_dropped, 0.5)


def snapshot_dropped():
    check("Attributes: unused for a while, the next change removes the handler", V._on_depsgraph not in
          bpy.app.handlers.depsgraph_update_post, str(keyops_handlers()))
    check("... and drops the cached mesh data", V._snap["data"] is None)
    V.snapshot(bpy.context)
    check("Attributes: used again, the handler is back", V._on_depsgraph in bpy.app.handlers.depsgraph_update_post)
    later(snapshot_again, 0.5)


def properties_space():
    win = bpy.context.window_manager.windows[0]
    area = next(a for a in win.screen.areas if a.type == 'PROPERTIES')
    return area, area.spaces.active


def snapshot_again():
    check("Attributes: and a fresh snapshot is made", V.snapshot(bpy.context) is not None)
    # Polycount List: listens while its Scene tab panel is drawn
    area, space = properties_space()
    space.context = 'SCENE'
    area.tag_redraw()
    later(scene_tab, 0.6)


def scene_tab():
    check("Polycount List: shown in the Scene tab, it listens", PC_HANDLER in bpy.app.handlers.depsgraph_update_post)
    area, space = properties_space()
    space.context = 'OBJECT'
    area.tag_redraw()
    bpy.context.active_object.location.y += 1.0
    bpy.context.view_layer.update()
    later(scene_tab_closed, 0.6)


def scene_tab_closed():
    check("Polycount List: closed, the next change removes its handler", PC_HANDLER not in
          bpy.app.handlers.depsgraph_update_post, str(keyops_handlers()))
    # Fast Loop Cut: the BVH cache handler only while the cache holds a mesh
    import bmesh
    bpy.ops.object.mode_set(mode='EDIT')
    obj = bpy.context.edit_object
    FLC.get_bvh(obj, bmesh.from_edit_mesh(obj.data))
    check("Fast Loop Cut: a cached mesh adds the handler that clears it", FLC._clear_cache_handler in
          bpy.app.handlers.depsgraph_update_post and bool(FLC._bvh_cache))
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.context.active_object.location.z += 1.0
    bpy.context.view_layer.update()
    later(loop_cut_cleared, 0.5)


def loop_cut_cleared():
    check("Fast Loop Cut: the next change clears the cache and removes the handler", not FLC._bvh_cache and
          FLC._clear_cache_handler not in bpy.app.handlers.depsgraph_update_post, str(keyops_handlers()))
    addon_utils.disable(MOD, default_set=True)
    check("Add-on disabled: no Key Ops handlers left", not keyops_handlers() and not keyops_handlers("load_post"),
          f"{keyops_handlers()} {keyops_handlers('load_post')}")
    finish()


def finish():
    print("ALLDONE", flush=True)
    bpy.ops.wm.quit_blender()


later(setup, 0.5)
