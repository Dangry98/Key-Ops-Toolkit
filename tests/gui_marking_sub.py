"""GUI test: a sub-pie in a Maya-style marking menu keeps working after it has been used.

Flick past an item that opens a sub-pie, then flick in the sub-pie and let go: its item runs. Doing it again
(and again) must work the same. Run by scripts/test.ps1 -Gui."""
import math
import sys

import addon_utils
import bpy

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
addon_utils.enable(MOD, default_set=True)
_w = sys.modules[MOD + ".ui.welcome"]
if bpy.app.timers.is_registered(_w._show_welcome):
    bpy.app.timers.unregister(_w._show_welcome)  # the first-run welcome would take the key presses
PM = sys.modules[MOD + ".pie_menus"]
MM = sys.modules[MOD + ".marking_menu"]
prefs = PM.get_keyops_prefs()


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def view3d():
    win = bpy.context.window_manager.windows[0]
    area = next(a for a in win.screen.areas if a.type == 'VIEW_3D')
    return win, area, next(r for r in area.regions if r.type == 'WINDOW')


def centre():
    _win, _area, region = view3d()
    return region.x + region.width // 2, region.y + region.height // 2


def ev(type, value, x=None, y=None):
    win, _a, _r = view3d()
    cx, cy = centre()
    win.event_simulate(type=type, value=value, x=cx if x is None else x, y=cy if y is None else y)


def meshes():
    return len([o for o in bpy.data.objects if o.type == 'MESH'])


state = {}


def make_menus():
    bpy.ops.keyops.pie_add(menu_type="PIE")
    top = prefs.pies[-1]
    top.name, top.pie_style = "Marking Top", "MARKING"
    state["top"] = top.uid
    prefs.active_pie = len(prefs.pies) - 1
    bpy.ops.keyops.submenu_add(slot=1)  # the right direction (Blender's slot order: W, E, S, N, ...)
    sub = prefs.pies[-1]
    state["sub"] = sub.uid
    it = sub.items[3]  # its top direction
    it.kind, it.idname, it.label = PM.O, "mesh.primitive_cube_add", "Cube"


def open_menu():
    ev('MOUSEMOVE', 'NOTHING')
    win, area, region = view3d()
    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.wm.keyops_marking_menu('INVOKE_DEFAULT', pie=state["top"], key='F9')
    st = MM._open[-1] if MM._open else None
    if st is not None:  # opened from a timer: the press position isn't the mouse's
        st.levels[0].x, st.levels[0].y = centre()


steps = []


def step(delay):
    def deco(fn):
        steps.append((delay, fn))
        return fn
    return deco


@step(2.0)
def setup():
    win, _area, region = view3d()
    win.event_simulate(type='ESC', value='PRESS', x=10, y=10)  # close the splash screen
    win.event_simulate(type='ESC', value='RELEASE', x=10, y=10)
    make_menus()


for n in range(3):
    @step(0.6)
    def flick_open(n=n):
        state["before"] = meshes()
        open_menu()
        cx, cy = centre()
        ev('MOUSEMOVE', 'NOTHING', cx + 150, cy)
        ev('MOUSEMOVE', 'NOTHING', cx + 300, cy)  # well past the right item: its sub-pie opens here

    @step(0.3)
    def opened(n=n):
        st = MM._open[-1] if MM._open else None
        check(f"#{n + 1}: flicking past the sub-pie's item opens it", st is not None and len(st.levels) == 2,
              str(len(st.levels)) if st else "menu closed")
        if st is None:
            return
        lv = st.levels[-1]
        x, y = int(lv.x), int(lv.y)
        ev('MOUSEMOVE', 'NOTHING', x, y + 70)
        ev('MOUSEMOVE', 'NOTHING', x, y + 140)  # the sub-pie's top item
        ev('F9', 'RELEASE', x, y + 140)

    @step(0.6)
    def picked(n=n):
        check(f"#{n + 1}: letting go on the sub-pie's item runs it", meshes() == state["before"] + 1,
              f"{state['before']} -> {meshes()}")
        check(f"#{n + 1}: and the marking menu is closed", not MM._open)

    # click mode: tap the key, click the item, the sub-pie opens; click in it
    @step(0.5)
    def tap_open(n=n):
        state["before"] = meshes()
        open_menu()
        st = MM._open[-1] if MM._open else None
        if st is not None:
            st.click_mode = True  # as after a quick tap (a window behind others gets the release too late)

    @step(0.3)
    def click_sub(n=n):
        cx, cy = centre()
        ev('MOUSEMOVE', 'NOTHING', cx + 120, cy)
        ev('LEFTMOUSE', 'PRESS', cx + 120, cy)
        ev('LEFTMOUSE', 'RELEASE', cx + 120, cy)

    @step(0.3)
    def click_in_sub(n=n):
        st = MM._open[-1] if MM._open else None
        check(f"#{n + 1}: clicking the sub-pie's item opens it", st is not None and len(st.levels) == 2,
              str(len(st.levels)) if st else "menu closed")
        if st is not None:
            lv = st.levels[-1]
            ev('MOUSEMOVE', 'NOTHING', int(lv.x), int(lv.y) + 70)
            ev('MOUSEMOVE', 'NOTHING', int(lv.x), int(lv.y) + 140)
            ev('LEFTMOUSE', 'PRESS', int(lv.x), int(lv.y) + 140)
            ev('LEFTMOUSE', 'RELEASE', int(lv.x), int(lv.y) + 140)

    @step(0.6)
    def clicked(n=n):
        check(f"#{n + 1}: clicking in the sub-pie runs its item", meshes() == state["before"] + 1,
              f"{state['before']} -> {meshes()}")
        if MM._open:
            ev('ESC', 'PRESS')
            ev('ESC', 'RELEASE')


for n in range(2):
    @step(0.5)
    def hover_open(n=n):
        state["before"] = meshes()
        open_menu()
        cx, cy = centre()
        ev('MOUSEMOVE', 'NOTHING', cx + 60, cy)
        ev('MOUSEMOVE', 'NOTHING', cx + 120, cy)  # on the right item, then rest there

    @step(0.8)
    def hovered(n=n):
        st = MM._open[-1] if MM._open else None
        check(f"hover #{n + 1}: resting on the sub-pie's item opens it", st is not None and len(st.levels) == 2,
              str(len(st.levels)) if st else "menu closed")
        if st is not None and len(st.levels) == 2:
            a, b = st.levels
            sub = PM.find_pie(b.uid)
            gap = math.hypot(b.x - a.x, b.y - a.y)
            check(f"hover #{n + 1}: its dot opens where the mouse rests (like Maya, the mouse is not moved)",
                  abs(b.x - (a.x + 120)) <= 2 and abs(b.y - a.y) <= 2, f"dot at {b.x - a.x:.0f}, {b.y - a.y:.0f}")
            # the sub-pie's item on the previous dot's side: getting there must not go back
            ev('MOUSEMOVE', 'NOTHING', int(a.x) + 8, int(a.y))  # passing right by the previous dot
            ev('MOUSEMOVE', 'NOTHING', int(b.x) - 50, int(b.y))

    @step(0.3)
    def toward_parent(n=n):
        st = MM._open[-1] if MM._open else None
        check(f"hover #{n + 1}: passing by the previous dot on the way to an item stays in the sub-pie",
              st is not None and len(st.levels) == 2, str(len(st.levels)) if st else "menu closed")
        if st is not None:
            lv = st.levels[-1]
            ev('MOUSEMOVE', 'NOTHING', int(lv.x), int(lv.y) + 70)
            ev('MOUSEMOVE', 'NOTHING', int(lv.x), int(lv.y) + 140)
            ev('F9', 'RELEASE', int(lv.x), int(lv.y) + 140)

    @step(0.6)
    def hover_picked(n=n):
        check(f"hover #{n + 1}: letting go on the sub-pie's item runs it", meshes() == state["before"] + 1,
              f"{state['before']} -> {meshes()}")
        if MM._open:
            ev('ESC', 'PRESS')
            ev('ESC', 'RELEASE')


@step(0.3)
def done():
    print("ALLDONE", flush=True)
    bpy.ops.wm.quit_blender()


def run(i=0):
    if i >= len(steps):
        return None
    _delay, fn = steps[i]
    try:
        fn()
    except Exception:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print("ALLDONE", flush=True)
        bpy.ops.wm.quit_blender()
        return None
    if i + 1 < len(steps):
        bpy.app.timers.register(lambda: run(i + 1), first_interval=steps[i + 1][0])
    return None


bpy.app.timers.register(lambda: run(0), first_interval=steps[0][0])
