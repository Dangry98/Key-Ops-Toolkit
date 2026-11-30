import bpy.types
import math
from ..utils.pref_utils import get_icon
from ..utils.node_groups import get_node_group


# Stable hook points for other add-ons, keep them when editing this file:
# - draw_lod_panel(self, context, draw_header=False) draws into one box, and draws
#   props "lod_difference" with layout.prop: extra rows may be added right after it.
# - Each LOD gets a DECIMATE modifier named "Decimate". A hook may remove it and reduce the
#   mesh data itself, after setting props.apply_decimate_modifier to False.


def delete_small_faces_node_group():
    """Geometry Nodes group that deletes faces smaller than 'Max Face Size' (by area)."""
    tree = bpy.data.node_groups.new(type='GeometryNodeTree', name="Delete Small Faces")
    tree.is_modifier = True
    tree.interface.new_socket(name="Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    tree.interface.new_socket(name="Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    size = tree.interface.new_socket(name="Max Face Size", in_out='INPUT', socket_type='NodeSocketFloat')
    size.default_value = 0.0001
    size.min_value = 0.0
    nodes, links = tree.nodes, tree.links
    group_in = nodes.new("NodeGroupInput")
    group_out = nodes.new("NodeGroupOutput")
    group_out.is_active_output = True
    area = nodes.new("GeometryNodeInputMeshFaceArea")
    compare = nodes.new("FunctionNodeCompare")
    compare.data_type = 'FLOAT'
    compare.operation = 'LESS_THAN'
    delete = nodes.new("GeometryNodeDeleteGeometry")
    delete.domain = 'FACE'
    delete.mode = 'ALL'
    links.new(area.outputs["Area"], compare.inputs[0])
    links.new(group_in.outputs["Max Face Size"], compare.inputs[1])
    links.new(group_in.outputs["Geometry"], delete.inputs["Geometry"])
    links.new(compare.outputs["Result"], delete.inputs["Selection"])
    links.new(delete.outputs["Geometry"], group_out.inputs["Geometry"])
    return tree


def _max_face_size_id(tree):
    return next(item.identifier for item in tree.interface.items_tree
                if getattr(item, "in_out", "") == 'INPUT' and item.name == "Max Face Size")


def _base_name(name, suffix):
    """Name without a "<suffix>0" ending, so running again on a LOD0 doesn't stack suffixes."""
    ending = f"{suffix}0"
    if suffix and name.endswith(ending) and len(name) > len(ending):
        return name[:-len(ending)]
    return name


def _delete_old_lods(base, suffix, keep):
    """Delete the objects named "<base><suffix>1", "<base><suffix>2", ... from an earlier run."""
    prefix = f"{base}{suffix}"
    for obj in list(bpy.data.objects):
        number = obj.name[len(prefix):]
        if (obj.name.startswith(prefix) and number.isdigit() and int(number) > 0
                and obj.type == 'MESH' and obj not in keep):
            mesh = obj.data
            bpy.data.objects.remove(obj)
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)


class AutoLOD(bpy.types.Operator):
    bl_idname = "keyops.auto_lod"
    bl_label = "Generate LODs"
    bl_description = ("Make lower-detail copies of the selected meshes. "
                      "Each LOD has fewer faces than the one before it")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and any(o.type == 'MESH' for o in context.selected_objects)

    def execute(self, context):
        props = context.scene.keyops.auto_lod_props
        sources = [obj for obj in context.selected_objects if obj.type == 'MESH']
        if not sources:
            self.report({'WARNING'}, "Select at least one mesh")
            return {'CANCELLED'}

        suffix = props.suffix
        keep = 1.0 - props.lod_difference / 100.0

        wm = context.window_manager
        wm.progress_begin(0, len(sources) * props.amount_of_lods)
        step = 0
        made = 0
        try:
            for obj in sources:
                base = _base_name(obj.name, suffix)
                collections = list(obj.users_collection) or [context.collection]
                if props.replace_old_lods:
                    _delete_old_lods(base, suffix, sources)
                for i in range(1, props.amount_of_lods + 1):
                    wm.progress_update(step)
                    step += 1
                    lod = self.make_lod(context, props, obj, collections, f"{base}{suffix}{i}", keep ** i, i)
                    made += 1
                    if props.lod_parent_object:
                        lod.parent = obj
                        lod.matrix_parent_inverse = obj.matrix_world.inverted()
                obj.name = f"{base}{suffix}0"
        finally:
            wm.progress_end()

        self.report({'INFO'}, f"Made {made} LOD{'s' if made != 1 else ''}")
        return {'FINISHED'}

    def make_lod(self, context, props, source, collections, name, ratio, level):
        lod = source.copy()
        lod.data = source.data.copy()
        lod.name = name
        for collection in collections:
            collection.objects.link(lod)

        if props.unlock_normals_on_all_lods:
            with context.temp_override(object=lod, active_object=lod, selected_objects=[lod]):
                bpy.ops.mesh.customdata_custom_splitnormals_clear()

        if props.edge_split:
            split = lod.modifiers.new("Edge Split", 'EDGE_SPLIT')
            split.show_in_editmode = False
            split.split_angle = math.radians(props.edge_split_angle)

        decimate = lod.modifiers.new("Decimate", 'DECIMATE')
        decimate.ratio = ratio
        decimate.use_symmetry = props.keep_symmetry_X

        if props.apply_decimate_modifier:
            with context.temp_override(object=lod, active_object=lod, selected_objects=[lod]):
                for mod in list(lod.modifiers):
                    bpy.ops.object.modifier_apply(modifier=mod.name)

        if props.delete_loose_edges:
            mod = lod.modifiers.new("Delete Loose Edge", 'NODES')
            mod.node_group = get_node_group("Delete Loose Edge")

        if props.remove_non_manifold_faces:
            tree = bpy.data.node_groups.get("Delete Small Faces") or delete_small_faces_node_group()
            mod = lod.modifiers.new("Delete Small Faces", 'NODES')
            mod.node_group = tree
            mod[_max_face_size_id(tree)] = props.max_face_size * (props.multipler ** (level - 1))

        if props.transfere_normals or props.transfere_edge_normals:
            mod = lod.modifiers.new("Transfer Normals", 'DATA_TRANSFER')
            mod.object = source
            mod.use_object_transform = False
            if props.transfere_edge_normals:
                mod.use_edge_data = True
                mod.data_types_edges = {'SHARP_EDGE'}
            if props.transfere_normals:
                mod.use_loop_data = True
                mod.data_types_loops = {'CUSTOM_NORMAL'}

        if props.add_weighted_normals:
            mod = lod.modifiers.new("Weighted Normals", 'WEIGHTED_NORMAL')
            mod.keep_sharp = True

        return lod


def register():
    bpy.utils.register_class(AutoLOD)


def unregister():
    bpy.utils.unregister_class(AutoLOD)


def _fold(layout, data, attr, text):
    """Compact fold-out section: a flat triangle + title row. Returns an indented column
    for the contents when open, else None."""
    is_open = getattr(data, attr)
    row = layout.row()
    row.alignment = 'LEFT'
    row.prop(data, attr, text=text, emboss=False,
             icon='DOWNARROW_HLT' if is_open else 'RIGHTARROW')
    if not is_open:
        return None
    row = layout.row()
    row.separator(factor=0.5)
    return row.column()


def draw_lod_panel(self, context, draw_header=False):
    box = self.layout.box()
    props = context.scene.keyops.auto_lod_props

    if draw_header:
        box.label(text="Generate LOD", icon_value=get_icon("mesh_icosphere2"))

    box.prop(props, "suffix")
    col = box.column(align=True)
    col.prop(props, "amount_of_lods", text="LODs")
    col.prop(props, "lod_difference", text="Reduction")
    # Hook point: extra rows go here, right after "lod_difference"

    col = _fold(box, props, "show_options", "Options")
    if col:
        col.prop(props, "replace_old_lods")
        col.prop(props, "lod_parent_object")
        col.prop(props, "keep_symmetry_X")

    col = _fold(box, props, "show_normals", "Normals")
    if col:
        row = col.row()
        row.active = not props.add_weighted_normals  # Weighted Normals replaces the copied normals
        row.prop(props, "transfere_normals")
        col.prop(props, "transfere_edge_normals")
        col.prop(props, "add_weighted_normals")
        col.prop(props, "unlock_normals_on_all_lods")

    col = _fold(box, props, "show_cleanup", "Cleanup")
    if col:
        col.prop(props, "delete_loose_edges")
        # Each option: its check box, then its settings in one aligned block below it
        col.prop(props, "remove_non_manifold_faces")
        sub = col.column(align=True)
        sub.enabled = props.remove_non_manifold_faces
        sub.prop(props, "max_face_size")
        sub.prop(props, "multipler")
        col.prop(props, "edge_split")
        sub = col.column(align=True)
        sub.enabled = props.edge_split
        sub.prop(props, "edge_split_angle")

    row = box.row()
    row.scale_y = 1.4
    row.operator("keyops.auto_lod", text="Generate LODs", icon='MESH_ICOSPHERE')
