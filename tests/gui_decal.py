"""GUI test: the Decal tool places a decal where you click on a surface, slides it along other surfaces when
dragged, the UV gizmo moves and scales its texture and the cage resizes the decal. Real window, simulated events. Run by
scripts/test.ps1 -Gui. Set KEYOPS_DECAL_SHOT to a .png path to also save a screenshot of the 3D View."""
import math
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
D = sys.modules[MOD + ".tools.decal_tool"]
P = H.world_to_px
state = {}


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def decals():
    return [o for o in bpy.data.objects if D.is_decal(o)]


def scene(context):
    if context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    p = H.prefs()
    p.experimental = True
    p.enable_decal_tool = True
    bpy.ops.mesh.primitive_plane_add(size=4, rotation=(math.radians(20), 0, 0))
    state["plane"] = context.active_object
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0.6, 0.9))
    state["cube"] = context.active_object
    bpy.ops.object.select_all(action='DESELECT')
    context.scene.keyops.decal.size = 0.6
    bpy.ops.wm.tool_set_by_id(name=D.TOOL_ID)
    r = H.area().spaces.active.region_3d
    r.view_rotation = Euler((0.9, 0, 0.6)).to_quaternion()
    r.view_location = (0, 0, 0.4)
    r.view_distance = 3.5


def plane_point():
    plane = state["plane"]
    return plane.matrix_world @ Vector((-1.0, -1.2, 0.0))


def after_place(context):
    ds = decals()
    plane = state["plane"]
    ok = len(ds) == 1
    check("click on a surface places one decal", ok, f"{len(ds)} decals")
    if not ok:
        return
    d = ds[0]
    state["decal"] = d
    n = (plane.matrix_world.to_3x3() @ Vector((0, 0, 1))).normalized()
    check("decal lies on the clicked surface, facing out",
          d.matrix_world.col[2].to_3d().normalized().dot(n) > 0.999 and d.parent is plane
          and (d.matrix_world.translation - plane_point()).length < 0.1,
          f"{tuple(round(c, 3) for c in d.matrix_world.translation)}")
    check("decal is active and selected", context.active_object is d and d.select_get())
    check("UV cage shows on the active decal", D.KEYOPS_GGT_decal_uv.poll(context))


def drag_start():
    return P(state["decal"].matrix_world @ Vector((0.3, 0.3, 0.0)))()


def cube_top():
    return P((0.0, 0.6, 1.4))()


def after_slide(context):
    d = state["decal"]
    check("dragging a decal slides it onto another surface",
          d.parent is state["cube"] and d.matrix_world.col[2].to_3d().normalized().z > 0.999
          and abs(d.matrix_world.translation.z - 1.4) < 0.01,
          f"parent {d.parent.name if d.parent else None}, at {tuple(round(c, 3) for c in d.matrix_world.translation)}")
    check("dragging did not add a decal", len(decals()) == 1)
    state["uv"] = tuple(d.keyops_decal.uv_center)


def cage_center():
    d = state["decal"]
    m = d.matrix_world @ D.cage_matrix(d.keyops_decal)
    return P(m.translation)()


def cage_target():
    d = state["decal"]
    return P(d.matrix_world @ Vector((0.25, 0.0, 0.0)))()


def after_cage(context):
    d = state["decal"]
    c = tuple(d.keyops_decal.uv_center)
    # dragged to decal-local (0.25, 0): the texture's center follows the mouse there
    a = D.uv_anchor(d.keyops_decal)
    check("dragging the UV ring puts the texture's center under the mouse on the decal",
          abs(a.x - 0.25) < 0.06 and abs(a.y) < 0.03, f"{state['uv']} -> {c}, center at {tuple(round(v, 3) for v in a)}")
    check("moving the UVs leaves the decal where it is", abs(d.matrix_world.translation.z - 1.4) < 0.01)
    check("UV drag adds no decal", len(decals()) == 1)
    state["uv_size"] = tuple(d.keyops_decal.uv_size)


def arrow_point(outward):
    d = state["decal"]
    props = d.keyops_decal
    size = (d.matrix_world.col[0].to_3d().length, d.matrix_world.col[1].to_3d().length)
    a = D.uv_anchor(props)
    direction, length = D.texture_axis(props, size)
    p = Vector((a.x * size[0], a.y * size[1])) + direction * (length * 0.5 * outward)
    return P(D.decal_frame(d) @ Vector((p.x, p.y, 0.0)))()


def after_uv_scale(context):
    d = state["decal"]
    s = tuple(d.keyops_decal.uv_size)
    check("dragging the UV arrow outward makes the texture bigger (smaller UV size)",
          s[0] < state["uv_size"][0] * 0.95, f"{state['uv_size']} -> {s}")
    state["size"] = tuple(d.keyops_decal.size)


def cage_corner(f):
    d = state["decal"]
    return P(d.matrix_world @ Vector((0.5 * f, 0.5 * f, 0.0)))()


def after_resize(context):
    d = state["decal"]
    size = tuple(d.keyops_decal.size)
    check("dragging the cage's corner outward makes the decal bigger",
          size[0] > state["size"][0] * 1.1 and size[1] > state["size"][1] * 1.1, f"{state['size']} -> {size}")
    check("resizing adds no decal", len(decals()) == 1)


def shot(context):
    path = os.environ.get("KEYOPS_DECAL_SHOT")
    if not path:
        return
    # a UV grid texture, so the shot shows what the cage does
    U = sys.modules[MOD + ".operators.decal_uv"]
    img = bpy.data.images.new("UV Grid", 512, 512)
    img.generated_type = 'UV_GRID'
    d = state["decal"]
    d.data.materials.append(U.make_decal_material(img))
    d.keyops_decal.uv_rotation = math.radians(20)
    d.keyops_decal.uv_size = (0.6, 0.6)
    a = H.area()
    a.spaces.active.shading.color_type = 'TEXTURE'
    r = a.spaces.active.region_3d
    r.view_location = d.matrix_world.translation
    r.view_distance = 2.2
    a.tag_redraw()


def take_shot(context):
    path = os.environ.get("KEYOPS_DECAL_SHOT")
    if not path:
        return
    a = H.area()
    with context.temp_override(window=H.window(), area=a, region=H.region(a)):
        bpy.ops.screen.screenshot_area(filepath=path)
    print("shot", path, flush=True)


steps = [("wait", 1.0), ("key", 'ESC'), ("wait", 0.5), ("move", 0.5, 0.9, 0.1), ("click", 'LEFTMOUSE'), ("wait", 0.5),
         ("call", scene), ("wait", 0.5),
         ("move", lambda: P(plane_point())(), 0.2), ("click", 'LEFTMOUSE'), ("wait", 0.5),
         ("call", after_place),
         ("drag", drag_start, cube_top, 0.8), ("wait", 0.5),
         ("call", after_slide),
         ("move", cage_center, 0.3), ("wait", 0.3),
         ("drag", cage_center, cage_target, 0.6), ("wait", 0.5),
         ("call", after_cage),
         ("move", lambda: arrow_point(1.0), 0.3), ("wait", 0.3),
         ("drag", lambda: arrow_point(1.0), lambda: arrow_point(1.6), 0.6), ("wait", 0.5),
         ("call", after_uv_scale),
         ("move", lambda: cage_corner(1.0), 0.3), ("wait", 0.3),
         ("drag", lambda: cage_corner(1.0), lambda: cage_corner(1.5), 0.6), ("wait", 0.5),
         ("call", after_resize),
         ("move", 0.95, 0.05, 0.2), ("wait", 0.5),
         ("call", shot), ("wait", 1.0), ("call", take_shot), ("wait", 0.5),
         ("call", lambda c: print("ALLDONE", flush=True))]
H.run(steps)
