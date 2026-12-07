"""Slide Scale: scale the selection while every vertex slides along one of its edges, like scaling with the
edges as rails. The surface around the selection keeps its shape: a ring of vertices on a curved surface
scales along the surface instead of floating off it.

Each selected vertex on the selection's border takes the part of the plain move that runs along the surface
(the part straight off it is dropped) and follows it across the face corner it falls into, as a mix of that
corner's two edges, so it stays on the surface and neighbouring vertices move together. On a sharp crease or an
open border it keeps to that crease or border, and a hard corner (a cube corner) stays put. With no face corner
(a loose wire line) it slides along its best single edge. Vertices inside the selection scale as usual.
"""

import math

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector

AXES = {'X': Vector((1, 0, 0)), 'Y': Vector((0, 1, 0)), 'Z': Vector((0, 0, 1))}
SHARP_ANGLE = math.radians(30.0)  # faces meeting at more than this form a crease the vertices keep to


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


class _Rails:
    """Per selected vertex: where it starts (local and world) and the edges it may slide along.

    A vertex with unselected neighbours (on the border of the selection, or on a selected line) may slide along
    any of its edges, its own selected ones too: a vertex on a selected line keeps to the line (also a diagonal
    line across a cylinder), and a ring on a sphere picks the edges across it. A vertex inside a selected area
    moves freely (its neighbours move too)."""

    def __init__(self, obj, preserve_uv=False):
        self.obj = obj
        self.bm = bmesh.from_edit_mesh(obj.data)
        self.uv_layer = self.bm.loops.layers.uv.active if preserve_uv else None
        mw = obj.matrix_world
        self.m3 = mw.to_3x3()
        self.im3 = self.m3.inverted_safe()
        self.items = []
        for v in self.bm.verts:
            if not v.select:
                continue
            co = v.co.copy()
            edges = []
            sharp = []  # (edge, to an unselected vertex) along creases, corners and open borders
            border = False
            for e in v.link_edges:
                o = e.other_vert(v)
                if not o.select:
                    border = True
                d_world = self.m3 @ (o.co - co)
                if d_world.length > 1e-12:
                    edge = (o.co - co, d_world, d_world.normalized())
                    edges.append(edge)
                    nf = len(e.link_faces)
                    if nf == 1 or (nf == 2 and e.calc_face_angle(0.0) > SHARP_ANGLE):
                        sharp.append((edge, not o.select))
            # On a crease, a corner or an open border, sliding into a face would bend the other faces meeting
            # there (a cube corner pulled into one side): keep to the sharp edges instead, preferring the ones
            # leaving the selection, so a corner doesn't slide along its own selected loop.
            if len(sharp) >= 3 and all(len(e.link_faces) == 2 for e in v.link_edges):
                rails = []  # a true corner (cube corner): sliding along any edge bends the face across it
            elif len(sharp) >= 2:
                outward = [edge for edge, out in sharp if out]
                rails = outward or [edge for edge, _out in sharp]
            else:
                rails = None
            corners = []
            if border and rails is None:
                for loop in v.link_loops:
                    a_local = loop.link_loop_next.vert.co - co
                    b_local = loop.link_loop_prev.vert.co - co
                    a, b = self.m3 @ a_local, self.m3 @ b_local
                    aa, ab, bb = a.dot(a), a.dot(b), b.dot(b)
                    det = aa * bb - ab * ab
                    if det > 1e-12 * max(aa * bb, 1e-24):
                        corners.append((a_local, b_local, a, b, aa, ab, bb, det))
            n_world = self.im3.transposed() @ v.normal
            n_world = n_world.normalized() if n_world.length > 1e-12 else None
            if border and rails is not None:
                edges = rails
            # edges None: inside a selected area (moves freely); an empty list: nowhere to slide (stays)
            self.items.append((v, co, mw @ co, edges if border else None, corners, n_world, rails is not None))
        self._keep_uvs()

    def _keep_uvs(self):
        """Preserve UVs: the faces around the selected vertices as they were (corner positions and UVs), so each
        moved vertex's UVs can be looked up again in the face it slid into."""
        self.faces0 = {}
        if self.uv_layer is None:
            return
        uv = self.uv_layer
        start = {v: co for v, co, *_rest in self.items}  # (where the selected vertices started: U may come mid-drag)
        for v, *_rest in self.items:
            for f in v.link_faces:
                if f.index not in self.faces0:
                    self.faces0[f.index] = (f, [start.get(l.vert, l.vert.co).copy() for l in f.loops],
                                            [l[uv].uv.copy() for l in f.loops], [l.vert for l in f.loops])
        self.loops0 = {l: l[uv].uv.copy() for v, *_rest in self.items for l in v.link_loops}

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
        for v, co, *_rest in self.items:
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

    @staticmethod
    def _in_corner(corners, slide):
        """The face corner the slide direction falls into, as (corner, s, t) with slide ~ s*a + t*b, s, t >= 0.
        Moving by a mix of the corner's two edges keeps the vertex inside that face, so it stays on the surface
        and neighbouring vertices don't flip between unrelated edges."""
        best = None
        for c in corners:
            _al, _bl, a, b, aa, ab, bb, det = c
            ra, rb = a.dot(slide), b.dot(slide)
            s = (bb * ra - ab * rb) / det
            t = (aa * rb - ab * ra) / det
            if s < -1e-9 or t < -1e-9:
                continue
            miss = (slide - a * s - b * t).length
            if best is None or miss < best[3]:
                best = (c, max(s, 0.0), max(t, 0.0), miss)
        return best

    def apply(self, move_of, clamp, slide_only):
        """move_of(world position) -> where plain transforming would put that point (world)."""
        for v, co, w, edges, corners, n_world, on_crease in self.items:
            disp = move_of(w) - w
            if disp.length < 1e-12:
                v.co = co
                continue
            if edges is None:
                if slide_only:
                    v.co = co
                else:
                    v.co = co + self.im3 @ disp  # inside a selected area: its neighbours move too
                continue
            # Only the part of the move along the surface can be followed: the part straight off it (outward on
            # a cylinder when scaling a ring) is dropped instead of being forced onto some unrelated edge.
            # On a crease the vertex normal is a blend of unrelated sides, so the edges take the plain move as is.
            slide = disp - n_world * disp.dot(n_world) if n_world is not None and not on_crease else disp
            if slide.length < 1e-12:
                v.co = co
                continue
            hit = self._in_corner(corners, slide)
            if hit is not None:
                (a_local, b_local, *_rest), s, t, _miss = hit
                if clamp:  # never past the end of either edge (the face's far corner, on a quad)
                    s, t = min(s, 1.0), min(t, 1.0)
                v.co = co + a_local * s + b_local * t
                continue
            # No face corner fits (a loose wire line, an open border): slide along the best single edge.
            best = max(edges, key=lambda e: e[2].dot(slide), default=None)
            amount = best[2].dot(slide) if best is not None else 0.0
            if amount > 1e-9:
                d_local, d_world, _dir = best
                # Move by the plain move's share along the edge: never more than the plain move itself, so
                # neighbouring vertices that pick different edges still land close together.
                frac = amount / d_world.length
                if clamp:
                    frac = min(frac, 1.0)
                v.co = co + d_local * frac
            else:
                v.co = co  # no edge goes that way: moving freely would leave the surface, so it stays
        self._correct_uvs()
        self.bm.normal_update()
        bmesh.update_edit_mesh(self.obj.data, loop_triangles=True, destructive=False)

    def restore(self):
        for v, co, *_rest in self.items:
            v.co = co
        if self.uv_layer is not None:
            for loop, uv0 in self.loops0.items():
                loop[self.uv_layer].uv = uv0
        bmesh.update_edit_mesh(self.obj.data, loop_triangles=True, destructive=False)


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
                             description="Vertices inside a selected area stay put instead of moving freely") # type: ignore
    preserve_uv: BoolProperty(name="Preserve UVs", default=False,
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
        return pivot, [_Rails(o, self.preserve_uv) for o in objs]

    def _move_of(self, pivot):
        """The plain transform as a function of a world point (scale or rotation around the pivot)."""
        axis = AXES.get(self.axis)
        if self.mode == 'ROTATE':
            rot_axis = axis if axis is not None else getattr(self, "view_axis", Vector((0, 0, 1)))
            rot = Matrix.Rotation(self.angle, 3, rot_axis)
            return lambda w: pivot + rot @ (w - pivot)
        f = self.factor
        if axis is None:
            return lambda w: pivot + (w - pivot) * f
        return lambda w: w + axis * ((w - pivot).dot(axis) * (f - 1.0))

    def execute(self, context):
        setup = self._setup(context)
        if setup is None:
            self.report({'WARNING'}, "Select something to scale")
            return {'CANCELLED'}
        pivot, rails = setup
        for r in rails:
            r.apply(self._move_of(pivot), self.clamp, self.slide_only)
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
        self.start_vec = mouse - self.pivot_2d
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
            text += f"  along {self.axis}"
        context.area.header_text_set(text + "    LMB Confirm   RMB Cancel   R Scale/Rotate   X/Y/Z Axis   Ctrl Snap"
                                     f"   Shift Precise   C Clamp {'on' if self.clamp else 'off'}"
                                     f"   U Preserve UVs {'on' if self.preserve_uv else 'off'}")

    def _rebuild(self, context):
        pass  # the rails don't depend on the axis any more: nothing to rebuild

    def _update(self, context):
        move_of = self._move_of(self.pivot_world)
        for r in self.rails:
            r.apply(move_of, self.clamp, self.slide_only)
        self._status(context)

    def modal(self, context, event):
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'}:
            return {'PASS_THROUGH'}
        if event.type == 'MOUSEMOVE' and not self.typed and self.mode == 'ROTATE':
            mouse = Vector((event.mouse_region_x, event.mouse_region_y))
            cur = mouse - self.pivot_2d
            if cur.length > 1e-6 and self.start_vec.length > 1e-6:
                a = math.atan2(self.start_vec.x * cur.y - self.start_vec.y * cur.x, self.start_vec.dot(cur))
                # counter-clockwise on screen turns the view-facing side counter-clockwise
                a = -a if self.axis == 'NONE' else a
                if event.ctrl:
                    a = math.radians(round(math.degrees(a) / 5.0) * 5.0)
                self.angle = a
                self._update(context)
            return {'RUNNING_MODAL'}
        if event.type == 'MOUSEMOVE' and not self.typed:
            mouse = Vector((event.mouse_region_x, event.mouse_region_y))
            f = (mouse - self.pivot_2d).length / self.start_dist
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
        elif event.value == 'PRESS':
            t = event.type
            digits = {'ZERO': "0", 'ONE': "1", 'TWO': "2", 'THREE': "3", 'FOUR': "4", 'FIVE': "5", 'SIX': "6",
                      'SEVEN': "7", 'EIGHT': "8", 'NINE': "9"}
            key = t[7:] if t.startswith('NUMPAD_') else t
            if key in digits or t in {'PERIOD', 'NUMPAD_PERIOD'}:
                self.typed += digits.get(key, ".")
            elif t == 'BACK_SPACE' and self.typed:
                self.typed = self.typed[:-1]
            elif t in {'MINUS', 'NUMPAD_MINUS'}:
                self.typed = self.typed[1:] if self.typed.startswith("-") else "-" + self.typed
            elif t in {'X', 'Y', 'Z'}:
                self.axis = 'NONE' if self.axis == t else t
                self._rebuild(context)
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
                self.start_vec = Vector((event.mouse_region_x, event.mouse_region_y)) - self.pivot_2d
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
                    if self.mode == 'ROTATE':
                        self.angle = math.radians(value)
                    else:
                        self.factor = value
                except ValueError:
                    pass
            self._update(context)
        return {'RUNNING_MODAL'}


def register():
    bpy.utils.register_class(KEYOPS_OT_slide_scale)


def unregister():
    bpy.utils.unregister_class(KEYOPS_OT_slide_scale)
