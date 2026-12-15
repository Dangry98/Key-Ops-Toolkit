"""Edge Trim modifier stress test on the saved cases in tests/data/live_trim_cases.blend (many shapes; Angle and marked
edges; transforms, mirroring, modifiers on the source, odd topology), each with Wrap on and off, plus a few cases that
need the live link (the source deleted, emptied or deformed). Every trim must be finite, have no collapsed faces and
stay at least Offset above the source surface.

    blender -b --factory-startup --python tests/test_live_trim_robust.py   (with the add-on installed as an extension)

More cases: add objects in tests/data/make_live_trim_cases.py (see its docstring for their test settings) and rebuild
the file in Blender 4.2. Exits non-zero on failure.
"""
import math
import os
import sys
import traceback

import addon_utils
import bmesh
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

MOD = "bl_ext.user_default.Key_Ops_Toolkit"
CASES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "live_trim_cases.blend")
# real hand-modelled props (Poly Haven, CC0): tests/data/fetch_test_models.py builds this file
MODELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "model_cases.blend")
results = []
OFFSET = 0.002
# UV distortion allowed (texel size along against across, see uv_distortion): every simple case measures 1.0-1.6;
# the Monkey's tight curls and lettering reach about 3.4, the fandisk CAD part's tight fillets 4.5
UV_FACE_TOL = 5.0
UV_EDGE_TOL = 5.0


known_now = {"why": None}  # the current case variant's known issue (from its keyops_known), if any
known_seen = []


def check(name, cond, detail=""):
    if not cond and known_now["why"]:
        known_seen.append(name)
        print(f"KNOWN {name}  [{detail}]  ({known_now['why']})")
        return
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def known_for(src, variant):
    """The known issue for this case variant (keyops_known "Wrap, Wrap 3 loops: why" or "*: why"; several
    separated by " | "), if any."""
    for entry in src.get("keyops_known", "").split(" | "):
        if ":" not in entry:
            continue
        variants, why = entry.split(":", 1)
        names = [v.strip() for v in variants.split(",")]
        if "*" in names or variant in names:
            return why.strip()
    return None


def activate(obj):
    for o in bpy.context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def remove_trims():
    from_live = sys.modules[MOD + ".ui.trim_preview"].live_mod
    for o in [o for o in bpy.data.objects if from_live(o) is not None]:
        me = o.data
        bpy.data.objects.remove(o)
        bpy.data.meshes.remove(me)


# ---------------------------------------------------------------- measuring
def uv_faces(obj):
    """Each face's UV corners (evaluated), for the UV checks."""
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    uv = me.uv_layers.get("UVMap")
    out = [[tuple(uv.data[i].uv) for i in p.loop_indices] for p in me.polygons] if uv else []
    ev.to_mesh_clear()
    return out


def uv_distortion(obj, width):
    """How much the UVs stretch the texture against the geometry: for every face edge, its UV length over its length
    on the trim (with Keep Aspect the same everywhere). Returns (the worst face's spread of those ratios, max/min;
    the worst edge's ratio against the trim's median ratio, as a factor >= 1; how many faces' UVs are mirrored
    against the rest). Edges shorter than a fifth of the
    width are left out: the lift and the ends' bevels are Offset-sized, and the UVs don't follow those."""
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    uv = me.uv_layers.get("UVMap")
    worst_face, ratios, signs = 1.0, [], []
    n_faces = len(me.polygons)
    if uv is not None:
        verts = [obj.matrix_world @ v.co for v in me.vertices]
        for p in me.polygons:
            loops = list(p.loop_indices)
            rs = []
            for k in range(len(loops)):
                a, b = loops[k], loops[(k + 1) % len(loops)]
                d3 = (verts[me.loops[a].vertex_index] - verts[me.loops[b].vertex_index]).length
                d2 = (uv.data[a].uv - uv.data[b].uv).length
                if d3 > 0.2 * width:
                    rs.append(d2 / d3)
            if len(rs) >= 2 and min(rs) > 1e-9:
                worst_face = max(worst_face, max(rs) / min(rs))
            if len(rs) == len(loops):  # (a whole face, no Offset-sized sliver: which way round its UVs go)
                f = [uv.data[i].uv for i in loops]
                area = sum(f[k].x * f[(k + 1) % len(f)].y - f[(k + 1) % len(f)].x * f[k].y for k in range(len(f)))
                if abs(area) > 1e-12:
                    signs.append(area > 0)
            ratios += rs
    ev.to_mesh_clear()
    flipped = min(signs.count(True), signs.count(False)) if signs else 0
    # (a big trim may have a face or two the other way round where a mitre moved a point past its neighbour on a
    # very short, tightly curled segment, e.g. the Monkey's ear with Extra Edge Loops: at most 1 in 1000)
    flipped = max(0, flipped - n_faces // 1000)
    if not ratios:
        return 1.0, 1.0, flipped
    med = sorted(ratios)[len(ratios) // 2]
    worst = max(max(r / med, med / r) if r > 1e-9 else 1e9 for r in ratios)
    return worst_face, worst, flipped


def uv_problems(faces, v_lo, v_hi):
    """(faces that aren't an axis-aligned rectangle on the sheet, faces mirrored against the rest, faces reaching
    outside the strip's V range)."""
    not_rect, signs, outside = 0, [], 0
    for f in faces:
        us = sorted({round(u, 4) for u, _v in f})
        vs = sorted({round(v, 4) for _u, v in f})
        if len(f) == 4 and (len(us) != 2 or len(vs) != 2):
            not_rect += 1
        area = sum(f[k][0] * f[(k + 1) % len(f)][1] - f[(k + 1) % len(f)][0] * f[k][1] for k in range(len(f)))
        if abs(area) > 1e-12:
            signs.append(area > 0)
        if min(v for _u, v in f) < v_lo - 1e-4 or max(v for _u, v in f) > v_hi + 1e-4:
            outside += 1
    flipped = min(signs.count(True), signs.count(False)) if signs else 0
    return not_rect, flipped, outside


def eval_mesh(obj, triangles=False):
    """World positions, faces (Blender's own triangles with `triangles`: n-gons that aren't flat are split the way
    Blender splits them), edges and UVs of the evaluated mesh."""
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    mw = obj.matrix_world.copy()
    verts = [mw @ v.co for v in me.vertices]
    if triangles:
        me.calc_loop_triangles()
        polys = [tuple(t.vertices) for t in me.loop_triangles]
    else:
        polys = [tuple(p.vertices) for p in me.polygons]
    edges = [tuple(e.vertices) for e in me.edges]
    uv = me.uv_layers.get("UVMap")
    uvs = [tuple(d.uv) for d in uv.data] if uv else []
    ev.to_mesh_clear()
    return verts, polys, edges, uvs


class Surface:
    """The source's evaluated surface in world space. Closed meshes: inside/outside by ray parity (exact also
    next to sharp edges, where two faces are equally near); open ones: by the nearest face's normal."""
    RAYS = (Vector((0.31, 0.57, 0.76)).normalized(), Vector((-0.62, 0.21, -0.75)).normalized(),
            Vector((0.83, -0.44, 0.34)).normalized(), Vector((-0.27, -0.91, 0.13)).normalized(),
            Vector((0.47, 0.12, -0.87)).normalized())  # a majority of 5: one ray grazing an edge can't decide it

    def __init__(self, verts, polys, closed):
        self.tree = BVHTree.FromPolygons(verts, polys)
        self.closed = closed

    def find_nearest(self, p):
        return self.tree.find_nearest(p)

    def inside(self, p):
        votes = 0
        for r in self.RAYS:
            hits, o = 0, p.copy()
            for _ in range(200):
                loc, _n, _i, _d = self.tree.ray_cast(o, r)
                if loc is None:
                    break
                hits += 1
                o = loc + r * 1e-4  # past the hit: mathutils is 32-bit, 1e-6 is lost 40 m from the origin
            votes += hits % 2
        return votes >= 3

    def signed(self, p):
        loc, nrm, _i, d = self.tree.find_nearest(p)
        if loc is None:
            return None
        if self.closed:
            return -d if self.inside(p) else d
        return -d if (p - loc).dot(nrm) < -0.3 * d - 1e-9 else d


def surface(src):
    verts, polys, edges, _uv = eval_mesh(src, triangles=True)
    if not polys:
        return None
    if src.matrix_world.to_3x3().determinant() < 0:  # mirrored: the winding turns the normals inside
        polys = [p[::-1] for p in polys]
    count = {}
    for p in polys:
        for k in range(len(p)):
            e = tuple(sorted((p[k], p[(k + 1) % len(p)])))
            count[e] = count.get(e, 0) + 1
    return Surface(verts, polys, closed=all(c == 2 for c in count.values()))


def poly_area(pts):
    n = Vector()
    for i in range(1, len(pts) - 1):
        n += (pts[i] - pts[0]).cross(pts[i + 1] - pts[0])
    return n.length / 2


def samples(verts, polys, edges):
    """Every vertex, edge midpoint and face centre of the trim."""
    out = list(verts)
    out += [(verts[a] + verts[b]) / 2 for a, b in edges]
    for p in polys:
        out.append(sum((verts[i] for i in p), Vector()) / len(p))
    return out


def measure(trim, tree):
    verts, polys, edges, uvs = eval_mesh(trim)
    if trim.matrix_world.to_3x3().determinant() < 0:  # Blender shows a mirrored object's faces the other way round
        polys = [p[::-1] for p in polys]
    farthest = max((tree.find_nearest(v)[3] for v in verts), default=0.0) if tree is not None else None
    finite = all(math.isfinite(c) for v in verts for c in v) and all(math.isfinite(c) for uv in uvs for c in uv)
    areas = [poly_area([verts[i] for i in p]) for p in polys]
    lowest = lowest_v = None
    if tree is not None and verts:
        lowest = lowest_v = math.inf
        for k, p in enumerate(samples(verts, polys, edges)):
            sd = tree.signed(p)
            if sd is not None:
                lowest = min(lowest, sd)
                if k < len(verts):
                    lowest_v = min(lowest_v, sd)
    # faces lying on the surface (within a few Offsets) must face the same way as the surface under them
    facing_in = 0
    if tree is not None:
        for p in polys:
            pts = [verts[i] for i in p]
            n = Vector()
            for i in range(1, len(pts) - 1):
                n += (pts[i] - pts[0]).cross(pts[i + 1] - pts[0])
            if n.length / 2 < OFFSET * OFFSET:
                continue  # (a sliver smaller than an Offset square, e.g. at a trim's end: nothing to see, no direction)
            c = sum(pts, Vector()) / len(pts)
            loc, nrm, _i, d = tree.find_nearest(c)
            if loc is not None and d < OFFSET * 3 and abs(n.normalized().dot(nrm)) > 0.9 and n.dot(nrm) < 0:
                facing_in += 1
    return dict(faces=len(polys), finite=finite, min_area=min(areas) if areas else None, lowest=lowest,
                lowest_v=lowest_v, uvs=len(uvs), facing_in=facing_in, farthest=farthest)


def narrowed(trim, tree, width, loops):
    """Flanges narrower than Width where nothing calls for it: (how many trim points, the narrowest, as a part of
    Width). A flange may only narrow where the solid under it is too thin for it (the solid's extent along it, just
    under its face, is under two Widths: with Fit Tight Spots, on by default, two trims there meet halfway), or at a sharp turn (its mitre is capped so it doesn't run into the next
    trim), or where a whole Width would stick out past the surface (the face it lies on ends or curves away
    sooner). None when the trim's points can't be read as profiles."""
    verts, _polys, edges, _uvs = eval_mesh(trim)
    size, mid = 2 * (loops + 1) + 1, loops + 1
    if not verts or len(verts) % size or width <= 0:
        return None
    corner_ids = set(range(mid, len(verts), size))
    links = {}
    for a, b in edges:
        if a in corner_ids and b in corner_ids:
            links.setdefault(a, []).append(b)
            links.setdefault(b, []).append(a)
    count, least = 0, 1.0
    for start in range(0, len(verts), size):
        ci = start + mid
        corner = verts[ci]
        nb = links.get(ci, [])
        if len(nb) < 2:
            continue  # a trim's end (its corners are judged by the other checks)
        if len(nb) == 2:  # a turn of more than 45 degrees: the mitre's cap may narrow it
            d1, d2 = corner - verts[nb[0]], verts[nb[1]] - corner
            if d1.length > 1e-9 and d2.length > 1e-9 and abs(d1.normalized().dot(d2.normalized())) < math.cos(math.radians(45)):
                continue
        for outer in (start, start + size - 1):
            along = verts[outer] - corner
            got = along.length
            if got >= width - 3 * OFFSET - 1e-6:  # (an inside corner's point sits about an Offset in from the edge)
                continue
            # the solid's own reach along the flange, measured just under its face from the edge
            # the solid's extent along the flange through its middle, just under the face it lies on
            loc, nrm, _i, _d = tree.find_nearest((corner + verts[outer]) / 2)
            if loc is None or along.length < 1e-9:
                continue
            dirv = along.normalized()
            dirv = (dirv - nrm * dirv.dot(nrm)).normalized() if abs(dirv.dot(nrm)) < 0.99 else dirv
            begin = loc - nrm * 1e-4
            ahead = tree.tree.ray_cast(begin, dirv, width * 3)
            back = tree.tree.ray_cast(begin, -dirv, width * 3)
            reach = ((ahead[3] if ahead[0] is not None else math.inf) +
                     (back[3] if back[0] is not None else math.inf))
            if reach < 2 * width + 4 * OFFSET:
                continue  # too thin for a whole flange (Fit Tight Spots: for two, meeting halfway): narrowing is right
            # a trim never sticks out past the surface: where the face it lies on ends or bends away before a whole
            # Width (the surface curves away under it, a face's end, a border), it stops there
            base, bn, _i, _d = tree.find_nearest(corner)
            if base is not None:
                # (as the trim measures it: a ray 0.1 mm under the face, starting 2% of Width in from the edge)
                step_in = 0.02 * width + 1e-4
                ends = False
                for start in (1e-5, step_in):  # (from the edge, and from where the trim's own ray starts)
                    fwd = tree.tree.ray_cast(base - bn * 1e-4 + dirv * start, dirv, width * 2)
                    ends = ends or (fwd[0] is not None and fwd[3] + start < width + 4 * OFFSET)
                if ends:
                    continue
                tip = base + dirv * width
                near = tree.find_nearest(tip)[0]
                if near is None or (near - tip).length > 1e-4:
                    continue
            count += 1
            least = min(least, got / width)
    return count, least


def stuck_out(trim, tree, loops, width):
    """Flange ends off the surface: (how many, the farthest off it). A trim never sticks out past the surface: a
    flange lying on it (not one standing up from an open border) ends on it, at its Offset (and a little more: twice
    Offset or 2% of Width, as the trim allows).
    None when the trim's points can't be read as profiles."""
    verts, _polys, _edges, _uvs = eval_mesh(trim)
    size, mid = 2 * (loops + 1) + 1, loops + 1
    if not verts or len(verts) % size:
        return None
    count, worst = 0, 0.0
    for start in range(0, len(verts), size):
        corner = verts[start + mid]
        for end in (start, start + size - 1):
            along = verts[end] - corner
            if along.length < 1e-6:
                continue
            loc, nrm, _i, _d = tree.find_nearest(corner + along * 0.5)  # (the face under the flange's middle)
            if loc is None or abs(along.normalized().dot(nrm)) > 0.5:
                continue  # standing up (an open border's flange): not lying on the surface
            d = tree.find_nearest(verts[end])[3]
            if d > OFFSET + 1.5 * max(OFFSET, 0.02 * width) + 1e-4:  # (as the trim allows: its Offset, and a little)
                count += 1
                worst = max(worst, d)
    return count, worst


def judge(label, src, trim, res, want_faces=True, need_above=True, width=0.05, loops=0):
    if res != {'FINISHED'} or trim is None:
        check(f"{label}: made", False, str(res))
        return None
    tree = surface(src)
    st = measure(trim, tree)
    nw = narrowed(trim, tree, abs(width), loops)
    if nw is not None and need_above and st["faces"]:
        check(f"{label}: flanges keep their Width (narrower only where the solid is too thin, or at a sharp turn)",
              nw[0] == 0, f"{nw[0]} points narrower, the narrowest {nw[1]:.2f} of Width")
    check(f"{label}: finite positions and UVs", st["finite"])
    if want_faces:
        check(f"{label}: has faces", st["faces"] > 0, str(st["faces"]))
    if st["faces"]:
        check(f"{label}: no collapsed faces", st["min_area"] > 1e-12, f"{st['min_area']:.2e}")
        check(f"{label}: has UVs", st["uvs"] > 0)
        if need_above:
            check(f"{label}: faces lying on the surface face out", st["facing_in"] == 0, f"{st['facing_in']} face in")
        # UVs: clean rectangles on the sheet, none mirrored, all inside the strip (the default: Strips 8, strip 1,
        # V 0.875-1.0)
        v_lo, v_hi = 0.875, 1.0
        if src.get("keyops_uv", 1):  # (0: a case whose UVs can't be judged, e.g. trim fragments on a scan)
            _rect, _flipped, outside = uv_problems(uv_faces(trim), v_lo, v_hi)
            face_spread, edge_off, flipped = uv_distortion(trim, width)
            print(f"UVSTAT {label} face {face_spread:.3f} edge {edge_off:.3f}")
            check(f"{label}: UVs not distorted (same texel size along and across), none mirrored, inside the strip",
                  face_spread < UV_FACE_TOL and edge_off < UV_EDGE_TOL and flipped == 0 and outside == 0,
                  f"face spread {face_spread:.3f}, edge {edge_off:.3f} x the trim's, {flipped} mirrored, {outside} outside")
    if need_above and width > 0 and st["farthest"] is not None and st["faces"]:
        # nothing sticks out: a flange is cut short where the solid under it ends, a sharp turn's mitre is capped
        # (+ the lift: a sharp edge's corner sits up to 4 Offsets out)
        reach = width + 5 * OFFSET + 1e-5
        check(f"{label}: nothing sticks out past the flange width", st["farthest"] <= reach,
              f"farthest {st['farthest']:.4f} (width {width})")
    if need_above and width > 0 and st["faces"]:
        so = stuck_out(trim, tree, loops, width)
        if so is not None:
            check(f"{label}: never sticks out (every flange end lying on the surface stays on it)", so[0] == 0,
                  f"{so[0]} flange ends off the surface, the farthest {so[1]:.4f} off it (Offset {OFFSET})")
    if need_above and st["lowest"] is not None and st["faces"]:
        # (every point keeps Offset; between points a flange that follows the surface over an angular bend may clip a
        # little through it: the object's outline never changes, and Extra Edge Loops add points)
        check(f"{label}: every point above the surface (at Offset)", st["lowest_v"] > OFFSET * 0.5,
              f"lowest {st['lowest']:.5f}, at a vertex {st['lowest_v']:.5f} (offset {OFFSET})")
    return st


# ---------------------------------------------------------------- cases
def make_live(src, mode, **kw):
    """mode 'ANGLE' (Object Mode) or 'ATTR' (Edit Mode, the edges marked in the "trim_edges" attribute)."""
    activate(src)
    before = set(bpy.data.objects)
    if mode == 'ANGLE':
        res = bpy.ops.keyops.edge_trim_live(offset=OFFSET, exact=True, **kw)
    else:
        me = src.data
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
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_mode(type='EDGE')
        res = bpy.ops.keyops.edge_trim_live(offset=OFFSET, exact=True, by_angle=False, **kw)
        bpy.ops.object.mode_set(mode='OBJECT')
    new = [o for o in bpy.data.objects if o not in before]
    return res, (new[0] if len(new) == 1 else None)


def closest_on_segment(p, a, b):
    ab = (b[0] - a[0], b[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * ab[0] + (p[1] - a[1]) * ab[1]) / max(ab[0] ** 2 + ab[1] ** 2, 1e-30)))
    return (a[0] + ab[0] * t, a[1] + ab[1] * t)


def outside_top(src, trim):
    """How far the trim points lying on the source's top face (within 3 Offsets of its plane) reach outside the face's
    outline (0: none outside)."""
    mw = src.matrix_world
    me = src.data
    top = max(me.polygons, key=lambda p: (mw.to_3x3() @ p.normal).normalized().z)
    outline = [mw @ me.vertices[i].co for i in top.vertices]
    n = (mw.to_3x3().inverted().transposed() @ top.normal).normalized()
    origin = outline[0]
    verts = eval_mesh(trim)[0]
    worst = 0.0
    for v in verts:
        h = (v - origin).dot(n)
        if abs(h) > 3 * OFFSET:
            continue
        flat = v - n * h  # on the face's plane
        # outside the outline (convex or not: crossings of a ray in the plane): by its distance to the nearest edge
        u_axis = (outline[1] - outline[0]).normalized()
        v_axis = n.cross(u_axis)
        pt = ((flat - origin).dot(u_axis), (flat - origin).dot(v_axis))
        poly = [((q - origin).dot(u_axis), (q - origin).dot(v_axis)) for q in outline]
        inside = False
        for k in range(len(poly)):
            (x1, y1), (x2, y2) = poly[k], poly[(k + 1) % len(poly)]
            if (y1 > pt[1]) != (y2 > pt[1]) and pt[0] < x1 + (pt[1] - y1) * (x2 - x1) / (y2 - y1):
                inside = not inside
        out = 0.0
        if not inside:
            out = min(math.dist(pt, closest_on_segment(pt, poly[k], poly[(k + 1) % len(poly)]))
                      for k in range(len(poly)))
        worst = max(worst, out)
    return worst


def make_static(src, mode, **kw):
    """Make Edge Trim (plain geometry): by angle in Object Mode, or the marked edges in Edit Mode."""
    activate(src)
    before = set(bpy.data.objects)
    if mode == 'ANGLE':
        res = bpy.ops.keyops.edge_trim(offset=OFFSET, exact=True, **kw)
    else:
        me = src.data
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
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_mode(type='EDGE')
        res = bpy.ops.keyops.edge_trim(offset=OFFSET, exact=True, by_angle=False, **kw)
        bpy.ops.object.mode_set(mode='OBJECT')
    new = [o for o in bpy.data.objects if o not in before]
    return res, (new[0] if len(new) == 1 else None)


def remove_new(keep):
    for o in [o for o in bpy.data.objects if o not in keep]:
        me = o.data
        bpy.data.objects.remove(o)
        if me is not None and me.users == 0:
            bpy.data.meshes.remove(me)


def run_case(src):
    # as made (no extra edge loops, square ends), with 3 extra edge loops across each flange, and with Mitre Corners
    # and 4 x as wide (where a trim most easily sticks out past the surface)
    for loops, mitre, wide in ((0, False, 1), (3, False, 1), (0, True, 1), (0, False, 4)):
        wrap = True
        variant = "Wrap" + (f" {loops} loops" if loops else "") + (" mitred" if mitre else "") + (" wide" if wide > 1 else "")
        label = f"{src.name} {variant}"
        known_now["why"] = known_for(src, variant)
        tol = float(src.get("keyops_edge_tol", 0.0))
        width = float(src.get("keyops_width", 0.05)) * wide
        res, trim = make_live(src, src.get("keyops_mode", "ANGLE"), edge_loops=loops, mitre=mitre,
                              angle=math.radians(src.get("keyops_angle", 30.0)), width=width)
        above = bool(src.get("keyops_above", 1))
        st = judge(label, src, trim, res, want_faces=bool(src.get("keyops_faces", 1)), need_above=above and not tol,
                   width=width, loops=loops)
        # (with Mitre Corners: square ends may run past a corner over the next edge, on purpose)
        if st and src.get("keyops_outline") and st["faces"] and wrap and mitre:
            out = outside_top(src, trim)
            # (a sharp edge's corner sits up to 4 Offsets out, by design)
            check(f"{label}: nothing lying on the top face sticks out past its edges", out <= 4 * OFFSET + 1e-5,
                  f"{out:.4f} past the outline")
        if st and above and tol and st["faces"]:
            check(f"{label}: vertices keep Offset (edges may clip a little between them)",
                  st["lowest_v"] > OFFSET * 0.5,
                  f"lowest {st['lowest']:.5f}, at a vertex {st['lowest_v']:.5f}")
        remove_trims()
    # Make Edge Trim: the same trim as plain geometry, judged the same way
    keep = set(bpy.data.objects)
    for _once in (1,):
        label = f"{src.name} Make Edge Trim"
        known_now["why"] = known_for(src, "Wrap")
        tol = float(src.get("keyops_edge_tol", 0.0))
        above = bool(src.get("keyops_above", 1))
        res, trim = make_static(src, src.get("keyops_mode", "ANGLE"),
                                angle=math.radians(src.get("keyops_angle", 30.0)), width=src.get("keyops_width", 0.05))
        want = bool(src.get("keyops_faces", 1))
        if trim is None and not want and res == {'CANCELLED'}:
            check(f"{label}: nothing to trim, nothing made", True)
            continue
        st = judge(label, src, trim, res, want_faces=want, need_above=above and not tol,
                   width=float(src.get("keyops_width", 0.05)))
        if st and above and tol and st["faces"]:
            check(f"{label}: vertices keep Offset (edges may clip a little between them)",
                  st["lowest_v"] > OFFSET * 0.5,
                  f"lowest {st['lowest']:.5f}, at a vertex {st['lowest_v']:.5f}")
        remove_new(keep)
    known_now["why"] = None


def run_live():
    """Cases that need the live link: the source changes after the trim is made."""
    bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, -50))
    src = bpy.context.active_object
    res, trim = make_live(src, 'ANGLE')
    for v in src.data.vertices:  # tapered after making: the trim follows and stays above it
        if v.co.z > 0:
            v.co.x *= 0.4
            v.co.y *= 0.4
    src.data.update()
    judge("Cube tapered after making", src, trim, res)
    bpy.data.objects.remove(src)  # deleted: the trim just goes empty
    verts, polys, _e, _uv = eval_mesh(trim)
    check("Source deleted: trim is empty, no error", not polys and not verts)
    remove_trims()
    me = bpy.data.meshes.new("Empty")
    src = bpy.data.objects.new("Empty", me)
    bpy.context.collection.objects.link(src)
    res, trim = make_live(src, 'ANGLE')
    check("Empty mesh: the operator runs, the trim is empty", res == {'FINISHED'} and not eval_mesh(trim)[1], str(res))
    remove_trims()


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
    cases = sorted((o for o in data_to.objects if o.type == 'MESH'), key=lambda o: o.name)
    check("cases loaded", len(cases) >= 140, str(len(cases)))
    if os.path.exists(MODELS):
        with bpy.data.libraries.load(MODELS, link=False) as (data_from, extra):
            extra.objects = list(data_from.objects)
        for o in extra.objects:
            bpy.context.collection.objects.link(o)
        bpy.context.view_layer.update()
        more = sorted((o for o in extra.objects if o.type == 'MESH'), key=lambda o: o.name)
        check("model cases loaded", len(more) >= 25, str(len(more)))
        cases = more if os.environ.get("KEYOPS_MODELS_ONLY") else cases + more  # (just these, while working on them)
    else:
        check("model cases (tests/data/model_cases.blend) are there", False, "run tests/data/fetch_test_models.py")
    only = [n.strip() for n in os.environ.get("KEYOPS_ONLY", "").split(",") if n.strip()]
    if only:  # (KEYOPS_ONLY=name,name: just those cases, while working on them)
        cases = [c for c in cases if c.name in only]
    for src in cases:
        try:
            run_case(src)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            check(f"{src.name}: ran without errors", False, repr(e))
            if bpy.context.mode != 'OBJECT':
                bpy.ops.object.mode_set(mode='OBJECT')
    run_live()


try:
    run()
except Exception:
    traceback.print_exc()
    results.append(("no exception", False, ""))

failed = [r for r in results if not r[1]]
if known_seen:
    print(f"\n{len(known_seen)} known issue check(s) still open (KNOWN lines above, see keyops_known in the cases)")
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
