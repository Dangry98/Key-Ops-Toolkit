"""Benchmark for Edge Trim modifier and Make Edge Trim, to compare a change against these numbers (not a pass/fail test:
timings depend on the machine). Run with the add-on installed (as scripts/test.sh installs it):

    blender -b --factory-startup --python scripts/bench_edge_trim.py            # everything (a few minutes)
    blender -b --factory-startup --python scripts/bench_edge_trim.py -- quick   # smaller scenes only

What it times, each the best of 3 in a fresh scene:
- mesh size: Make Edge Trim in Edit Mode on meshes from a cube to a 12,546-face cylinder (the old bmesh version took
  1.5 s on that one, the modifier version about 0.12 s)
- big scene: Make Edge Trim on one cube in Edit Mode with thousands of other objects in the scene, with the scene's
  update at the next redraw included (a slow path here once took 3x as long as needed: leaving Edit Mode and adding
  temporary objects to the user's scene both make Blender rebuild the whole scene)
- many objects: Make Edge Trim with many objects in Edit Mode at once
- live: the Edge Trim modifier's own evaluation on dense meshes

Reference (Blender 5.3, Linux, this repo on 2026-12-01, constant width): cube 17-37 ms; Monkey 33-50 ms; 12,546-face
cylinder about 110 ms; 5,000 other objects 330 ms (of which 250 ms is Blender rebuilding the scene for the new
object); 300 objects in Edit Mode 1.0 s; live modifier on a subdivided Monkey 26-28 ms, dense bevel box 25-28 ms,
dense cylinder 66-72 ms.
2026-12-02 (never sticks out, both sides even, no folds; nested groups), Blender 5.3 quick run: cube 32 ms, Monkey
82 ms, 12,546-face cylinder 229 ms; live modifier on a subdivided Monkey 70 ms, dense bevel box 67 ms, dense
cylinder 130 ms (the surface probes cost about 2x the run above).
2026-12-14, v1.6 (the same trims, fewer surface lookups: Held and Runs In share one probe, Keep Above's later passes
and Pull In / Follow Surface only look at the points that can change, Reach rays only as long as can matter), live
modifier, best of 15, Blender 5.4 Windows, v1.5 -> v1.6: subdivided Monkey 77 -> 65 ms, dense bevel box 78 -> 66 ms,
dense cylinder 148 -> 125 ms, a 61,206-face cube's 12 edges 84 -> 80 ms; Blender 4.2: 118 -> 84, 144 -> 103,
821 -> 416, 159 -> 114 ms."""
import math
import sys
import time

import addon_utils
import bmesh
import bpy

addon_utils.enable("bl_ext.user_default.Key_Ops_Toolkit", default_set=True)
QUICK = "quick" in sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else False


def clear():
    if bpy.context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    bpy.data.batch_remove(list(bpy.data.objects) + list(bpy.data.meshes))


def add_mesh(kind):
    if kind == "Cube":
        bpy.ops.mesh.primitive_cube_add()
    elif kind == "Bevel box":
        bpy.ops.mesh.primitive_cube_add()
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.mesh.bevel(offset=0.1, segments=3)
        bpy.ops.object.mode_set(mode='OBJECT')
    elif kind == "Monkey":
        bpy.ops.mesh.primitive_monkey_add()
    elif kind == "Monkey subdivided":
        bpy.ops.mesh.primitive_monkey_add()
        m = bpy.context.object.modifiers.new("s", 'SUBSURF')
        m.levels = 2
        bpy.ops.object.modifier_apply(modifier="s")
    elif kind == "Dense bevel box":
        bpy.ops.mesh.primitive_cube_add()
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.mesh.bevel(offset=0.2, segments=6)
        bpy.ops.mesh.subdivide(number_cuts=3)
        bpy.ops.object.mode_set(mode='OBJECT')
    elif kind == "Dense cylinder":
        bpy.ops.mesh.primitive_cylinder_add(vertices=256, depth=2)
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.mesh.subdivide(number_cuts=6)
        bpy.ops.object.mode_set(mode='OBJECT')
    return bpy.context.object


ANGLE = {"Monkey subdivided": 20, "Dense bevel box": 10}


def select_sharp(objs, angle):
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_mode(type='EDGE')
    bpy.ops.mesh.select_all(action='DESELECT')
    bpy.ops.mesh.edges_select_sharp(sharpness=math.radians(angle))


def make_trim():
    """Make Edge Trim on the selected edges; its time, and with the next redraw's scene update."""
    t = time.perf_counter()
    bpy.ops.keyops.edge_trim(by_angle=False, offset=0.002)
    t1 = time.perf_counter()
    bpy.context.evaluated_depsgraph_get()
    return t1 - t, time.perf_counter() - t


def best(fn, n=3):
    return min((fn() for _ in range(n)), key=lambda r: r[-1])


def mesh_size():
    print("\nMake Edge Trim, Edit Mode, by mesh size")
    for kind in ("Cube", "Bevel box", "Monkey", "Monkey subdivided", "Dense bevel box", "Dense cylinder"):
        def one():
            clear()
            o = add_mesh(kind)
            select_sharp([o], ANGLE.get(kind, 30))
            return make_trim() + (len(o.data.polygons), o.data.total_edge_sel)
        _op, total, faces, edges = best(one)
        print(f"  {kind:18s} {faces:6d} faces {edges:5d} edges  {total * 1000:8.1f} ms")


def big_scene():
    print("\nMake Edge Trim on one cube, Edit Mode, other objects in the scene (operator / with the redraw's update)")
    cases = ((0, False), (1000, False), (1000, True)) if QUICK else \
        ((0, False), (1000, False), (5000, False), (1000, True), (3000, True))
    for n, heavy in cases:
        def one():
            clear()
            bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8)
            proto = bpy.context.object
            for i in range(n):
                o = proto.copy()
                o.data = proto.data.copy()
                o.location = (3 * (i % 50), 3 * (i // 50) + 5, 0)
                bpy.context.scene.collection.objects.link(o)
                if heavy:
                    m = o.modifiers.new("b", 'BEVEL')
                    m.width, m.segments = 0.05, 2
                    o.modifiers.new("s", 'SUBSURF').levels = 1
            bpy.data.objects.remove(proto)
            cube = add_mesh("Bevel box")
            for o in bpy.context.selected_objects:
                o.select_set(o == cube)
            select_sharp([cube], 30)
            bpy.context.evaluated_depsgraph_get()  # the scene evaluated once, as on screen
            return make_trim()
        op, total = best(one)
        label = f"{n} other objects" + (" with Bevel + Subdivision" if heavy else "")
        print(f"  {label:42s} {op * 1000:8.1f} ms / {total * 1000:8.1f} ms")


def many_objects():
    print("\nMake Edge Trim, many objects in Edit Mode at once")
    for n in ((10, 100) if QUICK else (10, 100, 300)):
        def one():
            clear()
            base = add_mesh("Bevel box")
            objs = [base]
            for i in range(1, n):
                o = base.copy()
                o.data = base.data.copy()
                o.location = (3 * (i % 40), 3 * (i // 40), 0)
                bpy.context.scene.collection.objects.link(o)
                objs.append(o)
            select_sharp(objs, 30)
            return make_trim()
        _op, total = best(one, 2)
        print(f"  {n:4d} objects  {total:7.2f} s  ({total / n * 1000:.1f} ms per object)")


def live():
    print("\nEdge Trim modifier, its evaluation")
    for kind, angle in (("Monkey subdivided", 20), ("Dense bevel box", 10), ("Dense cylinder", 30)):
        clear()
        o = add_mesh(kind)
        o.select_set(True)
        bpy.context.view_layer.objects.active = o
        bpy.ops.keyops.edge_trim_live(angle=math.radians(angle), offset=0.002)
        trim = bpy.context.active_object
        ts = []
        for _ in range(5):
            trim.update_tag()
            t = time.perf_counter()
            bpy.context.evaluated_depsgraph_get()
            ts.append(time.perf_counter() - t)
        print(f"  {kind:18s} {len(o.data.polygons):6d} faces  {sorted(ts)[2] * 1000:8.1f} ms")


print(f"Edge trim benchmark, Blender {bpy.app.version_string}" + (" (quick)" if QUICK else ""))
clear()  # (a first run loads the node group from the add-on's file: not timed)
select_sharp([add_mesh("Cube")], 30)
make_trim()
mesh_size()
big_scene()
many_objects()
live()
