"""Headless checks for Realtime Booleans off (Toolkit panel) and the Retopology theme restore.

The real key presses and the transform itself need a window (tests/gui_realtime_booleans.py); here the
operator and the handlers it relies on are called directly, in the order a G move would call them.

Run with the add-on installed as an extension in the user_default repository:
    blender -b --factory-startup --python tests/test_realtime_booleans.py
Exits non-zero on failure.
"""

import sys
import traceback

import addon_utils
import bpy

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
OP = "transform.entering_transform_none_live_booleans"
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def temps():
    return [o.name for o in bpy.context.scene.objects if o.name.startswith("temp_boolean_cutter_")]


def our_keys():
    km = bpy.context.window_manager.keyconfigs.addon.keymaps.get("Object Mode")
    return sorted(k.type for k in km.keymap_items if k.idname == OP) if km else []


def scene():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 0))
    target = bpy.context.active_object
    target.name = "Target"
    bpy.ops.mesh.primitive_cube_add(size=0.8, location=(0, 0, 1))
    cutter = bpy.context.active_object
    cutter.name = "Cutter"
    target.modifiers.new("Bool", 'BOOLEAN').object = cutter
    bpy.ops.object.select_all(action='DESELECT')
    cutter.select_set(True)
    bpy.context.view_layer.objects.active = cutter
    return target, cutter


def realtime_booleans(pkg):
    NLB = pkg.operators.none_live_booleans
    watcher = NLB.is_current_running_modal_transform_none_live_booleans
    wm = bpy.context.window_manager
    check("on by default", wm.keyops.live_booleans and not our_keys())

    wm.keyops.live_booleans = False
    check("off: G, R and S added in Object Mode", our_keys() == ['G', 'R', 'S'], str(our_keys()))
    check("off: transform watcher added", watcher in bpy.app.handlers.depsgraph_update_pre)
    check("off: undo/redo clean-up added", NLB.delete_temp_objs_on_redo_undo in bpy.app.handlers.undo_post
          and NLB.delete_temp_objs_on_redo_undo in bpy.app.handlers.redo_post)
    wm.keyops.live_booleans = False  # set again (update callbacks fire on every assignment)
    check("off twice: still one key each", our_keys() == ['G', 'R', 'S'], str(our_keys()))

    # G pressed: the cutter is swapped for a copy that moves instead
    target, cutter = scene()
    res = bpy.ops.transform.entering_transform_none_live_booleans()
    check("key press passes through to the transform", res == {'PASS_THROUGH'}, str(res))
    check("cutter hidden while moving", cutter.hide_get())
    check("one copy made, selected", len(temps()) == 1 and bpy.data.objects[temps()[0]].select_get(), str(temps()))
    check("Boolean keeps the (still) cutter", target.modifiers["Bool"].object == cutter)
    copy = bpy.data.objects[temps()[0]]
    copy.location.x += 1.5  # what the transform does to the selection

    # the move ends: the watcher sees no transform running any more
    NLB.was_transforming = True
    watcher(None, None)
    check("move end: cutter takes the copy's place", abs(cutter.location.x - 1.5) < 1e-5, str(tuple(cutter.location)))
    check("move end: cutter visible and selected", not cutter.hide_get() and cutter.select_get())
    check("move end: copy gone from the scene", not temps(), str(temps()))
    check("move end: Boolean uses the cutter", target.modifiers["Bool"].object == cutter)

    # undo lands on the step where the copy still existed: it is cleaned up again
    bpy.context.scene.collection.objects.link(copy)
    cutter.hide_set(True)
    copy.select_set(True)
    NLB.delete_temp_objs_on_redo_undo(None, None)
    check("undo: copy removed again", not temps(), str(temps()))
    check("undo: cutter shown again", not cutter.hide_get())

    # G with nothing that cuts: nothing is copied or hidden
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    bpy.ops.mesh.primitive_cube_add()
    plain = bpy.context.active_object
    bpy.ops.transform.entering_transform_none_live_booleans()
    check("no booleans: nothing copied or hidden", not temps() and not plain.hide_get())
    NLB.was_transforming = True
    watcher(None, None)
    NLB.reset_globals()

    # a loaded file starts with the switch on again
    NLB.unregister_none_live_booleans(None)
    check("file load: restore scheduled", bpy.app.timers.is_registered(NLB._after_load))
    bpy.app.timers.unregister(NLB._after_load)
    NLB._after_load()
    check("file load: switch back on, keys and watcher gone",
          wm.keyops.live_booleans and not our_keys() and watcher not in bpy.app.handlers.depsgraph_update_pre)

    wm.keyops.live_booleans = False
    wm.keyops.live_booleans = True
    check("on again: keys removed", not our_keys(), str(our_keys()))
    check("on again: watcher and clean-up removed", watcher not in bpy.app.handlers.depsgraph_update_pre
          and NLB.delete_temp_objs_on_redo_undo not in bpy.app.handlers.undo_post)
    check("on again: operator unregistered", "entering_transform_none_live_booleans" not in dir(bpy.ops.transform))

    wm.keyops.live_booleans = False  # left off when Key Ops is disabled


def run():
    addon_utils.enable(MOD, default_set=True)
    pkg = sys.modules[MOD]
    p = bpy.context.preferences.addons[MOD].preferences
    realtime_booleans(pkg)

    NLB = pkg.operators.none_live_booleans
    addon_utils.disable(MOD, default_set=True)
    check("disable: G, R and S removed", not our_keys(), str(our_keys()))
    check("disable: no Realtime Booleans handler left",
          NLB.is_current_running_modal_transform_none_live_booleans not in bpy.app.handlers.depsgraph_update_pre
          and NLB.unregister_none_live_booleans not in bpy.app.handlers.load_post)


try:
    run()
except Exception:
    traceback.print_exc()
    results.append(("exception", False, ""))

failed = [r for r in results if not r[1]]
print(f"{len(results) - len(failed)} passed, {len(failed)} failed")
sys.exit(1 if failed else 0)
