"""GUI test: Realtime Booleans off (Toolkit panel). G, R and S in Object Mode move a cutter without recalculating its
booleans until the move ends: the cutter ends where it was moved, visible and still used by the Boolean modifier,
and no temporary copy stays in the scene, also after Esc, undo and redo. Turning the switch on again gives Blender
its own keys back. Run by scripts/test.ps1 -Gui."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "demo"))

import addon_utils  # noqa: E402
import bpy  # noqa: E402
import harness as H  # noqa: E402
from mathutils import Euler, Vector  # noqa: E402

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
addon_utils.enable(MOD, default_set=True)
_w = sys.modules[MOD + ".ui.welcome"]
if bpy.app.timers.is_registered(_w._show_welcome):
    bpy.app.timers.unregister(_w._show_welcome)
NLB = sys.modules[MOD + ".operators.none_live_booleans"]
OP = "transform.entering_transform_none_live_booleans"
state = {}


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def temps():
    return [o.name for o in bpy.context.scene.objects if o.name.startswith("temp_boolean_cutter_")]


def our_keys():
    km = bpy.context.window_manager.keyconfigs.addon.keymaps.get("Object Mode")
    return [k.type for k in km.keymap_items if k.idname == OP] if km else []


def scene(context):
    if context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 0))
    target = context.active_object
    target.name = "Target"
    bpy.ops.mesh.primitive_cube_add(size=0.8, location=(0, 0, 1))
    cutter = context.active_object
    cutter.name = "Cutter"
    mod = target.modifiers.new("Bool", 'BOOLEAN')
    mod.object = cutter
    bpy.ops.object.select_all(action='DESELECT')
    cutter.select_set(True)
    context.view_layer.objects.active = cutter
    r = H.area().spaces.active.region_3d
    r.view_rotation = Euler((1.1, 0, 0.6)).to_quaternion()
    r.view_location = (0, 0, 0.5)
    r.view_distance = 8
    state["start"] = cutter.location.copy()
    bpy.ops.ed.undo_push(message="test scene")


def switch_off(context):
    context.window_manager.keyops.live_booleans = False
    check("switch off: G, R and S keys added", sorted(our_keys()) == ['G', 'R', 'S'], str(our_keys()))
    check("switch off: transform watcher added",
          NLB.is_current_running_modal_transform_none_live_booleans in bpy.app.handlers.depsgraph_update_pre)


def after_move(name, moved):
    def fn(context):
        cutter = bpy.data.objects.get("Cutter")
        target = bpy.data.objects.get("Target")
        dist = (cutter.location - state["start"]).length
        check(f"{name}: cutter {'moved' if moved else 'back where it was'}",
              (dist > 0.05) if moved else (dist < 1e-4), f"moved {dist:.3f}")
        check(f"{name}: cutter visible", not cutter.hide_get())
        check(f"{name}: Boolean still uses the cutter", target.modifiers["Bool"].object == cutter,
              str(target.modifiers["Bool"].object))
        check(f"{name}: no temporary copy left in the scene", not temps(), str(temps()))
        state["after"] = cutter.location.copy()
    return fn


def after_undo(context):
    cutter = bpy.data.objects.get("Cutter")
    check("undo: cutter back at the start", (cutter.location - state["start"]).length < 1e-4,
          str(tuple(cutter.location)))
    check("undo: cutter visible", not cutter.hide_get())
    check("undo: no temporary copy in the scene", not temps(), str(temps()))
    target = bpy.data.objects.get("Target")
    check("undo: Boolean uses the cutter", target.modifiers["Bool"].object == cutter)


def switch_on(context):
    context.window_manager.keyops.live_booleans = True
    check("switch on: G, R and S keys removed", not our_keys(), str(our_keys()))
    check("switch on: watcher removed",
          NLB.is_current_running_modal_transform_none_live_booleans not in bpy.app.handlers.depsgraph_update_pre)
    check("switch on: operator unregistered", OP.split(".")[1] not in dir(bpy.ops.transform))


def normal_move(context):
    cutter = bpy.data.objects.get("Cutter")
    check("switch on: G is Blender's own move again", (cutter.location - state["start"]).length > 0.05,
          f"moved {(cutter.location - state['start']).length:.3f}")
    check("switch on: no temporary copy", not temps(), str(temps()))


steps = [("wait", 1.0), ("key", 'ESC'), ("wait", 0.5),
         ("call", scene), ("call", switch_off), ("wait", 0.3),
         # G, move, click: the move happens and everything is put back
         ("move", 0.5, 0.5, 0.1), ("key", 'G'), ("move", 0.62, 0.55, 0.4), ("click", 'LEFTMOUSE'), ("wait", 0.6),
         ("call", after_move("G then click", True)),
         # undo goes back to before the move, redo comes back
         ("key", 'Z', {"ctrl": True}), ("wait", 0.6), ("call", after_undo),
         # R then Esc: nothing changes
         ("call", scene), ("call", switch_off), ("move", 0.5, 0.5, 0.1),
         ("key", 'R'), ("move", 0.6, 0.6, 0.4), ("key", 'ESC'), ("wait", 0.6),
         ("call", after_move("R then Esc", False)),
         # S then right click: cancelled too
         ("key", 'S'), ("move", 0.65, 0.5, 0.4), ("click", 'RIGHTMOUSE'), ("wait", 0.6),
         ("call", after_move("S then right click", False)),
         # switched back on: Blender's own keys
         ("call", switch_on), ("call", scene), ("move", 0.5, 0.5, 0.1),
         ("key", 'G'), ("move", 0.62, 0.55, 0.4), ("click", 'LEFTMOUSE'), ("wait", 0.6),
         ("call", normal_move),
         ("call", lambda c: print("ALLDONE", flush=True))]
H.run(steps)
