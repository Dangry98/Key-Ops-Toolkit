"""GUI test: Legacy Shortcuts W context menu with real (simulated) key presses, in a real window.

With the feature on, W must open the context menu in Object Mode, Edit Mesh and Edit Curve, and must not
cycle the select tool (Blender's own W). With the feature off, or with shortcuts paused, W must give Blender's
select tool cycle back. Run by scripts/test.ps1 -Gui.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "demo"))

import addon_utils  # noqa: E402
import bpy  # noqa: E402
import harness as H  # noqa: E402

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
addon_utils.enable(MOD, default_set=True)
_w = sys.modules[MOD + ".ui.welcome"]
if bpy.app.timers.is_registered(_w._show_welcome):  # a fresh profile: the welcome screen would cover the view
    bpy.app.timers.unregister(_w._show_welcome)

MENUS = {
    "OBJECT": bpy.types.VIEW3D_MT_object_context_menu,
    "EDIT_MESH": bpy.types.VIEW3D_MT_edit_mesh_context_menu,
    "EDIT_CURVE": bpy.types.VIEW3D_MT_edit_curve_context_menu,
}
drawn = set()


def _hook(name):
    def fn(self, context):
        drawn.add(name)
    return fn


HOOKS = {name: _hook(name) for name in MENUS}
for name, menu in MENUS.items():
    menu.append(HOOKS[name])


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def tool_id(context):
    return context.workspace.tools.from_space_view3d_mode(context.mode).idname


def set_feature(on, paused=False):
    def fn(context):
        p = H.prefs()
        if on and not p.enable_legacy_shortcuts:
            p.enable_legacy_shortcuts = True
        if on and not p.keys_legacy_shortcuts:
            p.keys_legacy_shortcuts = True
        if p.enable_legacy_w_context_menu != on:
            p.enable_legacy_w_context_menu = on
        if p.pause_shortcuts != paused:
            p.pause_shortcuts = paused
    return fn


def scene(mode):
    def fn(context):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o)
        if mode == "EDIT_CURVE":
            bpy.ops.curve.primitive_bezier_curve_add()
        else:
            bpy.ops.mesh.primitive_cube_add(size=1)
        if mode != "OBJECT":
            bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.wm.tool_set_by_id(name="builtin.select_box")
        drawn.clear()
        results["tool"] = tool_id(context)
    return fn


results = {}


def expect_menu(mode, want_menu):
    def fn(context):
        got_menu = mode in drawn
        tool_changed = tool_id(context) != results["tool"]
        label = "opens the context menu" if want_menu else "gives Blender's select tool cycle back"
        check(f"W in {mode}: {label}", got_menu == want_menu and tool_changed != want_menu,
              f"menu drawn={got_menu}, tool {results['tool']} -> {tool_id(context)}")
    return fn


def press_w(mode, want_menu):
    return [("call", scene(mode)), ("wait", 0.3), ("move", 0.5, 0.5, 0.1),
            ("key", 'W'), ("wait", 0.5), ("call", expect_menu(mode, want_menu)),
            ("key", 'ESC'), ("wait", 0.3)]


steps = [("wait", 1.0), ("key", 'ESC'), ("wait", 0.5), ("move", 0.5, 0.9, 0.1), ("click", 'LEFTMOUSE'),
         ("wait", 0.5)]  # close Blender's splash screen (factory startup)
steps += [("call", set_feature(True)), ("wait", 0.3)]
for m in MENUS:
    steps += press_w(m, True)
steps += [("call", set_feature(False)), ("wait", 0.3)]
for m in MENUS:
    steps += press_w(m, False)
steps += [("call", set_feature(True, paused=True)), ("wait", 0.3)]
steps += press_w("OBJECT", False)
steps += [("call", set_feature(True)), ("wait", 0.3)]  # switching back on after a pause works again
steps += press_w("EDIT_MESH", True)
steps += [("call", lambda c: print("ALLDONE", flush=True))]
H.run(steps)
