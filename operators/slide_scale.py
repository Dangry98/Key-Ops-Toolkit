"""Slide Scale / Slide Rotate: scale or rotate the selection while every vertex slides along the edges around it,
like transforming with the edges as rails. The surface around the selection keeps its shape: a ring on a curved
surface scales and tilts along the surface instead of floating off it, and an edge loop keeps its edge flow.

How a vertex moves:

- The plain move (what normal scaling or rotating would do) is taken, minus the part straight off the surface.
- A vertex on the border of the selection knows the loop it belongs to (the selection's border, walked in order),
  so it has a direction along the loop and a direction across it. The part of the move across the loop goes along
  its side rail (the edge leaving the loop on that side), the part along the loop goes along the loop's own edge.
  Neighbouring vertices pick matching rails, so the loop stays clean instead of zig-zagging.
- Rotating: the part along the loop is evened out over the whole loop. Tilting a ring makes it slide on its side
  rails only (no bunching up on one side); turning a ring around its own axis still turns it along its edges.
- Where no single side rail is clear (the corner of a selected square, triangles), the vertex moves inside the face
  corner the move falls into, as a mix of that corner's two edges, so it stays on the surface.
- On a sharp crease or an open border a vertex keeps to that crease or border; a hard corner (a cube corner) stays.
- A loose wire line slides along its best single edge.
- Vertices inside a selected area slide over the surface too (or stay put with Slide Only).
"""

import math

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector

AXES = {'X': Vector((1, 0, 0)), 'Y': Vector((0, 1, 0)), 'Z': Vector((0, 0, 1))}
SHARP_ANGLE = math.radians(30.0)  # faces meeting at more than this form a crease the vertices keep to
SIDE_MIN = 0.5  # a side rail runs at least this much across the loop (cos 60 degrees) ...
SIDE_GAP = 0.2  # ... and clearly more than any other edge on that side; else the face corners decide


def _pivot(context, objs):
    pp = context.tool_settings.transform_pivot_point
    if pp == 'CURSOR':
        return context.scene.cursor.location.copy()
    pts = []
    active = None
    for obj in objs:
        bm = bmesh.from_edit_mesh(obj.data)
        mw = obj.matrix_world
        sel = [mw @ v.co for v in bm.verts if v.select]
        pts += sel
        act = bm.select_history.active
        if pp == 'ACTIVE_ELEMENT' and act is not None and obj == context.edit_object:
            if isinstance(act, bmesh.types.BMVert):
                active = mw @ act.co
            elif isinstance(act, bmesh.types.BMFace):
                active = mw @ act.calc_center_median()
            else:
                active = mw @ ((act.verts[0].co + act.verts[1].co) / 2)
    if not pts:
        return None
    if active is not None:
        return active
    if pp == 'BOUNDING_BOX_CENTER':
        lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
        hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
        return (lo + hi) / 2
    return sum(pts, Vector()) / len(pts)


class _Edge:
    """One edge leaving a vertex: its vector in local and world space, its world direction and length."""
    __slots__ = ("local", "world", "unit", "length", "edge")

    def __init__(self, edge, local, world):
        self.edge = edge
        self.local = local
        self.world = world
        self.length = world.length
        self.unit = world / self.length


class _Item:
    """One selected vertex: where it started and how it may slide (`kind`)."""
    __slots__ = ("v", "co", "w", "kind", "n", "t", "seq", "pivot", "corners", "edges", "side", "c", "prev",
                 "next")

    def __init__(self, v, co, w):
        self.v, self.co, self.w = v, co, w
        self.kind = 'face'
        self.n = self.t = self.c = self.prev = self.next = self.pivot = None
        self.seq = -1
        self.corners = []
        self.edges = []
        self.side = {}


def _solve2(d, a, b):
    """s, t with s*a + t*b closest to d (least squares), or None when a and b run the same way."""
    aa, ab, bb = a.dot(a), a.dot(b), b.dot(b)
    det = aa * bb - ab * ab
    if det <= 1e-12 * max(aa * bb, 1e-24):
        return None
    ra, rb = a.dot(d), b.dot(d)
    return (bb * ra - ab * rb) / det, (aa * rb - ab * ra) / det


class _Rails:
    """The selected vertices of one object and the rails each of them slides along."""

    def __init__(self, obj, preserve_uv=False, individual=False):
        self.obj = obj
        self.bm = bmesh.from_edit_mesh(obj.data)
        self.uv_layer = self.bm.loops.layers.uv.active if preserve_uv else None
        mw = obj.matrix_world
        self.m3 = mw.to_3x3()
        self.im3 = self.m3.inverted_safe()
        nm3 = self.im3.transposed()
        sel = [v for v in self.bm.verts if v.select]
        self.items = []
        self.seqs = []  # per walked loop: the items on it

        def border_edge(e):
            if not (e.verts[0].select and e.verts[1].select):
                return False
            fs = e.link_faces
            return len(fs) <= 1 or not all(f.select for f in fs)

        nbrs = {v: [e.other_vert(v) for e in v.link_edges if border_edge(e)] for v in sel}
        walk_of = self._walk(sel, nbrs)
        items = {}
        for v in sel:
            co = v.co.copy()
            it = _Item(v, co, mw @ co)
            items[v] = it
            self.items.append(it)
            n = nm3 @ v.normal
            it.n = n.normalized() if n.length > 1e-12 else None
            recs = {}
            for e in v.link_edges:
                o = e.other_vert(v)
                world = self.m3 @ (o.co - co)
                if world.length > 1e-12:
                    recs[o] = _Edge(e, o.co - co, world)
            it.edges = list(recs.values())
            for loop in v.link_loops:
                a_local = loop.link_loop_next.vert.co - co
                b_local = loop.link_loop_prev.vert.co - co
                a, b = self.m3 @ a_local, self.m3 @ b_local
                aa, ab, bb = a.dot(a), a.dot(b), b.dot(b)
                det = aa * bb - ab * ab
                if det > 1e-12 * max(aa * bb, 1e-24):
                    it.corners.append((a_local, b_local, a, b, aa, ab, bb, det, len(loop.face.verts)))
            border = bool(nbrs[v]) or any(not e.other_vert(v).select for e in v.link_edges)
            prev, nxt, seq = walk_of.get(v, (None, None, -1))
            if prev is not None or nxt is not None:
                t = (self.m3 @ ((nxt.co if nxt else co) - (prev.co if prev else co)))
                it.t = t.normalized() if t.length > 1e-12 else None
                it.seq = seq if it.t is not None else -1

            if not v.link_faces:
                it.kind = 'wire'
                continue
            # On a crease, a corner or an open border, sliding into a face would bend the other faces meeting
            # there (a cube corner pulled into one side): keep to the sharp edges instead, preferring the ones
            # leaving the selection, so a corner doesn't slide along its own selected loop.
            sharp = []
            for o, rec in recs.items():
                nf = len(rec.edge.link_faces)
                if nf == 1 or (nf == 2 and rec.edge.calc_face_angle(0.0) > SHARP_ANGLE):
                    sharp.append((rec, not o.select))
            if len(sharp) >= 3 and all(len(e.link_faces) == 2 for e in v.link_edges):
                it.kind = 'stay'  # a true corner: sliding along any edge bends the face across it
                continue
            if len(sharp) >= 2:
                it.kind = 'crease'
                it.edges = [rec for rec, out in sharp if out] or [rec for rec, _out in sharp]
                continue
            if not border:
                it.kind = 'inner'
                continue
            # Side rails: with the loop running through the vertex (prev -> next), the edges leaving it across the
            # loop, one per side, as long as one clearly runs across (an edge loop through a quad grid).
            if prev is None or nxt is None or it.t is None or it.n is None:
                continue
            c = it.n.cross(it.t)
            if c.length < 1e-9:
                continue
            it.c = c.normalized()
            it.prev, it.next = recs.get(prev), recs.get(nxt)
            if it.prev is None or it.next is None:
                continue
            others = [rec for o, rec in recs.items() if o is not prev and o is not nxt]
            for sgn in (1.0, -1.0):
                scored = sorted(((rec.unit.dot(it.c) * sgn, i) for i, rec in enumerate(others)), reverse=True)
                scored = [s for s in scored if s[0] > 0.2]
                if scored and scored[0][0] >= SIDE_MIN and (len(scored) == 1 or scored[0][0] - scored[1][0] >= SIDE_GAP):
                    it.side[sgn] = others[scored[0][1]]
            if it.side:
                it.kind = 'rail'

        for seq in range(max((s for _p, _n, s in walk_of.values()), default=-1) + 1):
            self.seqs.append([items[v] for v, (_p, _n, s) in walk_of.items() if s == seq and items[v].t is not None])
        if individual:
            self._island_pivots(sel, items, mw)
        self._keep_uvs()

    @staticmethod
    def _walk(sel, nbrs):
        """Walk the selection's border in order: {vertex: (previous, next, loop number)}. Each walk starts at an
        open end when there is one and goes straight on at a branch; closed loops wrap around."""
        out = {}
        seq = 0
        for start in sel:
            if start in out or not nbrs[start]:
                continue
            comp, stack = {start}, [start]
            while stack:
                for u in nbrs[stack.pop()]:
                    if u not in comp:
                        comp.add(u)
                        stack.append(u)
            todo = sorted(comp, key=lambda u: len(nbrs[u]) != 1)  # open ends first
            seen = set()
            for first in todo:
                if first in seen:
                    continue
                path, prev, cur = [], None, first
                while cur is not None:
                    path.append(cur)
                    seen.add(cur)
                    nxt = [u for u in nbrs[cur] if u not in seen]
                    if not nxt:
                        break
                    if prev is not None and len(nxt) > 1:
                        d0 = (cur.co - prev.co).normalized()
                        nxt.sort(key=lambda u: -(u.co - cur.co).normalized().dot(d0))
                    prev, cur = cur, nxt[0]
                closed = len(path) > 2 and path[0] in nbrs[path[-1]]
                for i, u in enumerate(path):
                    p = path[i - 1] if i > 0 else (path[-1] if closed else None)
                    n = path[i + 1] if i < len(path) - 1 else (path[0] if closed else None)
                    out[u] = (p, n, seq)
                seq += 1
        return out

    @staticmethod
    def _island_pivots(sel, items, mw):
        """Individual Origins: each connected part of the selection turns around its own median point."""
        seen = set()
        for start in sel:
            if start in seen:
                continue
            island, stack = [start], [start]
            seen.add(start)
            while stack:
                for e in stack.pop().link_edges:
                    for o in e.verts:
                        if o.select and o not in seen:
                            seen.add(o)
                            island.append(o)
                            stack.append(o)
            center = sum((mw @ u.co for u in island), Vector()) / len(island)
            for u in island:
                items[u].pivot = center

    def _keep_uvs(self):
        """Preserve UVs: the faces around the selected vertices as they were (corner positions and UVs), so each
        moved vertex's UVs can be looked up again in the face it slid into."""
        self.faces0 = {}
        if self.uv_layer is None:
            return
        uv = self.uv_layer
        start = {it.v: it.co for it in self.items}  # (where the selected vertices started: U may come mid-drag)
        for it in self.items:
            for f in it.v.link_faces:
                if f.index not in self.faces0:
                    self.faces0[f.index] = (f, [start.get(l.vert, l.vert.co).copy() for l in f.loops],
                                            [l[uv].uv.copy() for l in f.loops], [l.vert for l in f.loops])
        self.loops0 = {l: l[uv].uv.copy() for it in self.items for l in it.v.link_loops}

    @staticmethod
    def _face_weights(cos, p):
        """Where p lies in a face (corner positions `cos`): (how far outside it, (i, j, k), (wi, wj, wk)), from the
        face split into a fan of triangles, in the triangle p falls in (else the one it's nearest to). Plain
        triangle weights: exact for a flat face, also on its edges (where polygon weights break down)."""
        best = None
        a = cos[0]
        for k in range(1, len(cos) - 1):
            b, c = cos[k], cos[k + 1]
            n = (b - a).cross(c - a)
            nn = n.length_squared
            if nn < 1e-24:
                continue
            wa = (c - b).cross(p - b).dot(n) / nn
            wb = (a - c).cross(p - c).dot(n) / nn
            wc = 1.0 - wa - wb
            miss = -min(wa, wb, wc)
            if best is None or miss < best[0]:
                best = (miss, (0, k, k + 1), (wa, wb, wc))
        return best

    def _correct_uvs(self):
        """Each moved vertex's UVs from where it is now in the faces around it as they were: per face corner, among
        the faces sharing that corner's UVs (one UV island; across a seam each side keeps its own), the face it
        landed in (else the nearest), interpolated there. Recomputed from the start each time (no drift)."""
        uv = self.uv_layer
        if uv is None:
            return
        for it in self.items:
            v, co = it.v, it.co
            p = v.co
            moved = (p - co).length_squared > 1e-18
            for loop in v.link_loops:
                uv0 = self.loops0.get(loop)
                if uv0 is None:
                    continue
                if not moved:
                    loop[uv].uv = uv0
                    continue
                best = None
                for f in v.link_faces:
                    rec = self.faces0.get(f.index)
                    if rec is None:
                        continue
                    _f, cos, uvs, verts = rec
                    k = verts.index(v) if v in verts else -1
                    if k < 0 or (uvs[k] - uv0).length_squared > 1e-12:
                        continue  # another UV island (across a seam)
                    hit = self._face_weights(cos, p)
                    if hit is not None and (best is None or hit[0] < best[0]):  # (miss 0 or less: inside)
                        best = (hit[0], hit[1], hit[2], uvs)
                if best is None:
                    continue
                _miss, (i, j, k), (wi, wj, wk), uvs = best
                loop[uv].uv = uvs[i] * wi + uvs[j] * wj + uvs[k] * wk

    # ---- placing one vertex
    @staticmethod
    def _in_corner(corners, slide):
        """The face corner the slide direction falls into, as (corner, s, t) with slide ~ s*a + t*b, s, t >= 0.
        Moving by a mix of the corner's two edges keeps the vertex inside that face, so it stays on the surface."""
        best = None
        for c in corners:
            _al, _bl, a, b, aa, ab, bb, det, _nv = c
            ra, rb = a.dot(slide), b.dot(slide)
            s = (bb * ra - ab * rb) / det
            t = (aa * rb - ab * ra) / det
            if s < -1e-9 or t < -1e-9:
                continue
            miss = (slide - a * s - b * t).length
            if best is None or miss < best[3]:
                best = (c, max(s, 0.0), max(t, 0.0), miss)
        return best

    @staticmethod
    def _along_edge(edges, d, clamp):
        """Along the single edge running most the way of d, by d's share along it (local offset), or None."""
        best = max(edges, key=lambda e: e.unit.dot(d), default=None)
        amount = best.unit.dot(d) if best is not None else 0.0
        if amount <= 1e-9:
            return None
        frac = amount / best.length
        if clamp:
            frac = min(frac, 1.0)
        return best.local * frac

    def _in_face(self, it, d, clamp):
        hit = self._in_corner(it.corners, d)
        if hit is not None:
            (a_local, b_local, *_rest, nv), s, t, _miss = hit
            if clamp:  # never past the face's edges
                if nv == 3 and s + t > 1.0:
                    s, t = s / (s + t), t / (s + t)
                s, t = min(s, 1.0), min(t, 1.0)
            return a_local * s + b_local * t
        # No face corner fits (moving off an open border): slide along the best single edge.
        return self._along_edge(it.edges, d, clamp)

    def _on_rail(self, it, d, clamp):
        """Across the loop along the side rail, along the loop along its own edge (both edges share a face)."""
        rail = it.side.get(1.0 if d.dot(it.c) >= 0.0 else -1.0)
        if rail is None:
            return self._in_face(it, d, clamp)
        tang = it.next if d.dot(it.t) >= 0.0 else it.prev
        st = _solve2(d, rail.world, tang.world)
        if st is None:
            return self._in_face(it, d, clamp)
        s, t = max(st[0], 0.0), max(st[1], 0.0)
        if clamp:
            s, t = min(s, 1.0), min(t, 1.0)
        return rail.local * s + tang.local * t

    def apply(self, move_of, pivot, clamp, slide_only, rotate):
        """move_of(world position, pivot) -> where plain transforming would put that point (world)."""
        moves = {}
        for it in self.items:
            d = move_of(it.w, it.pivot if it.pivot is not None else pivot) - it.w
            if it.n is not None and it.kind in {'face', 'rail', 'inner'}:
                d = d - it.n * d.dot(it.n)  # only the part along the surface can be followed
            moves[it] = d
        if rotate:
            # Even out the part along each loop: a tilted ring slides on its side rails only (no bunching up on
            # one side), a ring turned around its own axis still turns along its edges.
            for seq in self.seqs:
                if not seq:
                    continue
                twist = sum(moves[it].dot(it.t) for it in seq) / len(seq)
                for it in seq:
                    d = moves[it]
                    moves[it] = d - it.t * (d.dot(it.t) - twist)
        for it in self.items:
            d = moves[it]
            off = None
            if d.length > 1e-12 and it.kind != 'stay' and not (it.kind == 'inner' and slide_only):
                if it.kind == 'rail':
                    off = self._on_rail(it, d, clamp)
                elif it.kind in {'face', 'inner'}:
                    off = self._in_face(it, d, clamp)
                else:  # 'crease', 'wire': along the best single edge
                    off = self._along_edge(it.edges, d, clamp)
            it.v.co = it.co + off if off is not None else it.co
        self._correct_uvs()
        self.bm.normal_update()
        bmesh.update_edit_mesh(self.obj.data, loop_triangles=True, destructive=False)

    def restore(self):
        for it in self.items:
            it.v.co = it.co
        if self.uv_layer is not None:
            for loop, uv0 in self.loops0.items():
                loop[self.uv_layer].uv = uv0
        bmesh.update_edit_mesh(self.obj.data, loop_triangles=True, destructive=False)


DIGITS = {'ZERO': "0", 'ONE': "1", 'TWO': "2", 'THREE': "3", 'FOUR': "4", 'FIVE': "5", 'SIX': "6",
          'SEVEN': "7", 'EIGHT': "8", 'NINE': "9"}


class KEYOPS_OT_slide_scale(bpy.types.Operator):
    """Scale or rotate the selection with every vertex sliding along its edges, so the surface around it keeps
    its shape. Move the mouse, R switches scale / rotate, X / Y / Z for an axis, type a number, click to confirm"""
    bl_idname = "keyops.slide_scale"
    bl_label = "Slide Scale"
    bl_options = {'REGISTER', 'UNDO', 'GRAB_CURSOR', 'BLOCKING'}

    mode: EnumProperty(name="Mode", default='SCALE', items=(
        ('SCALE', "Scale", "Scale, sliding along the edges"),
        ('ROTATE', "Rotate", "Rotate, sliding along the edges (they follow the existing topology)"))) # type: ignore
    factor: FloatProperty(name="Scale", default=1.0, soft_min=0.0, soft_max=4.0) # type: ignore
    angle: FloatProperty(name="Angle", default=0.0, subtype='ANGLE') # type: ignore
    axis: EnumProperty(name="Axis", default='NONE', items=(
        ('NONE', "Free", "Scale in every direction; rotate around the view direction"), ('X', "X", ""),
        ('Y', "Y", ""), ('Z', "Z", ""))) # type: ignore
    clamp: BoolProperty(name="Clamp", default=True,
                        description="Never slide past the end of an edge (the next vertex)") # type: ignore
    slide_only: BoolProperty(name="Slide Only", default=False,
                             description="Vertices inside a selected area stay put instead of sliding "
                                         "over the surface") # type: ignore
    preserve_uv: BoolProperty(name="Preserve UVs", default=True,
                              description="Keep the texture where it was on the surface: each moved vertex's UVs "
                                          "follow it across the faces it slides over (U while scaling)") # type: ignore

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH'

    def _objs(self, context):
        return [o for o in context.objects_in_mode_unique_data if o.type == 'MESH']

    def _setup(self, context):
        objs = self._objs(context)
        pivot = _pivot(context, objs)
        if pivot is None:
            return None
        individual = context.tool_settings.transform_pivot_point == 'INDIVIDUAL_ORIGINS'
        return pivot, [_Rails(o, self.preserve_uv, individual) for o in objs]

    def _rot_axis(self):
        axis = AXES.get(self.axis)
        return axis if axis is not None else getattr(self, "view_axis", Vector((0, 0, 1)))

    def _move_of(self):
        """The plain transform as a function of (world point, pivot): scale or rotation around the pivot."""
        if self.mode == 'ROTATE':
            rot = Matrix.Rotation(self.angle, 3, self._rot_axis())
            return lambda w, p: p + rot @ (w - p)
        f = self.factor
        axis = AXES.get(self.axis)
        if axis is None:
            return lambda w, p: p + (w - p) * f
        return lambda w, p: w + axis * ((w - p).dot(axis) * (f - 1.0))

    def _apply(self, pivot, rails):
        move_of = self._move_of()
        for r in rails:
            r.apply(move_of, pivot, self.clamp, self.slide_only, self.mode == 'ROTATE')

    def execute(self, context):
        setup = self._setup(context)
        if setup is None:
            self.report({'WARNING'}, "Select something to scale")
            return {'CANCELLED'}
        self._apply(*setup)
        return {'FINISHED'}

    # ---- interactive
    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return self.execute(context)
        setup = self._setup(context)
        if setup is None:
            self.report({'WARNING'}, "Select something to scale")
            return {'CANCELLED'}
        self.pivot_world, self.rails = setup
        self.typed = ""
        self.factor = 1.0
        self.angle = 0.0
        self.axis = 'NONE'
        region, rv3d = context.region, context.region_data
        self.view_axis = (rv3d.view_rotation @ Vector((0.0, 0.0, -1.0))).normalized()
        p = view3d_utils.location_3d_to_region_2d(region, rv3d, self.pivot_world)
        self.pivot_2d = p if p is not None else Vector((region.width / 2, region.height / 2))
        mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        self.start_dist = max((mouse - self.pivot_2d).length, 10.0)
        self.last_vec = mouse - self.pivot_2d
        self.turned = 0.0  # mouse turn around the pivot on screen, counter-clockwise, summed (no wrap at 180)
        self.precise_base = None
        context.window_manager.modal_handler_add(self)
        self._status(context)
        return {'RUNNING_MODAL'}

    def _status(self, context):
        if self.mode == 'ROTATE':
            text = f"Slide Rotate: {self.typed or f'{math.degrees(self.angle):.1f}'}°"
        else:
            text = f"Slide Scale: {self.typed or f'{self.factor:.3f}'}"
        if self.axis != 'NONE':
            text += f"  along {self.axis}" if self.mode == 'SCALE' else f"  around {self.axis}"
        context.area.header_text_set(text + "    LMB Confirm   RMB Cancel   R Scale/Rotate   X/Y/Z Axis   Ctrl Snap"
                                     f"   Shift Precise   C Clamp {'on' if self.clamp else 'off'}"
                                     f"   U Preserve UVs {'on' if self.preserve_uv else 'off'}")

    def _update(self, context):
        self._apply(self.pivot_world, self.rails)
        self._status(context)

    def _angle_from_mouse(self, snap):
        """The screen turn as an angle around the rotation axis: counter-clockwise on screen turns the side facing
        the viewer counter-clockwise, whichever way the axis points."""
        a = -self.turned if self._rot_axis().dot(self.view_axis) > 0.0 else self.turned
        if snap:
            a = math.radians(round(math.degrees(a) / 5.0) * 5.0)
        return a

    def modal(self, context, event):
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'}:
            return {'PASS_THROUGH'}
        if event.type == 'MOUSEMOVE':
            if self.typed:
                return {'RUNNING_MODAL'}
            mouse = Vector((event.mouse_region_x, event.mouse_region_y))
            cur = mouse - self.pivot_2d
            if self.mode == 'ROTATE':
                last = self.last_vec
                if cur.length > 2.0 and last.length > 2.0:
                    delta = math.atan2(last.x * cur.y - last.y * cur.x, last.dot(cur))
                    self.turned += delta * (0.1 if event.shift else 1.0)
                    self.last_vec = cur
                self.angle = self._angle_from_mouse(event.ctrl)
            else:
                self.last_vec = cur
                f = cur.length / self.start_dist
                if event.shift:
                    if self.precise_base is None:
                        self.precise_base = (f, self.factor)
                    f = self.precise_base[1] + (f - self.precise_base[0]) * 0.1
                else:
                    self.precise_base = None
                if event.ctrl:
                    f = round(f * 10.0) / 10.0
                self.factor = f
            self._update(context)
            return {'RUNNING_MODAL'}
        if event.value != 'PRESS':
            return {'RUNNING_MODAL'}
        t = event.type
        key = t[7:] if t.startswith('NUMPAD_') else t
        if key in DIGITS or t in {'PERIOD', 'NUMPAD_PERIOD'}:
            self.typed += DIGITS.get(key, ".")
        elif t == 'BACK_SPACE' and self.typed:
            self.typed = self.typed[:-1]
        elif t in {'MINUS', 'NUMPAD_MINUS'}:
            self.typed = self.typed[1:] if self.typed.startswith("-") else "-" + self.typed
        elif t in {'X', 'Y', 'Z'}:
            self.axis = 'NONE' if self.axis == t else t
            if self.mode == 'ROTATE' and not self.typed:
                self.angle = self._angle_from_mouse(event.ctrl)
        elif t == 'C':
            self.clamp = not self.clamp
        elif t == 'U':
            self.preserve_uv = not self.preserve_uv
            for r in self.rails:  # (the faces as they were are kept only when it's on)
                r.uv_layer = r.bm.loops.layers.uv.active if self.preserve_uv else None
                if self.preserve_uv and not r.faces0:
                    r._keep_uvs()
                elif not self.preserve_uv and getattr(r, "loops0", None):
                    for loop, uv0 in r.loops0.items():  # off again: back to the UVs as they were
                        loop[r.bm.loops.layers.uv.active].uv = uv0
        elif t == 'R':
            self.mode = 'ROTATE' if self.mode == 'SCALE' else 'SCALE'
            self.typed = ""
            self.last_vec = Vector((event.mouse_region_x, event.mouse_region_y)) - self.pivot_2d
            if self.mode == 'ROTATE':
                self.angle = self._angle_from_mouse(event.ctrl)
        elif t in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER', 'SPACE'}:
            context.area.header_text_set(None)
            return {'FINISHED'}
        elif t in {'RIGHTMOUSE', 'ESC'}:
            for r in self.rails:
                r.restore()
            context.area.header_text_set(None)
            return {'CANCELLED'}
        else:
            return {'RUNNING_MODAL'}
        if self.typed:
            try:
                value = float(self.typed)
            except ValueError:
                value = None
            if value is not None:
                if self.mode == 'ROTATE':
                    self.angle = math.radians(value)
                else:
                    self.factor = value
        self._update(context)
        return {'RUNNING_MODAL'}


def register():
    bpy.utils.register_class(KEYOPS_OT_slide_scale)


def unregister():
    bpy.utils.unregister_class(KEYOPS_OT_slide_scale)
