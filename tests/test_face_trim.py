"""Make Face Trim on simple cases: poll (face select mode only), the face attribute, and the trim's shape.

    blender -b --factory-startup --python tests/test_face_trim.py   (with the add-on installed as an extension)

Exits non-zero on failure.
"""
import sys
import traceback

import addon_utils
import bmesh
import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def make_box(name, scale=(1.0, 1.0, 1.0), loc=(0.0, 0.0, 0.0)):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=2.0)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(obj)
    obj.scale = scale
    obj.location = loc
    bpy.context.view_layer.update()
    return obj


def edit_with_faces(obj, pick):
    """Edit obj in face select mode with the faces pick(polygon) returns True for selected."""
    for o in bpy.context.view_layer.objects:
        o.select_set(o is obj)
    bpy.context.view_layer.objects.active = obj
    me = obj.data
    flags = [bool(pick(p)) for p in me.polygons]
    me.polygons.foreach_set("select", flags)
    me.edges.foreach_set("select", [False] * len(me.edges))
    me.vertices.foreach_set("select", [False] * len(me.vertices))
    for p, f in zip(me.polygons, flags):
        if f:
            for i in p.vertices:
                me.vertices[i].select = True
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)


def world_tree(obj):
    mw = obj.matrix_world
    me = obj.data
    return BVHTree.FromPolygons([mw @ v.co for v in me.vertices], [tuple(p.vertices) for p in me.polygons])


def evaluated(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    mw = obj.matrix_world
    verts = [mw @ v.co for v in me.vertices]
    uvs = []
    uv = me.attributes.get("UVMap")
    if uv is not None:
        uvs = [Vector(d.vector) for d in uv.data]
    nf = len(me.polygons)
    ev.to_mesh_clear()
    return verts, uvs, nf


def run_case(name, scale, pick, width=0.1, offset=0.002, top_z=None):
    src = make_box(name, scale)
    tree = world_tree(src)
    edit_with_faces(src, pick)
    before = set(bpy.data.objects)
    res = bpy.ops.keyops.face_trim(width=width, offset=offset)
    check(f"{name}: operator finished", res == {'FINISHED'}, str(res))
    bpy.ops.object.mode_set(mode='OBJECT')
    attrs = [a for a in src.data.attributes if a.name.startswith("keyops_face_trim")]
    check(f"{name}: marked faces in a face boolean attribute",
          len(attrs) == 1 and attrs[0].domain == 'FACE' and attrs[0].data_type == 'BOOLEAN')
    new = [o for o in bpy.data.objects if o not in before]
    check(f"{name}: one new object", len(new) == 1, str(len(new)))
    if not new:
        return
    trim = new[0]
    mod = trim.modifiers[0] if trim.modifiers else None
    check(f"{name}: Face Trim modifier", mod is not None and mod.type == 'NODES' and mod.node_group is not None)
    verts, uvs, nf = evaluated(trim)
    check(f"{name}: trim has faces", nf > 0, str(nf))
    if not verts:
        return
    # lies on the surface: every point within offset (plus a little) of the source, never inside it
    worst_gap = max(tree.find_nearest(v)[3] for v in verts)
    check(f"{name}: hugs the surface (no point further than Offset, sqrt 3 x on a corner)",
          worst_gap < offset * 3 ** 0.5 + 1e-5,
          f"{worst_gap:.5f}")
    # inside a (convex) box: behind every one of its faces
    mw = src.matrix_world
    planes = [(mw @ p.center, (mw.to_3x3().inverted().transposed() @ p.normal).normalized()) for p in src.data.polygons]
    inside = sum(all((v - c).dot(n) < -1e-6 for c, n in planes) for v in verts)
    check(f"{name}: never inside the surface", inside == 0, str(inside))
    if top_z is not None:  # the wall reaches Width down the sides, no further
        lowest = min(v.z for v in verts)
        check(f"{name}: wall runs Width down the sides (metres, whatever the scale)",
              abs((top_z - lowest) - width) < offset + 1e-3, f"{top_z - lowest:.4f}")  # the lift tilts at corners
    if uvs:
        us = [uv.x for uv in uvs]
        vs = [uv.y for uv in uvs]
        check(f"{name}: UVs stay in one trim row", max(vs) - min(vs) <= 1.0 / 8 + 1e-4,
              f"V {min(vs):.4f}..{max(vs):.4f}")


def run():
    addon_utils.enable(MOD, default_set=True)
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    # poll: face select mode only
    src = make_box("PollBox")
    edit_with_faces(src, lambda p: p.normal.z > 0.5)
    check("poll: on in face select mode", bpy.ops.keyops.face_trim.poll())
    bpy.context.tool_settings.mesh_select_mode = (False, True, False)
    check("poll: off in edge select mode", not bpy.ops.keyops.face_trim.poll())
    bpy.ops.object.mode_set(mode='OBJECT')
    check("poll: off in Object Mode", not bpy.ops.keyops.face_trim.poll())
    bpy.data.objects.remove(src)

    run_case("Box Top", (1, 1, 1), lambda p: p.normal.z > 0.5, top_z=1.0)
    run_case("Scaled Box Top", (2, 1, 0.5), lambda p: p.normal.z > 0.5, top_z=0.5)
    # a short side: the wall would stick out past the bottom, it's shortened there and follows round
    run_case("Thin Box Top", (1, 1, 0.03), lambda p: p.normal.z > 0.5)


try:
    run()
except Exception:
    traceback.print_exc()
    results.append(("no exception", False, ""))

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
