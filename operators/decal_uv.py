"""Decal operators (experimental Decal tool): UV fit, atlas cell, match aspect, material from an image and
snap to surface. The tool itself, the decal data and the viewport UV gizmo live in tools/decal_tool.py."""
import os

import bpy
from bpy.props import IntProperty, StringProperty
from mathutils import Vector

from ..tools import decal_tool as D


def selected_decals(context):
    decals = [o for o in context.selected_objects if D.is_decal(o)]
    active = context.active_object
    if D.is_decal(active) and active not in decals:
        decals.append(active)
    return decals


def decal_image(obj):
    """The first image used by the decal's material, or None."""
    for slot in obj.material_slots:
        mat = slot.material
        if mat is None or not mat.use_nodes or mat.node_tree is None:
            continue
        for node in mat.node_tree.nodes:
            if node.type == 'TEX_IMAGE' and node.image is not None:
                return node.image
    return None


class KEYOPS_OT_decal_uv_fit(bpy.types.Operator):
    """Fit the decal's UVs to the whole texture (0 to 1)"""
    bl_idname = "keyops.decal_uv_fit"
    bl_label = "Fit UVs"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(selected_decals(context))

    def execute(self, context):
        for obj in selected_decals(context):
            p = obj.keyops_decal
            p.uv_rotation = 0.0
            p.uv_size = (1.0, 1.0)
            p.uv_center = (0.5, 0.5)
        return {'FINISHED'}


class KEYOPS_OT_decal_uv_cell(bpy.types.Operator):
    """Show this cell of the texture atlas on the decal"""
    bl_idname = "keyops.decal_uv_cell"
    bl_label = "Atlas Cell"
    bl_options = {'REGISTER', 'UNDO'}

    column: IntProperty(name="Column", default=0, min=0) # type: ignore
    row: IntProperty(name="Row", default=0, min=0) # type: ignore

    @classmethod
    def poll(cls, context):
        return bool(selected_decals(context))

    def execute(self, context):
        source = context.active_object if D.is_decal(context.active_object) else selected_decals(context)[0]
        cols, rows = source.keyops_decal.atlas_columns, source.keyops_decal.atlas_rows
        c, r = min(self.column, cols - 1), min(self.row, rows - 1)
        for obj in selected_decals(context):
            p = obj.keyops_decal
            p.atlas_columns, p.atlas_rows = cols, rows
            p.uv_rotation = 0.0
            p.uv_size = (1.0 / cols, 1.0 / rows)
            p.uv_center = ((c + 0.5) / cols, (r + 0.5) / rows)
        return {'FINISHED'}


class KEYOPS_OT_decal_match_aspect(bpy.types.Operator):
    """Change the decal's width so its shape matches the part of the texture it shows, so the texture isn't stretched"""
    bl_idname = "keyops.decal_match_aspect"
    bl_label = "Match Aspect"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(selected_decals(context))

    def execute(self, context):
        for obj in selected_decals(context):
            p = obj.keyops_decal
            image = decal_image(obj)
            w, h = image.size if image is not None and image.size[1] else (1, 1)
            aspect = (w * abs(p.uv_size[0])) / max(1e-9, h * abs(p.uv_size[1]))
            mw = obj.matrix_world.copy()
            x, y = mw.col[0].to_3d(), mw.col[1].to_3d()
            new_x = x.normalized() * (y.length * aspect)
            for i in range(3):
                mw[i][0] = new_x[i]
            obj.matrix_world = mw
        return {'FINISHED'}


class KEYOPS_OT_decal_material_from_image(bpy.types.Operator):
    """Make a decal material from an image (its alpha cuts the decal's shape) and use it for new and selected decals"""
    bl_idname = "keyops.decal_material_from_image"
    bl_label = "Decal Material from Image"
    bl_options = {'REGISTER', 'UNDO'}

    filepath: StringProperty(subtype='FILE_PATH') # type: ignore
    filter_image: bpy.props.BoolProperty(default=True, options={'HIDDEN', 'SKIP_SAVE'}) # type: ignore
    filter_folder: bpy.props.BoolProperty(default=True, options={'HIDDEN', 'SKIP_SAVE'}) # type: ignore

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        if not self.filepath or not os.path.isfile(bpy.path.abspath(self.filepath)):
            self.report({'WARNING'}, "Pick an image file")
            return {'CANCELLED'}
        image = bpy.data.images.load(self.filepath, check_existing=True)
        mat = make_decal_material(image)
        context.scene.keyops_decal.material = mat
        for obj in selected_decals(context):
            if obj.material_slots:
                obj.material_slots[0].material = mat
            else:
                obj.data.materials.append(mat)
        return {'FINISHED'}


def make_decal_material(image):
    mat = bpy.data.materials.new("Decal " + os.path.splitext(image.name)[0])
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    bsdf = next((n for n in nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if bsdf is None:
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")
        out = next((n for n in nodes if n.type == 'OUTPUT_MATERIAL'), None) or nodes.new("ShaderNodeOutputMaterial")
        links.new(bsdf.outputs[0], out.inputs[0])
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = image
    tex.extension = 'CLIP'  # nothing outside the texture, so a decal can show a part of it
    tex.location = bsdf.location + Vector((-320.0, 0.0))
    links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
    # EEVEE: see-through where the image is transparent (4.2 renamed the setting)
    if hasattr(mat, "surface_render_method"):
        mat.surface_render_method = 'DITHERED'
    elif hasattr(mat, "blend_method"):
        mat.blend_method = 'HASHED'
    return mat


class KEYOPS_OT_decal_snap(bpy.types.Operator):
    """Snap the selected decals back onto the surface under them, aligned to its normal (after moving them with G)"""
    bl_idname = "keyops.decal_snap"
    bl_label = "Snap to Surface"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and bool(selected_decals(context))

    def execute(self, context):
        settings = context.scene.keyops_decal
        missed = 0
        for obj in selected_decals(context):
            mw = obj.matrix_world
            normal = mw.col[2].to_3d().normalized()
            center = mw.translation.copy()
            reach = max(mw.col[0].to_3d().length, mw.col[1].to_3d().length, 0.01)
            skip = lambda o, obj=obj: D.is_decal(o) or o is obj
            # look down the decal's normal first, then up, from a little way above it
            hit = (D.ray_cast(context, center + normal * reach, -normal, skip=skip)
                   or D.ray_cast(context, center - normal * reach, normal, skip=skip))
            if hit is None:
                missed += 1
                continue
            loc, n, surface = hit
            if n.dot(normal) < 0:
                n = -n
            D.place_on_surface(obj, loc, n, surface, settings)
        if missed:
            self.report({'WARNING'}, f"{missed} decal(s) have no surface under them")
        return {'FINISHED'}


classes = (KEYOPS_OT_decal_uv_fit, KEYOPS_OT_decal_uv_cell, KEYOPS_OT_decal_match_aspect,
           KEYOPS_OT_decal_material_from_image, KEYOPS_OT_decal_snap)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
