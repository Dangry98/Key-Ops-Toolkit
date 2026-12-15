import bpy
from ..properties import KeyOpsWindowProperties
from ..utils.pref_utils import get_keyops_prefs
from ..utils.pref_utils import feature_on
from ..utils.pref_utils import clear_registered_keymaps
import bmesh
import math
from ..utils.utilities import BLENDER_VERSION_MAJOR_POINT_MINOR, select_loop, select_ring, operator_exists, safe_icon
from ..utils.pref_utils import get_icon
from .add_modifier import AddModifier
from . import none_live_booleans
from .none_live_booleans import ENTERING_TRANSFORM_OT_None_Live_Booleans
from .add_modifier import BooleanScroll, AddBooleanModifier
from ..utils.node_groups import get_node_group


BLENDER_VERSION = bpy.app.version

EDIT_MESH_TYPES = {"un_subdivide_cylinder", "subdivide_cylinder", "change_cylinder_segments_modifier", "set_vertex_color"}
OBJECT_MODE_TYPES = {"unique_collection_duplicat", "high", "low", "cleanup", "duplicate_linked_modifiers", "duplicate_linked_modifiers_and_move"}
SWITCH_TO_OBJECT_MODE_TYPES = {"Smart_Join_Objects", "set_sphere_normal", "seprate_objects_by"}


def move_selected_to_collection(context, collection):
    for obj in context.selected_objects:
        if collection not in obj.users_collection:
            collection.objects.link(obj)
        for coll in list(obj.users_collection):
            if coll != collection:
                coll.objects.unlink(obj)


def move_selected_to_new_collection(context, name):
    collection = bpy.data.collections.new(name)
    context.scene.collection.children.link(collection)
    move_selected_to_collection(context, collection)


registered_toolkit_panel_keymaps = []
registered_edit_toolkit_keymaps = []  # Edit Mode Toolkit shortcuts (Mesh keymap)

def register_toolkit_panel_keymaps():
    global registered_toolkit_panel_keymaps
    wm = bpy.context.window_manager
    km = wm.keyconfigs.addon.keymaps.new(name='Object Mode', space_type='EMPTY')

    kmi = km.keymap_items.new('keyops.toolkit_panel', 'C', 'PRESS', alt=True)
    kmi.properties.type = 'Instant_Apply_Modifiers'
    registered_toolkit_panel_keymaps.append((km, kmi))

    # Alt+3 Snap to Floor: added by snap_to_floor.register_snap_to_floor

    # its own object.* operator, so the menu entry and the Toolkit buttons show the shortcut on hover
    kmi = km.keymap_items.new('object.duplicate_linked_modifiers', 'D', 'PRESS', alt=True, shift=True)
    registered_toolkit_panel_keymaps.append((km, kmi))

    kmi = km.keymap_items.new('object.add_boolean_modifier_operator', 'NUMPAD_MINUS', 'PRESS', ctrl=True)
    kmi.properties.type = 'DIFFERENCE'
    registered_toolkit_panel_keymaps.append((km, kmi))

    kmi = km.keymap_items.new('object.add_boolean_modifier_operator', 'NUMPAD_PLUS', 'PRESS', ctrl=True)
    kmi.properties.type = 'UNION'
    registered_toolkit_panel_keymaps.append((km, kmi))

    kmi = km.keymap_items.new('object.add_boolean_modifier_operator', 'NUMPAD_ASTERIX', 'PRESS', ctrl=True)
    kmi.properties.type = 'INTERSECT'
    registered_toolkit_panel_keymaps.append((km, kmi))

    kmi = km.keymap_items.new('object.add_boolean_modifier_operator', 'NUMPAD_SLASH', 'PRESS', ctrl=True)
    kmi.properties.type = 'SLICE'
    registered_toolkit_panel_keymaps.append((km, kmi))

    kmi = km.keymap_items.new('keyops.fast_mirror', 'X', 'PRESS', alt=True)
    registered_toolkit_panel_keymaps.append((km, kmi))

    kmi = km.keymap_items.new('keyops.fast_mirror_options', 'D', 'PRESS')
    registered_toolkit_panel_keymaps.append((km, kmi))

    km = wm.keyconfigs.addon.keymaps.new(name='Mesh', space_type='EMPTY')
    kmi = km.keymap_items.new('wm.call_menu', 'M', 'PRESS', alt=True)
    kmi.properties.name = 'MATERIAL_MT_material_list'
    registered_toolkit_panel_keymaps.append((km, kmi))

    kmi = km.keymap_items.new('keyops.fast_mirror', 'X', 'PRESS', alt=True)
    registered_edit_toolkit_keymaps.append((km, kmi))

    kmi = km.keymap_items.new('keyops.fast_mirror_options', 'D', 'PRESS')
    registered_edit_toolkit_keymaps.append((km, kmi))

    # Alt C cleans up the mesh in Edit Mode (in Object Mode it's Smart Combine)
    kmi = km.keymap_items.new('keyops.mesh_cleanup', 'C', 'PRESS', alt=True)
    registered_edit_toolkit_keymaps.append((km, kmi))

# fix attribute toggle in edit mode/objet mode

def make_duplicate_linked(self, context):
    node_group = get_node_group("Duplicate Linked Modifiers")

    supported_objects = ['MESH', 'CURVE', 'FONT']  # Geometry Nodes modifiers are not supported on surfaces

    og_selected_objects = bpy.context.selected_objects
    og_selected_meshes = [obj for obj in og_selected_objects if obj.type in supported_objects]
    
    names = []
    for obj in og_selected_meshes:
        name = obj.name
        if obj.modifiers:
            mod = obj.modifiers[0]
            if len(obj.modifiers) == 1:
                if mod.name == "Duplicate Linked Modifiers":
                    for item in mod.node_group.interface.items_tree:
                        if item.in_out == "INPUT" and item.identifier == 'Socket_2': 
                            if mod[item.identifier]:
                                name = mod[item.identifier].name
        names.append(name)
        
    bpy.ops.object.duplicate(linked=True)

    new_selected_objects = bpy.context.selected_objects
    new_selected_meshes = [obj for obj in new_selected_objects if obj.type in supported_objects]
    
    iteration = -1
    for obj in new_selected_meshes:
        iteration += 1

        for modifier in obj.modifiers:
            obj.modifiers.remove(modifier) 

        if obj.modifiers.get("Duplicate Linked Modifiers") is None:
            mod = obj.modifiers.new('Duplicate Linked Modifiers', 'NODES')
            if mod is None:
                continue
            mod.node_group = node_group
            if not self.instance:
                mod.show_in_editmode = False    

        #add option to only duplate the shoruce object so the modifers is not wrong! Go after socket name? Works, but not when adding a modifier :(
        if BLENDER_VERSION >= (5,2,0):
            obj.modifiers["Duplicate Linked Modifiers"].properties.inputs.Socket_2.value = bpy.data.objects[names[iteration]]
            obj.modifiers["Duplicate Linked Modifiers"].properties.inputs.Socket_3.value = self.instance
        else:
            obj.modifiers["Duplicate Linked Modifiers"]["Socket_2"] = bpy.data.objects[names[iteration]]
            obj.modifiers["Duplicate Linked Modifiers"]["Socket_3"] = self.instance
        name = obj.name.split("_Link_Mod")[0]
        obj.name = names[iteration] + "_Link_Mod"
        #obj.modifiers["Duplicate Linked Modifiers"].show_in_editmode = False
    
    # bpy.ops.transform.translate('INVOKE_DEFAULT')
    if self.instance:
        self.report({'INFO'}, "Created Linked Modifier Instance")
        # self.report({'WARNING'}, "Created Linked Modifier Instance; New Modifiers might not work with Instances!")
    else:
        self.report({'INFO'}, "Created Linked Modifier Object")

def select_atribute(attribute_name):
    C = bpy.context
    ip_name = attribute_name
    named_attributes = C.object.data.attributes

    set_act = named_attributes.get(ip_name)
    C.object.data.attributes.active = set_act
    set_act_index = C.object.data.attributes.find(ip_name)
    C.object.data.attributes.active_index = set_act_index

def get_description(type: str) -> str:
    if type == "offset_uv":
        return ("Offset UV.\n"
                "In Edit Mode only the selected faces are added")
    elif type == "Remove_Offset_UV":
        return ("Remove the Offset UV modifier.\n"
                "In Edit Mode only the selected faces are taken out, the modifier stays")
    elif type == "Triplanar_UV_Mapping":
        return ("Triplanar UV Mapping.\n"
                "In Edit Mode only the selected faces are added")
    elif type == "Remove_Triplanar_UV_Mapping":
        return ("Remove the Triplanar UV Mapping modifier.\n"
                "In Edit Mode only the selected faces are taken out, the modifier stays")
    elif type == "Instant_Apply_Modifiers":
        return "Apply All Modifiers on currently Selected Objects (very fast, since it only returns whats on screen)"
    elif type == "clear_custom_normals":
        return "Clear all Custom Normals on currently Selected Objects"
    elif type == "Smart_Join_Objects":
        return "Join/Combine selected objects"
    elif type == "seprate_objects_by":
        return "Separate Selected Objects by"
    elif type == "un_subdivide_cylinder":
        return ("Halve the number of sides of a cylinder by dissolving every other edge loop that runs along it.\n"
                "Select one edge that runs along the length of the cylinder")
    elif type == "subdivide_cylinder":
        return ("Double the number of sides of a cylinder by adding an edge loop between each pair that runs along it.\n"
                "Select one edge that runs along the length of the cylinder")
    elif type == "change_cylinder_segments_modifier":
        return ("Revolve the selected edges around the object's origin with a Screw modifier, to make a round shape "
                "from a profile. The axis is picked from the profile (change it in Adjust Last Operation).\n"
                "Everything that is not selected in this object is deleted first")

TRIPLANAR_GROUP = "Triplanar UV"   # rebuilt group (scripts/build_node_groups.py); files keep the old one
TRIPLANAR_MOD = "Triplanar UV"
TRIPLANAR_ATTR = "Triplanar_UV_Mapping"
OFFSET_UV_ATTR = "Offset_UV"


def get_offset_uv_value(mod):
    """The plain value of the Offset UV modifier's selection input (Socket_2)."""
    if BLENDER_VERSION_MAJOR_POINT_MINOR >= 5.2 and hasattr(mod, "properties"):
        return getattr(mod.properties.inputs.Socket_2, "value", False)
    return mod.get("Socket_2", False)


def gn_input_id(mod, name):
    """The identifier (Socket_N) of a Geometry Nodes modifier's input, by its name."""
    group = mod.node_group
    for it in group.interface.items_tree:
        if it.item_type == 'SOCKET' and it.in_out == 'INPUT' and it.name == name:
            return it.identifier
    return None


def set_gn_input(mod, name, value):
    ident = gn_input_id(mod, name)
    if ident is None:
        return False
    if BLENDER_VERSION_MAJOR_POINT_MINOR >= 5.2 and hasattr(mod, "properties"):
        sock = getattr(mod.properties.inputs, ident)
        if hasattr(sock, "type") and sock.type == "ATTRIBUTE" and not isinstance(value, str):
            sock.type = "VALUE"
        sock.value = value
    else:
        if mod.get(ident + "_use_attribute"):
            mod[ident + "_use_attribute"] = False
        mod[ident] = value
    return True


def set_gn_attribute_input(obj, mod, name, attribute):
    """Make a modifier input read a named attribute instead of a value."""
    ident = gn_input_id(mod, name)
    if ident is None:
        return False
    if BLENDER_VERSION_MAJOR_POINT_MINOR >= 5.2 and hasattr(mod, "properties"):
        sock = getattr(mod.properties.inputs, ident)
        sock.attribute_name = attribute
        sock.type = "ATTRIBUTE"
    else:
        if not mod.get(ident + "_use_attribute"):
            mod[ident + "_use_attribute"] = True
        mod[ident + "_attribute_name"] = attribute
    obj.update_tag()
    return True


def gn_ident_uses_attribute(mod, ident):
    """True when the modifier input (by identifier) reads a named attribute instead of a value."""
    if BLENDER_VERSION_MAJOR_POINT_MINOR >= 5.2 and hasattr(mod, "properties"):
        sock = getattr(mod.properties.inputs, ident, None)
        return sock is not None and getattr(sock, "type", "") == "ATTRIBUTE"
    return bool(mod.get(ident + "_use_attribute"))


def set_gn_ident_attribute(obj, mod, ident, attribute):
    """Make a modifier input (by identifier) read a named attribute instead of a value."""
    if BLENDER_VERSION_MAJOR_POINT_MINOR >= 5.2 and hasattr(mod, "properties"):
        sock = getattr(mod.properties.inputs, ident)
        sock.attribute_name = attribute
        sock.type = "ATTRIBUTE"
    else:
        mod[ident + "_use_attribute"] = True
        mod[ident + "_attribute_name"] = attribute
    obj.update_tag()


def set_selected_faces_flag(objects, attribute, value, fill=None):
    """Edit Mode: set a boolean face attribute to `value` on the selected faces of each object.

    fill: {obj: bool} - for objects listed here the attribute is first set to that value on every face
    (used when a modifier switches from a plain value to the attribute, so the unselected faces keep
    what they had). The attribute is made when it is missing. Hidden faces count by their select state.
    """
    fill = fill or {}
    objects = [o for o in objects if o.type == 'MESH']
    if not objects:
        return
    # write the mesh data directly: Blender 4.2's bmesh has no boolean layers
    bpy.ops.object.mode_set(mode='OBJECT')
    try:
        for obj in objects:
            me = obj.data
            n = len(me.polygons)
            attr = me.attributes.get(attribute)
            if attr is not None and (attr.domain != 'FACE' or attr.data_type != 'BOOLEAN'):
                me.attributes.remove(attr)
                attr = None
            if attr is None:
                attr = me.attributes.new(name=attribute, type='BOOLEAN', domain='FACE')
            vals = [False] * n
            if obj in fill:
                vals = [fill[obj]] * n
            else:
                attr.data.foreach_get("value", vals)
            sel = [False] * n
            me.polygons.foreach_get("select", sel)
            for i, s in enumerate(sel):
                if s:
                    vals[i] = value
            attr.data.foreach_set("value", vals)
            me.update()
    finally:
        bpy.ops.object.mode_set(mode='EDIT')


def make_instances_real(context, instances):
    """Turn collection-instance empties into real objects (each a single user, so modifiers can be
    applied), keep them selected, and remove the now-empty instancers. Returns how many objects were made."""
    view_layer = context.view_layer
    keep_active = view_layer.objects.active
    if keep_active in instances:
        keep_active = None  # it may be removed below
    others = [o for o in context.selected_objects if o not in instances]
    for o in context.selected_objects:
        o.select_set(False)
    made = []
    for inst in instances:
        inst.select_set(True)
        view_layer.objects.active = inst
        before = set(context.scene.objects)
        bpy.ops.object.duplicates_make_real(use_base_parent=False, use_hierarchy=True)
        new = [o for o in context.scene.objects if o not in before]
        for o in new:
            if o.data is not None and o.data.users > 1:
                o.data = o.data.copy()  # its own data: applying modifiers mustn't change the collection's
        made += new
        inst.select_set(False)
    for inst in instances:
        if not inst.children:
            bpy.data.objects.remove(inst)
        else:
            inst.instance_type = 'NONE'
    for o in others + made:
        if o.name in view_layer.objects:
            o.select_set(True)
    active = keep_active if keep_active and keep_active.name in view_layer.objects else (made[0] if made else None)
    if active is not None:
        view_layer.objects.active = active
    return len(made)


def revolve_axis(points):
    """The local axis ('X', 'Y' or 'Z') to revolve a profile around: the one it runs along most while
    sitting away from it (a vertical line beside the origin makes a cylinder around Z). A flat profile through
    the axis (a disc) has no length along any axis: then it's the axis it is farthest from, Z on a tie."""
    import mathutils
    lo = mathutils.Vector((min(p.x for p in points), min(p.y for p in points), min(p.z for p in points)))
    hi = mathutils.Vector((max(p.x for p in points), max(p.y for p in points), max(p.z for p in points)))
    size = max((hi - lo).length, 1e-6)
    best, best_score = 'Z', -1.0
    for i, name in ((2, 'Z'), (0, 'X'), (1, 'Y')):  # Z first: it wins ties
        others = [j for j in range(3) if j != i]
        radius = sum((p[others[0]] ** 2 + p[others[1]] ** 2) ** 0.5 for p in points) / len(points)
        score = radius * ((hi[i] - lo[i]) + 0.01 * size)
        if score > best_score + 1e-9:
            best, best_score = name, score
    return best


class ToolkitPanel(bpy.types.Operator):
    bl_description = "Object Panel Operator"
    bl_idname = "keyops.toolkit_panel"
    bl_label = "Object Operator"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def description(cls, context, properties):
        return get_description(properties.type)

    type: bpy.props.StringProperty() # type: ignore
    select_children: bpy.props.BoolProperty(name="Select Children", default=True) # type: ignore    
    select_parent: bpy.props.BoolProperty(name="Select Parent", default=True) # type: ignore
    select_top_parent: bpy.props.BoolProperty(name="Select Top Parent", default=True) # type: ignore
    # set_material_index: bpy.props.BoolProperty(name="Set Material Index", default=False) # type: ignore
    join_objects: bpy.props.BoolProperty(name="Join Objects", default=True) # type: ignore
    apply_instances: bpy.props.BoolProperty(name="Apply Instances", default=True) # type: ignore
    scale: bpy.props.FloatProperty(name="Scale", default=5.0) # type: ignore
    mix_factor: bpy.props.FloatProperty(name="Mix Factor", default=1.0, min=0.0, max=1.0) # type: ignore
    set_orgin_to_geometry: bpy.props.BoolProperty(name="Set Origin to Geometry", default=True) # type: ignore
    subdivide: bpy.props.IntProperty(name="Subdivide", default=6, min=0, max=10) # type: ignore
    try_deduplicate_materials: bpy.props.BoolProperty(name="Try Deduplicate Materials", default=True) # type: ignore
    triangulate: bpy.props.BoolProperty(name="Triangulate", default=False) # type: ignore
    rename_uv_layer: bpy.props.BoolProperty(name="Rename UV Layer 0 To UVMap", default=True) # type: ignore
    join_children: bpy.props.BoolProperty(name="Join Children", default=True) # type: ignore
    world_offset: bpy.props.BoolProperty(name="World Offset", default=False) # type: ignore
    world_scale: bpy.props.BoolProperty(name="World Scale", default=True) # type: ignore
    scale_triplanar: bpy.props.FloatProperty(name="Scale", default=0.5) # type: ignore
    tri_size: bpy.props.FloatProperty(name="Texture Size", default=1.0, min=0.0001, soft_max=10.0, subtype='DISTANCE',
                                      description="How many metres one UV tile covers") # type: ignore
    tri_world_rotation: bpy.props.BoolProperty(name="World Rotation", default=False,
                                               description="Project along the world axes instead of the object's own") # type: ignore
    tri_offset_x: bpy.props.FloatProperty(name="Offset X", default=0.0) # type: ignore
    tri_offset_y: bpy.props.FloatProperty(name="Offset Y", default=0.0) # type: ignore
    rotation_triplanar: bpy.props.FloatProperty(name="Rotation", default=0.0) # type: ignore
    axis_x: bpy.props.FloatProperty(name="X", default=0.5) # type: ignore
    axis_y: bpy.props.FloatProperty(name="Y", default=0.5 ) # type: ignore
    appy_triplanar: bpy.props.BoolProperty(name="Apply Triplanar", default=False) # type: ignore
    recalculate_normals: bpy.props.BoolProperty(name="Recalculate Normals", default=False) # type: ignore
    triangulate_end: bpy.props.BoolProperty(name="Triangulate End", default=True) # type: ignore
    angle_to_skip: bpy.props.FloatProperty(name="Angle to Skip", subtype='ANGLE', default=1.5708, min=0.0, max=1.5708) # type: ignore
    full_edge_loops: bpy.props.BoolProperty(name="Full Edge Loops", default=True) # type: ignore
    angle_to_add: bpy.props.FloatProperty(name="Angle to Add", subtype='ANGLE', default=1.5708, min=0.0, max=1.5708) # type: ignore
    use_full_edge_loops: bpy.props.BoolProperty(name="Full Edge Loops", default=True) # type: ignore
    convert_to_options: bpy.props.EnumProperty(name="Convert To", 
                                               items=[("Insta_Apply_Modifiers", "Apply Viewport Modifiers", "Apply Modifiers", "MODIFIER_ON", 0),
                                                      ("Mesh", "Mesh", "Mesh", "OUTLINER_OB_MESH", 1),
                                                      ("Curve", "Curve", "Curve", "OUTLINER_OB_CURVE", 2),
                                                      ("Curves", "Curves", "Curves", "OUTLINER_OB_CURVES", 3),
                                                      ("Grease_Pencil", "Grease Pencil", "Grease Pencil", "OUTLINER_OB_GREASEPENCIL", 4)],
                                                      default="Insta_Apply_Modifiers") # type: ignore
    remove_modifiers: bpy.props.BoolProperty(name="Remove Modifiers", default=True) # type: ignore
    ovveride_color: bpy.props.BoolProperty(name="Override Color", default=False) # type: ignore
    ovveride_color_vec: bpy.props.FloatVectorProperty(name="Color", default=(0.0, 0.0, 0.0, 1.0), subtype='COLOR', size=4) # type: ignore
    instance: bpy.props.BoolProperty(name="Instanced", description="Might provde better viewport performance, but some modifiers and exporters will not work", default=False) # type: ignore
    screw_axis: bpy.props.EnumProperty(name="Axis", default="AUTO",
                                       items=[("AUTO", "Auto", "Pick the axis from the selected profile: the one it "
                                               "runs along and sits away from, so revolving it makes a round wall"),
                                              ("X", "X", "Revolve around the object's X axis"),
                                              ("Y", "Y", "Revolve around the object's Y axis"),
                                              ("Z", "Z", "Revolve around the object's Z axis")]) # type: ignore
    screw_steps: bpy.props.IntProperty(name="Steps", default=32, min=3, max=512) # type: ignore
    seprate_by: bpy.props.EnumProperty(name="Separate By",
                                       items=[("MATERIAL", "Material", "Separate by Material", "MATERIAL", 0),
                                              ("LOOSE", "Loose Parts", "Separate by Loose Islands", "LOOSE", 1)],
                                        default="LOOSE") # type: ignore
    def invoke(self, context, event):
        global ev 
        ev = []
        if event.ctrl:
            ev.append("Ctrl")
        if event.shift:
            ev.append("Shift")
        if event.alt:
            ev.append("Alt")

        return self.execute(context)
    
    @classmethod
    def description(cls, context, properties):
        return get_description(properties.type)
    
    def draw(self, context):
        #add operation text + icon label for all!
        layout = self.layout
        # if self.type == "offset_uv":
        #     layout.label(text="Offset UV", icon="AREA_JOIN")
        #     if context.mode == 'EDIT_MESH':
        #         layout.prop(self, "true_false")
        if self.type == "Triplanar_UV_Mapping":
            layout.label(text="Triplanar UV", icon_value=get_icon("ops_triplanar_uv"))
            layout.prop(self, "tri_size")
            layout.prop(self, "rotation_triplanar")
            row = layout.row(align=True)
            row.prop(self, "world_scale", toggle=True)
            row.prop(self, "tri_world_rotation", toggle=True)
            row.prop(self, "world_offset", toggle=True)
            row = layout.row(align=True)
            row.prop(self, "tri_offset_x")
            row.prop(self, "tri_offset_y")
            layout.prop(self, "appy_triplanar")
            layout.label(text="Per-axis scale and rotation: in the modifier", icon='INFO')
        elif self.type == "Smart_Join_Objects":
            layout.label(text="Quick Join Objects", icon_value=get_icon("union"))
            # layout.prop(self, "set_material_index")   
            layout.prop(self, "join_objects")  
            layout.prop(self, "join_children")   
            layout.prop(self, "apply_instances") 
            layout.prop(self, "rename_uv_layer")
            layout.prop(self, "recalculate_normals")
            layout.prop(self, "triangulate")
        elif self.type == "set_sphere_normal":
            layout.prop(self, "mix_factor")
            layout.prop(self, "scale")
            layout.prop(self, "subdivide")
            layout.prop(self, "set_orgin_to_geometry")
        elif self.type == "set_normal_from_selection":
            layout.prop(self, "mix_factor")
        elif self.type == "subdivide_cylinder":
            layout.prop(self, "triangulate_end")
            layout.prop(self, "angle_to_add")
            layout.prop(self, "use_full_edge_loops")
        elif self.type == "un_subdivide_cylinder":
            layout.prop(self, "angle_to_skip")
            layout.prop(self, "full_edge_loops")
        elif self.type == "change_cylinder_segments_modifier":
            layout.row().prop(self, "screw_axis", expand=True)
            layout.prop(self, "screw_steps")
        elif self.type == "Instant_Apply_Modifiers":
            layout.label(text="Apply All Modifiers", icon_value=get_icon("mesh"))
            layout.prop(self, "convert_to_options", text="Convert To")
        elif self.type == "duplicate_linked_modifiers":
            layout.label(text="Duplicate Linked Modifiers", icon="LINKED")
            layout.prop(self, "instance")
        elif self.type == "seprate_objects_by":
            layout.label(text="Seperate", icon_value=get_icon("slice"))
            layout.scale_x = 1.2
            layout.prop(self, "seprate_by", text="by")
        elif self.type == "clear_custom_normals":
            layout.label(text="Clear Normals", icon="X")

    def execute(self, context):
        if self.type in EDIT_MESH_TYPES and context.mode != 'EDIT_MESH':
            self.report({'WARNING'}, "Only works in mesh Edit Mode")
            return {'CANCELLED'}

        if self.type in OBJECT_MODE_TYPES and context.mode != 'OBJECT':
            self.report({'WARNING'}, "Only works in Object Mode")
            return {'CANCELLED'}

        # These switch to Object Mode themselves
        if self.type in SWITCH_TO_OBJECT_MODE_TYPES or (self.type == "Instant_Apply_Modifiers" and (self.convert_to_options != "Insta_Apply_Modifiers" or context.mode != 'EDIT_MESH')):
            if context.mode != 'OBJECT' and context.active_object is not None:
                bpy.ops.object.mode_set(mode='OBJECT')

        def add_UV_offset_modifier(obj):
            if obj.modifiers.get("Offset UV") is None:
                obj.modifiers.new('Offset UV', 'NODES')
                obj.modifiers['Offset UV'].node_group = bpy.data.node_groups['Offset UV']
                if bpy.context.mode == 'OBJECT':
                    if  BLENDER_VERSION_MAJOR_POINT_MINOR >= 5.2:
                        obj.modifiers["Offset UV"].properties.inputs.Socket_2.value = True
                    else:
                        obj.modifiers["Offset UV"]["Socket_2"] = True

                if bpy.context.mode == 'EDIT_MESH': 
                    mod = obj.modifiers["Offset UV"]
                    if BLENDER_VERSION_MAJOR_POINT_MINOR >= 5.2:
                        mod.properties.inputs.Socket_2.attribute_name = "Offset_UV"
                        mod.properties.inputs.Socket_2.type = "ATTRIBUTE"
                    else:
                        mod["Socket_2_use_attribute"] = True
                        mod["Socket_2_attribute_name"] = "Offset_UV"

        if self.type == "Triplanar_UV_Mapping":
            active_object = bpy.context.active_object
            group = get_node_group(TRIPLANAR_GROUP)
            edit = context.mode == 'EDIT_MESH'
            meshes = [o for o in bpy.context.selected_objects if o.type == 'MESH']
            fill = {}
            for obj in meshes:
                bpy.context.view_layer.objects.active = obj
                if obj.data.uv_layers.active is None:
                    obj.data.uv_layers.new(name="UVMap")
                uv_name = obj.data.uv_layers.active.name
                mod = obj.modifiers.get(TRIPLANAR_MOD)
                existed = mod is not None
                if mod is None:
                    mod = obj.modifiers.new(TRIPLANAR_MOD, 'NODES')
                mod.node_group = group
                if edit:
                    # only the selected faces: the Selection input reads a face attribute set on them.
                    # A modifier that covered the whole object keeps covering it (attribute starts all on)
                    ident = gn_input_id(mod, "Selection")
                    if ident and not gn_ident_uses_attribute(mod, ident):
                        fill[obj] = existed
                    set_gn_attribute_input(obj, mod, "Selection", TRIPLANAR_ATTR)
                else:
                    set_gn_input(mod, "Selection", True)
                set_gn_input(mod, "UV Map", uv_name)
                set_gn_input(mod, "Texture Size", self.tri_size)
                set_gn_input(mod, "Rotation", self.rotation_triplanar)
                set_gn_input(mod, "World Scale", self.world_scale)
                set_gn_input(mod, "World Rotation", self.tri_world_rotation)
                set_gn_input(mod, "World Offset", self.world_offset)
                set_gn_input(mod, "Offset X", self.tri_offset_x)
                set_gn_input(mod, "Offset Y", self.tri_offset_y)
                mod.show_group_selector = False
                obj.data.update()
            if edit:
                set_selected_faces_flag(meshes, TRIPLANAR_ATTR, True, fill)

            if self.appy_triplanar and not edit:
                for obj in [o for o in bpy.context.selected_objects if o.modifiers.get(TRIPLANAR_MOD)]:
                    bpy.context.view_layer.objects.active = obj
                    bpy.ops.object.modifier_apply(modifier=TRIPLANAR_MOD)

            bpy.context.view_layer.objects.active = active_object

        elif self.type == "Remove_Triplanar_UV_Mapping":
            active_object = bpy.context.active_object

            if context.mode == 'EDIT_MESH':
                # Edit Mode: take the selected faces out of the mapping, keep the modifier
                targets, fill = [], {}
                for obj in [o for o in bpy.context.selected_objects if o.type == 'MESH']:
                    mod = obj.modifiers.get(TRIPLANAR_MOD)
                    if mod is None or mod.node_group is None:
                        continue
                    ident = gn_input_id(mod, "Selection")
                    if ident is None:
                        continue
                    if not gn_ident_uses_attribute(mod, ident):
                        fill[obj] = True  # it covered the whole object
                        set_gn_attribute_input(obj, mod, "Selection", TRIPLANAR_ATTR)
                    targets.append(obj)
                set_selected_faces_flag(targets, TRIPLANAR_ATTR, False, fill)
                return {'FINISHED'}

            for obj in bpy.context.selected_objects:
                if obj.type == 'MESH':
                    bpy.context.view_layer.objects.active = obj
                    for name in (TRIPLANAR_MOD, "Triplanar UV Mapping"):  # the new modifier and the one from older versions
                        if obj.modifiers.get(name) is not None:
                            obj.modifiers.remove(obj.modifiers[name])
            bpy.context.view_layer.objects.active = active_object

        elif self.type == "offset_uv":
            active_object = bpy.context.active_object
            get_node_group("Offset UV")

            for area in bpy.context.screen.areas:
                if area.type == 'IMAGE_EDITOR':
                    with context.temp_override(area=area):
                        if not area.spaces.active.uv_editor.show_modified_edges:
                            area.spaces.active.uv_editor.show_modified_edges = True

            offset_targets, offset_fill = [], {}
            for obj in bpy.context.selected_objects:
                #add option to ctrl click for forcing adding a new modifier
                if obj.type == 'MESH':
                    if bpy.context.mode == 'OBJECT':
                        add_UV_offset_modifier(obj)
                    if bpy.context.mode == 'EDIT_MESH':
                        if obj.data.total_vert_sel > 0:
                            existed = obj.modifiers.get("Offset UV") is not None
                            add_UV_offset_modifier(obj)
                            mod = obj.modifiers["Offset UV"]
                            if not gn_ident_uses_attribute(mod, "Socket_2"):
                                # it offset the whole object (or nothing): the unselected faces keep that
                                offset_fill[obj] = existed and bool(get_offset_uv_value(mod))
                                set_gn_ident_attribute(obj, mod, "Socket_2", OFFSET_UV_ATTR)
                            offset_targets.append(obj)

                    for mod in obj.modifiers:
                        if mod.name == "Offset UV":
                            active_uv_name = obj.data.uv_layers.active.name
                            if BLENDER_VERSION_MAJOR_POINT_MINOR >= 5.2:
                                uv_name_input = mod.properties.inputs.Socket_5
                                current_uv_name = uv_name_input.value
                            else:
                                current_uv_name = mod["Socket_5"]
                            if current_uv_name == "UVMap" and active_uv_name != "UVMap":
                                if BLENDER_VERSION_MAJOR_POINT_MINOR >= 5.2:
                                    uv_name_input.value = active_uv_name
                                else:
                                    mod["Socket_5"] = active_uv_name
                                obj.modifiers["Offset UV"].show_group_selector = False
                                break

                bpy.context.view_layer.objects.active = active_object

            if offset_targets:
                set_selected_faces_flag(offset_targets, OFFSET_UV_ATTR, True, offset_fill)

        elif self.type == "Remove_Offset_UV":
            if context.mode != 'EDIT_MESH':
                active_object = bpy.context.active_object

                for obj in bpy.context.selected_objects:
                    if obj.type == 'MESH':
                        bpy.context.view_layer.objects.active = obj
                        if bpy.context.object.modifiers.get("Offset UV") is not None:
                            bpy.context.object.modifiers.remove(bpy.context.object.modifiers['Offset UV'])
                bpy.context.view_layer.objects.active = active_object
            else:
                # Edit Mode: take the selected faces out of the offset, keep the modifier
                targets, fill = [], {}
                for obj in [o for o in bpy.context.selected_objects if o.type == 'MESH']:
                    mod = obj.modifiers.get("Offset UV")
                    if mod is None or mod.node_group is None:
                        continue
                    if not gn_ident_uses_attribute(mod, "Socket_2"):
                        fill[obj] = bool(get_offset_uv_value(mod))  # it covered the whole object (or nothing)
                        set_gn_ident_attribute(obj, mod, "Socket_2", OFFSET_UV_ATTR)
                    targets.append(obj)
                set_selected_faces_flag(targets, OFFSET_UV_ATTR, False, fill)

        elif self.type == "set_sphere_normal":
            current_selectded_objects = [obj for obj in bpy.context.selected_objects if obj.type == 'MESH']
            if not current_selectded_objects:
                self.report({'WARNING'}, "No mesh objects selected")
                return {'CANCELLED'}

            if self.set_orgin_to_geometry == True:
                bpy.ops.object.origin_set(type='ORIGIN_GEOMETRY', center='BOUNDS')

            for obj in current_selectded_objects:
                bpy.context.view_layer.objects.active = obj
                bpy.ops.view3d.snap_cursor_to_active()
                bpy.ops.keyops.add_mesh(mesh_type='QUADSPHERE', scale_property=self.scale, use_relative_scale=False, sub_amount=self.subdivide)

                bpy.ops.object.shade_smooth()
                bpy.context.object.display_type = 'WIRE'
                sphere_object = bpy.context.active_object

                bpy.context.view_layer.objects.active = obj
                if bpy.app.version >= (4, 1, 0):
                        pass
                else:
                    bpy.ops.object.shade_smooth(use_auto_smooth=True)
                bpy.ops.object.modifier_add(type='DATA_TRANSFER')
                data_transfer_modifier = bpy.context.object.modifiers[-1]
                data_transfer_modifier.use_loop_data = True
                data_transfer_modifier.data_types_loops = {'CUSTOM_NORMAL'}
                data_transfer_modifier.mix_factor = self.mix_factor
                data_transfer_modifier.object = sphere_object

        elif self.type == "set_normal_from_selection":
            if context.active_object is None or context.active_object.type != 'MESH':
                self.report({'WARNING'}, "Needs an active mesh object")
                return {'CANCELLED'}
            if bpy.context.mode != 'EDIT_MESH':
                bpy.ops.object.mode_set(mode='EDIT')
            if context.active_object.data.total_vert_sel == 0:
                self.report({'WARNING'}, "Nothing selected")
                return {'CANCELLED'}
            bpy.ops.mesh.duplicate_move(MESH_OT_duplicate={"mode":1}, TRANSFORM_OT_translate={"value":(0, 0, 0), "orient_type":'GLOBAL', "orient_matrix":((0, 0, 0), (0, 0, 0), (0, 0, 0)), "orient_matrix_type":'GLOBAL', "constraint_axis":(False, False, False), "mirror":False, "snap":False, "snap_elements":{'INCREMENT'}, "use_snap_project":False, "snap_target":'CLOSEST', "use_snap_self":True, "use_snap_edit":True, "use_snap_nonedit":True, "use_snap_selectable":False, "snap_point":(0, 0, 0), "snap_align":False, "snap_normal":(0, 0, 0), "gpencil_strokes":False, "cursor_transform":False, "texture_space":False, "remove_on_cancel":False, "use_duplicated_keyframes":False, "view2d_edge_pan":False, "release_confirm":False, "use_accurate":False, "use_automerge_and_split":False})
            bpy.ops.mesh.separate(type='SELECTED')
            duplicated_object = bpy.context.selected_objects[1]
            duplicated_object.modifiers.clear()
            current_name = duplicated_object.name
            duplicated_object.name = current_name + "_normal_transfer"

            bpy.ops.object.editmode_toggle()

            bpy.context.view_layer.objects.active = bpy.context.selected_objects[0]
            if bpy.app.version >= (4, 1, 0):
                pass
            else:
                bpy.ops.object.shade_smooth(use_auto_smooth=True)
            bpy.ops.object.modifier_add(type='DATA_TRANSFER')
            data_transfer_modifier = bpy.context.object.modifiers[-1]
            data_transfer_modifier.use_loop_data = True
            data_transfer_modifier.data_types_loops = {'CUSTOM_NORMAL'}
            data_transfer_modifier.mix_factor = self.mix_factor
            data_transfer_modifier.object = duplicated_object
            
        elif self.type == "seprate_objects_by":
            if self.seprate_by == "MATERIAL":
                bpy.ops.mesh.separate(type='MATERIAL')
            elif self.seprate_by == "LOOSE":
                bpy.ops.mesh.separate(type='LOOSE')

        elif self.type == "unique_collection_duplicat":
            if bpy.data.collections.get("high"):
                self.default_name = "low"
            else:
                self.default_name = "high"
        
            bpy.ops.object.duplicate()
            move_selected_to_new_collection(context, self.default_name)

            objects_to_duplicate = [obj for obj in context.selected_objects if obj.data and obj.data.users > 1]

            for obj in objects_to_duplicate:

                obj.data = obj.data.copy()
                #should auto get all booleons, so they do not need to be selected
                booleans = [mod for mod in obj.modifiers if mod.type == 'BOOLEAN' and mod.object and mod.object.data.users > 1]

                for mod in booleans:
                    mod.object.data = mod.object.data.copy()

        elif self.type == "Smart_Join_Objects":
            #import time
            #exec_time = time.time()
            if bpy.context.mode == 'EDIT_MESH':                                                             
                bpy.ops.object.mode_set(mode='OBJECT')
            
            new_selected_meshes = bpy.context.selected_objects
            new_selected_meshes = [obj for obj in new_selected_meshes if (obj.type == 'MESH' or obj.type == 'CURVE' or obj.type == 'INSTANCE') and obj.display_type != 'WIRE']

            if len(new_selected_meshes) == 0:
                self.report({'WARNING'}, "No Objects Selected")
                return {'CANCELLED'}
            
            elif bpy.context.active_object is None:
                bpy.context.view_layer.objects.active = new_selected_meshes[0]

            if self.join_children:
                bpy.ops.object.select_grouped(extend=True, type='CHILDREN_RECURSIVE')
            
            cursor_loc = context.scene.cursor.location
            pos2 = (cursor_loc[0], cursor_loc[1], cursor_loc[2])
            bpy.ops.view3d.snap_cursor_to_active()

            if self.apply_instances == True:
                bpy.ops.object.duplicates_make_real()

            bpy.ops.object.select_all(action='DESELECT')

            for selected_obj in new_selected_meshes:
                selected_obj.select_set(True)

            bpy.context.view_layer.objects.active = new_selected_meshes[0]

            bpy.ops.object.make_single_user(object=True, obdata=True, material=False, animation=False, obdata_animation=False)
            bpy.ops.object.parent_clear(type='CLEAR_KEEP_TRANSFORM')
            #bpy.ops.object.convert(target='MESH')
            bpy.ops.keyops.toolkit_panel(type="Instant_Apply_Modifiers")

            new_selected_meshes = bpy.context.selected_objects
        
            if self.rename_uv_layer == True:
                for obj in new_selected_meshes:
                    if obj.type == 'MESH':
                        if obj.data.uv_layers.active is not None:
                            #if it already has a "UVMap", it needs to rename it to old
                            if obj.data.uv_layers[0].name != "UVMap":
                                obj.data.uv_layers[0].name = "UVMap"

            for selected_obj in new_selected_meshes:
                selected_obj.select_set(True)
                bpy.context.view_layer.objects.active = selected_obj
                bpy.ops.mesh.customdata_custom_splitnormals_add()

            if self.join_objects == True:
                bpy.ops.object.join()
                if self.triangulate == True:
                    bpy.ops.object.modifier_add(type='TRIANGULATE')
            else:
                if self.triangulate == True:
                    for selected_obj in new_selected_meshes:
                        bpy.context.view_layer.objects.active = selected_obj
                        bpy.ops.object.modifier_add(type='TRIANGULATE')
            
            bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
            if bpy.app.version <= (4, 0, 0):
                bpy.context.object.data.use_auto_smooth = True

            # if self.set_material_index == True and feature_on("material_index"):
            #     bpy.ops.keyops.material_index(type="Make_Material_Index")
            bpy.ops.object.origin_set(type='ORIGIN_CURSOR', center='MEDIAN')
            context.scene.cursor.location = (pos2[0], pos2[1], pos2[2])

            if self.recalculate_normals == True:
                bpy.ops.object.mode_set(mode='EDIT')
                bpy.ops.mesh.select_all(action='SELECT')
                bpy.ops.mesh.normals_make_consistent(inside=False)
                bpy.ops.object.mode_set(mode='OBJECT')

            #perf_time = time.time() - perf_time
            #print(f"Total Selection Time: {perf_time:.4f} seconds")
            #can crash sometimes, dont know why, debug
            #needs a way to make sure to presver normals, maybe add custom split normals data if it does not have it?, no does not work
            #print(f"Total Time: {time.time() - exec_time:.4f} seconds")
        elif self.type == "Instant_Apply_Modifiers":
            import time
            perf_time = time.time()

            # collection instances: make their objects real first, so their modifiers can be applied too
            instances = [o for o in bpy.context.selected_objects
                         if o.type == 'EMPTY' and o.instance_type == 'COLLECTION' and o.instance_collection]
            if instances:
                made_real = make_instances_real(bpy.context, instances)
                self.report({'INFO'}, f"Made {len(instances)} collection instance(s) real ({made_real} objects)")

            if self.convert_to_options == "Insta_Apply_Modifiers":
                new_selected_objects = bpy.context.selected_objects
                new_selected_meshes = [obj for obj in new_selected_objects if obj.type == 'MESH']
                selected_curves = [obj for obj in new_selected_objects if obj.type == 'CURVE' or obj.type == 'FONT' or obj.type == 'SURFACE' or obj.type == 'META']
                active_object = bpy.context.active_object

                if new_selected_objects:
                    depsgraph = bpy.context.evaluated_depsgraph_get()
                    for obj in new_selected_meshes:
                        object_eval = obj.evaluated_get(depsgraph)
                        mesh_from_eval = bpy.data.meshes.new_from_object(object_eval, depsgraph=depsgraph)

                        if obj.mode != 'EDIT':
                            obj.data = mesh_from_eval
                        else:
                            bm = bmesh.from_edit_mesh(obj.data)
                            bm.clear()
                            bm.from_mesh(mesh_from_eval)
                            bmesh.update_edit_mesh(obj.data)
                            
                        if self.remove_modifiers:
                            obj.modifiers.clear()

                    for obj in selected_curves:
                        name = obj.name
                 
                        object_collection = obj.users_collection[0]

                        object_eval = obj.evaluated_get(depsgraph)
                        mesh_from_eval = bpy.data.meshes.new_from_object(object_eval, depsgraph=depsgraph)

                        new_obj = bpy.data.objects.new("temp_mesh", mesh_from_eval)
                        object_collection.objects.link(new_obj)

                        new_obj.matrix_world = obj.matrix_world
                        new_obj.select_set(True)
                        bpy.data.objects.remove(obj)

                        # restore the original name
                        new_obj.name = name

                        #set the new object as active if the old object was active
                        if obj == active_object:
                            active_object = new_obj
               
                    bpy.context.view_layer.objects.active = active_object
                   
                else:
                    self.report({'WARNING'}, "No Objects are Selected")
                print(f"Total Time: {time.time() - perf_time:.4f} seconds")

            elif self.convert_to_options == "Mesh":
                bpy.ops.object.convert(target='MESH')
            elif self.convert_to_options == "Curve":
                bpy.ops.object.convert(target='CURVE')
            elif self.convert_to_options == "Curves":
                bpy.ops.object.convert(target='CURVES')
            elif self.convert_to_options == "Grease_Pencil":
                bpy.ops.object.convert(target='GREASEPENCIL' if BLENDER_VERSION >= (4, 3, 0) else 'GPENCIL')
            return {'FINISHED'}

        elif self.type == "toggle_high_low":
            if bpy.context.scene.collection.children.get("high") is not None and bpy.context.scene.collection.children.get("low") is not None:
                high_index = bpy.context.scene.collection.children.find("high") + 1
                low_index = bpy.context.scene.collection.children.find("low") + 1
                active_index = bpy.context.scene.collection.children.find(bpy.context.view_layer.active_layer_collection.name) + 1
                if active_index == high_index:
                    bpy.ops.object.hide_collection(collection_index=low_index, extend=False)
                else:
                    bpy.ops.object.hide_collection(collection_index=high_index, extend=False)
            else:
                self.report({'WARNING'}, "high or low collections not found")
    
        elif self.type == "high":
            if bpy.context.scene.collection.children.get("high") is None:
                if len(bpy.context.scene.collection.children) == 1 and not bpy.context.scene.collection.children[0].name == "low":
                    bpy.context.scene.collection.children[0].name = "high"
                else:
                    move_selected_to_new_collection(context, "high")
            else:
                move_selected_to_collection(context, bpy.context.scene.collection.children["high"])

        elif self.type == "low":
            if bpy.context.scene.collection.children.get("low") is None:
                if len(bpy.context.scene.collection.children) == 1 and not bpy.context.scene.collection.children[0].name == "high":
                    bpy.context.scene.collection.children[0].name = "low"
                else:
                    move_selected_to_new_collection(context, "low")
            else:
                move_selected_to_collection(context, bpy.context.scene.collection.children["low"])

        elif self.type == "un_subdivide_cylinder":
            bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type='EDGE')

            for obj in [o for o in context.objects_in_mode if o.type == 'MESH']:
                if obj.data.total_vert_sel > 0:
                    context.view_layer.objects.active = obj
                    if obj.data.attributes.get('Edge_Un_Subdivied_Cylinder') is None:
                        obj.data.attributes.new(name='Edge_Un_Subdivied_Cylinder', type='BOOLEAN', domain='EDGE')
                    obj.data.attributes.active = obj.data.attributes.get('Edge_Un_Subdivied_Cylinder')
                    obj.data.update()
                    bpy.ops.mesh.attribute_set(value_bool=True)

            for obj in [o for o in context.objects_in_mode if o.type == 'MESH']:
                if obj.data.total_vert_sel > 0:    
                    mesh = obj.data
                    bm = bmesh.from_edit_mesh(mesh)
                    current_selection = [e for e in bm.edges if e.select]

                    if len(current_selection) == 0:
                        self.report({'INFO'}, "No edges selected")
                        obj.data.attributes.remove(obj.data.attributes.get('Edge_Un_Subdivied_Cylinder'))
                        return {'CANCELLED'}
                    
                    bpy.ops.mesh.select_all(action='DESELECT')
                    current_selection[0].select = True

                    select_ring()
                    bpy.ops.mesh.select_nth('EXEC_DEFAULT', True, skip=1, nth=1, offset=0)

                    #compare if current_selection does not match any in the new_selection, if then increase the offset with +1
                    new_selection = [e for e in bm.edges if e.select]
                    if any(e in current_selection for e in new_selection):
                        select_ring()
                        bpy.ops.mesh.select_nth('EXEC_DEFAULT', True, skip=1, nth=1, offset=1)

                    select_loop()

                    if self.angle_to_skip <= 1.570:
                        bpy.ops.mesh.select_all(action='INVERT')
                        bpy.ops.mesh.edges_select_sharp(sharpness=self.angle_to_skip)
                        bpy.ops.mesh.select_all(action='INVERT')
                        if self.full_edge_loops == True:
                            select_loop()

                    bpy.ops.mesh.dissolve_mode('EXEC_DEFAULT', True, use_verts=True)
                    bpy.ops.mesh.select_by_attribute()

                    bmesh.update_edit_mesh(mesh)
                    bm.free()

            for obj in [o for o in context.objects_in_mode if o.type == 'MESH']:
                if obj.data.attributes.get('Edge_Un_Subdivied_Cylinder') is not None:
                    context.view_layer.objects.active = obj
                    bpy.ops.mesh.select_by_attribute()
                    obj.data.attributes.remove(obj.data.attributes.get('Edge_Un_Subdivied_Cylinder'))
                    
        elif self.type == "subdivide_cylinder":
            mesh_obj = bpy.context.active_object

            bm = bmesh.from_edit_mesh(mesh_obj.data)

            active_edge = bm.select_history.active
            selected_edges = [e for e in bm.edges if e.select]

            bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type='EDGE')

            if len(selected_edges) == 0:
                self.report({'WARNING'}, "No edges selected")
                return {'CANCELLED'}

            if active_edge is None or not isinstance(active_edge, bmesh.types.BMEdge):
                loop = selected_edges[0].link_loops[0]
            else:
                loop = active_edge.link_loops[0]

            next_loop = loop.link_loop_next

            for edge in bm.edges:
                edge.select = False
            next_loop.edge.select = True

            select_ring()
            select_loop()

            if self.angle_to_add <= 1.570:
                bm = bmesh.from_edit_mesh(mesh_obj.data)
                # Define the angle threshold for edge deletion
                angle_threshold = self.angle_to_add  # already in radians (subtype ANGLE)

                # Loop through all edges in the mesh
                for edge in bm.edges:
                    # Check if the edge has exactly 2 faces
                    if len(edge.link_faces) == 2:
                        # Calculate the angle between the connected faces
                        angle = edge.calc_face_angle()

                        # Check if the angle is below the threshold
                        if angle < angle_threshold:
                            # Mark the edge to be deselected
                            edge.select = False
                    else:
                        # Handle the case where the edge doesn't have 2 faces
                        self.report({'WARNING'}, "Edge doesn't use 2 faces")

                # Update the mesh
                bmesh.update_edit_mesh(mesh_obj.data)

            if self.use_full_edge_loops == True:
                select_loop()


            bpy.ops.mesh.connect2()
            bpy.ops.mesh.set_mesh_edge_flow(tension=180, iterations=3)

            if self.triangulate_end == True:
                bm = bmesh.from_edit_mesh(mesh_obj.data)

                new_selected_edges = [e for e in bm.edges if e.select]
                
                select_ring()
                bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type='VERT')
                bpy.ops.mesh.region_to_loop()
                bpy.ops.mesh.loop_to_region()
                bpy.ops.mesh.quads_convert_to_tris(quad_method='BEAUTY', ngon_method='BEAUTY')

                for edge in bm.edges:
                    edge.select = False

                for edge in new_selected_edges:
                    edge.select = True

                bmesh.update_edit_mesh(mesh_obj.data)
                bm.free()

                bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type='EDGE')

        elif self.type == "change_cylinder_segments_modifier":
            obj = bpy.context.active_object
            bm = bmesh.from_edit_mesh(obj.data)
            profile = [v.co.copy() for v in bm.verts if v.select]
            if not profile:
                self.report({'WARNING'}, "Select the profile edges to revolve")
                return {'CANCELLED'}
            axis = self.screw_axis if self.screw_axis != "AUTO" else revolve_axis(profile)

            bpy.ops.mesh.select_all(action='INVERT')
            bpy.ops.mesh.delete(type='EDGE')

            mod = obj.modifiers.new(type='SCREW', name='Screw')
            mod.axis = axis
            mod.use_normal_calculate = True
            mod.use_merge_vertices = True
            mod.steps = self.screw_steps
            mod.render_steps = self.screw_steps
            bpy.ops.object.modifier_move_to_index(modifier=mod.name, index=0)
            self.report({'INFO'}, f"Revolving around {axis}")

        elif self.type == "clear_custom_normals":
            selection = bpy.context.selected_objects
            old_version = BLENDER_VERSION < (4, 5)

            if old_version:
                for obj in selection:
                    if obj.type == 'MESH':
                        bpy.context.view_layer.objects.active = obj
                        bpy.ops.mesh.customdata_custom_splitnormals_clear()
            else:
                for obj in selection:
                    if obj.type == 'MESH':
                        for atri in obj.data.attributes:
                            if atri.name == "custom_normal":
                                obj.data.attributes.remove(atri)

        elif self.type == "cleanup":
            bpy.ops.object.select_all(action='DESELECT')
            bpy.ops.object.select_all(action='SELECT')
            bpy.ops.object.delete(use_global=False)

        elif self.type == "set_vertex_color":
            space = context.space_data
            if space is not None and space.type == 'VIEW_3D' and space.shading.color_type != 'VERTEX':
                space.shading.color_type = 'VERTEX'

            selection = [o for o in context.objects_in_mode if o.type == 'MESH']

            for obj in selection:
                if obj.data.total_vert_sel > 0: 
                    if obj.data.attributes.active_color is None:
                        context.view_layer.objects.active = obj
                        obj.data.color_attributes.new(name="Vertex_Color", type="BYTE_COLOR", domain="POINT")
                        
                    active_attribute = obj.data.attributes.active_color.name

                    set_act_index = obj.data.attributes.find(active_attribute)
                    obj.data.attributes.active_index = set_act_index

            if not any(obj.data.total_vert_sel > 0 for obj in selection):
                self.report({'WARNING'}, "Nothing selected")
                return {'CANCELLED'}

            if self.ovveride_color != True:
                color = bpy.context.scene.keyops.vertex_color
            else:
                color = self.ovveride_color_vec
            bpy.ops.mesh.attribute_set(value_color=(color[0], color[1], color[2], color[3]))
       
        elif self.type == "duplicate_linked_modifiers":
            make_duplicate_linked(self, context)

        elif self.type == "duplicate_linked_modifiers_and_move":
            make_duplicate_linked(self, context)
            bpy.ops.transform.translate('INVOKE_DEFAULT')

        return {'FINISHED'}

class OBJECT_OT_duplicate_linked_modifiers(bpy.types.Operator):
    """Duplicate the selected objects sharing their modifier stack (a Geometry Nodes modifier reads the
    original's), then move the copies"""
    bl_idname = "object.duplicate_linked_modifiers"
    bl_label = "Duplicate Linked Modifiers"
    bl_options = {'REGISTER', 'UNDO'}
    instance: bpy.props.BoolProperty(name="Instanced", description="Might provde better viewport performance, but some modifiers and exporters will not work", default=False) # type: ignore

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and bool(context.selected_objects)

    def execute(self, context):
        make_duplicate_linked(self, context)
        return {'FINISHED'}

    def invoke(self, context, event):
        make_duplicate_linked(self, context)
        bpy.ops.transform.translate('INVOKE_DEFAULT')
        return {'FINISHED'}


def toggle_realtime_booleans(self, context):
    # Update callbacks fire on every assignment, not only when the value changes.
    if not bpy.context.window_manager.keyops.live_booleans:
        none_live_booleans.enable()
    elif ENTERING_TRANSFORM_OT_None_Live_Booleans.is_registered:
        none_live_booleans.disable()
        
def update_vertex_color(self, context):
    bpy.ops.keyops.toolkit_panel(type="set_vertex_color")  
    #bpy.ops.mesh.attribute_set(value_color=(bpy.context.scene.keyops.vertex_color[0], bpy.context.scene.keyops.vertex_color[1], bpy.context.scene.keyops.vertex_color[2], bpy.context.scene.keyops.vertex_color[3]))

def click_rgb_enum(self, context):
    if bpy.context.scene.RGB_Enum == 'R':
        bpy.ops.keyops.toolkit_panel(type="set_vertex_color", ovveride_color=True, ovveride_color_vec=(1.0, 0.0, 0.0, 1.0))
    elif bpy.context.scene.RGB_Enum == 'G':
        bpy.ops.keyops.toolkit_panel(type="set_vertex_color", ovveride_color=True, ovveride_color_vec=(0.0, 1.0, 0.0, 1.0))
    elif bpy.context.scene.RGB_Enum == 'B':
        bpy.ops.keyops.toolkit_panel(type="set_vertex_color", ovveride_color=True, ovveride_color_vec=(0.0, 0.0, 1.0, 1.0))

class ExtrudeEdgeByNormal(bpy.types.Operator):
    bl_idname = "mesh.extrude_edge_by_normal"
    bl_label = "Extrude Edge by Normal"
    bl_options = {'REGISTER', 'UNDO'}

    offset: bpy.props.FloatProperty(name="Offset", default=1) # type: ignore    

    def execute(self, context):
        #import time 
        #perf_time = time.time()
        node_group = get_node_group("Extrude Edge By Normal")

        node_group.is_mode_edit = True
        node_group.nodes["Extrude Mesh"].inputs["Offset Scale"].default_value = self.offset
        bpy.ops.geometry.execute_node_group(name=node_group.name)
        node_group.is_mode_edit = False
        #print(f"Total Time: {time.time() - perf_time:.4f} seconds")

        return {'FINISHED'}
    
def menu_extrude(self, context):
    if bpy.context.mode == 'EDIT_MESH' and not bpy.context.tool_settings.mesh_select_mode[2] == True:
        self.layout.operator(ExtrudeEdgeByNormal.bl_idname, text="Extrude Edge by Normal")
def draw_modifier_panel(self, context, draw_header=False):
        layout = self.layout
        prefs = get_keyops_prefs()

        box = layout.box()
        col = box.column(align=False)
        if draw_header:
            col.label(text="Modifiers", icon_value=get_icon("modifier"))
        # Create: the Fast tools first, then lattices
        col = box.column(align=False)
        col.label(text="Create")
        grid = col.column(align=False)
        row = grid.row(align=False)
        row.operator("keyops.fast_bevel", text="Bevel", icon="MOD_BEVEL")
        row.operator("keyops.fast_array", text="Array", icon="MOD_ARRAY")
        row.operator("keyops.fast_solidify", text="Solidify", icon="MOD_SOLIDIFY")
        row = grid.row(align=False)
        row.operator("keyops.add_modifier", text="Lattice", icon="MOD_LATTICE").type = "LATTICE"
        for n in (3, 4):
            op = row.operator("keyops.add_modifier", text=f"FFD {n}x")
            op.subdivisions = n
            op.type = "LATTICE"
        # a live trim over the selected faces (Edit Mode, face select mode only); otherwise a Geometry Nodes trim
        # that follows the selected edges (Edit Mode) or the sharp edges (Object Mode). Never both at once.
        if context.mode == 'EDIT_MESH' and context.tool_settings.mesh_select_mode[2]:
            row = grid.row(align=False)
            row.operator("keyops.face_trim", text="Face Trim", icon_value=get_icon("ops_face_trim"))
        elif context.mode in {'EDIT_MESH', 'OBJECT'}:
            row = grid.row(align=True)  # (the preview toggle joined to its operation)
            row.operator("keyops.edge_trim_live", text="Edge Trim Modifier", icon_value=get_icon("ops_edge_trim"))
            if hasattr(context.window_manager.keyops, "keyops_trim_preview"):
                row.prop(context.window_manager.keyops, "keyops_trim_preview", text="", icon_value=get_icon("ops_trim_preview"))

        # UV
        col = box.column(align=False)
        col.label(text="UV")
        column = col.column(align=False)
        row = column.split(factor=0.57, align=False)
        row.operator("keyops.toolkit_panel", text="Offset UV", icon_value=get_icon("ops_offset_uv")).type = "offset_uv"
        row.operator("keyops.toolkit_panel", text="Remove").type = "Remove_Offset_UV"
        row = column.split(factor=0.57, align=False)
        row.operator("keyops.toolkit_panel", text="Triplanar UV", icon_value=get_icon("ops_triplanar_uv")).type = "Triplanar_UV_Mapping"
        row.operator("keyops.toolkit_panel", text="Remove").type = "Remove_Triplanar_UV_Mapping"
        if feature_on("uv_tools"):
            column.operator("keyops.sharp_from_uv_islands", text="Sharp from UV Islands",
                            icon_value=get_icon("ops_sharp_from_uv"))

class ModifierPanel(bpy.types.Panel):
    bl_description = "Modifier Operations"
    bl_label = "Modifiers"
    bl_idname = "KEYOPS_PT_modifier_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Toolkit'
    # bl_parent_id = "KEYOPS_PT_toolkit_panel"

    def draw_header(self, context):
        layout = self.layout
        layout.label(text="", icon_value=get_icon("modifier"))

    @classmethod
    def poll(cls, context):
        return feature_on("modifier_toolkit")

    def draw(self, context):
       draw_modifier_panel(self, context, draw_header=False)


def draw_edge_flow(row):
    row.operator("mesh.set_mesh_edge_flow", text="Set Flow")


# Edit Toolkit layout helpers: every section is a label plus a column of separate (spaced) buttons,
# two per row. A button wrapped in _wide() (or an odd one at the end) spans the whole row.
def _op(idname, text, icon=None, **props):
    """icon: one of Key Ops' own icons (icons/<name>.png), for its own operators."""
    def draw(layout):
        op = layout.operator(idname, text=text, icon_value=get_icon(icon)) if icon else layout.operator(idname, text=text)
        for name, value in props.items():
            setattr(op, name, value)
    return draw


def _menu_op(menu, text):
    def draw(layout):
        layout.operator("wm.call_menu", text=text).name = menu
    return draw


def _wide(draw):
    draw.wide = True
    return draw


def _section(box, label, items, first=False):
    items = [item for item in items if item is not None]
    if not items:
        return
    if label:
        if not first:
            box.separator(factor=0.5)
        box.label(text=label)
    col = box.column(align=False)
    row = None
    for item in items:
        if getattr(item, "wide", False):
            item(col.row(align=False))
            row = None
            continue
        if row is None:
            row = col.row(align=False)
            item(row)
        else:
            item(row)
            row = None


# click vert, edge andface again should go to object mode!
def draw_edit_mode_panel(self, context, draw_header=False):
    sel_mode = bpy.context.tool_settings.mesh_select_mode[:]
    prefs = get_keyops_prefs()

    # Off = only Key Ops operators, on = Key Ops + Blender built-in operators (3ds Max-style)
    show_blender_ops = getattr(prefs, "edit_toolkit_show_blender_ops", False)

    layout = self.layout
    box = layout.box()
    row = box.row(align=True)
    if draw_header:
        row.label(text="Edit Toolkit", icon_value=get_icon("editmode"))
    sub = row.row(align=True)
    sub.alignment = 'RIGHT'
    # the filter: on = only Key Ops' own operators
    sub.prop(prefs, "edit_toolkit_show_blender_ops", text="", icon='FILTER', invert_checkbox=True)

    vert_mode, edge_mode, face_mode = sel_mode
    fast_merge = feature_on("fast_merge")

    # Selection
    if show_blender_ops:
        loop_ring = ([_op("mesh.select_edge_loop_multi", "Loop"), _op("mesh.select_edge_ring_multi", "Ring")]
                     if BLENDER_VERSION >= (5, 1, 0) else
                     [_op("mesh.loop_multi_select", "Loop", ring=False), _op("mesh.loop_multi_select", "Ring", ring=True)])
        _section(box, "Selection", [
            _op("mesh.select_more", "More"), _op("mesh.select_less", "Less"),
            *loop_ring,
            _op("mesh.region_to_loop", "Boundary"), _op("mesh.loop_to_region", "Inner Region"),
            _op("mesh.faces_select_linked_flat", "By Angle") if face_mode else _op("mesh.edges_select_sharp", "Edge Angle"),
            _op("keyops.select_similar", "Similar", icon="ops_select_similar"),
            _op("mesh.select_nth", "Checker Deselect"),
            _op("mesh.select_non_manifold", "Non Manifold") if (vert_mode or edge_mode) else None,
            _op("mesh.select_face_by_sides", "Ngons", type='GREATER'),
            _op("keyops.select_thin_triangles", "Thin Triangles", icon="ops_thin_triangles"),
        ], first=True)
    else:
        _section(box, "Selection", [
            _op("keyops.select_similar", "Similar", icon="ops_select_similar"),
            _op("keyops.select_thin_triangles", "Thin Triangles", icon="ops_thin_triangles"),
        ], first=True)

    # Edit vertices / edges / polygons
    if show_blender_ops:
        title = ("Edit Mesh" if sum(sel_mode) > 1 else
                 "Edit Vertices" if vert_mode else "Edit Edges" if edge_mode else "Edit Polygons")
        items = {}
        if vert_mode:
            items["remove"] = _op("mesh.delete", "Remove", type='VERT')
        if edge_mode:
            items.setdefault("remove", _op("mesh.dissolve_mode", "Remove"))
            items["split"] = _op("mesh.rip", "Split")
        if face_mode:
            items.setdefault("remove", _op("mesh.delete", "Remove", type='FACE'))
        items["extrude"] = _menu_op("VIEW3D_MT_edit_mesh_extrude", "Extrude")
        items["weld"] = _op("mesh.remove_doubles", "Weld")
        items["bevel"] = (_op("mesh.bevel", "Chamfer", affect='VERTICES') if vert_mode and not (edge_mode or face_mode)
                          else _op("mesh.bevel", "Bevel", affect='EDGES'))
        if fast_merge:
            items["connect"] = _op("mesh.connect2", "Connect", icon="ops_connect")
        if face_mode:
            items["inset"] = _op("mesh.inset", "Inset")
            items["flip"] = _op("mesh.flip_normals", "Flip")
        if edge_mode or face_mode:
            items["bridge"] = _op("mesh.bridge_edge_loops", "Bridge")
        items["fill"] = _op("mesh.edge_face_add", "Fill")
        items["flow"] = _op("mesh.set_mesh_edge_flow", "Set Flow", icon="ops_set_flow")
        items["dissolve"] = _op("mesh.dissolve_limited", "Dissolve")
        if vert_mode or edge_mode:
            items["resample"] = _op("keyops.resample_edges", "Resample", icon="ops_resample_edges")
            if not face_mode:  # Face Trim takes its place
                items["trim"] = _op("keyops.edge_trim", "Edge Trim", icon="ops_edge_trim")
        if edge_mode:
            items["to_curve"] = _op("keyops.edges_to_curve", "To Curve", icon="curve")
        if face_mode:
            items["face_trim"] = _op("keyops.face_trim", "Face Trim", icon="ops_face_trim")
        _section(box, title, list(items.values()))
    else:
        _section(box, "Edit Mesh", [
            _op("mesh.connect2", "Connect", icon="ops_connect") if fast_merge else None,
            _op("mesh.set_mesh_edge_flow", "Set Flow", icon="ops_set_flow"),
            _op("keyops.resample_edges", "Resample", icon="ops_resample_edges"),
            _op("keyops.edge_trim", "Edge Trim", icon="ops_edge_trim") if not face_mode else None,
            _op("keyops.edges_to_curve", "To Curve", icon="curve") if edge_mode else None,
            _op("keyops.face_trim", "Face Trim", icon="ops_face_trim") if face_mode else None,
        ])

    # UV: Preserve UVs sits on the header row, right of the label
    box.separator(factor=0.5)
    row = box.row(align=True)
    row.label(text="UV")
    sub = row.row(align=True)
    sub.alignment = 'RIGHT'
    sub.prop(context.scene.keyops, "correct_uvs", text="Preserve UVs")
    _section(box, None, [
        _wide(lambda layout: layout.menu("VIEW3D_MT_uv_map", text="UV Unwrap")),
        _op("mesh.mark_seam", "Mark Seam", clear=False),
        _op("mesh.mark_seam", "Clear Seam", clear=True),
        _wide(_op("keyops.seam_by_angle", "Seam by Angle", icon="ops_seam_by_angle")) if feature_on("uv_tools") else None,
    ])

    # Vertex color
    _section(box, "Vertex Color", [
        _op("keyops.toolkit_panel", "Set Color", icon="ops_vertex_color", type="set_vertex_color"),
        lambda layout: layout.prop(context.scene.keyops, "vertex_color", text=""),
    ])

    # Edit geometry
    if show_blender_ops:
        box.separator(factor=0.5)
        row = box.row(align=True)
        row.label(text="Edit Geometry")
        sub = row.row(align=True)
        sub.alignment = 'RIGHT'
        sub.popover_group(context=".mesh_edit", space_type='VIEW_3D', region_type='UI', category="Tool")

        loop_tools = []
        if BLENDER_VERSION >= (5, 3, 0):  # these LoopTools-style tools are built into Blender from 5.3
            if operator_exists("mesh.flatten"):
                loop_tools.append(_op("mesh.flatten", "Make Planar"))
            if operator_exists("mesh.circularize"):
                loop_tools.append(_op("mesh.circularize", "Circle"))
            if operator_exists("mesh.relax_edge_loops"):
                loop_tools.append(_op("mesh.relax_edge_loops", "Relax"))
        if len(loop_tools) % 2:
            loop_tools[-1] = _wide(loop_tools[-1])

        _section(box, None, [
            _op("mesh.merge", "Merge Center", type='CENTER'), _op("mesh.edge_collapse", "Collapse"),
            _op("mesh.separate", "Separate"), _op("mesh.rip_move", "Rip"),
            _op("mesh.bisect", "Slice Plane"), _op("mesh.knife_tool", "Cut"),
            _op("mesh.subdivide", "Subdivide"), _op("mesh.unsubdivide", "Un-Subdivide"),
            *loop_tools,
            _op("keyops.mesh_cleanup", "Clean Up", icon="ops_cleanup"), _op("keyops.extract_geometry", "Extract", icon="ops_extract"),
            _op("mesh.hide", "Hide Selected"), _op("mesh.reveal", "Unhide All"),
            _op("mesh.hide", "Hide Unselected", unselected=True),
        ])
    else:
        _section(box, "Edit Geometry", [
            _op("keyops.mesh_cleanup", "Clean Up", icon="ops_cleanup"), _op("keyops.extract_geometry", "Extract", icon="ops_extract"),
        ])

    # Round shapes: sides and rings of cylinders, pipes and other revolved shapes
    _section(box, "Rings & Sides", [
        _wide(_op("keyops.set_cylinder_sides", "Change Number of Sides", icon="ops_cylinder_sides")),
        _op("keyops.toolkit_panel", "Halve Sides", icon="ops_halve_sides", type="un_subdivide_cylinder"),
        _op("keyops.toolkit_panel", "Double Sides", icon="ops_double_sides", type="subdivide_cylinder"),
        _wide(_op("keyops.toolkit_panel", "Revolve Edges (Screw Modifier)", icon="ops_revolve", type="change_cylinder_segments_modifier")),
        _op("keyops.rebevel", "Re-Bevel", icon="ops_rebevel"),
    ])
    _section(box, "Transform", [
        _op("keyops.slide_scale", "Slide Scale", icon="ops_slide_scale"),
        _op("keyops.slide_scale", "Slide Rotate", icon="ops_slide_rotate", mode='ROTATE'),
    ])


class EditModePanel(bpy.types.Panel):
    bl_description = "Modeling Panel"
    bl_label = ""
    bl_idname = "KEYOPS_PT_modeling_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Toolkit'
    # bl_parent_id = "KEYOPS_PT_toolkit_panel"

    @classmethod
    def poll(cls, context):
        if context.mode == 'EDIT_MESH':
            return True
        
    def draw_header(self, context):
        layout = self.layout
        row = layout.row(align=True)
        row.label(text="Edit Mesh", icon_value=get_icon("editmode"))
        prefs = get_keyops_prefs()
        if prefs is not None and hasattr(prefs, "edit_toolkit_show_blender_ops"):
            row.prop(prefs, "edit_toolkit_show_blender_ops", text="", icon='FILTER', invert_checkbox=True)

    def draw(self, context):
        draw_edit_mode_panel(self, context, draw_header=False)

class ObjectModePanel(bpy.types.Panel):
    bl_description = "Object Mode Panel"
    bl_label = "Object"
    bl_idname = "KEYOPS_PT_object_mode_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Toolkit'
    # bl_parent_id = "KEYOPS_PT_toolkit_panel"

    def draw_header(self, context):
        layout = self.layout
        row = layout.row(align=True)
        row.label(text="", icon_value=get_icon('mesh_cube'))

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'
    def draw(self, context):
        layout = self.layout

        box = layout.box()
        box.label(text="Object Operations")
        col = box.column(align=False) 

        row = col.row(align=True)
        row.scale_y = 1.15
        row.operator("keyops.toolkit_panel", text="Quick Join Objects", icon = "EVENT_J").type = "Smart_Join_Objects"

        row = col.row(align=True)
        row.scale_y = 1.15
        row.operator_context = 'INVOKE_DEFAULT'
        row.operator("object.duplicate_linked_modifiers", text="Duplicate Linked Modifiers", icon="LINKED")
        row = col.row(align=False)
        row.scale_y = 1.15
        row.operator("keyops.toolkit_panel", text="Instant Apply All Modifiers",  icon_value=get_icon("mesh")).type = "Instant_Apply_Modifiers"
        row = col.row(align=True)
        row.scale_y = 1.15
        row.operator("keyops.snap_to_floor", text="Snap to Grid Floor", icon = "VIEW_PERSPECTIVE")
        row = col.row(align=True)
        row.scale_y = 1.15
        row.operator("object.smart_apply_scale", text="Smart Apply Scale", icon = "FREEZE")
        row = col.row(align=True)
        row.scale_y = 1.15
        row.operator("keyops.mesh_cleanup", text="Clean Up", icon="BRUSH_DATA")
        row.operator("keyops.extract_geometry", text="Extract", icon="DUPLICATE")
        row = col.row(align=True)
        row.operator("keyops.toolkit_panel", text="Clear Custom Normals", icon="X").type = "clear_custom_normals"

        box = layout.box()
        box.label(text="High/Low Collections")
        col = box.column(align=True)
        row = col.row(align=True)
        row.operator("keyops.toolkit_panel", text="Unique Collection Copy", icon="COLLECTION_COLOR_02").type = "unique_collection_duplicat"
        row = col.row(align=True)
        row.operator("keyops.toolkit_panel", text="Toggle").type = "toggle_high_low"
        row.operator("keyops.toolkit_panel", text="high").type = "high"
        row.operator("keyops.toolkit_panel", text="low").type = "low"

class EDIT_PT_Settings(bpy.types.Panel):
    bl_label = "Edit Toolkit Settings"
    bl_description = "Choose which operators the Edit Toolkit shows"
    bl_idname = "EDIT_PT_Settings"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_options = {'DEFAULT_CLOSED'}
    bl_ui_units_x = 11  # just wide enough that the labels below don't clip

    def draw(self, context):
        prefs = get_keyops_prefs()
        layout = self.layout
        layout.label(text="Edit Toolkit Settings")
        layout.prop(prefs, "edit_toolkit_show_blender_ops")
        col = layout.column(align=True)
        col.scale_y = 0.8
        col.enabled = False
        if getattr(prefs, "edit_toolkit_show_blender_ops", False):
            col.label(text="Key Ops + Blender operators", icon='INFO')
        else:
            col.label(text="Key Ops operators only", icon='INFO')


classes = (ToolkitPanel, EDIT_PT_Settings, AddModifier, AddBooleanModifier, BooleanScroll, OBJECT_OT_duplicate_linked_modifiers)


def object_menu_duplicate(self, context):
    """Object menu: Duplicate Linked Modifiers, the same command as its key, so the menu shows the shortcut."""
    if not feature_on("toolkit_panel"):
        return
    layout = self.layout
    layout.separator()
    layout.operator_context = 'INVOKE_DEFAULT'
    layout.operator("object.duplicate_linked_modifiers", text="Duplicate Linked Modifiers", icon='LINKED')


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    register_toolkit_panel_keymaps()
    bpy.types.VIEW3D_MT_object.append(object_menu_duplicate)
    KeyOpsWindowProperties.live_booleans = bpy.props.BoolProperty(name="Realtime Booleans", default=True, description="Wether to calculate Booleons in real time or not, if turned off, it will only calculate once you stoped moving the object, making interaction way smoother", update=toggle_realtime_booleans)


def unregister():
    try:
        bpy.types.VIEW3D_MT_object.remove(object_menu_duplicate)
    except (ValueError, RuntimeError):
        pass  # never added (register stopped early)
    clear_registered_keymaps(registered_toolkit_panel_keymaps)
    clear_registered_keymaps(registered_edit_toolkit_keymaps)
    for cls in reversed(classes):
        if cls.is_registered:
            bpy.utils.unregister_class(cls)
    if hasattr(KeyOpsWindowProperties, "live_booleans"):
        del KeyOpsWindowProperties.live_booleans
    none_live_booleans.disable()  # its G/R/S keys and handlers too, not only the operator
    if bpy.app.timers.is_registered(none_live_booleans._after_load):
        bpy.app.timers.unregister(none_live_booleans._after_load)
