"""GUI test: a macro runs as one of Blender's own macro operators, so Adjust Last Operation shows every step.
Background Blender keeps no operator history, so this needs a real window. Run by scripts/test.ps1 -Gui."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "demo"))

import addon_utils  # noqa: E402
import bpy  # noqa: E402
import harness as H  # noqa: E402

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
addon_utils.enable(MOD, default_set=True)
_w = sys.modules[MOD + ".ui.welcome"]
if bpy.app.timers.is_registered(_w._show_welcome):
    bpy.app.timers.unregister(_w._show_welcome)
PM = sys.modules[MOD + ".pie_menus"]
prefs = bpy.context.preferences.addons[MOD].preferences


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def run_macro(context):
    bpy.ops.keyops.pie_add(menu_type="MENU")
    menu = prefs.pies[-1]
    uid = menu.uid
    it = menu.items[0]
    it.kind, it.label = PM.MACRO, "Cube Moved"
    for idname, props in (("mesh.primitive_cube_add", "size=1"), ("transform.translate", "value=(2, 0, 0)")):
        st = it.steps.add()
        st.idname, st.props = idname, props
    a = H.area()
    with context.temp_override(window=context.window, area=a, region=H.region(a)):
        bpy.ops.wm.keyops_run_macro("EXEC_DEFAULT", True, pie=uid, slot=0)  # undo=True: like a key press
    ops = context.window_manager.operators
    last = ops[-1] if len(ops) else None
    check("the macro is Blender's last operation, so Adjust Last Operation can change it",
          last is not None and last.bl_idname.startswith("KEYOPS_OT_macro_") and last.bl_label == "Cube Moved",
          last and last.bl_idname)
    steps = [m.bl_idname for m in last.macros] if last is not None else []
    check("its panel has every step's settings", steps == ["MESH_OT_primitive_cube_add", "TRANSFORM_OT_translate"],
          str(steps))
    if last is not None and len(last.macros) == 2:
        check("each step keeps the options it was given",
              abs(last.macros[0].properties.size - 1) < 1e-4 and abs(last.macros[1].properties.value[0] - 2) < 1e-4)
    check("the object ends up where the steps put it", abs(context.object.location.x - 2) < 1e-4,
          f"{context.object.location.x:.2f}")
    prefs.pies.remove([p.uid for p in prefs.pies].index(uid))


_undo = {}


def macro_mode_change(context):
    """A macro whose second step changes mode (add a cube, then Edit Mode): Undo and Redo must not crash."""
    bpy.ops.keyops.pie_add(menu_type="MENU")
    menu = prefs.pies[-1]
    _undo["uid"] = menu.uid
    it = menu.items[0]
    it.kind, it.label = PM.MACRO, "Cube Edit"
    for idname in ("mesh.primitive_cube_add", "object.editmode_toggle"):
        it.steps.add().idname = idname
    _undo["before"] = len(bpy.data.objects)
    a = H.area()
    with context.temp_override(window=context.window, area=a, region=H.region(a)):
        bpy.ops.wm.keyops_run_macro("EXEC_DEFAULT", True, pie=menu.uid, slot=0)
    check("a macro that ends in Edit Mode leaves the new cube in Edit Mode",
          context.mode == 'EDIT_MESH' and len(bpy.data.objects) == _undo["before"] + 1, context.mode)


def undone(context):
    check("Undo takes the whole macro back", len(bpy.data.objects) == _undo["before"] and context.mode == 'OBJECT',
          f"{len(bpy.data.objects)} objects, {context.mode}")


def redone(context):
    check("Redo brings it back", len(bpy.data.objects) == _undo["before"] + 1, f"{len(bpy.data.objects)} objects")
    prefs.pies.remove([p.uid for p in prefs.pies].index(_undo["uid"]))



H.run([("wait", 1.0), ("key", 'ESC'), ("wait", 0.5), ("call", run_macro), ("wait", 0.3), ("call", macro_mode_change), ("wait", 0.5),
       ("key", 'Z', {"ctrl": True}), ("wait", 0.8), ("call", undone),
       ("key", 'Z', {"ctrl": True, "shift": True}), ("wait", 0.8), ("call", redone),
       ("call", lambda c: print("ALLDONE", flush=True))])
