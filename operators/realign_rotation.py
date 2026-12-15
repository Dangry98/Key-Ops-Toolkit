"""Re-Align Rotation: give an object back a rotation that matches its shape.

When an object's rotation has been applied (frozen), its mesh sits turned inside an unrotated object: the
bounding box is loose and rotating it along its own axes is awkward. This finds the orientation the shape
really has and turns the object to it, while the mesh is turned back the other way, so nothing moves in the
scene: only the object's axes (and its rotation values) change.

The orientation comes from the selected faces (their normal is up, their longest edge is X), or, without a
selection, from the mesh's mirror plane (plus a second one square to it, or the main direction of its edges)
when it is mirrored, else from the tightest box around the mesh, snapped to its largest flat area. A mirrored
organic mesh (a head) has no clear box, but its mirror plane is exact. The axis that was closest
to up stays up, so objects never end up upside down.

Transform (on by default) then clears the new rotation, so the object and its mesh turn straight along the world
axes around the origin. The new axes are drawn in the viewport for a moment, so the result is visible either way.
"""

import math
import time

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty
from mathutils import Matrix, Vector

from ..utils.geometry_math_utils import min_oriented_box


def _flat_area_normal(me):
    """The normal of the mesh's largest flat area (faces pointing the same way, by total area), or None."""
    groups = []
    for p in me.polygons:
        n = p.normal
        for g in groups:
            if g[0].dot(n) > 0.999:
                g[1] += p.area
                break
        else:
            groups.append([n.copy(), p.area])
    if not groups:
        return None
    n, area = max(groups, key=lambda g: g[1])
    total = sum(g[1] for g in groups)
    return n if total > 0 and area / total > 0.05 else None


def _orthonormal(z, x_hint):
    z = z.normalized()
    x = x_hint - z * x_hint.dot(z)
    if x.length < 1e-6:
        x = z.orthogonal()
    x.normalize()
    y = z.cross(x)
    return Matrix((x, y, z)).transposed()


def _from_selection(me):
    """Rotation (local space) from the selected faces: average normal up, longest selected edge along X."""
    faces = [p for p in me.polygons if p.select]
    if not faces:
        return None
    n = sum((p.normal * p.area for p in faces), Vector())
    area = sum(p.area for p in faces)
    if n.length < 0.1 * area or n.length < 1e-9:  # faces facing every way (a whole closed part): no up
        return None
    best, best_len = None, -1.0
    for p in faces:
        vs = [me.vertices[i].co for i in p.vertices]
        for i in range(len(vs)):
            d = vs[(i + 1) % len(vs)] - vs[i]
            if d.length > best_len:
                best, best_len = d, d.length
    return _orthonormal(n, best if best is not None else Vector((1, 0, 0)))


def _edge_dirs(me):
    """(unit direction, length) of every edge with a length."""
    out = []
    vs = me.vertices
    for e in me.edges:
        d = vs[e.vertices[1]].co - vs[e.vertices[0]].co
        ln = d.length
        if ln > 1e-9:
            out.append((d / ln, ln))
    return out


def _edge_alignment(edges, n):
    """Share of the edge length that runs along n or square to it (within about 2 degrees)."""
    total = sum(ln for _d, ln in edges)
    if total <= 0:
        return 0.0
    good = sum(ln for d, ln in edges if abs(d.dot(n)) > 0.9994 or abs(d.dot(n)) < 0.035)
    return good / total


def _mirror_normals(me, edges):
    """The normals of the mesh's mirror planes (left/right symmetry), best first, or []. Modeled objects are
    very often mirrored, and that plane is exact even where the outline is uneven (a head, a car). When several
    planes fit (a box also mirrors across its diagonals), the ones the edges run along or across come first."""
    from mathutils.kdtree import KDTree
    pts = [v.co.copy() for v in me.vertices]
    n_pts = len(pts)
    if n_pts < 4:
        return []
    centre = sum(pts, Vector()) / n_pts  # a mirrored set of points has its centre on the mirror plane
    size = max((p - centre).length for p in pts)
    if size < 1e-9:
        return []
    tol = size * 1e-3
    tree = KDTree(n_pts)
    for i, p in enumerate(pts):
        tree.insert(p, i)
    tree.balance()

    def mirrors(n, sample):
        miss_left = max(1, len(sample) // 20)  # allow small one-sided details
        for p in sample:
            q = p - n * (2.0 * (p - centre).dot(n))
            if tree.find(q)[2] > tol:
                miss_left -= 1
                if miss_left <= 0:
                    return False
        return True

    step = max(1, n_pts // 64)
    sample = pts[::step]
    # the plane sends a point far from the centre to another point just as far: try pairs of such points
    dists = [(p - centre).length for p in pts]
    order = sorted(range(n_pts), key=lambda i: -dists[i])
    candidates = []
    for i0 in order[:3]:
        p0, d0 = pts[i0], dists[i0]
        for j in order:
            if dists[j] < d0 - tol:
                break
            if j == i0:
                continue
            n = pts[j] - p0
            if n.length < tol:
                continue
            n.normalize()
            if not any(abs(n.dot(m)) > 0.9999 for m in candidates):
                candidates.append(n)
            if len(candidates) > 200:
                break
    found = [n for n in candidates if mirrors(n, sample) and mirrors(n, pts)]
    return sorted(found, key=lambda n: -_edge_alignment(edges, n))


def _in_plane_axis(edges, n):
    """The direction square to n that most edges run along (or across), from a histogram of the edges'
    directions folded to 90 degrees, or None when the edges show no clear direction."""
    u = n.orthogonal().normalized()
    w = n.cross(u)
    res = 10  # bins per degree
    nb = 90 * res
    bins = [0.0] * nb
    flat = []
    for d, ln in edges:
        a, b = d.dot(u) * ln, d.dot(w) * ln
        pl = math.hypot(a, b)
        if pl < 1e-9:
            continue
        ang = math.degrees(math.atan2(b, a)) % 90.0
        bins[int(ang * res) % nb] += pl
        flat.append((ang, pl))
    total = sum(bins)
    if total <= 0:
        return None
    win = 2 * res  # look at +-2 degrees around each bin
    acc = sum(bins[i % nb] for i in range(-win, win + 1))
    best_i, best_acc = 0, acc
    for i in range(1, nb):
        acc += bins[(i + win) % nb] - bins[(i - win - 1) % nb]
        if acc > best_acc:
            best_i, best_acc = i, acc
    if best_acc < 2.0 * total * (2 * win + 1) / nb:  # not twice the average: no clear direction
        return None
    # refine: the busiest 0.1 degree bin near the peak, then the mean angle (on a 90 degree circle) close to it
    peak = max(range(best_i - win, best_i + win + 1), key=lambda i: bins[i % nb])
    centre_ang = (peak % nb + 0.5) / res
    sx = sy = 0.0
    for ang, pl in flat:
        if abs((ang - centre_ang + 45.0) % 90.0 - 45.0) <= 0.3:
            t = math.radians(ang * 4.0)
            sx += math.cos(t) * pl
            sy += math.sin(t) * pl
    best = math.atan2(sy, sx) / 4.0 if (sx or sy) else math.radians(centre_ang)
    return (u * math.cos(best) + w * math.sin(best)).normalized()


def _from_mirror(me):
    """Rotation (local space) from the mirror plane (one axis) and a second mirror plane square to it, or else
    the edges' main direction in it."""
    edges = _edge_dirs(me)
    normals = _mirror_normals(me, edges)
    if not normals:
        return None
    n = normals[0]
    square = [m for m in normals[1:] if abs(m.dot(n)) < 1e-3]
    d = square[0] if square else _in_plane_axis(edges, n)
    if d is None:
        return None
    return Matrix((n, d, n.cross(d))).transposed()


def _auto(me):
    """Rotation (local space) from the mirror plane when the mesh has one, else of the tightest box, with one
    axis snapped to the largest flat area."""
    pts = [v.co for v in me.vertices]
    if len(pts) < 2:
        return None
    rot = _from_mirror(me)
    if rot is not None:
        return rot
    _c, rot, _s = min_oriented_box(pts)
    axes = [rot.col[i].to_3d() for i in range(3)]
    flat = _flat_area_normal(me)
    if flat is not None:
        k = max(range(3), key=lambda i: abs(axes[i].dot(flat)))
        if abs(axes[k].dot(flat)) > math.cos(math.radians(10)):  # close: lock that axis exactly to the face
            sign = 1.0 if axes[k].dot(flat) > 0 else -1.0
            other = axes[(k + 1) % 3]
            r = _orthonormal(flat * sign, other)
            # put the snapped axis back in slot k
            cols = [r.col[0].to_3d(), r.col[1].to_3d(), r.col[2].to_3d()]
            order = {2: (0, 1, 2), 0: (2, 0, 1), 1: (1, 2, 0)}[k]
            axes = [cols[order[0]], cols[order[1]], cols[order[2]]]
    return Matrix(axes).transposed()


def _keep_upright(rot, current_world_rot):
    """Reorder / flip the box axes so the one closest to the object's current up (world Z) is Z and the one
    closest to its current X is X: the object turns as little as possible and never goes upside down."""
    axes = [rot.col[i].to_3d() for i in range(3)]
    world = [current_world_rot @ a for a in axes]
    up = Vector((0, 0, 1))
    z = max(range(3), key=lambda i: abs(world[i].dot(up)))
    zs = 1.0 if world[z].dot(up) >= 0 else -1.0
    cur_x = current_world_rot @ Vector((1, 0, 0))
    rest = [i for i in range(3) if i != z]
    x = max(rest, key=lambda i: abs(world[i].dot(cur_x)))
    xs = 1.0 if world[x].dot(cur_x) >= 0 else -1.0
    ax_z, ax_x = axes[z] * zs, axes[x] * xs
    return Matrix((ax_x, ax_z.cross(ax_x), ax_z)).transposed()


class KEYOPS_OT_realign_rotation(bpy.types.Operator):
    """Turn the object's axes to match its shape (after its rotation was applied), without moving the mesh.
    Uses the selected faces when there are any, else the mirror plane, or the tightest box and largest flat area"""
    bl_idname = "keyops.realign_rotation"
    bl_label = "Re-Align Rotation"
    bl_options = {'REGISTER', 'UNDO'}

    source: EnumProperty(name="From", default='AUTO', items=(
        ('AUTO', "Auto", "In Edit Mode the selected faces, if some are; otherwise the shape (mirror plane, or "
                         "tightest box and largest flat area)"),
        ('SHAPE', "Shape", "The mesh's mirror plane when it has one, else the tightest box around the mesh, "
                           "snapped to its largest flat area"),
        ('SELECTION', "Selected Faces", "Up is the selected faces' normal, X their longest edge (also from Object "
                                        "Mode: the faces last selected in Edit Mode)"))) # type: ignore
    turn: IntProperty(name="Turn", default=0, min=-3, max=3,
                      description="Turn the new axes around their up axis in 90 degree steps") # type: ignore
    flip: BoolProperty(name="Flip Up", default=False, description="Turn the new axes upside down") # type: ignore
    straighten: BoolProperty(name="Transform", default=True,
                             description="Also clear the new rotation, so the object turns straight along the "
                                         "world axes (its parent's axes when it has a parent). The mesh moves; "
                                         "the location stays") # type: ignore
    @classmethod
    def poll(cls, context):
        return context.mode in {'OBJECT', 'EDIT_MESH'} and any(o.type == 'MESH' for o in context.selected_objects)

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.prop(self, "source")
        layout.prop(self, "turn")
        layout.prop(self, "flip")
        layout.prop(self, "straighten")

    def execute(self, context):
        was_edit = context.mode == 'EDIT_MESH'
        if was_edit:
            bpy.ops.object.mode_set(mode='OBJECT')  # the selection and mesh are up to date in Object Mode
        # matrix_world is runtime data: right after an undo (which is how the Adjust Last Operation panel re-runs
        # this) it is identity until the scene is evaluated again. Evaluate first so the upright test reads the
        # real rotation
        context.view_layer.update()
        done, skipped = 0, 0
        seen = set()
        previewed = []
        for obj in [o for o in context.selected_objects if o.type == 'MESH']:
            me = obj.data
            if me in seen or obj.library or me.library:
                skipped += 1 if (obj.library or me.library) else 0
                continue
            seen.add(me)
            rot = None
            # Auto reads the face selection only in Edit Mode, where you can see it, and only when it is part of
            # the mesh (a fresh primitive has every face selected); Selected Faces reads it in any mode
            selected = sum(1 for p in me.polygons if p.select)
            if self.source == 'SELECTION' or (self.source == 'AUTO' and was_edit and 0 < selected < len(me.polygons)):
                rot = _from_selection(me)
            if rot is None and self.source in {'AUTO', 'SHAPE'}:
                rot = _auto(me)
            if rot is None:
                skipped += 1
                continue
            mw = obj.matrix_world
            loc, wrot, scale = mw.decompose()
            rot = _keep_upright(rot, wrot.to_matrix())
            if self.flip:
                rot = rot @ Matrix.Rotation(math.pi, 3, 'X')
            if self.turn:
                rot = rot @ Matrix.Rotation(math.radians(90 * self.turn), 3, 'Z')
            self._apply(context, obj, rot)
            previewed.append(obj)
            if obj.data is not me:  # it got its own mesh: the others still sharing the old one get their turn
                seen.discard(me)
            done += 1
        if was_edit:
            bpy.ops.object.mode_set(mode='EDIT')
        if not done:
            self.report({'WARNING'}, "Nothing to re-align (select mesh objects)")
            return {'CANCELLED'}
        _show_axes(context, previewed)
        msg = f"Re-aligned {done} object{'s' if done != 1 else ''}"
        self.report({'INFO'}, msg + (f", skipped {skipped}" if skipped else ""))
        return {'FINISHED'}

    def _apply(self, context, obj, rot):
        """Turn obj (and every object sharing its mesh) by rot in its own space; the mesh turns back."""
        me = obj.data
        users = [o for o in bpy.data.objects if o.data == me]
        sx, sy, sz = obj.scale
        uniform = abs(sx - sy) < 1e-6 and abs(sy - sz) < 1e-6
        r4 = rot.to_4x4()
        if not uniform:
            # a turn inside an unevenly scaled object would shear it: bake the scale into the mesh first. Objects
            # sharing the mesh with a different scale can't share the baked mesh: this one gets its own copy
            if any((Vector(o.scale) - Vector(obj.scale)).length > 1e-6 for o in users):
                obj.data = me = me.copy()
                users = [obj]
            s4 = Matrix.Diagonal((*obj.scale, 1.0))
            me.transform(s4)
            for o in users:
                for child in o.children:
                    child.matrix_parent_inverse = s4 @ child.matrix_parent_inverse
                o.scale = (1.0, 1.0, 1.0)
            context.view_layer.update()
        me.transform(r4.inverted())
        me.update()
        for o in users:
            # turn in the object's own space through matrix_basis (its saved location / rotation / scale), never
            # matrix_world: that one can be stale after an undo, and writing it back would reset the location
            o.matrix_basis = o.matrix_basis @ r4
            for child in o.children:
                child.matrix_parent_inverse = r4.inverted() @ child.matrix_parent_inverse
            if self.straighten:
                # clear the rotation (whatever the rotation mode), keeping location and scale: the object, its
                # mesh and its children turn straight around the origin
                loc, _rot, sca = o.matrix_basis.decompose()
                o.matrix_basis = Matrix.LocRotScale(loc, None, sca)


# Viewport preview: after a run, each object's new axes are drawn at its origin (X red, Y green, Z blue) for a
# moment and fade out, so the new directions are visible even when the mesh itself does not move
_PREVIEW_SECONDS = 2.5
_preview = {"handle": None, "lines": [], "start": 0.0}


def _show_axes(context, objects):
    if bpy.app.background:
        return
    context.view_layer.update()
    lines = []
    for obj in objects:
        mw = obj.matrix_world
        origin = mw.translation.copy()
        size = max(max(obj.dimensions) * 0.6, 0.1)
        rot = mw.to_3x3().normalized()
        for i, colour in enumerate(((1.0, 0.2, 0.32), (0.55, 0.86, 0.0), (0.16, 0.56, 1.0))):
            lines.append((origin, origin + rot.col[i] * size, colour))
    _preview["lines"] = lines
    _preview["start"] = time.perf_counter()
    if _preview["handle"] is None:
        _preview["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw_axes, (), 'WINDOW', 'POST_VIEW')
    if not bpy.app.timers.is_registered(_preview_tick):
        bpy.app.timers.register(_preview_tick, first_interval=0.03)
    _redraw_views()


def _redraw_views():
    wm = getattr(bpy.context, "window_manager", None)
    for window in (wm.windows if wm else ()):
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def _clear_preview():
    if _preview["handle"] is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_preview["handle"], 'WINDOW')
        except (ValueError, RuntimeError):
            pass
        _preview["handle"] = None
    _preview["lines"] = []


def _preview_tick():
    _redraw_views()
    if time.perf_counter() - _preview["start"] >= _PREVIEW_SECONDS:
        _clear_preview()
        _redraw_views()
        return None
    return 0.03


def _draw_axes():
    lines = _preview["lines"]
    if not lines:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    t = (time.perf_counter() - _preview["start"]) / _PREVIEW_SECONDS
    alpha = 1.0 if t < 0.6 else max(0.0, 1.0 - (t - 0.6) / 0.4)
    if alpha <= 0.0:
        return
    pos, col = [], []
    for a, b, c in lines:
        pos += [a, b]
        col += [(*c, alpha), (*c, alpha)]
    shader = gpu.shader.from_builtin('POLYLINE_SMOOTH_COLOR')
    batch = batch_for_shader(shader, 'LINES', {"pos": pos, "color": col})
    region = bpy.context.region
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    shader.bind()
    shader.uniform_float("viewportSize", (region.width, region.height) if region else (1.0, 1.0))
    shader.uniform_float("lineWidth", 3.0)
    batch.draw(shader)
    gpu.state.blend_set('NONE')


def register():
    bpy.utils.register_class(KEYOPS_OT_realign_rotation)


def unregister():
    if bpy.app.timers.is_registered(_preview_tick):
        bpy.app.timers.unregister(_preview_tick)
    _clear_preview()
    bpy.utils.unregister_class(KEYOPS_OT_realign_rotation)
