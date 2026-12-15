"""Face Trim: a live trim over the selected faces.

Marks the selected faces in a boolean face attribute on the source and adds a new object whose Geometry Nodes
modifier ("Face Trim", resources/node_groups.blend, built by scripts/build_node_groups.py) reads that attribute:
an exact copy of the marked faces lifted by Offset, plus a wall of Width running from the copy's whole border
over the faces beside it, with trim sheet UVs in one row. A sibling of Live Edge Trim.
"""
import bpy
from bpy.props import BoolProperty, FloatProperty

FACE_TRIM_GROUP = "Face Trim"  # resources/node_groups.blend
FACE_TRIM_MOD = "Face Trim"
ATTR_PREFIX = "keyops_face_trim"


def face_trim_group():
    """The Face Trim group for a new trim: the file's own when it's this add-on's build, else a fresh copy from
    resources/ (an older one is renamed and left to the trims that use it, so they keep working as they were)."""
    from ..utils.node_groups import get_node_group
    from .edge_trim import LIVE_BUILD  # (one fingerprint for every group the build script makes)
    group = bpy.data.node_groups.get(FACE_TRIM_GROUP)
    if group is not None and LIVE_BUILD is not None and group.get("keyops_build") != LIVE_BUILD:
        group.name = FACE_TRIM_GROUP + " (older)"
    return get_node_group(FACE_TRIM_GROUP)


def face_select_mode(context):
    return context.mode == 'EDIT_MESH' and context.tool_settings.mesh_select_mode[2]


def free_attribute_name(me, prefix=ATTR_PREFIX):
    n = 1
    while f"{prefix}_{n}" in me.attributes:
        n += 1
    return f"{prefix}_{n}"


class KEYOPS_OT_face_trim(bpy.types.Operator):
    """Make a live trim over the selected faces: a new object with a copy of the faces lifted off the surface and
    a wall from their border over the faces beside them, with trim sheet UVs. Updates whenever the mesh changes;
    every setting stays editable in its modifier"""
    bl_idname = "keyops.face_trim"
    bl_label = "Make Face Trim"
    bl_options = {'REGISTER', 'UNDO'}

    width: FloatProperty(name="Width", default=0.05, min=0.0, soft_max=1.0, subtype='DISTANCE',
                         description="How far the wall runs from the faces' border over the faces beside them, "
                                     "in metres") # type: ignore
    offset: FloatProperty(name="Offset", default=0.002, min=0.0, soft_max=0.1, subtype='DISTANCE',
                          description="Gap between the trim and the surface, in metres") # type: ignore
    flat_borders: BoolProperty(name="Wall on Flat Borders", default=True,
                               description="Also run the wall where the faces beside the selection carry on flat "
                                           "(like the trim's open ends); off: no wall there") # type: ignore

    @classmethod
    def poll(cls, context):
        obj = context.edit_object
        return obj is not None and obj.type == 'MESH' and face_select_mode(context)

    def invoke(self, context, event):
        from ..utils.node_groups import load_before_redo
        load_before_redo(FACE_TRIM_GROUP, load=face_trim_group)
        return self.execute(context)

    def execute(self, context):
        from .toolkit_panel import set_gn_input
        src = context.edit_object
        if src.data.total_face_sel == 0:
            self.report({'WARNING'}, "Select the faces to put the trim on")
            return {'CANCELLED'}
        try:
            group = face_trim_group()  # before anything changes: nothing to undo if it's missing
        except (KeyError, OSError) as e:
            self.report({'ERROR'}, f"Face Trim: {e}")
            return {'CANCELLED'}
        bpy.ops.object.mode_set(mode='OBJECT')  # attributes are written in Object Mode
        try:
            return self._make(context, src, group, set_gn_input)
        finally:
            if context.mode != 'EDIT_MESH':
                bpy.ops.object.mode_set(mode='EDIT')  # keep editing: the trim follows

    def _make(self, context, src, group, set_gn_input):
        me = src.data
        name = free_attribute_name(me)
        attr = me.attributes.new(name=name, type='BOOLEAN', domain='FACE')
        flags = [False] * len(me.polygons)
        me.polygons.foreach_get("select", flags)
        attr.data.foreach_set("value", flags)
        trim_me = bpy.data.meshes.new(f"{src.name}_FaceTrim")
        trim = bpy.data.objects.new(f"{src.name}_FaceTrim", trim_me)
        for coll in src.users_collection:
            coll.objects.link(trim)
        mod = trim.modifiers.new(FACE_TRIM_MOD, 'NODES')
        mod.node_group = group
        set_gn_input(mod, "Source", src)
        set_gn_input(mod, "Face Attribute", name)
        set_gn_input(mod, "Width", self.width)
        set_gn_input(mod, "Offset", self.offset)
        set_gn_input(mod, "Wall on Flat Borders", self.flat_borders)
        # the trim gets the source's material (its active one, else its first), and a slot for it
        mat = src.active_material or next((m for m in me.materials if m is not None), None)
        if mat is not None:
            set_gn_input(mod, "Material", mat)
            trim_me.materials.append(mat)
        mod.show_group_selector = False
        self.report({'INFO'}, f"Face trim on {trim.name} (faces marked as {name})")
        return {'FINISHED'}


def register():
    bpy.utils.register_class(KEYOPS_OT_face_trim)


def unregister():
    bpy.utils.unregister_class(KEYOPS_OT_face_trim)
