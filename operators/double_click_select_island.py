import math
import bpy
import bpy.types
import bmesh
from mathutils import Vector
from ..utils.pref_utils import clear_registered_keymaps
from ..utils.utilities import BLENDER_VERSION

first_invoked = True
registered_double_click_select_island_keymaps = []

def register_double_click_select_island_keymaps():
    global registered_double_click_select_island_keymaps
    wm = bpy.context.window_manager

    km = wm.keyconfigs.addon.keymaps.new(name='Mesh', space_type='EMPTY')
    kmi = km.keymap_items.new('keyops.double_click_select_island', 'LEFTMOUSE', 'DOUBLE_CLICK')
    registered_double_click_select_island_keymaps.append((km, kmi))
    kmi = km.keymap_items.new('keyops.double_click_select_island', 'LEFTMOUSE', 'DOUBLE_CLICK', shift=True)
    kmi.properties.deselect = False
    registered_double_click_select_island_keymaps.append((km, kmi))
    kmi = km.keymap_items.new('keyops.double_click_select_island', 'LEFTMOUSE', 'DOUBLE_CLICK', ctrl=True)
    kmi.properties.deselect = True
    registered_double_click_select_island_keymaps.append((km, kmi))
    kmi = km.keymap_items.new('keyops.select_edge_loop', 'LEFTMOUSE', 'DOUBLE_CLICK')
    registered_double_click_select_island_keymaps.append((km, kmi))
    kmi = km.keymap_items.new('keyops.select_edge_loop', 'LEFTMOUSE', 'DOUBLE_CLICK', shift=True)
    registered_double_click_select_island_keymaps.append((km, kmi))

    km = wm.keyconfigs.addon.keymaps.new(name='UV Editor', space_type='EMPTY')
    kmi = km.keymap_items.new('keyops.double_click_select_island', 'LEFTMOUSE', 'DOUBLE_CLICK')
    registered_double_click_select_island_keymaps.append((km, kmi))
    kmi = km.keymap_items.new('keyops.double_click_select_island', 'LEFTMOUSE', 'DOUBLE_CLICK', shift=True)
    kmi.properties.extend = True
    registered_double_click_select_island_keymaps.append((km, kmi))
    kmi = km.keymap_items.new('keyops.double_click_select_island', 'LEFTMOUSE', 'DOUBLE_CLICK', ctrl=True)
    kmi.properties.deselect = True
    registered_double_click_select_island_keymaps.append((km, kmi))

    km = wm.keyconfigs.addon.keymaps.new(name='Curve', space_type='EMPTY')
    kmi = km.keymap_items.new('keyops.double_click_select_island', 'LEFTMOUSE', 'DOUBLE_CLICK')
    registered_double_click_select_island_keymaps.append((km, kmi))
    kmi = km.keymap_items.new('curve.select_linked', 'LEFTMOUSE', 'DOUBLE_CLICK', shift=True)
    registered_double_click_select_island_keymaps.append((km, kmi))
    kmi = km.keymap_items.new('curve.select_linked_pick', 'LEFTMOUSE', 'DOUBLE_CLICK', ctrl=True)
    kmi.properties.deselect = True
    registered_double_click_select_island_keymaps.append((km, kmi))

    km = wm.keyconfigs.addon.keymaps.new(name='Curves', space_type='EMPTY')
    kmi = km.keymap_items.new('curves.select_linked', 'LEFTMOUSE', 'DOUBLE_CLICK')
    registered_double_click_select_island_keymaps.append((km, kmi))

# Blender 5.2+ UV Select Linked can stop at seams, sharp edges and material borders
UV_DELIMIT = "delimit" in bpy.ops.uv.select_linked_pick.get_rna_type().properties.keys()


def _uv_edge_mode(context):
    """True in the UV Editor's edge select mode (with UV sync on, the mesh's edge-only mode)."""
    ts = context.tool_settings
    if ts.use_uv_select_sync:
        return tuple(ts.mesh_select_mode) == (False, True, False)
    return getattr(ts, "uv_select_mode", "") == 'EDGE'


# ---------------------------------------------------------------- UV Delimit for Blender before 5.2
# Blender's island pick runs as usual, then the part of the island past a seam / sharp edge / material
# border (seen from the clicked face) gets its selection from before the click back.

def _uv_same(a, b):
    return (a - b).length_squared < 1e-12


def _in_poly(p, pts):
    inside = False
    j = len(pts) - 1
    for i in range(len(pts)):
        a, b = pts[i], pts[j]
        if (a.y > p.y) != (b.y > p.y) and p.x < (b.x - a.x) * (p.y - a.y) / (b.y - a.y) + a.x:
            inside = not inside
        j = i
    return inside


def _uv_seed(faces, uv, loc):
    """The face under loc in UV space, else the one whose UV centre is nearest."""
    best, best_d = None, None
    for f in faces:
        pts = [l[uv].uv for l in f.loops]
        if _in_poly(loc, pts):
            return f
        c = sum(pts, pts[0] * 0) / len(pts)
        d = (c - loc).length_squared
        if best_d is None or d < best_d:
            best, best_d = f, d
    return best


def _uv_island(seed, uv, ok):
    """Faces UV-connected to seed through shared UV vertices, as Blender's islands are."""
    island, todo = {seed}, [seed]
    while todo:
        f = todo.pop()
        for l in f.loops:
            co = l[uv].uv
            for l2 in l.vert.link_loops:
                g = l2.face
                if g not in island and ok(g) and _uv_same(l2[uv].uv, co):
                    island.add(g)
                    todo.append(g)
    return island


def _uv_delimited_island(seed, uv, ok, delimit):
    """Faces reached from seed across UV-joined edges, never across a delimited edge."""
    island, todo = {seed}, [seed]
    while todo:
        f = todo.pop()
        for l in f.loops:
            e = l.edge
            if ('SEAM' in delimit and e.seam) or ('SHARP' in delimit and not e.smooth):
                continue
            for l2 in e.link_loops:
                g = l2.face
                if g is f or g in island or not ok(g):
                    continue
                if 'MATERIAL' in delimit and g.material_index != f.material_index:
                    continue
                # same UVs at both ends of the edge (l2 runs the other way round)
                if _uv_same(l2[uv].uv, l.link_loop_next[uv].uv) and _uv_same(l2.link_loop_next[uv].uv, l[uv].uv):
                    island.add(g)
                    todo.append(g)
    return island


def _uv_state(f, uv):
    if hasattr(f, "uv_select"):  # Blender 5.0+: UV selection on the mesh elements
        return (f.uv_select, [(l.uv_select_vert, l.uv_select_edge) for l in f.loops])
    return (None, [(l[uv].select, l[uv].select_edge) for l in f.loops])


def _uv_state_set(f, uv, state):
    fs, loops = state
    if fs is not None:
        f.uv_select = fs
        for l, (a, b) in zip(f.loops, loops):
            l.uv_select_vert, l.uv_select_edge = a, b
    else:
        for l, (a, b) in zip(f.loops, loops):
            l[uv].select, l[uv].select_edge = a, b


class UVDelimitFallback:
    """Snapshot before Blender's island pick, trim after it."""

    def __init__(self, context, delimit):
        self.obj = context.edit_object
        self.delimit = set(delimit)
        self.sync = context.tool_settings.use_uv_select_sync
        bm = bmesh.from_edit_mesh(self.obj.data)
        self.uv = bm.loops.layers.uv.active
        if self.uv is None:
            return
        bm.faces.ensure_lookup_table()
        if self.sync:
            self.before = ({v.index for v in bm.verts if v.select}, {e.index for e in bm.edges if e.select},
                           {f.index for f in bm.faces if f.select})
        else:
            self.before = {f.index: _uv_state(f, self.uv) for f in bm.faces if f.select and not f.hide}

    def trim(self, loc):
        if self.uv is None:
            return
        bm = bmesh.from_edit_mesh(self.obj.data)
        uv = bm.loops.layers.uv.active
        sync = self.sync
        ok = (lambda f: not f.hide) if sync else (lambda f: not f.hide and f.select)
        seed = _uv_seed([f for f in bm.faces if ok(f)], uv, loc)
        if seed is None:
            return
        keep = _uv_delimited_island(seed, uv, ok, self.delimit)
        extra = _uv_island(seed, uv, ok) - keep
        if not extra:
            return
        if sync:
            verts, edges, faces = self.before
            kept_verts = {v for f in keep for v in f.verts}
            kept_edges = {e for f in keep for e in f.edges}
            for f in extra:
                f.select = f.index in faces
                for e in f.edges:
                    if e not in kept_edges:
                        e.select = e.index in edges
                for v in f.verts:
                    if v not in kept_verts:
                        v.select = v.index in verts
        else:
            for f in extra:
                if f.index in self.before:
                    _uv_state_set(f, uv, self.before[f.index])
        bmesh.update_edit_mesh(self.obj.data, loop_triangles=False, destructive=False)


class DoubleClickSelectIsland(bpy.types.Operator):
    bl_idname = "keyops.double_click_select_island"
    bl_label = "Select Linked"
    bl_description = "KeyOps: Select Linked (Double Click)"
    bl_options = {'REGISTER', 'UNDO'}

    extend: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE"}) # type: ignore
    deselect: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE"}) # type: ignore

    delimit: bpy.props.EnumProperty(
        name="Delimit",
        description="Limits selection by chosen criteria",
        items=[
            ("NORMAL", "Normal", ""),
            ("ANGLE", "Angle", ""),
            ("MATERIAL", "Material", ""),
            ("SEAM", "Seam", ""),
            ("SHARP", "Sharp", ""),
            ("UV", "UV", ""),
        ],
        default={'NORMAL'},
        options={'ENUM_FLAG'}  # <-- allow multiple selections
    ) # type: ignore

    uv_delimit: bpy.props.EnumProperty(
        name="Delimit",
        description="Delimit selection by",
        items=[("SEAM", "Seam", "Delimit selection at seams"),
               ("SHARP", "Sharp", "Delimit selection at sharp edges"),
               ("MATERIAL", "Material", "Delimit selection at material borders")],
        default=set(), options={'ENUM_FLAG'}) # type: ignore
    # where the UV Editor was double clicked, in UV space, so Adjust Last Operation picks the same island again
    location: bpy.props.FloatVectorProperty(size=2, options={'SKIP_SAVE', 'HIDDEN'}) # type: ignore

    index: bpy.props.IntProperty(default=0, options={"SKIP_SAVE"}) # type: ignore
    object_index: bpy.props.IntProperty(default=0, options={"SKIP_SAVE"}) # type: ignore

    angle: bpy.props.FloatProperty(
        name="Angle",
        subtype="ANGLE",
        min=0,
        max=3.14159,
        default=0.0174533
    ) # type: ignore

    @classmethod
    def poll(cls, context):
        # Only bound in the Mesh, UV Editor, Curve and Curves keymaps, all edit-mode
        if context.object is None or context.area is None or context.mode not in {'EDIT_MESH', 'EDIT_CURVE', 'EDIT_CURVES'}:
            return False
        # in the 3D View in edge-only select mode a double click selects a full edge loop instead (SelectEdgeLoop)
        if context.mode == 'EDIT_MESH' and context.area.type == 'VIEW_3D' \
                and tuple(context.tool_settings.mesh_select_mode) == (False, True, False):
            return False
        return True

    def invoke(self, context, event):
        global first_invoked

        if event.shift:
            self.extend = True
        if event.ctrl:
            self.deselect = True

        obj = context.object

        if context.area.type == 'IMAGE_EDITOR' and context.region and context.region.type == 'WINDOW':
            self.location = context.region.view2d.region_to_view(event.mouse_region_x, event.mouse_region_y)

        if context.area.type != 'IMAGE_EDITOR' and obj.type == "MESH":
            first_invoked = True

            delimit_set = set(self.delimit)
            if "ANGLE" not in delimit_set:
                bpy.ops.mesh.select_linked_pick(
                    'INVOKE_DEFAULT',
                    deselect=self.deselect,
                    delimit=delimit_set
                )
            else:
                # Handle ANGLE specially
                ob = context.edit_object
                me = ob.data
                bm = bmesh.from_edit_mesh(me)
                original_selection = {f.index for f in bm.faces if f.select}

                bpy.ops.mesh.select_linked_pick(
                    'INVOKE_DEFAULT',
                    deselect=self.deselect,
                    delimit={"NORMAL"}
                )

                # Reset to original selection
                bm = bmesh.from_edit_mesh(me)
                for f in bm.faces:
                    f.select = f.index in original_selection
                bmesh.update_edit_mesh(me)

            # Capture Blender reports for index tracking
            message = ""
            if BLENDER_VERSION >= (5, 2, 0):
                if bpy.context.window_manager.reports:
                    r = bpy.context.window_manager.reports[-1]
                    message = r.message
            else:
                def get_latest_reports():
                    original_area = bpy.context.area.type
                    bpy.context.area.type = 'INFO'
                    bpy.ops.info.select_all(action='SELECT')
                    bpy.ops.info.report_copy()
                    bpy.context.area.type = original_area
                    return bpy.context.window_manager.clipboard

                message = ""
                messages = get_latest_reports()
                if messages:
                    message = messages.splitlines()[-1]

            if message:
                for m in message.split(","):
                    if "object_index" in m:
                        self.object_index = int(m.split("=")[-1].replace(")", ""))
                    if "index" in m:
                        self.index = int(m.split("=")[-1].replace(")", ""))

        return self.execute(context)

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True

        if context.area and context.area.type == 'IMAGE_EDITOR':
            # the UV ops' own options, drawn like Blender's UV Select Linked / Select Loop panels
            layout.use_property_decorate = False
            layout.prop(self, "extend")
            if not _uv_edge_mode(context):
                layout.prop(self, "deselect")
                layout.prop(self, "uv_delimit")  # Blender's own from 5.2, Key Ops' stand-in before
            return

        if context.object.type == 'MESH' and context.edit_object:
            if "ANGLE" in self.delimit:
                if not context.tool_settings.mesh_select_mode[2]:
                    layout.label(text="Only works in Face Mode", icon="ERROR")
                else:
                    layout.prop(self, "deselect")
                    layout.prop(self, "angle")
            else:
                layout.prop(self, "deselect")

            layout.prop(self, "delimit", expand=True)

    def execute(self, context):
        global first_invoked
        obj = context.active_object

        if obj and obj.type == 'MESH':
            if context.area.type == 'IMAGE_EDITOR':
                loc = tuple(self.location)
                if _uv_edge_mode(context):  # edge mode: the UV edge loop instead of the island
                    bpy.ops.uv.select_loop(extend=self.extend, location=loc)
                    return {'FINISHED'}
                kwargs = dict(deselect=self.deselect, extend=self.extend, location=loc)
                fallback = None
                if UV_DELIMIT:
                    kwargs["delimit"] = set(self.uv_delimit)
                elif self.uv_delimit:
                    fallback = UVDelimitFallback(context, self.uv_delimit)
                bpy.ops.uv.select_linked_pick(**kwargs)
                if fallback:
                    fallback.trim(Vector(loc))
                return {'FINISHED'}

            delimit_set = set(self.delimit)
            if "ANGLE" not in delimit_set:
                if not first_invoked:
                    bpy.ops.mesh.select_linked_pick(
                        'INVOKE_DEFAULT',
                        deselect=self.deselect,
                        delimit=delimit_set,
                        index=self.index,
                        object_index=self.object_index
                    )
            else:
                if self.deselect or self.extend:
                    ob = context.edit_object
                    me = ob.data
                    bm = bmesh.from_edit_mesh(me)

                    original_selection = {f.index for f in bm.faces if f.select}
                    active_face = next(
                        (f for f in reversed(bm.select_history) if isinstance(f, bmesh.types.BMFace)),
                        None
                    )

                    if not active_face:
                        return {'FINISHED'}

                    for f in bm.faces:
                        f.select = False
                    active_face.select = True

                bpy.ops.mesh.faces_select_linked_flat(sharpness=self.angle)

                if self.deselect or self.extend:
                    bm = bmesh.from_edit_mesh(context.edit_object.data)
                    new_selection = {f.index for f in bm.faces if f.select}

                    if self.deselect:
                        final_selection = original_selection - new_selection
                    elif self.extend:
                        final_selection = original_selection | new_selection
                    else:
                        final_selection = new_selection

                    for f in bm.faces:
                        f.select = f.index in final_selection

            first_invoked = False

        elif obj and obj.type == 'CURVE' and bpy.ops.curve.select_linked_pick.poll():
            bpy.ops.curve.select_linked_pick('INVOKE_DEFAULT')
        elif obj and obj.type == 'CURVES' and "select_linked_pick" in dir(bpy.ops.curves) and bpy.ops.curves.select_linked_pick.poll():
            bpy.ops.curves.select_linked_pick('INVOKE_DEFAULT')

        return {'FINISHED'}
    
def register():
    bpy.utils.register_class(DoubleClickSelectIsland)
    bpy.utils.register_class(SelectEdgeLoop)
    register_double_click_select_island_keymaps()
def unregister():
    clear_registered_keymaps(registered_double_click_select_island_keymaps)
    bpy.utils.unregister_class(DoubleClickSelectIsland)
    bpy.utils.unregister_class(SelectEdgeLoop)



# ---------------------------------------------------------------- full edge loop / ring

_ALL_THROUGH = {'POLES', 'TRIS'}  # n-gons: Blender's own loop select already carries on past them


def _native_delimit():
    """Blender 5.2+ loop select can stop at seams, sharp edges, n-gons and corners by itself."""
    return ("select_edge_loop_multi" in dir(bpy.ops.mesh) and
            "delimit_edge_loop" in bpy.ops.mesh.select_edge_loop_multi.get_rna_type().properties.keys())


NATIVE_DELIMIT = _native_delimit()
if NATIVE_DELIMIT:  # the same choices and defaults as Blender's own loop select
    _DELIMIT_ITEMS = [(p.identifier, p.name, p.description) for p in
                      bpy.ops.mesh.select_edge_loop_multi.get_rna_type().properties["delimit_edge_loop"].enum_items]
    _DELIMIT_DEFAULT = set(bpy.ops.mesh.select_edge_loop_multi.get_rna_type().properties["delimit_edge_loop"].default_flag)
else:  # older Blender: the same options, done by Key Ops (trim_chain, _border_stop)
    _DELIMIT_ITEMS = [
        ("SEAM", "Seam", "Delimit edge loop selection at seams"),
        ("SHARP", "Sharp", "Delimit edge loop selection at sharp edges"),
        ("NGONS", "N-gons", "Stop boundary selection at n-gons"),
        ("INNER_CORNERS", "Inner Corners", "Stop boundary selection at vertices with more than three edges"),
        ("OUTER_CORNERS", "Outer Corners",
         "Stop boundary selection at vertices with two edges when they share a face that is not an n-gon")]
    _DELIMIT_DEFAULT = {'NGONS', 'OUTER_CORNERS'}


def _border_stop(v, nxt, delimit):
    """True when a border loop arriving at v must not go on to the border edge nxt (N-gons / corners)."""
    if 'INNER_CORNERS' in delimit and len(v.link_edges) > 3:
        return True
    if 'OUTER_CORNERS' in delimit and len(v.link_edges) == 2 and any(len(f.verts) <= 4 for f in v.link_faces):
        return True
    if 'NGONS' in delimit and any(len(f.verts) > 4 for f in nxt.link_faces):
        return True
    return False


def _fan(v, e):
    """The edges around an interior manifold vertex v in fan order, starting at e; None when v is not one."""
    if v.is_boundary or not all(x.is_manifold for x in v.link_edges):
        return None
    order, cur, prev_face = [e], e, None
    for _ in range(len(v.link_edges)):
        faces = [f for f in cur.link_faces if f is not prev_face]
        if not faces:
            return None
        f = faces[0]
        nxt = None
        for loop in f.loops:
            if loop.vert is v:
                a, b = loop.edge, loop.link_loop_prev.edge
                nxt = b if a is cur else a
                break
        if nxt is None:
            return None
        if nxt is e:
            break
        order.append(nxt)
        cur, prev_face = nxt, f
    return order if len(order) == len(v.link_edges) else None


def _tangent(d, n):
    """d flattened onto the plane with normal n, so the surface's curve doesn't count as a turn."""
    if n.length > 1e-9:
        d = d - n * d.dot(n)
    return d.normalized() if d.length > 1e-12 else None


def _next_loop_edge(v, e, through=_ALL_THROUGH, max_angle=0.872665, delimit=frozenset()):
    """The edge that carries a loop on from edge e through vertex v, or None where the loop ends.

    Plain grid vertex (four quads): the opposite edge. Border: the next border edge. Even poles whose
    faces are all quads or all triangles (a UV sphere's pole): the edge half way round the fan. Anywhere
    else (odd poles, triangles, n-gons): the straightest edge within max_angle, measured flat on the
    surface, never one that turns a corner of a triangle or quad next to e."""
    others = [x for x in v.link_edges if x is not e]
    if not others:
        return None
    faces = list(v.link_faces)
    sizes = {len(f.verts) for f in faces}
    valence = len(v.link_edges)

    if e.is_boundary:  # a border: follow the border, whatever its shape
        border = [x for x in others if x.is_boundary]
        if len(border) != 1:
            return None
        return None if _border_stop(v, border[0], delimit) else border[0]

    if valence == 4 and sizes == {4} and len(faces) == 4:
        opposite = [x for x in others if not set(x.link_faces) & set(e.link_faces)]
        if len(opposite) == 1:
            return opposite[0]

    if 3 in sizes and 'TRIS' not in through:
        return None
    if sizes == {4} and valence != 4 and 'POLES' not in through:
        return None

    if valence % 2 == 0 and sizes in ({4}, {3}):
        fan = _fan(v, e)
        if fan:
            return fan[valence // 2]

    d_in = _tangent(v.co - e.other_vert(v).co, v.normal)
    if d_in is None:
        return None
    corner = {f for f in e.link_faces if len(f.verts) <= 4}  # an edge sharing one of these turns a corner
    best, best_dot = None, math.cos(max_angle)
    for x in others:
        if corner & set(x.link_faces):
            continue
        d = _tangent(x.other_vert(v).co - v.co, v.normal)
        if d is None:
            continue
        dot = d_in.dot(d)
        if dot > best_dot:
            best, best_dot = x, dot
    return best


def _edge_state(e, delimit):
    return (e.seam if 'SEAM' in delimit else None, (not e.smooth) if 'SHARP' in delimit else None)


def _crosses_delimit(v, state, delimit):
    """True when v touches a seam (or sharp edge) that the loop would cross: only checked for the markings
    the clicked edge doesn't have, since a loop started on a seam follows the seam instead."""
    seam, sharp = state
    for x in v.link_edges:
        if seam is False and x.seam:
            return True
        if sharp is False and not x.smooth:
            return True
    return False


def full_loop(start, through=_ALL_THROUGH, max_angle=0.872665, delimit=frozenset()):
    """Every edge of the loop through `start`, walking both ways until it closes or nothing carries on.

    Delimit: a loop started on an unmarked edge stops where it meets a seam / sharp edge; one started on
    a marked edge only follows edges with the same marking."""
    state = _edge_state(start, delimit)
    loop, seen = [start], {start}
    for v0 in start.verts:
        e, v = start, v0
        while True:
            if delimit and _crosses_delimit(v, state, delimit):
                break
            nxt = _next_loop_edge(v, e, through, max_angle, delimit)
            if nxt is None or nxt in seen or _edge_state(nxt, delimit) != state:
                break
            seen.add(nxt)
            loop.append(nxt)
            e, v = nxt, nxt.other_vert(v)
    return loop


def blender_loop(obj, act_index, delimit=None):
    """The edges of Blender's own loop select through edge act_index, leaving the rest of the selection as it
    was. Blender's multi loop operator works on the selection, so it runs on that one edge alone."""
    bpy.ops.mesh.select_all(action='DESELECT')
    bm = bmesh.from_edit_mesh(obj.data)
    bm.edges.ensure_lookup_table()
    bm.edges[act_index].select_set(True)
    bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
    if NATIVE_DELIMIT and delimit is not None:
        bpy.ops.mesh.select_edge_loop_multi(delimit_edge_loop=set(delimit))
    elif bpy.app.version >= (5, 1, 0) and "select_edge_loop_multi" in dir(bpy.ops.mesh):
        bpy.ops.mesh.select_edge_loop_multi()
    else:
        bpy.ops.mesh.loop_multi_select(ring=False)
    bm = bmesh.from_edit_mesh(obj.data)
    return [e for e in bm.edges if e.select]


def trim_chain(start, edges, delimit):
    """The part of the loop `edges` around `start` inside the delimit: no seam / sharp crossing (see full_loop)
    and, on borders, no n-gon or corner past which Blender 5.2's loop select stops."""
    state = _edge_state(start, delimit)
    pool = set(edges)
    out, seen = [start], {start}
    for v0 in start.verts:
        e, v = start, v0
        while True:
            if _crosses_delimit(v, state, delimit):
                break
            nxt = [x for x in v.link_edges if x in pool and x is not e]
            if len(nxt) != 1 or nxt[0] in seen or _edge_state(nxt[0], delimit) != state:
                break
            if e.is_boundary and nxt[0].is_boundary and _border_stop(v, nxt[0], delimit):
                break
            e = nxt[0]
            seen.add(e)
            out.append(e)
            v = e.other_vert(v)
    return out


class SelectEdgeLoop(bpy.types.Operator):
    """Double click an edge (edge select mode): select its whole loop, carrying on through poles, triangles and
    n-gons where Blender's loop select stops"""
    bl_idname = "keyops.select_edge_loop"
    bl_label = "Select Edge Loop"
    bl_description = "Select the edge loop of the active edge; Full Loop carries it on through poles, triangles and n-gons"
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    full: bpy.props.BoolProperty(
        name="Full Loop",
        description="Carry the loop on where Blender's loop select stops. Off: Blender's own loop select",
        default=False) # type: ignore
    through: bpy.props.EnumProperty(
        name="Through",
        description="Where the loop carries on instead of stopping",
        items=[("POLES", "Poles", "Carry on through vertices with more or fewer than four edges"),
               ("TRIS", "Triangles", "Carry on past triangles")],
        default=_ALL_THROUGH, options={'ENUM_FLAG'}) # type: ignore
    max_angle: bpy.props.FloatProperty(
        name="Max Angle",
        description="Sharpest turn the loop takes where the topology doesn't say which way to go",
        subtype='ANGLE', min=0.0, max=math.radians(89.0), default=math.radians(50.0)) # type: ignore
    delimit: bpy.props.EnumProperty(
        name="Delimit",
        description="Where the loop stops (started on a seam or sharp edge, it follows that marking)",
        items=_DELIMIT_ITEMS, default=_DELIMIT_DEFAULT, options={'ENUM_FLAG'}) # type: ignore

    @classmethod
    def poll(cls, context):
        return (
            context.active_object and
            context.active_object.type == 'MESH' and
            context.mode == 'EDIT_MESH' and
            context.scene.tool_settings.mesh_select_mode[1] and
            context.area is not None
        )

    def draw(self, context):
        layout = self.layout
        # Key Ops' additions on top, then Blender's own Loop Select panel unchanged, all drawn Blender's way
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.prop(self, "full")
        col = layout.column()
        col.active = self.full
        col.prop(self, "through")
        col.prop(self, "max_angle")
        layout.prop(self, "delimit")

    def execute(self, context):
        obj = context.edit_object
        bm = bmesh.from_edit_mesh(obj.data) if obj and obj.type == 'MESH' else None
        act = bm.select_history.active if bm else None
        if not isinstance(act, bmesh.types.BMEdge):
            # nothing picked by the first click: Blender's own loop select
            if bpy.ops.mesh.loop_select.poll():
                bpy.ops.mesh.loop_select('INVOKE_DEFAULT', extend=True)
            return {'FINISHED'}

        delimit = set(self.delimit)
        if self.full:
            edges = full_loop(act, set(self.through), self.max_angle, delimit)
        else:
            bm.edges.ensure_lookup_table()
            before = [e.index for e in bm.edges if e.select]
            act_index = act.index
            edges = blender_loop(obj, act_index, delimit)
            bm = bmesh.from_edit_mesh(obj.data)
            bm.edges.ensure_lookup_table()
            act = bm.edges[act_index]
            if delimit and not NATIVE_DELIMIT:
                edges = trim_chain(act, edges, delimit)
            for e in bm.edges:
                e.select_set(False)
            for i in before:
                bm.edges[i].select_set(True)

        for e in edges:
            e.select_set(True)
        bm.select_history.add(act)
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
        return {'FINISHED'}
