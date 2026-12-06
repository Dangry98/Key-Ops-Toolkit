"""Decal tool (experimental): place quad decals on mesh surfaces and slide them along the surface.

A decal is a small grid mesh object (a single quad by default) lying in its local XY plane,
from -0.5 to 0.5, facing +Z. Its size is the object's scale. Each decal keeps its UV placement in
``Object.keyops_decal`` (center, size and rotation of the UV window); its UVs are written from those
values, so changing them (from the panel, the atlas grid or the viewport UV gizmo) re-maps the decal.

The toolbar tool (Object Mode):
  * click on a mesh: a new decal snaps to the surface there, aligned to its normal and lifted a little off
    it so it doesn't z-fight; keep the mouse button down and drag to slide it before letting go
  * click and drag an existing decal: it slides along whatever surface is under the mouse
  * while dragging: mouse wheel rotates around the surface normal, Ctrl + wheel scales
  * Esc or right-click while dragging: cancel
  * the cage drawn on the active decal moves, scales and rotates its UVs in the viewport
"""
import math
import os

import bmesh
import bpy
from bpy.props import BoolProperty, FloatProperty, FloatVectorProperty, IntProperty, PointerProperty
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector

ICON_DIR = os.path.join(os.path.dirname(__file__), "icons")
TOOL_ID = "object.keyops_decal_tool"
CONFORM_MOD = "Decal Conform"
UV_NAME = "UVMap"
GIZMO_LIFT = 0.002  # the UV cage sits this far above the decal (local units), so it isn't hidden by it


# ---------------------------------------------------------------- data

def _update_uvs(self, context):
    obj = self.id_data
    if isinstance(obj, bpy.types.Object):
        apply_uvs(obj)


def _update_conform(self, context):
    obj = self.id_data
    if isinstance(obj, bpy.types.Object) and self.is_decal:
        update_conform(obj, context.scene.keyops_decal.offset)


class KeyOpsDecalProps(bpy.types.PropertyGroup):
    """Per-object decal data (Object.keyops_decal)."""
    is_decal: BoolProperty(name="Decal", default=False, description="This object is a Key Ops decal") # type: ignore
    uv_center: FloatVectorProperty(
        name="UV Center", size=2, default=(0.5, 0.5), step=1, precision=3, update=_update_uvs,
        description="Where the middle of the decal sits on its texture, in UV space") # type: ignore
    uv_size: FloatVectorProperty(
        name="UV Size", size=2, default=(1.0, 1.0), step=1, precision=3, update=_update_uvs,
        description="How much of the texture the decal shows, in UV space (1, 1 = the whole texture)") # type: ignore
    uv_rotation: FloatProperty(
        name="UV Rotation", default=0.0, subtype='ANGLE', update=_update_uvs,
        description="Rotation of the texture on the decal") # type: ignore
    atlas_columns: IntProperty(
        name="Columns", default=4, min=1, max=16,
        description="Columns of the texture atlas, used by the atlas grid") # type: ignore
    atlas_rows: IntProperty(
        name="Rows", default=4, min=1, max=16,
        description="Rows of the texture atlas, used by the atlas grid") # type: ignore
    conform: BoolProperty(
        name="Conform", default=False, update=_update_conform,
        description="Subdivide the decal and wrap it onto the surface below, for curved surfaces") # type: ignore
    conform_subdivisions: IntProperty(
        name="Subdivisions", default=8, min=1, max=64, update=_update_conform,
        description="Grid cuts used when the decal conforms to a curved surface") # type: ignore
    surface: PointerProperty(
        name="Surface", type=bpy.types.Object,
        description="The object the decal sits on") # type: ignore


class KeyOpsDecalSettings(bpy.types.PropertyGroup):
    """Settings for new decals (Scene.keyops_decal)."""
    size: FloatProperty(name="Size", default=0.5, min=0.0001, soft_max=10.0, subtype='DISTANCE',
                        description="Width of a new decal") # type: ignore
    offset: FloatProperty(name="Offset", default=0.001, min=0.0, soft_max=0.05, subtype='DISTANCE', precision=4,
                          description="How far decals float above the surface, so they don't z-fight with it") # type: ignore
    parent: BoolProperty(name="Parent", default=True,
                         description="Parent decals to the object they are placed on, so they follow it") # type: ignore
    conform: BoolProperty(name="Conform", default=False,
                          description="New decals wrap onto curved surfaces (subdivided, with a Shrinkwrap modifier)") # type: ignore
    material: PointerProperty(name="Material", type=bpy.types.Material,
                              description="Material given to new decals") # type: ignore
    uv_gizmo: BoolProperty(name="UV Gizmo", default=True,
                           description="Show a cage on the active decal to move, scale and rotate its UVs in the viewport") # type: ignore


def is_decal(obj):
    return obj is not None and obj.type == 'MESH' and obj.keyops_decal.is_decal


# ---------------------------------------------------------------- mesh and UVs

def uv_matrix(props):
    """2D affine (3x3) from decal-local XY (-0.5..0.5) to UV: uv = center + R(rotation) * (size * p)."""
    cx, cy = props.uv_center
    sx, sy = props.uv_size
    c, s = math.cos(props.uv_rotation), math.sin(props.uv_rotation)
    return Matrix(((c * sx, -s * sy, cx), (s * sx, c * sy, cy), (0.0, 0.0, 1.0)))


def apply_uvs(obj):
    """Write the decal's UVs from its UV center, size and rotation."""
    me = obj.data
    if obj.mode == 'EDIT' or not isinstance(me, bpy.types.Mesh):
        return
    layer = me.uv_layers.get(UV_NAME) or (me.uv_layers[0] if me.uv_layers else me.uv_layers.new(name=UV_NAME))
    m = uv_matrix(obj.keyops_decal)
    verts = me.vertices
    data = layer.data
    for loop in me.loops:
        co = verts[loop.vertex_index].co
        uv = m @ Vector((co.x, co.y, 1.0))
        data[loop.index].uv = (uv.x, uv.y)
    me.update()


def fill_grid(me, cuts):
    """Replace a mesh's geometry with a flat grid from -0.5 to 0.5 in XY, `cuts` cuts per side."""
    n = max(0, cuts) + 1
    bm = bmesh.new()
    rows = [[bm.verts.new((i / n - 0.5, j / n - 0.5, 0.0)) for i in range(n + 1)] for j in range(n + 1)]
    for j in range(n):
        for i in range(n):
            bm.faces.new((rows[j][i], rows[j][i + 1], rows[j + 1][i + 1], rows[j + 1][i]))
    bm.loops.layers.uv.new(UV_NAME)
    bm.to_mesh(me)
    bm.free()


def update_conform(obj, offset):
    """Conform on: a subdivided grid with a Shrinkwrap modifier onto the surface. Off: a single quad."""
    props = obj.keyops_decal
    cuts = props.conform_subdivisions if props.conform else 0
    if len(obj.data.vertices) != (cuts + 2) ** 2:
        fill_grid(obj.data, cuts)
    mod = obj.modifiers.get(CONFORM_MOD)
    if props.conform:
        if mod is None:
            mod = obj.modifiers.new(CONFORM_MOD, 'SHRINKWRAP')
            mod.wrap_method = 'PROJECT'
            mod.wrap_mode = 'ABOVE_SURFACE'
            mod.use_negative_direction = True
            mod.use_positive_direction = True
            mod.use_project_z = True
        mod.target = props.surface if props.surface and props.surface.type == 'MESH' else None
        mod.offset = offset
    elif mod is not None:
        obj.modifiers.remove(mod)
    apply_uvs(obj)


def create_decal(context, settings):
    """A new decal object in the active collection, selected and active."""
    me = bpy.data.meshes.new("Decal")
    fill_grid(me, 0)
    obj = bpy.data.objects.new("Decal", me)
    context.collection.objects.link(obj)
    obj.keyops_decal.is_decal = True
    obj.display_type = 'TEXTURED'
    if settings.material is not None:
        me.materials.append(settings.material)
    # decals never cast shadows onto what they sit on
    if hasattr(obj, "visible_shadow"):
        obj.visible_shadow = False
    for o in context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    apply_uvs(obj)
    return obj


# ---------------------------------------------------------------- surface placement

def mouse_ray(context, coord):
    region, rv3d = context.region, context.region_data
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord).normalized()
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)
    return origin, direction


def ray_cast(context, origin, direction, skip=None):
    """First hit along the ray, skipping objects for which skip(obj) is true.
    Returns (location, normal, original object) or None."""
    depsgraph = context.evaluated_depsgraph_get()
    for _ in range(64):
        hit, loc, normal, _index, obj, _mat = context.scene.ray_cast(depsgraph, origin, direction)
        if not hit:
            return None
        orig = obj.original
        if skip is not None and skip(orig):
            origin = loc + direction * 1e-4
            continue
        return loc, normal.normalized(), orig
    return None


def surface_matrix(location, normal, up_hint, scale, offset):
    """World matrix for a decal at location on a surface with this normal, its Y axis as close to
    up_hint as the surface allows, scaled by (sx, sy) and lifted by offset along the normal."""
    z = normal.normalized()
    y = up_hint - z * up_hint.dot(z)
    if y.length < 1e-5:
        fallback = Vector((0.0, 0.0, 1.0)) if abs(z.z) < 0.99 else Vector((0.0, 1.0, 0.0))
        y = fallback - z * fallback.dot(z)
    y.normalize()
    x = y.cross(z).normalized()
    m = Matrix((x * scale[0], y * scale[1], z)).transposed().to_4x4()
    m.translation = location + z * offset
    return m


def place_on_surface(obj, location, normal, surface, settings, up_hint=None, scale=None):
    """Snap a decal onto a surface point; parent it to the surface object when the setting is on."""
    mw = obj.matrix_world
    if up_hint is None:
        up_hint = mw.col[1].to_3d()
    if scale is None:
        scale = (mw.col[0].to_3d().length, mw.col[1].to_3d().length)
    world = surface_matrix(location, normal, up_hint, scale, settings.offset)
    if settings.parent and surface is not None and surface is not obj and obj.parent is not surface \
            and not _is_child_of(surface, obj):
        obj.parent = surface
        obj.matrix_parent_inverse = surface.matrix_world.inverted()
    elif not settings.parent and obj.parent is not None:
        obj.parent = None
    obj.matrix_world = world
    props = obj.keyops_decal
    if props.surface is not surface:
        props.surface = surface
        mod = obj.modifiers.get(CONFORM_MOD)
        if mod is not None:
            mod.target = surface if surface is not None and surface.type == 'MESH' else None


def _is_child_of(obj, parent):
    p = obj.parent
    while p is not None:
        if p is parent:
            return True
        p = p.parent
    return False


# ---------------------------------------------------------------- tool operator

class KEYOPS_OT_decal_tool(bpy.types.Operator):
    """Click on a mesh to place a decal, or drag a decal to slide it along the surface"""
    bl_idname = "keyops.decal_tool"
    bl_label = "Place Decal"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D' and context.mode == 'OBJECT'

    def invoke(self, context, event):
        settings = context.scene.keyops_decal
        coord = (event.mouse_region_x, event.mouse_region_y)
        origin, direction = mouse_ray(context, coord)
        first = ray_cast(context, origin, direction)
        if first is None:
            # a click in empty space deselects, as Blender's select tools do
            for o in context.selected_objects:
                o.select_set(False)
            return {'CANCELLED'}

        loc, normal, obj = first
        self.created = False
        if is_decal(obj):
            self.decal = obj
            for o in context.selected_objects:
                o.select_set(False)
            obj.select_set(True)
            context.view_layer.objects.active = obj
            # keep the point you grabbed under the mouse instead of jumping the decal's middle to it
            center = view3d_utils.location_3d_to_region_2d(context.region, context.region_data,
                                                           obj.matrix_world.translation)
            self.grab = (center - Vector(coord)) if center is not None else Vector((0.0, 0.0))
        else:
            hit = ray_cast(context, origin, direction, skip=is_decal)
            if hit is None:
                return {'CANCELLED'}
            loc, normal, surface = hit
            self.decal = create_decal(context, settings)
            self.created = True
            self.grab = Vector((0.0, 0.0))
            view_up = context.region_data.view_rotation @ Vector((0.0, 1.0, 0.0))
            size = settings.size
            place_on_surface(self.decal, loc, normal, surface, settings, up_hint=view_up, scale=(size, size))
            if settings.conform:
                self.decal.keyops_decal.conform = True

        self.start = (self.decal.matrix_world.copy(), self.decal.parent, self.decal.matrix_parent_inverse.copy(),
                      self.decal.keyops_decal.surface)
        self.moved = False
        self._status(context)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _status(self, context):
        context.workspace.status_text_set(
            "Drag: slide along the surface | Wheel: rotate | Ctrl Wheel: scale | Esc / RMB: cancel")

    def _finish(self, context):
        context.workspace.status_text_set(None)

    def slide(self, context, event):
        coord = Vector((event.mouse_region_x, event.mouse_region_y)) + self.grab
        origin, direction = mouse_ray(context, coord)
        decal = self.decal
        hit = ray_cast(context, origin, direction, skip=lambda o: is_decal(o) or o is decal)
        if hit is None:
            return
        loc, normal, surface = hit
        place_on_surface(decal, loc, normal, surface, context.scene.keyops_decal)
        self.moved = True

    def turn(self, angle):
        mw = self.decal.matrix_world
        pivot = mw.translation.copy()
        axis = mw.col[2].to_3d().normalized()
        rot = Matrix.Rotation(angle, 4, axis)
        new = rot @ mw
        new.translation = pivot
        self.decal.matrix_world = new

    def resize(self, factor):
        mw = self.decal.matrix_world
        self.decal.matrix_world = mw @ Matrix.Diagonal((factor, factor, 1.0, 1.0))

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            self.slide(context, event)
        elif event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            sign = 1.0 if event.type == 'WHEELUPMOUSE' else -1.0
            if event.ctrl:
                self.resize(1.1 ** sign)
            else:
                self.turn(math.radians(15.0) * sign)
        elif event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            self._finish(context)
            return {'FINISHED'}
        elif event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._finish(context)
            if self.created:
                me = self.decal.data
                bpy.data.objects.remove(self.decal)
                if me.users == 0:
                    bpy.data.meshes.remove(me)
            else:
                mw, parent, pinv, surface = self.start
                self.decal.parent = parent
                self.decal.matrix_parent_inverse = pinv
                self.decal.matrix_world = mw
                self.decal.keyops_decal.surface = surface
            return {'CANCELLED'}
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}


# ---------------------------------------------------------------- UV gizmo

def _flatten(m):
    """Matrix -> 16 floats, column-major (how Blender stores gizmo matrices)."""
    return [m[r][c] for c in range(4) for r in range(4)]


def _unflatten(values):
    return Matrix([values[c * 4:c * 4 + 4] for c in range(4)]).transposed()


def cage_matrix(props):
    """The texture's 0-1 square in decal-local space, for a cage of dimensions (1, 1) centered on 0:
    a cage point q (-0.5..0.5) is the texture point uv = q + 0.5, which sits at local p = A (uv - center),
    with A the inverse of R(rotation) * size."""
    m = uv_matrix(props).to_2x2()
    if abs(m.determinant()) < 1e-12:
        return Matrix.Identity(4)
    a = m.inverted()
    t = a @ (Vector((0.5, 0.5)) - Vector(props.uv_center))
    return Matrix(((a[0][0], a[0][1], 0.0, t.x),
                   (a[1][0], a[1][1], 0.0, t.y),
                   (0.0, 0.0, 1.0, 0.0),
                   (0.0, 0.0, 0.0, 1.0)))


def set_from_cage(props, m):
    """Inverse of cage_matrix: read UV center, size and rotation back from a cage matrix."""
    a = Matrix(((m[0][0], m[0][1]), (m[1][0], m[1][1])))
    if abs(a.determinant()) < 1e-12:
        return
    b = a.inverted()  # = R(rotation) * diag(size)
    col0, col1 = Vector((b[0][0], b[1][0])), Vector((b[0][1], b[1][1]))
    rotation = math.atan2(col0.y, col0.x)
    sx = col0.length
    sy = col1.length if b.determinant() > 0 else -col1.length
    t = Vector((m[0][3], m[1][3]))
    center = Vector((0.5, 0.5)) - b @ t
    props.uv_rotation = rotation
    props.uv_size = (sx, sy)
    props.uv_center = center


def tool_active(context):
    tool = context.workspace.tools.from_space_view3d_mode(context.mode, create=False) if context.workspace else None
    return tool is not None and tool.idname == TOOL_ID


class KEYOPS_GGT_decal_uv(bpy.types.GizmoGroup):
    bl_idname = "KEYOPS_GGT_decal_uv"
    bl_label = "Decal UV"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_options = {'3D', 'PERSISTENT'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return (context.mode == 'OBJECT' and is_decal(obj) and obj.visible_get()
                and context.scene.keyops_decal.uv_gizmo and tool_active(context))

    def setup(self, context):
        gz = self.gizmos.new("GIZMO_GT_cage_2d")
        # BOX_TRANSFORM draws the whole outline and a rotate handle; plain BOX only the corners
        gz.draw_style = 'BOX_TRANSFORM'
        gz.transform = {'TRANSLATE', 'SCALE', 'ROTATE'}
        # move the UVs only from the center handle: a drag anywhere else on the decal slides the decal itself
        gz.draw_options = {'XFORM_CENTER_HANDLE'}
        gz.dimensions = (1.0, 1.0)
        gz.color = (0.46, 1.0, 0.69)
        gz.alpha = 0.6
        gz.color_highlight = (1.0, 1.0, 1.0)
        gz.alpha_highlight = 1.0
        gz.use_draw_modal = True

        def get():
            obj = bpy.context.active_object
            return _flatten(cage_matrix(obj.keyops_decal)) if is_decal(obj) else _flatten(Matrix.Identity(4))

        def set_(values):
            obj = bpy.context.active_object
            if is_decal(obj):
                set_from_cage(obj.keyops_decal, _unflatten(values))

        gz.target_set_handler("matrix", get=get, set=set_)
        self.cage = gz

    def draw_prepare(self, context):
        obj = context.active_object
        if is_decal(obj):
            self.cage.matrix_basis = obj.matrix_world @ Matrix.Translation((0.0, 0.0, GIZMO_LIFT))


# ---------------------------------------------------------------- panel

def draw_decal_settings(layout, settings):
    layout.prop(settings, "size")
    layout.prop(settings, "offset")
    layout.prop(settings, "parent")
    layout.prop(settings, "conform")
    layout.prop(settings, "uv_gizmo")


def draw_uv_props(layout, obj):
    props = obj.keyops_decal
    col = layout.column(align=True)
    col.prop(props, "uv_center")
    col.prop(props, "uv_size")
    col.prop(props, "uv_rotation")
    row = layout.row(align=True)
    row.operator("keyops.decal_uv_fit", icon='FULLSCREEN_ENTER')
    row.operator("keyops.decal_match_aspect", icon='ARROW_LEFTRIGHT')

    box = layout.box()
    head = box.row(align=True)
    head.label(text="Atlas", icon='MESH_GRID')
    head.prop(props, "atlas_columns", text="")
    head.prop(props, "atlas_rows", text="")
    grid = box.column(align=True)
    cols, rows = props.atlas_columns, props.atlas_rows
    for r in reversed(range(rows)):  # top row of the texture first
        line = grid.row(align=True)
        for c in range(cols):
            cell = (c + 0.5) / cols, (r + 0.5) / rows
            on = (abs(props.uv_center[0] - cell[0]) < 1e-4 and abs(props.uv_center[1] - cell[1]) < 1e-4
                  and abs(props.uv_size[0] - 1.0 / cols) < 1e-4 and abs(props.uv_size[1] - 1.0 / rows) < 1e-4)
            op = line.operator("keyops.decal_uv_cell", text=str((rows - 1 - r) * cols + c + 1), depress=on)
            op.column, op.row = c, r


class VIEW3D_PT_keyops_decal(bpy.types.Panel):
    bl_label = "Decal"
    bl_idname = "VIEW3D_PT_keyops_decal"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Toolkit'

    @classmethod
    def poll(cls, context):
        from ..utils.pref_utils import feature_on
        return context.mode == 'OBJECT' and feature_on("decal_tool") and (
            is_decal(context.active_object) or tool_active(context))

    def draw_header(self, context):
        from ..utils.pref_utils import get_icon
        self.layout.label(text="", icon_value=get_icon("tool_decal_tool"))

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        settings = context.scene.keyops_decal
        obj = context.active_object

        layout.label(text="New Decals")
        col = layout.column()
        draw_decal_settings(col, settings)
        row = layout.row(align=True)
        row.prop(settings, "material", text="Material")
        row.operator("keyops.decal_material_from_image", text="", icon='FILE_IMAGE')

        if not is_decal(obj):
            return
        layout.separator()
        layout.label(text=f"Active Decal: {obj.name}")
        col = layout.column()
        draw_uv_props(col, obj)
        col.separator()
        props = obj.keyops_decal
        col.prop(props, "conform")
        sub = col.column()
        sub.active = props.conform
        sub.prop(props, "conform_subdivisions")
        col.operator("keyops.decal_snap", icon='SNAP_ON')


# ---------------------------------------------------------------- toolbar tool

class WorkSpaceDecalTool(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = TOOL_ID
    bl_label = "Decal"
    bl_description = ("Click on a mesh to place a decal on its surface.\n"
                      "Drag a decal to slide it along the surface (wheel rotates, Ctrl wheel scales).\n"
                      "The cage on the active decal moves, scales and rotates its UVs")
    bl_icon = os.path.join(ICON_DIR, "ops.object.decal_tool")
    bl_cursor = 'PAINT_CROSS'
    bl_widget = None
    bl_keymap = (
        ("keyops.decal_tool", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
    )

    def draw_settings(context, layout, tool):
        settings = context.scene.keyops_decal
        layout.prop(settings, "size")
        layout.prop(settings, "offset")
        layout.prop(settings, "parent")
        layout.prop(settings, "conform")
        layout.prop(settings, "uv_gizmo")
        layout.prop(settings, "material", text="")


classes = (KeyOpsDecalProps, KeyOpsDecalSettings, KEYOPS_OT_decal_tool, KEYOPS_GGT_decal_uv, VIEW3D_PT_keyops_decal)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Object.keyops_decal = PointerProperty(type=KeyOpsDecalProps)
    bpy.types.Scene.keyops_decal = PointerProperty(type=KeyOpsDecalSettings)


def unregister():
    del bpy.types.Scene.keyops_decal
    del bpy.types.Object.keyops_decal
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


def set_enabled(on):
    """The tool sits in the toolbar only while the feature is on."""
    from .merge_tool import remove_stale_tool
    try:
        if on and not hasattr(WorkSpaceDecalTool, "_bl_tool"):
            remove_stale_tool(WorkSpaceDecalTool)
            bpy.utils.register_tool(WorkSpaceDecalTool, after={"builtin.measure"}, separator=True, group=False)
        elif not on and hasattr(WorkSpaceDecalTool, "_bl_tool"):
            bpy.utils.unregister_tool(WorkSpaceDecalTool)
    except Exception as e:
        print(f"Key Ops: could not update the Decal tool in the toolbar: {e}")
