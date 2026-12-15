"""GUI test: drive Set Cylinder Sides interactively with simulated events.

A cylinder with a bevelled top edge, the bevel's faces selected: scroll the sides up, press S and scroll the
bevel's rings up, press P, type a ring count, confirm. Then check the mesh and the redo properties, and check
that cancelling puts the mesh back. Run through scripts/test.ps1 -Gui (a window opens and closes by itself).
"""
import sys
import traceback

import addon_utils
import bmesh
import bpy

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
addon_utils.enable(MOD, default_set=True)
win = bpy.context.window_manager.windows[0]
results = []


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def ov():
    area = max((a for a in win.screen.areas if a.type == 'VIEW_3D'), key=lambda a: a.width * a.height)
    region = next(r for r in area.regions if r.type == 'WINDOW')
    return dict(window=win, screen=win.screen, area=area, region=region)


def ev(t, v='NOTHING', **kw):
    r = ov()["region"]
    win.event_simulate(type=t, value=v, x=r.x + r.width // 2, y=r.y + r.height // 2, **kw)


def key(t, **kw):
    ev(t, 'PRESS', **kw)
    ev(t, 'RELEASE', **kw)


def setup():
    with bpy.context.temp_override(**ov()):
        if bpy.context.object and bpy.context.object.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o)
        bpy.ops.mesh.primitive_cylinder_add(vertices=16, depth=2, end_fill_type='NGON')
        obj = bpy.context.object
        bpy.ops.object.mode_set(mode='EDIT')
        bm = bmesh.from_edit_mesh(obj.data)
        for el in (bm.verts, bm.edges, bm.faces):
            for e in el:
                e.select = False
        for e in bm.edges:
            if all(abs(v.co.z - 1) < 1e-4 and v.co.xy.length > 0.5 for v in e.verts):
                e.select_set(True)
        bmesh.update_edit_mesh(obj.data)
        bpy.ops.mesh.bevel(offset=0.3, segments=4, affect='EDGES', profile=0.5)
    return obj


def run():
    yield
    try:
        obj = setup()
        yield
        ev('MOUSEMOVE')
        yield
        with bpy.context.temp_override(**ov()):
            bpy.ops.keyops.set_cylinder_sides('INVOKE_DEFAULT')
        yield
        for _ in range(2):
            key('WHEELUPMOUSE')
            yield
        key('S')
        yield
        for _ in range(4):
            key('WHEELUPMOUSE')
            yield
        key('P')
        yield
        key('SIX')
        yield
        yield
        key('RET')
        for _ in range(3):
            yield
        bm = bmesh.from_edit_mesh(obj.data)
        check("18 sides, 6 bevel rings", len(bm.verts) == 18 * 8, f"verts={len(bm.verts)}")
        check("mesh is sound", all(e.is_manifold for e in bm.edges))
        op = bpy.context.window_manager.operator_properties_last("keyops.set_cylinder_sides")
        check("redo properties", op.change == 2 and op.ring_change == 2 and op.profile == 'LINEAR',
              f"change={op.change} ring_change={op.ring_change} profile={op.profile}")

        # cancel puts it back
        before = len(bm.verts)
        with bpy.context.temp_override(**ov()):
            bpy.ops.keyops.set_cylinder_sides('INVOKE_DEFAULT')
        yield
        key('S')
        yield
        key('WHEELDOWNMOUSE')
        yield
        yield
        key('ESC')
        yield
        bm = bmesh.from_edit_mesh(obj.data)
        check("cancel restores", len(bm.verts) == before, f"{before} -> {len(bm.verts)}")
    except Exception:
        traceback.print_exc()
        results.append(False)
    print(f"\n{sum(results)}/{len(results)} passed", flush=True)
    print("ALLDONE", flush=True)
    bpy.ops.wm.quit_blender()


gen = run()


def tick():
    try:
        next(gen)
    except StopIteration:
        return None
    return 0.15


bpy.app.timers.register(tick, first_interval=2.0)
