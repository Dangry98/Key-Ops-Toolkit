"""GUI test: the Workspaces pie (Shift \) opens and switches workspace in every mode and editor, in a real
window with simulated keys. Run by scripts/test.ps1 -Gui."""
import bpy, sys, addon_utils
MOD = "bl_ext.user_default.Key_Ops_Toolkit"
addon_utils.enable(MOD, default_set=True)
PM = sys.modules[MOD + ".pie_menus"]
_w = sys.modules[MOD + ".ui.welcome"]
if bpy.app.timers.is_registered(_w._show_welcome):
    bpy.app.timers.unregister(_w._show_welcome)
p = bpy.context.preferences.addons[MOD].preferences
if not p.pies_installed:
    PM.install_presets(p, "BLENDER_PLUS")
pie = next(x for x in p.pies if x.preset == "workspace")
pie.enabled = True
pie.pie_style = "BLENDER"
PM.sync_keymaps()
win = bpy.context.window_manager.windows[0]


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def area_of(kind):
    areas = [a for a in win.screen.areas if a.type == kind]
    return max(areas, key=lambda a: a.width * a.height) if areas else None


def press(t, area, **kw):
    x, y = area.x + area.width // 2, area.y + area.height // 2
    win.event_simulate(type='MOUSEMOVE', value='NOTHING', x=x, y=y)
    win.event_simulate(type=t, value='PRESS', x=x, y=y, **kw)
    win.event_simulate(type=t, value='RELEASE', x=x, y=y, **kw)


def set_mode(kind, mode):
    win.workspace = bpy.data.workspaces["Layout"]
    yield
    area = area_of('VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with bpy.context.temp_override(window=win, area=area, region=region):
        if bpy.context.object and bpy.context.object.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o)
        if kind == 'MESH':
            bpy.ops.mesh.primitive_cube_add()
        elif kind == 'CURVE':
            bpy.ops.curve.primitive_bezier_curve_add()
        elif kind == 'ARMATURE':
            bpy.ops.object.armature_add()
        elif kind == 'GPENCIL':
            if "grease_pencil_add" in dir(bpy.ops.object):
                bpy.ops.object.grease_pencil_add(type='STROKE')
            else:
                bpy.ops.object.gpencil_add(type='STROKE')
        if mode != 'OBJECT':
            bpy.ops.object.mode_set(mode=mode)
    yield


CASES = [('MESH', 'OBJECT', 'VIEW_3D'), ('MESH', 'EDIT', 'VIEW_3D'), ('MESH', 'SCULPT', 'VIEW_3D'),
         ('MESH', 'VERTEX_PAINT', 'VIEW_3D'), ('MESH', 'WEIGHT_PAINT', 'VIEW_3D'), ('MESH', 'TEXTURE_PAINT', 'VIEW_3D'),
         ('CURVE', 'EDIT', 'VIEW_3D'), ('ARMATURE', 'POSE', 'VIEW_3D'), ('ARMATURE', 'EDIT', 'VIEW_3D'),
         ('GPENCIL', 'PAINT_GREASE_PENCIL' if bpy.app.version >= (4, 3) else 'PAINT_GPENCIL', 'VIEW_3D'),
         ('MESH', 'OBJECT', 'OUTLINER'), ('MESH', 'OBJECT', 'PROPERTIES'), ('MESH', 'EDIT', 'PROPERTIES'),
         ('MESH', 'OBJECT', 'DOPESHEET_EDITOR')]


def run():
    yield
    for kind, mode, editor in CASES:
        name = f"{kind} {mode} over {editor}"
        try:
            yield from set_mode(kind, mode)
        except Exception as e:  # noqa: BLE001  a mode this Blender lacks
            print(f"SKIP {name}: {e}", flush=True)
            continue
        area = area_of(editor)
        if area is None:
            print(f"SKIP {name}: no {editor} in Layout", flush=True)
            continue
        press('BACK_SLASH', area, shift=True)
        yield
        yield
        press('NUMPAD_6', area)  # right: Modeling
        yield
        yield
        got = win.workspace.name
        check(f"Workspaces pie switches workspace: {name}", got == "Modeling", got)
    print("ALLDONE", flush=True)
    bpy.ops.wm.quit_blender()


gen = run()


def tick():
    try:
        next(gen)
    except StopIteration:
        return None
    return 0.3


bpy.app.timers.register(tick, first_interval=2.0)
