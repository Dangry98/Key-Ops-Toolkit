import bpy
from ..properties import KeyOpsWindowProperties
from ..utils.pref_utils import get_icon, get_addon_name
from ..utils.pref_utils import feature_on
from ..operators.poly_count_list import draw_polycount_list_ui
from ..operators.auto_lod import draw_lod_panel
from ..operators.quick_bake_name import draw_quick_bake_name
from ..operators.cad_decimate import draw_cad_decimate_panel
from ..operators.toolkit_panel import draw_edit_mode_panel, draw_modifier_panel
from ..utils.pref_utils import get_keyops_prefs
BLENDER_VERSION = bpy.app.version

startup = True

def set_default_panels():
    prefs = get_keyops_prefs()
    wm = bpy.context.window_manager
    if feature_on("toolkit_panel") or feature_on("quick_bake_name"):
        wm.keyops.toolkit_panel_mode |= {'OBJECT'}

    if feature_on("edit_toolkit"):
        wm.keyops.toolkit_panel_mode |= {'EDIT'}
    if feature_on("modifier_toolkit"):
        wm.keyops.toolkit_panel_mode |= {'MODIFIERS'}

        
def get_toolkit_panel_items(scene, context):
    global startup
    prefs = get_keyops_prefs()
    
    items = []
    if feature_on("toolkit_panel") or feature_on("quick_bake_name"):
        items.append(('OBJECT', "", "Object Toolkit (in Object Mode)", get_icon("mesh_cube"), 1))
    if feature_on("edit_toolkit"):
        items.append(('EDIT', "", "Edit Toolkit (in Edit Mode)", get_icon("editmode"), 32))
    if feature_on("modifier_toolkit"):
        items.append(('MODIFIERS', "", "Modifier Toolkit", get_icon("modifier"), 2))
    if feature_on("auto_lod"):
        items.append(('LOD', "", "Show LOD panel", get_icon("mesh_icosphere2"), 4))
    if feature_on("cad_decimate"):
        items.append(('CAD_DECIMATE', "", "Show CAD Decimate panel", get_icon("mod_decim"), 8))
    if feature_on("polycount_list"):
        items.append(("POLYCOUNT_LIST", "", "Show Polycount List panel", get_icon("polycount"), 16))

    # should deafult to object and modifiers if both are available, otherwise just show the one that is available
    if startup:
        startup = False        
        set_default_panels()

    return items

NPANEL_PROPOSAL = False  # True: the cleaner layout proposal (same buttons, same operators)


def _subheading(col, text):
    col.separator(factor=0.8)
    r = col.row()
    r.active = False
    r.label(text=text)


def draw_object_panel_clean(self, context):
    """Proposal: same sections and operators, one button height, quiet sub-headings."""
    layout = self.layout
    wm = context.window_manager
    box = layout.box()
    box.label(text="Object Toolkit", icon_value=get_icon("mesh_cube"))
    col = box.column(align=True)
    col.scale_y = 1.25
    pairs = (
        (("keyops.toolkit_panel", "Combine", get_icon("union"), None, "Smart_Join_Objects"),
         ("keyops.toolkit_panel", "Separate", get_icon("slice"), None, "seprate_objects_by")),
        (("keyops.toolkit_panel", "Apply Modifiers", get_icon("mesh"), None, "Instant_Apply_Modifiers"),
         ("object.smart_apply_scale", "Freeze Scale", 0, "FREEZE", None)),
        (("keyops.snap_to_floor", "Snap to Floor", 0, "VIEW_PERSPECTIVE", None),
         ("keyops.toolkit_panel", "Clear Normals", 0, "X", "clear_custom_normals")),
        (("keyops.fast_mirror", "Fast Mirror", 0, "MOD_MIRROR", None),
         ("keyops.select_similar", "Select Similar", 0, "POINTCLOUD_POINT", None)),
    )
    for pair in pairs:
        row = col.row(align=True)
        for idname, text, icon_value, icon, type_ in pair:
            if icon_value:
                op = row.operator(idname, text=text, icon_value=icon_value)
            else:
                op = row.operator(idname, text=text, icon=icon)
            if type_:
                op.type = type_
    row = col.row(align=True)
    row.operator("keyops.parent_used_objects", text="Parent Used", icon="CON_CHILDOF")
    row.operator("keyops.realign_rotation", text="Re-Align", icon="ORIENTATION_LOCAL")

    _subheading(col, "Duplicate Linked")
    row = col.row(align=True)
    row.operator("object.duplicate_move_linked", text="Mesh", icon="LINKED")
    row.operator("object.duplicate_linked_modifiers", text="Modifiers", icon="LINKED")

    if context and context.mode == 'OBJECT':
        _subheading(col, "Boolean")
        grid = col.grid_flow(row_major=True, columns=4, even_columns=True, align=True)
        for kind, icon in (("DIFFERENCE", "difference"), ("UNION", "union"), ("INTERSECT", "intersect"), ("SLICE", "slice")):
            grid.operator("object.add_boolean_modifier_operator", text="", icon_value=get_icon(icon)).type = kind
        col.separator(factor=0.4)
        row = col.row(align=False)
        row.prop(wm.keyops, "live_booleans", text="Realtime")
        scroll_icon = "EVENT_CAPSLOCK" if BLENDER_VERSION <= (4, 2, 99) else "MOUSE_MMB_SCROLL"
        row.operator("object.boolean_scroll", text="Boolean Scroll", icon=scroll_icon)


def draw_object_panel(self, context):
    if NPANEL_PROPOSAL:
        return draw_object_panel_clean(self, context)
    layout = self.layout
    wm = context.window_manager
    
    box = layout.box()
    box.label(text="Object Toolkit", icon_value=get_icon("mesh_cube"))
    col = box.column(align=False) 

    # row = col.row(align=True)
    # # add vert, edge, face, click on the menters edit mode
    # row.scale_y = 2
    # row.scale_x = 2
    # row.operator("keyops.toolkit_panel", text="", icon = "VERTEXSEL")
    # row.operator("keyops.toolkit_panel", text="", icon = "EDGESEL")
    # row.operator("keyops.toolkit_panel", text="", icon = "FACESEL")

    row = col.row(align=True)
    row.scale_y = 1.4
    row.operator("keyops.toolkit_panel", text="Combine", icon_value=get_icon("union")).type = "Smart_Join_Objects"
    row.operator("keyops.toolkit_panel", text="Separate", icon_value=get_icon("slice")).type = "seprate_objects_by"

    row = col.row(align=True)
    row.scale_y = 1.4
    row.operator("keyops.toolkit_panel", text="Apply Modifiers",  icon_value=get_icon("mesh")).type = "Instant_Apply_Modifiers"
    row.operator("object.smart_apply_scale", text="Freeze Scale", icon = "FREEZE")
    row = col.row(align=True)
    row.scale_y = 1.4
    row.operator("keyops.snap_to_floor", text="Snap to Floor", icon = "VIEW_PERSPECTIVE")
    row.operator("keyops.toolkit_panel", text="Clear Normals", icon="X").type = "clear_custom_normals"

    row = col.row(align=True)
    row.scale_y = 1.4
    row.operator("keyops.fast_mirror", text="Fast Mirror", icon="MOD_MIRROR")
    row.operator("keyops.select_similar", text="Select Similar", icon="POINTCLOUD_POINT")

    row = col.row(align=True)
    row.scale_y = 1.4
    row.operator("keyops.parent_used_objects", text="Parent Used", icon="CON_CHILDOF")
    row.operator("keyops.realign_rotation", text="Re-Align", icon="ORIENTATION_LOCAL")

    row = col.row(align=True)
    row.label(text="Duplicate Linked")
    row = col.row(align=True)
    row.scale_y = 1.3
    row.operator("object.duplicate_move_linked", text="Mesh", icon = "LINKED")
    row.operator("object.duplicate_linked_modifiers", text="Modifiers", icon="LINKED")
    
    
    if context and context.mode == 'OBJECT':
        # box.label(text="Booleans")
        row = box.row(align=True)
        row = box.row(align=True)
        row.label(text="Boolean")
        # row = box.row(align=True)
        row.scale_y = 1.5
        row.scale_x = 4
        row.operator("object.add_boolean_modifier_operator", text="", icon_value=get_icon("difference")).type = "DIFFERENCE"
        row.operator("object.add_boolean_modifier_operator", text="", icon_value=get_icon("union")).type = "UNION"
        row.operator("object.add_boolean_modifier_operator", text="", icon_value=get_icon("intersect")).type = "INTERSECT"
        row.operator("object.add_boolean_modifier_operator", text="", icon_value=get_icon("slice")).type = "SLICE"
        # row.operator("object.add_boolean_modifier_operator", text="", icon_value=get_icon("hole")).type = "SLICE"

        row = box.row()

        # row = box.row()
        row.scale_y = 1.1
        row.scale_x = 1
        row.alignment = 'LEFT'
        row.prop(wm.keyops, "live_booleans", text="Realtime")
        old_version = BLENDER_VERSION <= (4, 2, 99)
        if old_version:
            row.operator("object.boolean_scroll", text="Boolean Scroll", icon="EVENT_CAPSLOCK")
        else:
            row.operator("object.boolean_scroll", text="Boolean Scroll", icon="MOUSE_MMB_SCROLL")

    # box = layout.box()
    # box.label(text="High/Low Collections")
    # col = box.column(align=True)
    # row = col.row(align=True)
    # row.operator("keyops.toolkit_panel", text="Unique Collection Copy", icon="COLLECTION_COLOR_02").type = "unique_collection_duplicat"
    # row = col.row(align=True)
    # row.operator("keyops.toolkit_panel", text="Toggle").type = "toggle_high_low"
    # row.operator("keyops.toolkit_panel", text="high").type = "high"
    # row.operator("keyops.toolkit_panel", text="low").type = "low"



# Object and Edit share the first tab button (one shows in Object Mode, the other in Edit Mode)
_PAIRED = {'OBJECT': {'OBJECT', 'EDIT'}, 'EDIT': {'OBJECT', 'EDIT'}}


class ToggleToolkitPanelEnum(bpy.types.Operator):
    bl_idname = "keyops.toggle_toolkit_panel_enum"
    bl_label = "Toggle Toolkit Panel Enum"
    bl_description = "Show this section.\nShift-click to show several sections"
    bl_options = {'INTERNAL'}

    type: bpy.props.StringProperty(
        name="ID",
        description="ID of the panel to toggle",
        default="OBJECT"
    ) # type: ignore
    extend: bpy.props.BoolProperty(options={'SKIP_SAVE'}) # type: ignore

    @classmethod
    def description(cls, context, properties):
        for item in get_toolkit_panel_items(None, context):
            if item[0] == properties.type:
                return item[2] + ".\nShift-click to show several sections"
        return cls.bl_description

    def invoke(self, context, event):
        self.extend = event.shift
        return self.execute(context)

    def execute(self, context):
        # Click shows only this section and hides the others; Shift-click shows or hides it and keeps the rest
        wm = context.window_manager
        available = {item[0] for item in get_toolkit_panel_items(None, context)}
        if self.type not in available:
            self.report({'WARNING'}, f"Unknown or disabled toolkit panel: {self.type}")
            return {'CANCELLED'}
        ids = _PAIRED.get(self.type, {self.type}) & available
        mode = set(wm.keyops.toolkit_panel_mode)
        if self.extend:
            mode = mode - ids if self.type in mode else mode | ids
        else:
            mode = set(ids)
        wm.keyops.toolkit_panel_mode = mode
        return {'FINISHED'}


class NewToolkitPanel(bpy.types.Panel):
    bl_description = "KeyOps Toolkit Panel"
    bl_label = "Toolkit"
    bl_idname = "KEYOPS_PT_new_toolkit_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Toolkit'
    # bl_icon_value (Blender 5.2+) is set in register(): an icon id taken at import time goes stale
    # when the add-on is disabled and enabled again without a re-import, since the icons are freed.

    @classmethod
    def poll(cls, context):
        return get_toolkit_panel_items(context.scene, context)

    def draw_header(self, context):
        if not context.window_manager.keyops.toolkit_panel_mode:
            set_default_panels()

        layout = self.layout
        row = layout.row(align=True)
        row.scale_x = 0.94
        row.label(text="", icon_value=get_icon("K"))
        row.label(text="", icon_value=get_icon("ey"))
        row.label(text="", icon_value=get_icon("Op"))
        row.label(text="", icon_value=get_icon("s"))

    def draw_header_preset(self, context):
        layout = self.layout
        row = layout.row(align=True)
        row.operator("preferences.addon_show", text="Prefs", icon='PREFERENCES', emboss=True).module = get_addon_name()

    def draw(self, context):
        wm = context.window_manager
        layout = self.layout
        # layout.prop_tabs_enum(scene, "toolkit_panel_mode", icon_only=False)
        row = layout.row(align=True)
        layout = self.layout
        row = layout.row(align=True)
        # Fixed-size tab buttons aligned left, so a few tabs do not stretch across the panel
        row.scale_x = 2.0
        row.scale_y = 1.4
        row.alignment = 'LEFT'
        # The Object button shows only in Object Mode and the Edit button only in Edit Mode
        in_edit = context.mode == 'EDIT_MESH'
        hidden = 'OBJECT' if in_edit else 'EDIT'
        for item in get_toolkit_panel_items(None, context):
            if item[0] != hidden:
                # click shows only this section, Shift-click shows several (keyops.toggle_toolkit_panel_enum)
                row.operator("keyops.toggle_toolkit_panel_enum", text="", icon_value=item[3],
                             depress=item[0] in wm.keyops.toolkit_panel_mode).type = item[0]
        prefs = get_keyops_prefs()
        # row = layout.row(align=True)
        # row.scale_x = 12
        # row.scale_y = 1.25

        object = 'OBJECT' in wm.keyops.toolkit_panel_mode
        edit = 'EDIT' in wm.keyops.toolkit_panel_mode
        modifiers = 'MODIFIERS' in wm.keyops.toolkit_panel_mode
        lod = 'LOD' in wm.keyops.toolkit_panel_mode
        cad_decimate = 'CAD_DECIMATE' in wm.keyops.toolkit_panel_mode
        polycount_list = 'POLYCOUNT_LIST' in wm.keyops.toolkit_panel_mode

        # row.operator("keyops.toggle_toolkit_panel_enum", text="", icon_value=get_icon("mesh_cube"), depress=object, emboss=object).type = "OBJECT"
        # row.operator("keyops.toggle_toolkit_panel_enum", text="", icon_value=get_icon("modifier"), depress=modifiers, emboss=modifiers).type = "MODIFIERS"
        # row.operator("keyops.toggle_toolkit_panel_enum", text="", icon_value=get_icon("mesh_icosphere2"), depress=lod, emboss=lod).type = "LOD"
        # row.operator("keyops.toggle_toolkit_panel_enum", text="", icon_value=get_icon("mod_decim"), depress=cad_decimate, emboss=cad_decimate).type = "CAD_DECIMATE"
        # row.operator("keyops.toggle_toolkit_panel_enum", text="", icon="SORTSIZE", depress=polycount_list, emboss=polycount_list).type = "POLYCOUNT_LIST"
        
        # Object Toolkit in Object Mode, Edit Toolkit in Edit Mode: each with its own button
        if object and not in_edit:
            if feature_on("toolkit_panel"):
                draw_object_panel(self, context)
            draw_quick_bake_name(self, context, draw_header=True)
        if edit and in_edit and feature_on("edit_toolkit"):
            draw_edit_mode_panel(self, context, draw_header=True)
        if modifiers and feature_on("modifier_toolkit"):
            draw_modifier_panel(self, context, draw_header=True)
        if lod:
            draw_lod_panel(self, context, draw_header=True)
        if cad_decimate:
            draw_cad_decimate_panel(self, context, draw_header=True)
        if polycount_list:
            draw_polycount_list_ui(self, context)
    
        # row = layout.row(align=True)
        # row.scale_x = 12
        # row.scale_y = 1.25
        # object_emboss = show_object_panel
        # icoon = get_icon("mesh_cube_selected")
        # if not object_emboss:
        #     icoon = get_icon("mesh_cube")
        # print(object_emboss)
 
        # row.prop(context.scene.keyops, "show_object_panel", text="", icon_value=icoon, emboss= object_emboss)
        # row.prop(context.scene.keyops, "show_modifiers_panel", text="", icon_value=get_icon("modifier"), emboss=scene.show_modifiers_panel)
        # row.prop(context.scene.keyops, "show_lod_panel", text="", icon_value=get_icon("mesh_icosphere2"), emboss=scene.show_lod_panel)
        # row.prop(context.scene.keyops, "show_cad_decimate_panel", text="", icon_value=get_icon("mod_decim"), emboss=scene.show_cad_decimate_panel)


def register():
    KeyOpsWindowProperties.toolkit_panel_mode = bpy.props.EnumProperty(
        name="Toolkit Panel Mode",
        description="Manage which panels should show",
        items=get_toolkit_panel_items,
        options={'ENUM_FLAG'},
    )
    bpy.utils.register_class(ToggleToolkitPanelEnum)
    if BLENDER_VERSION >= (5, 2, 0):
        NewToolkitPanel.bl_icon_value = get_icon("K")
    bpy.utils.register_class(NewToolkitPanel)


def unregister():
    bpy.utils.unregister_class(NewToolkitPanel)
    bpy.utils.unregister_class(ToggleToolkitPanelEnum)
    del KeyOpsWindowProperties.toolkit_panel_mode
