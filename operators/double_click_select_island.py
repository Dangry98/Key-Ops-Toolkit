import math
import bpy
import bpy.types
import bmesh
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
                bpy.ops.uv.select_linked_pick(
                    'INVOKE_DEFAULT',
                    deselect=self.deselect,
                    extend=self.extend
                )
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

_ALL_THROUGH = {'POLES', 'TRIS', 'NGONS'}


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


def _next_loop_edge(v, e, through=_ALL_THROUGH, max_angle=0.872665):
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
        return border[0] if len(border) == 1 else None

    if valence == 4 and sizes == {4} and len(faces) == 4:
        opposite = [x for x in others if not set(x.link_faces) & set(e.link_faces)]
        if len(opposite) == 1:
            return opposite[0]

    if 3 in sizes and 'TRIS' not in through:
        return None
    if any(s > 4 for s in sizes) and 'NGONS' not in through:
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


def full_loop(start, through=_ALL_THROUGH, max_angle=0.872665, delimit=frozenset()):
    """Every edge of the loop through `start`, walking both ways until it closes or nothing carries on."""
    state = _edge_state(start, delimit)
    loop, seen = [start], {start}
    for v0 in start.verts:
        e, v = start, v0
        while True:
            nxt = _next_loop_edge(v, e, through, max_angle)
            if nxt is None or nxt in seen or _edge_state(nxt, delimit) != state:
                break
            seen.add(nxt)
            loop.append(nxt)
            e, v = nxt, nxt.other_vert(v)
    return loop


def full_ring(start, through=_ALL_THROUGH, delimit=frozenset()):
    """Every edge of the ring through `start`: across each quad (and even-sided n-gon) to the opposite edge."""
    state = _edge_state(start, delimit)
    ring, seen = [start], {start}
    for f0 in start.link_faces:
        e, f = start, f0
        while True:
            n = len(f.verts)
            if n % 2 or (n > 4 and 'NGONS' not in through):
                break
            loops = list(f.loops)
            i = next(i for i, loop in enumerate(loops) if loop.edge is e)
            opp = loops[(i + n // 2) % n].edge
            if opp in seen or _edge_state(opp, delimit) != state:
                break
            seen.add(opp)
            ring.append(opp)
            nxt = [x for x in opp.link_faces if x is not f]
            if len(nxt) != 1:
                break
            e, f = opp, nxt[0]
    return ring


class SelectEdgeLoop(bpy.types.Operator):
    """Double click an edge (edge select mode): select its whole loop, carrying on through poles, triangles and
    n-gons where Blender's loop select stops"""
    bl_idname = "keyops.select_edge_loop"
    bl_label = "Select Full Loop"
    bl_description = "Select the whole edge loop or ring of the active edge, through poles, triangles and n-gons"
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    mode: bpy.props.EnumProperty(
        name="Mode",
        items=[("LOOP", "Loop", "Select the edge loop"),
               ("RING", "Ring", "Select the edge ring")],
        default='LOOP', options={'SKIP_SAVE'}) # type: ignore
    through: bpy.props.EnumProperty(
        name="Through",
        description="Where the loop carries on instead of stopping",
        items=[("POLES", "Poles", "Carry on through vertices with more or fewer than four edges"),
               ("TRIS", "Triangles", "Carry on past triangles"),
               ("NGONS", "N-gons", "Carry on past n-gons")],
        default=_ALL_THROUGH, options={'ENUM_FLAG'}) # type: ignore
    max_angle: bpy.props.FloatProperty(
        name="Max Turn",
        description="Sharpest turn the loop takes where the topology doesn't say which way to go",
        subtype='ANGLE', min=0.0, max=math.radians(89.0), default=math.radians(50.0)) # type: ignore
    delimit: bpy.props.EnumProperty(
        name="Delimit",
        description="Stop where the edges change from the clicked edge",
        items=[("SEAM", "Seam", "Stop where the UV seam starts or ends"),
               ("SHARP", "Sharp", "Stop where the sharp marking starts or ends")],
        default=set(), options={'ENUM_FLAG'}) # type: ignore
    operation: bpy.props.EnumProperty(
        name="Then",
        description="Optional operation on the selected loop",
        items=[("NONE", "Nothing", "Only select the loop"),
               ("MARK_SEAM", "Mark Seam", "Mark the loop as a UV seam"),
               ("CLEAR_SEAM", "Clear Seam", "Clear UV seams on the loop"),
               ("MARK_SHARP", "Mark Sharp", "Mark the loop sharp"),
               ("CLEAR_SHARP", "Clear Sharp", "Clear sharp on the loop"),
               ("DISSOLVE", "Dissolve", "Dissolve the loop's edges")],
        default='NONE', options={'SKIP_SAVE'}) # type: ignore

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
        layout.use_property_split = True
        layout.row().prop(self, "mode", expand=True)
        layout.row().prop(self, "through", expand=True)
        if self.mode == 'LOOP':
            layout.prop(self, "max_angle")
        layout.row().prop(self, "delimit", expand=True)
        layout.prop(self, "operation")

    def execute(self, context):
        obj = context.edit_object
        bm = bmesh.from_edit_mesh(obj.data) if obj and obj.type == 'MESH' else None
        act = bm.select_history.active if bm else None
        if not isinstance(act, bmesh.types.BMEdge):
            # nothing picked by the first click: Blender's own loop select
            if bpy.ops.mesh.loop_select.poll():
                bpy.ops.mesh.loop_select('INVOKE_DEFAULT', extend=True, ring=self.mode == 'RING')
            return {'FINISHED'}

        through, delimit = set(self.through), set(self.delimit)
        if self.mode == 'RING':
            edges = full_ring(act, through, delimit)
        else:
            edges = full_loop(act, through, self.max_angle, delimit)

        for e in edges:
            e.select_set(True)
        bm.select_history.add(act)

        op = self.operation
        if op in {'MARK_SEAM', 'CLEAR_SEAM'}:
            for e in edges:
                e.seam = op == 'MARK_SEAM'
        elif op in {'MARK_SHARP', 'CLEAR_SHARP'}:
            for e in edges:
                e.smooth = op == 'CLEAR_SHARP'
        elif op == 'DISSOLVE':
            bmesh.ops.dissolve_edges(bm, edges=edges, use_verts=True, use_face_split=False)
            bm.select_flush_mode()

        bmesh.update_edit_mesh(obj.data, loop_triangles=op == 'DISSOLVE', destructive=op == 'DISSOLVE')
        return {'FINISHED'}
