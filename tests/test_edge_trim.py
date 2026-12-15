"""Make Edge Trim (and the Edge Trim modifier) on the saved cases in tests/data/trim_cases.blend.

    blender -b --factory-startup --python tests/test_edge_trim.py   (with the add-on installed as an extension)

Regenerate the cases with tests/data/make_trim_cases.py. Exits non-zero on failure.
"""
import math
import os
import sys
import traceback

import addon_utils
import bpy
from mathutils.bvhtree import BVHTree
from mathutils import Vector

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
CASES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "trim_cases.blend")
LIVE_ALL = True  # the Edge Trim modifier lays its flanges on the faces at any angle: every case
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def world_bvh(obj, depsgraph=None):
    me = obj.evaluated_get(depsgraph).to_mesh() if depsgraph else obj.data
    mw = obj.matrix_world
    tree = BVHTree.FromPolygons([mw @ v.co for v in me.vertices], [tuple(p.vertices) for p in me.polygons]) \
        if len(me.polygons) else None
    if depsgraph:
        obj.evaluated_get(depsgraph).to_mesh_clear()
    return tree


def select_case_edges(obj):
    me = obj.data
    flags = [False] * len(me.edges)
    me.attributes["trim_edges"].data.foreach_get("value", flags)
    for p in me.polygons:
        p.select = False
    for v in me.vertices:
        v.select = False
    for e, f in zip(me.edges, flags):
        e.select = f
        if f:
            for i in e.vertices:
                me.vertices[i].select = True


def stats(trim, src_tree, depsgraph=None):
    me = trim.evaluated_get(depsgraph).to_mesh() if depsgraph else trim.data
    mw = trim.matrix_world
    verts = [mw @ v.co for v in me.vertices]
    dists = [src_tree.find_nearest(v)[3] for v in verts] if src_tree else []
    areas, facing = [], []
    for p in me.polygons:
        pts = [verts[i] for i in p.vertices]
        n = (pts[1] - pts[0]).cross(pts[2] - pts[0])
        for i in range(3, len(pts)):
            n += (pts[i - 1] - pts[0]).cross(pts[i] - pts[0])
        areas.append(n.length / 2)
        if src_tree:
            c = sum(pts, pts[0] * 0) / len(pts)
            hit = src_tree.find_nearest(c)
            if hit[0] is not None and hit[3] < 1e-3 and n.length > 1e-12:
                facing.append(n.normalized().dot(hit[1]))
    zs = [v.z for v in verts]
    out = dict(n_faces=len(me.polygons), max_off=max(dists) if dists else 0.0,
               on_frac=(sum(d < 1e-4 for d in dists) / len(dists)) if dists else 0.0,
               min_area=min(areas) if areas else 0.0, facing=min(facing) if facing else None,
               z_span=(max(zs) - min(zs)) if zs else 0.0, sharp=[e for e in me.edges if e.use_edge_sharp])
    if depsgraph:
        trim.evaluated_get(depsgraph).to_mesh_clear()
    return out


def run_case(src):
    name = src.name
    tol = src.get("on_surface", 1e-4)
    for o in bpy.context.selected_objects:
        o.select_set(False)
    src.select_set(True)
    bpy.context.view_layer.objects.active = src
    select_case_edges(src)
    tree = world_bvh(src)
    before = set(bpy.data.objects)
    bpy.ops.object.mode_set(mode='EDIT')
    res = bpy.ops.keyops.edge_trim(by_angle=False, offset=0.0)
    bpy.ops.object.mode_set(mode='OBJECT')
    trims = [o for o in set(bpy.data.objects) - before if o.type == 'MESH']
    check(f"{name}: Make Edge Trim makes a trim object", res == {'FINISHED'} and len(trims) == 1, str(res))
    if len(trims) != 1:
        return
    st = stats(trims[0], tree)
    if tol >= 0:
        check(f"{name}: every trim point on the surface (within {tol})", st["max_off"] <= tol, f"{st['max_off']:.5f}")
    elif tree is not None:
        check(f"{name}: one flange on the face, one standing up", st["on_frac"] >= 0.6, f"{st['on_frac']:.2f}")
    check(f"{name}: no collapsed faces", st["min_area"] > 1e-7, f"{st['min_area']:.2e}")
    if st["facing"] is not None:
        check(f"{name}: trim faces face the same way as the faces under them", st["facing"] > 0.99, f"{st['facing']:.4f}")
    check(f"{name}: smooth, no sharp edges", not st["sharp"])
    if name == "Scaled Box":
        # the box is squashed to half height at object level: the side flange must still be 5 cm in the scene
        check("Scaled Box: widths are metres in the scene (object scale compensated)", abs(st["z_span"] - 0.05) < 1e-3,
              f"{st['z_span']:.4f}")
    bpy.data.objects.remove(trims[0])

    if LIVE_ALL:
        for o in bpy.context.selected_objects:
            o.select_set(False)
        src.select_set(True)
        bpy.context.view_layer.objects.active = src
        select_case_edges(src)
        before = set(bpy.data.objects)
        bpy.ops.object.mode_set(mode='EDIT')
        res = bpy.ops.keyops.edge_trim_live(width=0.05, offset=0.0, by_angle=False)
        bpy.ops.object.mode_set(mode='OBJECT')
        live = [o for o in set(bpy.data.objects) - before]
        dg = bpy.context.evaluated_depsgraph_get()
        if res != {'FINISHED'} or len(live) != 1:
            check(f"{name}: Edge Trim modifier made", False, str(res))
            return
        st = stats(live[0], tree, dg)
        if tol >= 0:
            check(f"{name}: Edge Trim modifier lies on the surface (within {max(tol, 1e-4)})",
                  st["n_faces"] > 0 and st["max_off"] <= max(tol, 1e-4), f"faces {st['n_faces']} off {st['max_off']:.5f}")
        elif tree is not None:
            # the corner and flange A's end lie on the face, flange B's end stands up
            check(f"{name}: Edge Trim modifier: one flange on the face, one standing up", st["n_faces"] > 0
                  and st["on_frac"] >= 0.6, f"faces {st['n_faces']} on {st['on_frac']:.2f}")
        else:
            check(f"{name}: Edge Trim modifier made faces", st["n_faces"] > 0, f"faces {st['n_faces']}")
        check(f"{name}: Edge Trim modifier has no collapsed faces", st["min_area"] > 1e-7, f"{st['min_area']:.2e}")
        if st["facing"] is not None:
            check(f"{name}: Edge Trim modifier faces face the same way as the faces under them", st["facing"] > 0.99,
                  f"{st['facing']:.4f}")
        me = live[0].evaluated_get(dg).to_mesh()
        mats = [m.name for m in me.materials if m]
        live[0].evaluated_get(dg).to_mesh_clear()
        if src.active_material is not None:
            check(f"{name}: Edge Trim modifier gets the source's material", src.active_material.name in mats, str(mats))
        if name == "Scaled Box":
            check("Scaled Box: Edge Trim modifier widths are metres in the scene", abs(st["z_span"] - 0.05) < 1e-3, f"{st['z_span']:.4f}")
        if name == "Cube Top Loop":
            # under a scaled (and mirrored) parent: still where the source is, the same width in metres, facing out
            holder = bpy.data.objects.new("Scaled Holder", None)
            bpy.context.scene.collection.objects.link(holder)
            holder.scale = (3.0, -2.0, 0.5)
            holder.location = (1.0, 2.0, 3.0)
            live[0].parent = holder
            bpy.context.view_layer.update()
            dg = bpy.context.evaluated_depsgraph_get()
            st1 = stats(live[0], tree, dg)
            check("Cube Top Loop: under a scaled, mirrored parent the trim stays in place, Width still metres",
                  abs(st1["z_span"] - st["z_span"]) < 1e-4 and st1["max_off"] < st["max_off"] + 1e-4,
                  f"z span {st1['z_span']:.4f} (was {st['z_span']:.4f}), off {st1['max_off']:.4f}")
            if st1["facing"] is not None:
                check("Cube Top Loop: ... and still faces out", st1["facing"] > 0.99, f"{st1['facing']:.4f}")
            live[0].parent = None
            bpy.data.objects.remove(holder)
        bpy.data.objects.remove(live[0])


def run():
    addon_utils.enable(MOD, default_set=True)
    with bpy.data.libraries.load(CASES, link=False) as (data_from, data_to):
        data_to.objects = list(data_from.objects)
    for o in list(bpy.data.objects):
        if o not in data_to.objects:
            bpy.data.objects.remove(o)
    for o in data_to.objects:
        bpy.context.collection.objects.link(o)
    bpy.context.view_layer.update()  # world matrices of the loaded objects
    check("cases loaded", len(data_to.objects) >= 13, str(len(data_to.objects)))
    for o in sorted(data_to.objects, key=lambda o: o.name):
        try:
            run_case(o)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            check(f"{o.name}: ran without errors", False, repr(e))
            if bpy.context.mode != 'OBJECT':
                bpy.ops.object.mode_set(mode='OBJECT')
    try:
        edit_mode_stays()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check("Edit Mode: ran without errors", False, repr(e))
    try:
        plain_cube()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check("Plain cube: ran without errors", False, repr(e))
    try:
        edge_weights()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check("Edge weights: ran without errors", False, repr(e))
    try:
        tight_spots()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check("Fit Tight Spots: ran without errors", False, repr(e))
    try:
        new_version_alongside()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check("New version alongside: ran without errors", False, repr(e))
    try:
        texture_aspect()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check("Texture Aspect: ran without errors", False, repr(e))
    try:
        connect_close()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check("Connect Distance: ran without errors", False, repr(e))
    try:
        never_sticks_out()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check("Never sticks out: ran without errors", False, repr(e))
    try:
        fast_mode()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check("Exact off: ran without errors", False, repr(e))


def new_version_alongside():
    """A newer add-on never changes the Edge Trim modifiers already in a file: a trim on an older version keeps its
    group, and a new trim gets the current version next to it (its version in the modifier's name)."""
    et = sys.modules[MOD + ".operators.edge_trim"]
    for o in list(bpy.data.objects):
        o.select_set(False)
    bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 180, 0))
    cube = bpy.context.object
    bpy.ops.keyops.edge_trim_live(width=0.05, offset=0.002)
    old_trim = bpy.context.active_object
    old_group = et.live_mod(old_trim).node_group
    old_group["keyops_version"] = "1.4"  # (as if made by an older add-on)
    for o in list(bpy.data.objects):
        o.select_set(o == cube)
    bpy.context.view_layer.objects.active = cube
    bpy.ops.keyops.edge_trim_live(width=0.05, offset=0.002)
    new_trim = bpy.context.active_object
    new_mod = et.live_mod(new_trim)
    check("New version alongside: the older trim keeps its own group (not updated)",
          et.live_mod(old_trim).node_group == old_group and old_group.get("keyops_version") == "1.4")
    check("New version alongside: the new trim gets the current version, named with it",
          new_mod.node_group != old_group and not et.is_outdated(new_mod.node_group)
          and new_mod.name == et.live_mod_name(), f"{new_mod.name} {new_mod.node_group.name}")
    for o in (new_trim, old_trim, cube):
        bpy.data.objects.remove(o)


def texture_aspect():
    """Keep Aspect on a trim sheet that isn't square (4:1): the trim takes the texture's aspect from its material, and
    its texels are square in pixels (as many pixels per metre along the trim as across it)."""
    for o in list(bpy.data.objects):
        o.select_set(False)
    bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 160, 0))
    cube = bpy.context.object
    img = bpy.data.images.new("Sheet 4x1", 400, 100)
    mat = bpy.data.materials.new("Wide Sheet")
    mat.use_nodes = True
    tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
    tex.image = img
    mat.node_tree.links.new(tex.outputs["Color"], mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
    cube.data.materials.append(mat)
    bpy.context.view_layer.objects.active = cube
    cube.select_set(True)
    for rotated in (False, True):
        for o in list(bpy.data.objects):
            o.select_set(o == cube)
        bpy.context.view_layer.objects.active = cube
        _aspect_case(cube, rotated)
    bpy.data.objects.remove(cube)


def _aspect_case(cube, rotated):
    bpy.ops.keyops.edge_trim_live(width=0.05, offset=0.002, strips=4, strip=1, uv_rotation=rotated)
    trim = bpy.context.active_object
    mod = sys.modules[MOD + ".operators.edge_trim"].live_mod(trim)
    aspect = sys.modules[MOD + ".operators.edge_trim"].get_live_input(mod, "Texture Aspect")
    check("Texture Aspect: taken from the material's texture (400 x 100: 4)" + (", turned 90°" if rotated else ""),
          aspect is not None and abs(aspect - 4.0) < 1e-4,
          str(aspect))
    ev = trim.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    uv = ev.uv_layers.get("UVMap")
    worst = 0.0
    for p in ev.polygons:
        if p.area < 1e-6:
            continue
        loops = list(p.loop_indices)
        co = [trim.matrix_world @ ev.vertices[ev.loops[li].vertex_index].co for li in loops]
        uvs = [uv.data[li].uv for li in loops]
        # each face edge: its length in pixels on the sheet against its length in metres, all edges alike
        rates = [((uvs[(k + 1) % len(loops)].x - uvs[k].x) * 400) ** 2 + ((uvs[(k + 1) % len(loops)].y - uvs[k].y) * 100) ** 2
                 for k in range(len(loops))]
        lens = [(co[(k + 1) % len(loops)] - co[k]).length for k in range(len(loops))]
        px = [math.sqrt(r) / l for r, l in zip(rates, lens) if l > 1e-4]
        if px:
            worst = max(worst, max(px) / min(px))
    check("Texture Aspect: square texels on the 4:1 sheet (pixels per metre the same along and across)"
          + (", turned 90°" if rotated else ""), worst < 1.1, f"worst {worst:.3f}")
    bpy.data.objects.remove(trim)


def connect_close():
    """Connect Distance (Advanced, 0: off): a cube's trims meet at its corners (each edge its own trim there). With
    it on, their points that close together are joined into one: fewer points, none left closer than the distance,
    and every face keeps its UVs exactly."""
    for o in list(bpy.data.objects):
        o.select_set(False)
    bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 140, 0))
    cube = bpy.context.object
    found = {}
    for dist in (0.0, 0.01):
        for o in list(bpy.data.objects):
            o.select_set(o == cube)
        bpy.context.view_layer.objects.active = cube
        bpy.ops.keyops.edge_trim_live(width=0.05, offset=0.002, connect=dist)
        trim = bpy.context.active_object
        ev = trim.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
        uv = ev.uv_layers.get("UVMap")
        verts = [trim.matrix_world @ v.co for v in ev.vertices]
        closest = min(((a - b).length for i, a in enumerate(verts) for b in verts[i + 1:]), default=1.0)
        # each face's UVs (a face's own, wherever its points were joined)
        faces = sorted(tuple(sorted(tuple(round(c, 4) for c in uv.data[li].uv) for li in p.loop_indices))
                       for p in ev.polygons if p.area > 1e-9)
        found[dist] = (len(verts), closest, faces, verts)
        bpy.data.objects.remove(trim)
    (n0, close0, faces0, v0), (n1, close1, faces1, v1) = found[0.0], found[0.01]
    moved = max((min((p - q).length for q in v0) for p in v1), default=0.0)
    check("Connect Distance: joined points stay where the points they join were (within the distance, nothing thrown off)",
          moved <= 0.01 + 1e-6, f"{moved:.5f}")
    check("Connect Distance: off, the trims' corner points lie on top of each other (not joined)", close0 < 0.01,
          f"closest {close0:.4f}")
    check("Connect Distance: on, they're joined: fewer points, none closer than the distance",
          n1 < n0 and close1 >= 0.01 - 1e-6, f"{n0} -> {n1} points, closest {close1:.4f}")
    check("Connect Distance: every face keeps its UVs", faces0 == faces1,
          f"{len(faces0)} faces -> {len(faces1)}, {len(set(faces0) ^ set(faces1))} differ")
    bpy.data.objects.remove(cube)


def never_sticks_out():
    """Wide trims never stick out past the surface: on shapes whose faces get narrower along the edge (a trapezoid
    prism, a pyramid, a triangle prism), at Widths far wider than the faces, with Mitre Corners on and off (square ends
    hanging off a corner of less than 90 degrees are cut along it), every flange end stays on the surface (within a
    little more than Offset; a corner on a very sharp edge sits a few Offsets out, by design)."""
    from mathutils.bvhtree import BVHTree
    shapes = {
        "trapezoid prism": ([(-1, -0.5, 0), (1, -0.5, 0), (0.3, 0.5, 0), (-0.3, 0.5, 0), (-1, -0.5, 0.4), (1, -0.5, 0.4),
                             (0.3, 0.5, 0.4), (-0.3, 0.5, 0.4)],
                            [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]),
        "pyramid": ([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0), (0, 0, 0.5)],
                    [(0, 3, 2, 1), (0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)]),
        "triangle prism": ([(0, 1, 0), (-0.9, -0.5, 0), (0.9, -0.5, 0), (0, 1, 0.3), (-0.9, -0.5, 0.3), (0.9, -0.5, 0.3)],
                           [(0, 2, 1), (3, 4, 5), (0, 1, 4, 3), (1, 2, 5, 4), (2, 0, 3, 5)]),
    }
    for k, (name, (verts, faces)) in enumerate(shapes.items()):
        me = bpy.data.meshes.new(name)
        me.from_pydata(verts, [], faces)
        obj = bpy.data.objects.new(name, me)
        obj.location = (10 * k, 120, 0)
        bpy.context.collection.objects.link(obj)
        bpy.context.view_layer.update()
        tree = BVHTree.FromPolygons([obj.matrix_world @ Vector(v) for v in verts], faces)
        worst = (0.0, "")
        for width in (0.2, 0.5, 1.0):
            for mitre in (True, False):
                for o in list(bpy.context.selected_objects):
                    o.select_set(False)
                obj.select_set(True)
                bpy.context.view_layer.objects.active = obj
                bpy.ops.keyops.edge_trim_live(angle=math.radians(40), width=width, offset=0.002, mitre=mitre)
                trim = bpy.context.active_object
                ev = trim.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
                for v in ev.vertices:
                    if v.index % 3 != 1:  # (flange ends; every profile is end, corner, end)
                        d = tree.find_nearest(trim.matrix_world @ v.co)[3]
                        if d > worst[0]:
                            worst = (d, f"Width {width}, mitre {mitre}")
                bpy.data.objects.remove(trim)
        check(f"Never sticks out: a {name}, trims up to 1 m wide, every flange end stays on the surface",
              worst[0] < 0.005, f"{worst[0]:.4f} off it ({worst[1]})")
        bpy.data.objects.remove(obj)


def fast_mode():
    """Exact off (the default) skips the surface passes: on a Monkey it makes the same faces as the exact trim, all
    finite and not collapsed, near the surface, and evaluates faster."""
    import statistics
    import time
    et = sys.modules[MOD + ".operators.edge_trim"]
    tp = sys.modules[MOD + ".operators.toolkit_panel"]
    for o in list(bpy.data.objects):
        o.select_set(False)
    bpy.ops.mesh.primitive_monkey_add(location=(0, 200, 0))
    monkey = bpy.context.object
    out = {}
    for fast in (True, False):
        for o in list(bpy.context.selected_objects):
            o.select_set(False)
        monkey.select_set(True)
        bpy.context.view_layer.objects.active = monkey
        res = bpy.ops.keyops.edge_trim_live(width=0.05, offset=0.002, exact=not fast)
        trim = bpy.context.active_object
        mod = et.live_mod(trim)
        check(f"Exact {'off' if fast else 'on'}: the modifier's Exact input follows the setting",
              res == {'FINISHED'} and mod is not None and et.get_live_input(mod, "Exact") == (not fast))
        dg = bpy.context.evaluated_depsgraph_get()
        times = []
        for i in range(5):
            tp.set_gn_input(mod, "Width", 0.05 + 0.001 * (i % 2))
            t0 = time.perf_counter()
            dg.update()
            times.append(time.perf_counter() - t0)
        ev = trim.evaluated_get(dg).data
        coords = [trim.matrix_world @ v.co for v in ev.vertices]
        tree = world_bvh(monkey, dg)
        far = max((tree.find_nearest(c)[3] for c in coords), default=1.0)
        out[fast] = (len(ev.polygons), statistics.median(times), far,
                     all(math.isfinite(x) for c in coords for x in c), min((p.area for p in ev.polygons), default=0.0))
        bpy.data.objects.remove(trim)
    bpy.data.objects.remove(monkey)
    on, off = out[True], out[False]
    check("Exact off: the same faces as the exact trim", on[0] == off[0] and on[0] > 0, f"{on[0]} / {off[0]}")
    check("Exact off: every point finite, no collapsed faces", on[3] and on[4] > 1e-9, f"min area {on[4]:.2e}")
    check("Exact off: every point near the surface (within twice Width)", on[2] < 0.1, f"{on[2]:.4f}")
    check("Exact off: evaluates faster than the exact trim", on[1] < off[1],
          f"{1000 * on[1]:.1f} ms against {1000 * off[1]:.1f} ms")


def tight_spots():
    """Fit Tight Spots (Angle mode, on by default): a box only 6 cm tall, trimmed 5 cm wide. Its sides are too narrow
    for the top's and the bottom's flanges both: with the option each takes half the side (they meet halfway); the
    top's flanges keep their whole width. Off: the side flanges are whole and overlap."""
    for o in list(bpy.data.objects):
        o.select_set(False)
    bpy.ops.mesh.primitive_cube_add(size=2, location=(0, -90, 0), scale=(1, 1, 0.03))
    box = bpy.context.object
    bpy.ops.object.transform_apply(scale=True)
    for fit in (True, False):
        for o in list(bpy.data.objects):
            o.select_set(o == box)
        bpy.context.view_layer.objects.active = box
        bpy.ops.keyops.edge_trim_live(width=0.05, offset=0.002, fit=fit)
        trim = bpy.context.active_object
        dg = bpy.context.evaluated_depsgraph_get()
        ev = trim.evaluated_get(dg).to_mesh()
        verts = [trim.matrix_world @ v.co for v in ev.vertices]
        trim.evaluated_get(dg).to_mesh_clear()
        side, top = [], []
        for k in range(0, len(verts) - 2, 3):  # (each trim point: flange A's edge, the corner, flange B's edge)
            for outer in (verts[k], verts[k + 2]):
                d = outer - verts[k + 1]
                if d.length < 1e-9:
                    continue
                if abs(d.z) > 0.95 * d.length:
                    side.append(d.length)  # straight down or up a side
                elif abs(d.z) < 0.05 * d.length and max(abs(d.x), abs(d.y)) > 0.95 * d.length:
                    top.append(d.length)  # straight across the top or bottom (not a mitred corner)
        label = "on" if fit else "off"
        if fit:
            check("Fit Tight Spots on: the side flanges take half the 6 cm side at most (the trims meet halfway)",
                  side and max(side) <= 0.03 + 0.002, f"longest {max(side):.4f}" if side else "none")
            check("Fit Tight Spots on: the flanges across the big top keep their whole Width (the other side of the "
                  "edge doesn't narrow them)", top and min(top) >= 0.05 - 1e-4, f"shortest {min(top):.4f}" if top else "none")
        else:
            check("Fit Tight Spots off: the side flanges keep more of their Width (overlapping)",
                  side and max(side) > 0.04, f"longest {max(side):.4f}" if side else "none")
        bpy.data.objects.remove(trim)
    bpy.data.objects.remove(box)


def edge_weights():
    """The edge attribute as a weight (0 to 1, like a bevel weight): only edges above 0 get the trim, and the weight
    scales Width there. A true/false attribute is all or nothing; bevel_weight_edge works the same way."""
    import sys as _sys
    tp = _sys.modules[MOD + ".operators.toolkit_panel"]
    et = _sys.modules[MOD + ".operators.edge_trim"]
    for o in list(bpy.data.objects):
        o.select_set(False)
    bpy.ops.mesh.primitive_cube_add(size=2, location=(0, -60, 0))
    cube = bpy.context.object
    me = cube.data
    top = [all(me.vertices[i].co.z > 0.5 for i in e.vertices) for e in me.edges]
    for name, kind, values, want in (("trim_w", 'FLOAT', [0.5 if t else 0.0 for t in top], 0.025),
                                     ("trim_b", 'BOOLEAN', top, 0.05),
                                     ("bevel_weight_edge", 'FLOAT', [0.5 if t else 0.0 for t in top], 0.025)):
        a = me.attributes.get(name) or me.attributes.new(name, kind, 'EDGE')
        a.data.foreach_set("value", values)
        for o in list(bpy.data.objects):
            o.select_set(o == cube)
        bpy.context.view_layer.objects.active = cube
        bpy.ops.keyops.edge_trim_live(width=0.05, offset=0.002)
        trim = bpy.context.active_object
        mod = et.live_mod(trim)
        et.set_live_mode(mod, False)
        tp.set_gn_input(mod, "Edge Attribute", name)
        trim.update_tag()
        dg = bpy.context.evaluated_depsgraph_get()
        ev = trim.evaluated_get(dg).to_mesh()
        mw = trim.matrix_world
        verts = [mw @ v.co for v in ev.vertices]
        faces = len(ev.polygons)
        trim.evaluated_get(dg).to_mesh_clear()
        widths = []
        for k in range(0, len(verts) - 2, 3):  # (each trim point: flange A's edge, the corner, flange B's edge)
            widths += [(verts[k] - verts[k + 1]).length, (verts[k + 2] - verts[k + 1]).length]
        label = {"trim_w": "a 0.5 weight", "trim_b": "a true/false attribute", "bevel_weight_edge": "bevel weight 0.5"}[name]
        check(f"Edge weights ({label}): only the marked edges (the 4 top ones) get a trim", faces == 8, f"{faces} faces")
        # (judged by the narrowest flange: all four trim points sit at the loop's 90 degree turns, where a mitre reaches
        # sqrt(2) further; each flange's edge is lifted a little, up to the Offset)
        check(f"Edge weights ({label}): the flanges are Width x the weight ({want} m)",
              widths and want - 1e-4 <= min(widths) <= want + 2 * 0.002, f"narrowest {min(widths):.4f}" if widths else "none")
        bpy.data.objects.remove(trim)
    bpy.data.objects.remove(cube)


def plain_cube():
    """The basic case, exactly: a default cube (also turned and stretched), Edge Trim modifier and Make Edge Trim.
    Square ends (Mitre Corners off, the default): every flange a straight rectangle Width wide, as long as its edge,
    right angles all round. Mitre Corners on: each flange's ends cut at 45 degrees (the trims at a corner meet
    without overlapping). A flange narrowing towards one end is the bug this guards against."""
    for o in list(bpy.data.objects):
        o.select_set(False)
    for rot, scale in (((0, 0, 0), (1, 1, 1)), ((0.3, 0.2, 0.1), (1.5, 1.0, 0.5))):
        bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 60, 0), rotation=rot)
        cube = bpy.context.object
        cube.scale = scale
        bpy.context.view_layer.update()
        mw_src = cube.matrix_world.copy()
        edge_lengths = sorted({round((mw_src @ cube.data.vertices[e.vertices[0]].co - mw_src @ cube.data.vertices[e.vertices[1]].co).length, 4)
                               for e in cube.data.edges})
        shape = "cube" if scale == (1, 1, 1) else "turned, stretched cube"
        for tool in ("live", "make"):
            for mitre in (False, True):
                for o in list(bpy.data.objects):
                    o.select_set(o == cube)
                bpy.context.view_layer.objects.active = cube
                before = set(bpy.data.objects)
                if tool == "live":
                    res = bpy.ops.keyops.edge_trim_live(width=0.05, offset=0.002, mitre=mitre)
                else:
                    res = bpy.ops.keyops.edge_trim(width=0.05, offset=0.002, mitre=mitre)
                new = [o for o in bpy.data.objects if o not in before]
                trim = new[0] if new else None
                label = f"Plain {shape}, {'Edge Trim modifier' if tool == 'live' else 'Make Edge Trim'}, " + \
                    ("Mitre Corners" if mitre else "square ends")
                if trim is None:
                    check(f"{label}: makes a trim", False, str(res))
                    continue
                dg = bpy.context.evaluated_depsgraph_get()
                me = trim.evaluated_get(dg).to_mesh()
                mw = trim.matrix_world
                faces = [[mw @ me.vertices[i].co for i in p.vertices] for p in me.polygons]
                trim.evaluated_get(dg).to_mesh_clear()
                check(f"{label}: 12 trims, 2 flanges each, all quads",
                      res == {'FINISHED'} and len(faces) == 24 and all(len(f) == 4 for f in faces), f"{res} {len(faces)} faces")
                bad = []
                for f in faces:
                    sides = [(f[(k + 1) % 4] - f[k]) for k in range(4)]
                    lengths = sorted(v.length for v in sides)
                    corners = [abs(sides[k].normalized().dot(sides[(k + 1) % 4].normalized())) for k in range(4)]
                    if not mitre:
                        # a rectangle: right angles; one of the cube's edge lengths long (plus the lift at its ends),
                        # Width wide (plus the lift)
                        ok = max(corners) < 1e-3 and abs(lengths[3] - lengths[2]) < 1e-4 \
                            and any(L - 1e-4 < lengths[3] < L + 0.01 for L in edge_lengths) \
                            and abs(lengths[0] - lengths[1]) < 1e-4 and 0.05 - 1e-4 < lengths[0] < 0.05 + 0.01
                    else:
                        # a trapezoid: the long sides parallel, the ends at 45 degrees, both ends as wide
                        long_sides = sorted(range(4), key=lambda k: -sides[k].length)[:2]
                        ok = abs(abs(sides[long_sides[0]].normalized().dot(sides[long_sides[1]].normalized())) - 1) < 1e-4 \
                            and all(abs(c - math.sqrt(0.5)) < 0.02 or c < 1e-3 for c in corners) \
                            and abs(lengths[0] - lengths[1]) < 1e-3 and lengths[3] - lengths[2] > 0.05
                    if not ok:
                        bad.append([tuple(round(c, 3) for c in v) for v in f])
                check(f"{label}: " + ("every flange a straight rectangle, Width wide, its edge's length" if not mitre
                                      else "every flange's ends cut at 45 degrees, as wide at both ends"),
                      not bad, f"{len(bad)} not: {bad[:2]}")
                bpy.data.objects.remove(trim)
        bpy.data.objects.remove(cube)


def edit_mode_stays():
    """Both trims from Edit Mode work without leaving it (which takes long in a big scene): nothing left behind,
    the selection kept, the new trim object not selected (else it would join Edit Mode)."""
    for o in list(bpy.data.objects):
        o.select_set(False)
    bpy.ops.mesh.primitive_cube_add(location=(50, 0, 0))
    cube = bpy.context.object
    scenes = len(bpy.data.scenes)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_mode(type='EDGE')
    bpy.ops.mesh.select_all(action='SELECT')
    before = set(bpy.data.objects)
    leaves = []
    handler = lambda *_a: leaves.append(bpy.context.mode)  # noqa: E731
    bpy.app.handlers.depsgraph_update_post.append(handler)
    try:
        res = bpy.ops.keyops.edge_trim(by_angle=False)
    finally:
        bpy.app.handlers.depsgraph_update_post.remove(handler)
    new = [o for o in bpy.data.objects if o not in before]
    check("Edit Mode: Make Edge Trim makes one trim object", res == {'FINISHED'} and len(new) == 1, f"{res} {len(new)}")
    check("Edit Mode: ... and stays in Edit Mode throughout", bpy.context.mode == 'EDIT_MESH' and
          all(m == 'EDIT_MESH' for m in leaves), f"{bpy.context.mode} {sorted(set(leaves))}")
    check("Edit Mode: ... leaves no helper scene or edge attribute", len(bpy.data.scenes) == scenes and
          not any(k.startswith("keyops_trim_") for k in cube.data.attributes.keys()),
          f"{len(bpy.data.scenes)} scenes, {list(cube.data.attributes.keys())}")
    check("Edit Mode: ... keeps the selection, the trim object isn't selected (so it doesn't join Edit Mode)",
          cube.data.total_edge_sel == 12 and new and not new[0].select_get() and
          new[0] not in bpy.context.objects_in_mode, f"{cube.data.total_edge_sel} selected edges")
    res = bpy.ops.keyops.edge_trim_live(by_angle=False)
    check("Edit Mode: Edge Trim modifier stays in Edit Mode, its edges kept in the mesh",
          res == {'FINISHED'} and bpy.context.mode == 'EDIT_MESH', f"{res} {bpy.context.mode}")
    bpy.ops.object.mode_set(mode='OBJECT')
    check("Edit Mode: ... the marked edges are saved when leaving Edit Mode",
          any(k.startswith("keyops_trim_") for k in cube.data.attributes.keys()), str(list(cube.data.attributes.keys())))
    name = cube.name
    for o in [o for o in bpy.data.objects if o.name == name or o.name.startswith(name + "_Trim")]:
        bpy.data.objects.remove(o)


try:
    run()
except Exception:
    traceback.print_exc()
    results.append(("no exception", False, ""))

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
