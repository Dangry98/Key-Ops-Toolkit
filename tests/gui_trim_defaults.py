"""GUI test: which edges the trim tools take when run from a shortcut (invoke, which needs a real window): in Edit
Mode with edges selected, always the selected edges; with nothing selected, by angle; in Object Mode, by angle. For
Edge Trim modifier and Make Edge Trim. Run by scripts/test.sh --gui."""
import sys
import traceback

import addon_utils
import bmesh
import bpy

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
addon_utils.enable(MOD, default_set=True)
_w = sys.modules[MOD + ".ui.welcome"]
if bpy.app.timers.is_registered(_w._show_welcome):
    bpy.app.timers.unregister(_w._show_welcome)  # the first-run welcome would take the key presses


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def view3d():
    win = bpy.context.window_manager.windows[0]
    area = next(a for a in win.screen.areas if a.type == 'VIEW_3D')
    return win, next(r for r in area.regions if r.type == 'WINDOW')


def key(k):
    win, region = view3d()
    x, y = region.x + region.width // 2, region.y + region.height // 2
    win.event_simulate(type='MOUSEMOVE', value='NOTHING', x=x, y=y)
    win.event_simulate(type=k, value='PRESS', x=x, y=y)
    win.event_simulate(type=k, value='RELEASE', x=x, y=y)


def cube():
    return bpy.data.objects["Cube"]


def trims():
    return [o for o in bpy.data.objects if o.name.startswith("Cube_Trim")]


def clear_trims():
    for o in trims():
        bpy.data.objects.remove(o)


def faces_of_trim():
    found = trims()
    if not found:
        return 0
    dg = bpy.context.evaluated_depsgraph_get()
    return len(found[0].evaluated_get(dg).data.polygons)


def select(top_only):
    """In Edit Mode: the cube's 4 top edges selected, or nothing."""
    me = cube().data
    bm = bmesh.from_edit_mesh(me)
    for f in bm.faces:
        f.select = False
    for e in bm.edges:
        e.select = False
    for v in bm.verts:
        v.select = top_only and v.co.z > 0.5
    for e in bm.edges:
        e.select = top_only and all(v.co.z > 0.5 for v in e.verts)
    bm.select_flush_mode()
    bmesh.update_edit_mesh(me)


steps = []
CASES = []  # (tool key, tool name, case)
for k, name in (('F7', "Edge Trim modifier"), ('F8', "Make Edge Trim")):
    for case in ("top selected", "nothing selected", "object mode"):
        CASES.append((k, name, case))


def step(delay):
    def deco(fn):
        steps.append((delay, fn))
        return fn
    return deco


@step(2.0)
def setup():
    km = bpy.context.window_manager.keyconfigs.addon.keymaps.new("Window", space_type='EMPTY')
    km.keymap_items.new("keyops.edge_trim_live", 'F7', 'PRESS')  # (no By Angle set: the tool decides)
    km.keymap_items.new("keyops.edge_trim", 'F8', 'PRESS')
    # close Blender's splash screen (factory startup): Esc, then a click in empty space
    win, region = view3d()
    win.event_simulate(type='ESC', value='PRESS', x=10, y=10)
    win.event_simulate(type='ESC', value='RELEASE', x=10, y=10)
    x, y = region.x + int(region.width * 0.9), region.y + int(region.height * 0.1)
    win.event_simulate(type='MOUSEMOVE', value='NOTHING', x=x, y=y)
    win.event_simulate(type='LEFTMOUSE', value='PRESS', x=x, y=y)
    win.event_simulate(type='LEFTMOUSE', value='RELEASE', x=x, y=y)


def make_case_steps(k, name, case):
    def prepare():
        clear_trims()
        for o in bpy.context.selected_objects:
            o.select_set(False)
        cube().select_set(True)
        bpy.context.view_layer.objects.active = cube()
        if case == "object mode":
            if bpy.context.mode != 'OBJECT':
                bpy.ops.object.mode_set(mode='OBJECT')
        else:
            if bpy.context.mode != 'EDIT_MESH':
                bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_mode(type='EDGE')
            select(case == "top selected")

    def press():
        key(k)

    def judge():
        if bpy.context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        got = faces_of_trim()
        want = 8 if case == "top selected" else 24  # (the 4 top edges, or all 12 by angle: 2 flanges each)
        what = "the selected edges" if case == "top selected" else "by angle"
        check(f"Shortcut, {name}, {case}: {what}", got == want, f"{got} faces")

    steps.extend([(0.5, prepare), (0.5, press), (1.0, judge)])


for k, name, case in CASES:
    make_case_steps(k, name, case)


@step(0.3)
def finish():
    print("ALLDONE", flush=True)


@step(0.3)
def quit_blender():
    bpy.ops.wm.quit_blender()


def run(i=0):
    if i >= len(steps):
        return None
    _delay, fn = steps[i]

    def go():
        try:
            fn()
        except Exception:
            traceback.print_exc()
            if fn is not finish and fn is not quit_blender:
                print("ALLDONE", flush=True)
                bpy.ops.wm.quit_blender()
                return None
        if i + 1 < len(steps):
            bpy.app.timers.register(lambda: run(i + 1), first_interval=steps[i + 1][0])
        return None
    bpy.app.timers.register(go, first_interval=0.01)
    return None


bpy.app.timers.register(lambda: run(0), first_interval=1.0)
