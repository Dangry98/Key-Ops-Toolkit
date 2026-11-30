"""GUI test for the Attributes panel's viewport overlay (Show in Viewport): every attribute type on every domain
it can live on is drawn in a real window, with value labels and the legend, and the Attributes panel is drawn
with its new layout. Draw errors are printed by Blender, not raised; scripts/test.ps1 -Gui fails on any
"Traceback" in the log. Set KEYOPS_SHOTS to a folder to also save a screenshot per attribute.
"""
import os

import addon_utils
import bpy

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
addon_utils.enable(MOD, default_set=True)
win = bpy.context.window_manager.windows[0]

# show the Attributes panel open (and the panels above it closed) for the screenshots: re-register with new options
for name, opts in (("DATA_PT_vertex_groups", {'DEFAULT_CLOSED'}), ("DATA_PT_shape_keys", {'DEFAULT_CLOSED'}),
                   ("DATA_PT_mesh_attributes", set())):
    cls = getattr(bpy.types, name)
    bpy.utils.unregister_class(cls)
    cls.bl_options = opts
    bpy.utils.register_class(cls)
SHOTS = os.environ.get("KEYOPS_SHOTS", "")

TYPES = ['BOOLEAN', 'INT', 'FLOAT', 'FLOAT_VECTOR', 'FLOAT2', 'FLOAT_COLOR', 'BYTE_COLOR']
DOMAINS = ['POINT', 'EDGE', 'FACE', 'CORNER']


def ov():
    area = max((a for a in win.screen.areas if a.type == 'VIEW_3D'), key=lambda a: a.width * a.height)
    region = next(r for r in area.regions if r.type == 'WINDOW')
    return dict(window=win, screen=win.screen, area=area, region=region)


def fill(me, attr):
    import numpy as np
    n = len(attr.data)
    t = np.linspace(0.0, 1.0, n, dtype=np.float32)
    if attr.data_type == 'BOOLEAN':
        attr.data.foreach_set("value", (np.arange(n) % 3 == 0))
    elif attr.data_type == 'INT':
        attr.data.foreach_set("value", (np.arange(n) % 7).astype(np.int32))
    elif attr.data_type == 'FLOAT':
        attr.data.foreach_set("value", t * 2.5)
    elif attr.data_type == 'FLOAT_VECTOR':
        attr.data.foreach_set("vector", np.stack([t, 1 - t, t * t], 1).ravel())
    elif attr.data_type == 'FLOAT2':
        attr.data.foreach_set("vector", np.stack([t, 1 - t], 1).ravel())
    else:
        attr.data.foreach_set("color", np.stack([t, 1 - t, t * 0.5, np.ones(n, np.float32)], 1).ravel())


def run():
    with bpy.context.temp_override(**ov()):
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o)
        bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8)
        obj = bpy.context.active_object
        me = obj.data
        for dt in TYPES:
            for dom in DOMAINS:
                fill(me, me.attributes.new(f"{dt.lower()}_{dom.lower()}", dt, dom))
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.view3d.view_selected()
        bpy.ops.mesh.select_all(action='DESELECT')
    o = ov()
    for _ in range(2):  # click into the empty viewport corner: closes the splash screens
        x, y = o["region"].x + 40, o["region"].y + 40
        win.event_simulate(type='MOUSEMOVE', value='NOTHING', x=x, y=y)
        win.event_simulate(type='LEFTMOUSE', value='PRESS', x=x, y=y)
        win.event_simulate(type='LEFTMOUSE', value='RELEASE', x=x, y=y)
        yield
    for area in win.screen.areas:  # the Attributes panel lives in the mesh data tab
        if area.type == 'PROPERTIES':
            area.spaces.active.context = 'DATA'
    wm = bpy.context.window_manager
    wm.keyops_atri_show = True
    yield
    for dt in TYPES:
        for dom in DOMAINS:
            name = f"{dt.lower()}_{dom.lower()}"
            me.attributes.active = me.attributes[name]
            for _ in range(6):  # the snapshot is read in a timer: give it time, redrawing meanwhile
                for a in win.screen.areas:
                    a.tag_redraw()
                yield
            if SHOTS:
                with bpy.context.temp_override(window=win, screen=win.screen):
                    bpy.ops.screen.screenshot(filepath=os.path.join(SHOTS, name + ".png"))
            print(f"PASS {name}", flush=True)
    with bpy.context.temp_override(**ov()):  # labels of a selection only
        bpy.ops.mesh.select_all(action='SELECT')
    yield
    wm.keyops_atri_labels = False
    yield
    wm.keyops_atri_show = False
    yield
    print("ALLDONE", flush=True)
    bpy.ops.wm.quit_blender()


gen = run()


def tick():
    try:
        next(gen)
    except StopIteration:
        return None
    except Exception:
        import traceback
        print("FAIL step\n" + traceback.format_exc(), flush=True)
        bpy.ops.wm.quit_blender()
        return None
    return 0.12


bpy.app.timers.register(tick, first_interval=2.0)
