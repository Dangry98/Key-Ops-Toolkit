"""GUI test: pick items from a Maya-style marking menu in a real window, then Ctrl+Z.

Adding a mesh from the marking menu and undoing it crashed Blender 5.4 (memfile undo). The picked item must run
after the marking menu has ended, like a click in one of Blender's own menus, so undo stays sound.
Also checks the marking menu's Back (go up one submenu level). Run by scripts/test.ps1 -Gui."""
import math
import sys
import traceback

import addon_utils
import bpy

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
addon_utils.enable(MOD, default_set=True)
_w = sys.modules[MOD + ".ui.welcome"]
if bpy.app.timers.is_registered(_w._show_welcome):
    bpy.app.timers.unregister(_w._show_welcome)  # the first-run welcome would take the key presses
PM = sys.modules[MOD + ".pie_menus"]
MM = sys.modules[MOD + ".marking_menu"]


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def view3d():
    win = bpy.context.window_manager.windows[0]
    area = next(a for a in win.screen.areas if a.type == 'VIEW_3D')
    return win, area, next(r for r in area.regions if r.type == 'WINDOW')


def centre():
    _win, _area, region = view3d()
    return region.x + region.width // 2, region.y + region.height // 2


def ev(type, value, x=None, y=None, ctrl=False):
    win, _a, _r = view3d()
    cx, cy = centre()
    win.event_simulate(type=type, value=value, x=cx if x is None else x, y=cy if y is None else y, ctrl=ctrl)


def undo():
    ev('LEFT_CTRL', 'PRESS')
    ev('Z', 'PRESS', ctrl=True)
    ev('Z', 'RELEASE', ctrl=True)
    ev('LEFT_CTRL', 'RELEASE')


def meshes():
    return sorted(o.name for o in bpy.data.objects if o.type == 'MESH')


def pie():
    p = next((p for p in PM.get_keyops_prefs().pies if p.preset == "add_objects"), None)
    p.pie_style = "MARKING"
    return p


def open_menu(p):
    """Open the pie as a marking menu at the view's centre, watching F9 for release (like holding its key)."""
    ev('MOUSEMOVE', 'NOTHING')
    win, area, region = view3d()
    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.wm.keyops_marking_menu('INVOKE_DEFAULT', pie=p.uid, key='F9')


def shot(name):
    """Save a picture of the 3D View next to the test logs (KEYOPS_SHOTS), when asked for."""
    import os
    folder = os.environ.get("KEYOPS_SHOTS")
    if not folder:
        return
    win, area, region = view3d()
    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.screen.screenshot_area(filepath=os.path.join(folder, name + ".png"))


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
    x, y = region.x + int(region.width * 0.9), region.y + int(region.height * 0.1)
    win.event_simulate(type='MOUSEMOVE', value='NOTHING', x=x, y=y)
    win.event_simulate(type='LEFTMOUSE', value='PRESS', x=x, y=y)
    win.event_simulate(type='LEFTMOUSE', value='RELEASE', x=x, y=y)


for n in range(3):
    @step(0.6)
    def flick_plane():
        open_menu(pie())
        cx, cy = centre()
        ev('MOUSEMOVE', 'NOTHING', cx, cy + 120)  # Plane is the top item
        ev('F9', 'RELEASE', cx, cy + 120)

    @step(0.6)
    def flick_sphere():
        open_menu(pie())
        cx, cy = centre()
        ev('MOUSEMOVE', 'NOTHING', cx - 100, cy - 100)  # Quad Sphere: bottom left
        ev('F9', 'RELEASE', cx - 100, cy - 100)

    @step(0.8)
    def added():
        check("Marking menu flicks add a Plane and a Quad Sphere", len(meshes()) >= 3, str(meshes()))
        undo()

    @step(0.8)
    def undo_again():
        undo()

    @step(0.8)
    def undone():
        check("Ctrl+Z after marking menu picks works (no crash)", meshes() == ['Cube'], str(meshes()))


def add_sub():
    """Add a submenu level 150 px right of the first dot (as if a submenu had opened there) and move onto it."""
    st = MM._open[-1] if MM._open else None
    if st is not None:
        cx, cy = centre()
        st.levels[0].x, st.levels[0].y = cx, cy  # (opened from a timer, the press position isn't the mouse's)
        st.levels.append(MM.Level(pie(), cx + 150, cy))
        st.click_mode = True
        ev('MOUSEMOVE', 'NOTHING', cx + 150, cy)
    return st


@step(0.5)
def back_open():
    open_menu(pie())


@step(0.3)
def back_sub():
    check("Marking menu opens", add_sub() is not None)


@step(0.3)
def back_key():
    st = MM._open[-1] if MM._open else None
    cx, cy = centre()
    ev('BACK_SPACE', 'PRESS', cx + 150, cy)
    ev('BACK_SPACE', 'RELEASE', cx + 150, cy)


@step(0.3)
def backed():
    st = MM._open[-1] if MM._open else None
    check("Backspace goes back one marking menu level", st is not None and len(st.levels) == 1,
          str(len(st.levels)) if st else "-")
    ev('ESC', 'PRESS')
    ev('ESC', 'RELEASE')


@step(0.5)
def retrace_open():
    open_menu(pie())


@step(0.3)
def retrace_sub():
    add_sub()
    cx, cy = centre()
    ev('MOUSEMOVE', 'NOTHING', cx + 60, cy)  # on the way back: still in the submenu


@step(0.3)
def retrace_halfway():
    st = MM._open[-1] if MM._open else None
    check("... moving toward the previous dot stays in the submenu until it gets there",
          st is not None and len(st.levels) == 2, str(len(st.levels)) if st else "-")
    cx, cy = centre()
    ev('MOUSEMOVE', 'NOTHING', cx + 3, cy)


@step(0.3)
def retraced():
    st = MM._open[-1] if MM._open else None
    check("Moving back onto the previous dot goes back to that menu (like Maya)", st is not None and len(st.levels) == 1,
          str(len(st.levels)) if st else "-")
    ev('ESC', 'PRESS')
    ev('ESC', 'RELEASE')


@step(0.5)
def sub_open():
    p = pie()
    other = next(q for q in PM.get_keyops_prefs().pies if q.preset == "add_modifier")
    other.menu_type = "PIE"
    p.items[5].kind, p.items[5].idname = PM.SUB, other.uid  # top right (was the Other menu)
    open_menu(p)


@step(0.3)
def sub_rest():
    st = MM._open[-1] if MM._open else None
    cx, cy = centre()
    if st is not None:
        st.levels[0].x, st.levels[0].y = cx, cy
    ev('MOUSEMOVE', 'NOTHING', cx + 52, cy + 52)  # on the submenu item, close to the dot (~74 px)


@step(0.8)
def sub_paused():
    st = MM._open[-1] if MM._open else None
    lv = st.levels if st else []
    cx, cy = centre()
    check("Resting on a submenu item opens it", len(lv) == 2, str(len(lv)))
    # opened that close, the mouse moves out along the same direction, far enough to keep the first dot clear
    ok = len(lv) == 2 and (lv[1].x, lv[1].y) == (st.mx, st.my) and abs((lv[1].x - cx) - (lv[1].y - cy)) < 1         and math.hypot(lv[1].x - cx, lv[1].y - cy) >= st._gap(PM.find_pie(lv[1].uid)) - 2
    check("... centred on the mouse, moved out along its direction to leave room", ok, str([(l.x, l.y) for l in lv]))
    ev('ESC', 'PRESS')
    ev('ESC', 'RELEASE')


@step(0.5)
def flick_open():
    open_menu(pie())


@step(0.3)
def flick_sub():
    st = MM._open[-1] if MM._open else None
    cx, cy = centre()
    if st is not None:
        st.levels[0].x, st.levels[0].y = cx, cy
    for d in (20, 40, 60, 80):  # a flick to the top right, past the item
        ev('MOUSEMOVE', 'NOTHING', cx + d, cy + d)


@step(0.3)
def flick_spaced():
    st = MM._open[-1] if MM._open else None
    lv = st.levels if st else []
    gap = ((lv[1].x - lv[0].x) ** 2 + (lv[1].y - lv[0].y) ** 2) ** 0.5 if len(lv) == 2 else 0
    check("Flicking past a submenu item opens it with room between the dots", len(lv) == 2 and gap >= 85, f"{gap:.0f} px")
    ev('ESC', 'PRESS')
    ev('ESC', 'RELEASE')


def box_centre(box):
    bh = MM.marking_box_height(MM._look(), bpy.context.preferences.system.ui_scale)
    return int(box[0] + box[2] / 2), int(box[1] + bh / 2)


@step(0.5)
def cas_open():
    p = pie()
    other = next(q for q in PM.get_keyops_prefs().pies if q.preset == "add_modifier")
    if len(p.items) < 9:  # a listed item under the menu that opens the Add Modifier menu
        it = p.items.add()
        it.kind, it.idname, it.label = PM.SUB, other.uid, "Modifiers"
    open_menu(p)


@step(0.3)
def cas_hover():
    st = MM._open[-1] if MM._open else None
    cx, cy = centre()
    st.levels[0].x, st.levels[0].y = cx, cy
    box = next(b for b in st._list(bpy.context, pie(), cx, cy) if b[-1] == 8)
    ev('MOUSEMOVE', 'NOTHING', *box_centre(box))


@step(0.4)
def cas_shown():
    st = MM._open[-1] if MM._open else None
    check("Resting on a listed submenu item shows its items as a list beside it (like Maya)",
          st is not None and len(st.cascades) == 1, str(len(st.cascades)) if st else "-")
    if st and st.cascades:
        c = st.cascades[0]
        box = st._cascade(bpy.context, 0)[1][1]
        x, y = box_centre(box)
        ev('MOUSEMOVE', 'NOTHING', int(c.x) + 2, y)  # straight across into the cascade
        ev('MOUSEMOVE', 'NOTHING', x, y)


@step(0.4)
def cas_inside():
    st = MM._open[-1] if MM._open else None
    shot("cascade")
    cpie, index, _d = st._active(bpy.context) if st else (None, None, 0)
    check("... moving onto it keeps it open, with its item active", st is not None and len(st.cascades) == 1
          and st.where == ("cascade", 0) and index is not None and cpie is not None
          and cpie.preset == "add_modifier", f"{st.where if st else '-'} {index}")
    ev('BACK_SPACE', 'PRESS')
    ev('BACK_SPACE', 'RELEASE')


@step(0.3)
def cas_back():
    st = MM._open[-1] if MM._open else None
    check("Backspace closes the cascade first", st is not None and not st.cascades and st in MM._open)
    cx, cy = centre()
    p = pie()
    box = next(b for b in st._list(bpy.context, p, cx, cy) if b[-1] == 8)
    ev('MOUSEMOVE', 'NOTHING', *box_centre(box))


@step(0.3)
def cas_again():
    cx, cy = centre()
    ev('MOUSEMOVE', 'NOTHING', cx, cy + 90)  # back up to the top item: the directions again


@step(0.3)
def cas_closed():
    st = MM._open[-1] if MM._open else None
    check("Moving back to the directions closes the cascade", st is not None and not st.cascades,
          str(len(st.cascades)) if st else "-")
    ev('ESC', 'PRESS')
    ev('ESC', 'RELEASE')


@step(0.5)
def icons_open():
    open_menu(pie())


@step(1.0)
def icons_shown():
    shot("icons")
    got = MM.icon_cache().get("MESH_PLANE")
    check("Marking menu items get their icons (picked up from the header)", got is not None,
          str(sorted(k for k, v in MM.icon_cache().tex.items() if v)))
    check("... and the pick-up is gone from the header again", MM._capture is None)
    ev('ESC', 'PRESS')
    ev('ESC', 'RELEASE')


@step(0.5)
def finish():
    check("Marking menu closed", not MM._open)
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
