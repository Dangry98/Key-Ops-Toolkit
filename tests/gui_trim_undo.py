"""GUI test: Make Edge Trim and Edge Trim modifier from Edit Mode in a real window, driven by key presses, then Ctrl+Z.
Both work without leaving Edit Mode (it takes long in a big scene), so their undo is Edit Mode's: Ctrl+Z must take
the new trim object away again and stay in Edit Mode. Run by scripts/test.sh --gui."""
import sys
import traceback

import addon_utils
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


def key(k, ctrl=False):
    win, region = view3d()
    x, y = region.x + region.width // 2, region.y + region.height // 2
    win.event_simulate(type='MOUSEMOVE', value='NOTHING', x=x, y=y)
    if ctrl:
        win.event_simulate(type='LEFT_CTRL', value='PRESS', x=x, y=y)
    win.event_simulate(type=k, value='PRESS', x=x, y=y, ctrl=ctrl)
    win.event_simulate(type=k, value='RELEASE', x=x, y=y, ctrl=ctrl)
    if ctrl:
        win.event_simulate(type='LEFT_CTRL', value='RELEASE', x=x, y=y)


def meshes():
    return sorted(o.name for o in bpy.data.objects if o.type == 'MESH')


steps = []


def step(delay):
    def deco(fn):
        steps.append((delay, fn))
        return fn
    return deco


@step(2.0)
def setup():
    km = bpy.context.window_manager.keyconfigs.addon.keymaps.new("Window", space_type='EMPTY')
    km.keymap_items.new("keyops.edge_trim", 'F8', 'PRESS').properties.by_angle = False
    km.keymap_items.new("keyops.edge_trim_live", 'F7', 'PRESS').properties.by_angle = False
    # close Blender's splash screen (factory startup): Esc, then a click in empty space
    win, region = view3d()
    win.event_simulate(type='ESC', value='PRESS', x=10, y=10)
    win.event_simulate(type='ESC', value='RELEASE', x=10, y=10)
    x, y = region.x + int(region.width * 0.9), region.y + int(region.height * 0.1)
    win.event_simulate(type='MOUSEMOVE', value='NOTHING', x=x, y=y)
    win.event_simulate(type='LEFTMOUSE', value='PRESS', x=x, y=y)
    win.event_simulate(type='LEFTMOUSE', value='RELEASE', x=x, y=y)


@step(0.5)
def select_cube():
    cube = bpy.data.objects["Cube"]  # (the click above deselected it)
    cube.select_set(True)
    bpy.context.view_layer.objects.active = cube


@step(0.5)
def edit():
    key('TAB')


@step(0.5)
def select_edges():
    key('TWO')  # edge select mode
    key('A')


@step(0.5)
def make():
    check("In Edit Mode with the cube's edges selected", bpy.context.mode == 'EDIT_MESH' and
          bpy.context.edit_object.data.total_edge_sel == 12, bpy.context.mode)
    key('F8')


@step(1.0)
def made():
    check("Make Edge Trim (shortcut, Edit Mode) makes its object and stays in Edit Mode",
          meshes() == ['Cube', 'Cube_Trim'] and bpy.context.mode == 'EDIT_MESH', f"{bpy.context.mode} {meshes()}")
    check("... the trim object isn't selected (it would join Edit Mode)",
          not bpy.data.objects["Cube_Trim"].select_get() if "Cube_Trim" in bpy.data.objects else False)
    key('Z', ctrl=True)


@step(1.0)
def undone():
    check("Ctrl+Z takes the trim object away, still in Edit Mode",
          meshes() == ['Cube'] and bpy.context.mode == 'EDIT_MESH', f"{bpy.context.mode} {meshes()}")
    check("... and leaves no helper scene", len(bpy.data.scenes) == 1, str([s.name for s in bpy.data.scenes]))
    key('F7')


@step(1.0)
def live():
    check("Edge Trim modifier (shortcut, Edit Mode) makes its object and stays in Edit Mode",
          meshes() == ['Cube', 'Cube_Trim'] and bpy.context.mode == 'EDIT_MESH', f"{bpy.context.mode} {meshes()}")
    key('Z', ctrl=True)


@step(1.0)
def live_undone():
    check("Ctrl+Z takes the Edge Trim modifier away, still in Edit Mode",
          meshes() == ['Cube'] and bpy.context.mode == 'EDIT_MESH', f"{bpy.context.mode} {meshes()}")


@step(0.3)
def finish():
    print("ALLDONE", flush=True)


@step(0.3)
def quit_blender():
    bpy.ops.wm.quit_blender()


def run(i=0):
    if i >= len(steps):
        return None
    delay, fn = steps[i]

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
