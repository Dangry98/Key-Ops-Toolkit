"""Curve helpers for the Q Menu: drag a curve's radius, and turn selected mesh edges into a curve."""
import bpy
from bpy.props import BoolProperty, FloatProperty
from ..utils.lazy_numpy import np


def _status(context, text):
    if context.workspace:
        context.workspace.status_text_set(text)


class KEYOPS_OT_curve_radius(bpy.types.Operator):
    """Drag to change the curve's thickness: in Object Mode its Bevel Depth, in Edit Mode the radius of the
    selected points"""
    bl_idname = "keyops.curve_radius"
    bl_label = "Curve Radius"
    bl_options = {'REGISTER', 'UNDO', 'GRAB_CURSOR', 'BLOCKING'}

    depth: FloatProperty(name="Depth", min=0.0, soft_max=10.0, subtype='DISTANCE', precision=4)  # type: ignore

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj is not None and obj.type == 'CURVE' and context.mode in ('OBJECT', 'EDIT_CURVE')

    def execute(self, context):
        for obj in self._curves(context):
            obj.data.bevel_depth = self.depth
        return {'FINISHED'}

    def _curves(self, context):
        sel = [o for o in context.selected_objects if o.type == 'CURVE']
        return sel or [context.active_object]

    def invoke(self, context, event):
        if context.mode == 'EDIT_CURVE':
            # Blender's own radius tool already works on the selected points (Alt S)
            return bpy.ops.transform.transform('INVOKE_DEFAULT', mode='CURVE_SHRINKFATTEN')
        self.start = {o.name: o.data.bevel_depth for o in self._curves(context)}
        self.base = context.active_object.data.bevel_depth
        self.x0 = event.mouse_x
        # pixels to metres: about a tenth of the object's size per 100 px, at least a millimetre
        size = max(max(context.active_object.dimensions), 0.01)
        self.per_px = size / 1000.0
        self.depth = self.base
        context.window_manager.modal_handler_add(self)
        self._update(context, event)
        return {'RUNNING_MODAL'}

    def _update(self, context, event):
        step = self.per_px * (0.1 if event.shift else 1.0)
        depth = max(0.0, self.base + (event.mouse_x - self.x0) * step)
        if event.ctrl:
            snap = 10 ** round(__import__("math").log10(max(depth, 1e-4))) / 10.0
            depth = round(depth / snap) * snap
        self.depth = depth
        self.execute(context)
        _status(context, f"Radius {depth:.4f}    LMB Confirm   RMB/Esc Cancel   Shift Precise   Ctrl Snap")

    def modal(self, context, event):
        if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
            self._update(context, event)
        elif event.type in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER', 'SPACE'} and event.value == 'PRESS':
            _status(context, None)
            return {'FINISHED'}
        elif event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            for obj in self._curves(context):
                if obj.name in self.start:
                    obj.data.bevel_depth = self.start[obj.name]
            _status(context, None)
            return {'CANCELLED'}
        elif event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}


def _selected_edge_chains(src):
    """The selected edges of a mesh in Edit Mode as chains of vertex indices: (indices, cyclic).
    Reads the mesh arrays in bulk (numpy) instead of walking every bmesh edge in Python."""
    src.update_from_editmode()
    me = src.data
    n_edges = len(me.edges)
    if n_edges == 0:
        return [], None
    sel = np.zeros(n_edges, dtype=bool)
    me.edges.foreach_get("select", sel)
    if not sel.any():
        return [], None
    ev = np.zeros(n_edges * 2, dtype=np.int32)
    me.edges.foreach_get("vertices", ev)
    pairs = ev.reshape(-1, 2)[sel]
    co = np.zeros(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)

    links = {}
    for a, b in pairs.tolist():
        links.setdefault(a, []).append(b)
        links.setdefault(b, []).append(a)
    used = set()

    def walk(start, nxt):
        chain = [start]
        prev, cur = start, nxt
        while True:
            used.add((prev, cur) if prev < cur else (cur, prev))
            chain.append(cur)
            if len(links[cur]) != 2:
                return chain, False  # an end or a branch
            step = next((v for v in links[cur] if ((cur, v) if cur < v else (v, cur)) not in used), None)
            if step is None:
                return (chain[:-1], True) if cur == start else (chain, False)
            prev, cur = cur, step

    chains = []
    # open chains first: they start at ends and branches
    for v, nbrs in links.items():
        if len(nbrs) != 2:
            for n in nbrs:
                if ((v, n) if v < n else (n, v)) not in used:
                    chains.append(walk(v, n))
    # what is left are closed loops
    for v, nbrs in links.items():
        for n in nbrs:
            if ((v, n) if v < n else (n, v)) not in used:
                chains.append(walk(v, n))
    return chains, co


def _chains_to_curve(name, chains, co):
    cu = bpy.data.curves.new(name, 'CURVE')
    cu.dimensions = '3D'
    for chain, cyclic in chains:
        if len(chain) < 2:
            continue
        spline = cu.splines.new('POLY')
        spline.points.add(len(chain) - 1)
        pts = np.ones((len(chain), 4), dtype=np.float32)
        pts[:, :3] = co[chain]
        spline.points.foreach_set("co", pts.ravel())
        spline.use_cyclic_u = cyclic
    return cu


class KEYOPS_OT_edges_to_curve(bpy.types.Operator):
    """Copy the selected edges into a new curve object (the mesh stays as it is), then drag its thickness"""
    bl_idname = "keyops.edges_to_curve"
    bl_label = "Edges to Curve"
    bl_options = {'REGISTER', 'UNDO'}

    stay_in_edit: BoolProperty(name="Stay in Edit Mode", default=False,
                               description="Keep editing the mesh instead of switching to the new curve")  # type: ignore
    depth: FloatProperty(name="Bevel Depth", default=1.0, min=0.0, soft_max=10.0, subtype='DISTANCE',
                         description="Give the new curve a round profile of this radius")  # type: ignore

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH'

    def execute(self, context):
        sources = [o for o in context.objects_in_mode_unique_data if o.type == 'MESH']
        made = []
        for src in sources:
            chains, co = _selected_edge_chains(src)
            if not chains:
                continue
            cu = _chains_to_curve(src.name + "_curve", chains, co)
            cu.bevel_depth = self.depth
            obj = bpy.data.objects.new(src.name + "_Curve", cu)
            for coll in src.users_collection:
                coll.objects.link(obj)
            # same parent as the mesh (bone parents too), and the same place in the world
            if src.parent is not None:
                obj.parent = src.parent
                obj.parent_type = src.parent_type
                if src.parent_type == 'BONE':
                    obj.parent_bone = src.parent_bone
                obj.matrix_parent_inverse = src.matrix_parent_inverse.copy()
                obj.matrix_basis = src.matrix_basis.copy()
            else:
                obj.matrix_world = src.matrix_world.copy()
            made.append(obj)
        if not made:
            self.report({'WARNING'}, "Select some edges first")
            return {'CANCELLED'}

        if not self.stay_in_edit:
            bpy.ops.object.mode_set(mode='OBJECT')
            for o in context.selected_objects:
                o.select_set(False)
            for obj in made:
                obj.select_set(True)
            context.view_layer.objects.active = made[0]
        self.report({'INFO'}, f"Made {len(made)} curve{'s' if len(made) > 1 else ''}")
        return {'FINISHED'}

    def invoke(self, context, event):
        """Make the curve, then drag its thickness right away (like Radius)."""
        result = self.execute(context)
        if result == {'FINISHED'} and not self.stay_in_edit and context.area and context.area.type == 'VIEW_3D':
            bpy.ops.keyops.curve_radius('INVOKE_DEFAULT')
        return result


classes = (KEYOPS_OT_curve_radius, KEYOPS_OT_edges_to_curve)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
