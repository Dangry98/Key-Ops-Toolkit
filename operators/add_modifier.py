import bpy.types
from ..utils.lazy_numpy import np
from mathutils import Vector, Matrix
from bpy.types import Menu
from ..utils.utilities import force_show_obj
from ..utils.pref_utils import get_icon
from .fast_array import FastArray
from .fast_bevel import FastBevel

# TODO: Use geometry nodes so we can auto pick best boolean solver depending on manifold etc. Also we can boolean any object type like curves/text!

started_in_edit_mode = False
BLENDER_VERSION = bpy.app.version

boolean_objects = set()
start_active_obj_booleon_scroll = None
boolean_index = 0
previus_bool_visibility = {}
# Names of the objects above. Undo during Boolean Scroll replaces every object, so the stored references
# go stale ("StructRNA of type Object has been removed"); each modal step looks them up again by name.
_scroll_names = (None, [], {})


def _remember_scroll_objects():
    global _scroll_names
    _scroll_names = (start_active_obj_booleon_scroll.name if start_active_obj_booleon_scroll else None,
                     [obj.name for obj in boolean_objects],
                     {obj.name: hidden for obj, hidden in previus_bool_visibility.items()})


def _refresh_scroll_objects():
    """Look the scroll's objects up again by name. False when the object being scrolled is gone."""
    global start_active_obj_booleon_scroll, boolean_objects, previus_bool_visibility
    active_name, names, hidden = _scroll_names
    objects = bpy.data.objects
    start_active_obj_booleon_scroll = objects.get(active_name) if active_name else None
    if start_active_obj_booleon_scroll is None:
        return False
    boolean_objects = [objects.get(name) for name in names]  # None keeps the indices of the others
    previus_bool_visibility = {objects[name]: h for name, h in hidden.items() if name in objects}
    return any(boolean_objects)

def toggle_visibility(context, new_index, start=False, dont_hide_last=False):
    global boolean_objects, boolean_index, start_active_obj_booleon_scroll
    
    boolean_index = new_index
    force_show_objs = []
    for i, obj in enumerate(boolean_objects):
        if obj:
            if (i != new_index):
                if not obj.hide_get():
                    obj.hide_set(not dont_hide_last)
                if obj.select_get():
                    obj.select_set(False)
            else:
                force_show_objs.append(obj)

    if force_show_objs:
        force_show_obj(force_show_objs, select=True)

    # set active modifier to the new index
    if start_active_obj_booleon_scroll:
        for mod in start_active_obj_booleon_scroll.modifiers:
            if mod.type == 'BOOLEAN' and mod.object == boolean_objects[boolean_index]:
                start_active_obj_booleon_scroll.modifiers.active = mod
                break

def properties_panel_pin(context, obj, pin=True):
    """ Pin/unpin the properties panel to the active object """
    for area in context.screen.areas:
        if area.type == 'PROPERTIES':
            space_data = area.spaces.active
            obj = context.active_object

            if pin:
                space_data.pin_id = obj
            else:
                space_data.pin_id = None
            break

def boolean_scroll_done(context):
    context.workspace.status_text_set(None) # Clear status bar
    properties_panel_pin(context, start_active_obj_booleon_scroll, pin=False)

def toggle_wire_solid_display(context, obj, value=None):
    """ Toggle or set wire/solid display mode for the given object """
    if obj:
        if value is None:
            value = 'SOLID' if obj.display_type == 'WIRE' else 'WIRE'
        obj.display_type = value
        is_solid = value == 'SOLID'
        obj.visible_camera = is_solid
        obj.visible_shadow = is_solid


def get_layer_collection_for_collection(context, collection):
    """Return the matching LayerCollection anywhere in the active view layer tree."""
    if not context or not context.view_layer or not collection:
        return None

    def _find(parent):
        if parent.collection == collection:
            return parent
        for child in parent.children:
            found = _find(child)
            if found:
                return found
        return None

    return _find(context.view_layer.layer_collection)


class BooleanScroll(bpy.types.Operator):
    bl_description = "Scroll through boolean modifiers"
    bl_idname = "object.boolean_scroll"
    bl_label = "Boolean Scroll"
    bl_options = {'INTERNAL'}

    @classmethod 
    def poll(cls, context):
        active = context.active_object
        if not active or active.type != 'MESH':
            return False
        return any(mod.type == 'BOOLEAN' for mod in context.active_object.modifiers)

    def modal(self, context, event):
        global start_active_obj_booleon_scroll, boolean_objects, boolean_index, previus_bool_visibility

        if not _refresh_scroll_objects():
            boolean_scroll_done(context)
            return {'CANCELLED'}

        # Draw shortcuts in status bar
        context.workspace.status_text_set(
            "Scroll up/down : Next/Previous | "
            "Shift : Keep Showing Cutter | "
            "Left Mouse : Confirm " + chr(0x2714) + " | "
            "Right Mouse : Cancel " + chr(0x2716) + " | "
            "Alt H : Show All | "
            "Q/E : Move up/down"
        )
        if (event.type == 'WHEELDOWNMOUSE' or event.type == 'PAGE_DOWN' or event.type == 'NUMPAD_PLUS' or event.type == 'S') and event.value == 'PRESS':
            next_index = (boolean_index + 1) % len(boolean_objects)
            toggle_visibility(context, next_index, dont_hide_last=event.shift)
            return {'RUNNING_MODAL'}
            
        elif (event.type == 'WHEELUPMOUSE' or event.type == 'PAGE_UP' or event.type == 'NUMPAD_MINUS' or event.type == 'W') and event.value == 'PRESS':
            prev_index = (boolean_index - 1) % len(boolean_objects)
            toggle_visibility(context, prev_index, dont_hide_last=event.shift)
            return {'RUNNING_MODAL'}
        
        elif event.type == 'LEFTMOUSE' or event.type == 'SPACE' or event.type == 'NUMPAD_ENTER' or event.type == 'ENTER':
            boolean_scroll_done(context)
            return {'FINISHED'}
        
        elif event.type == 'RIGHTMOUSE' or event.type == 'ESC':
            for obj in context.selected_objects:
                if obj:
                    obj.select_set(False)
                    obj.hide_set(False)
            # restore the visibility of the boolean objects
            for obj, visibility in previus_bool_visibility.items():
                if obj:
                    obj.hide_set(visibility)
                    # obj.select_set(False)
         
            if start_active_obj_booleon_scroll:
                context.view_layer.objects.active = start_active_obj_booleon_scroll
                start_active_obj_booleon_scroll.select_set(True)
            boolean_scroll_done(context)
            return {'CANCELLED'}
        
        elif event.type == 'H' and event.value == 'PRESS' and event.alt:
            force_show_obj([obj for obj in boolean_objects if obj], select=True)
            boolean_scroll_done(context)
            return {'FINISHED'}
        
        elif event.type in {'Q', 'E'} and event.value == 'PRESS':
            active_modifier = start_active_obj_booleon_scroll.modifiers.active
            if active_modifier is None:
                return {'RUNNING_MODAL'}
            active_index = start_active_obj_booleon_scroll.modifiers.find(active_modifier.name)
            offset = -1 if event.type == 'Q' else 1
            target_index = active_index + offset
            
            if 0 <= target_index < len(start_active_obj_booleon_scroll.modifiers):
                start_active_obj_booleon_scroll.modifiers.move(active_index, target_index)
            return {'RUNNING_MODAL'}
   
        return {'PASS_THROUGH'}

    def invoke(self, context, _event):
        global boolean_objects, boolean_index, start_active_obj_booleon_scroll, previus_bool_visibility
        for area in context.screen.areas:
            if area.type == 'PROPERTIES':
                area.spaces.active.context = 'MODIFIER'
        
        boolean_index = 0
        start_active_obj_booleon_scroll = context.active_object
        boolean_objects = [mod.object for mod in context.active_object.modifiers if mod.type == 'BOOLEAN' and mod.object]
        # save the current state of the boolean objects
        previus_bool_visibility = {obj: obj.hide_get() for obj in boolean_objects}
        _remember_scroll_objects()
        
        cutters_collection = bpy.data.collections.get("Cutters")
        if cutters_collection:
            for obj in cutters_collection.objects:
                obj.hide_set(True)
                obj.select_set(False)

        properties_panel_pin(context, start_active_obj_booleon_scroll, pin=True)

        for obj in context.selected_objects:
            obj.select_set(False)
            
        if boolean_objects:
            toggle_visibility(context, 0, start=True)
            # force_show_obj(context, boolean_objects[0], select=True)
            context.window_manager.modal_handler_add(self)

            return {'RUNNING_MODAL'}
        return {'CANCELLED'}

# The object types Blender lets each modifier go on (its own Add Modifier menu follows the same rule).
# Curves, surfaces and text get the modifiers that work on their generated mesh; lattices only the
# deform ones that move points.
MESH_LIKE_TYPES = {'MESH', 'CURVE', 'SURFACE', 'FONT'}
MODIFIER_OBJECT_TYPES = {
    'TRIANGULATE': MESH_LIKE_TYPES,
    'WELD': MESH_LIKE_TYPES,
    'WEIGHTED_NORMAL': {'MESH'},
    'LATTICE': MESH_LIKE_TYPES | {'LATTICE'},
    'SHRINKWRAP': MESH_LIKE_TYPES | {'LATTICE'},
}


def objects_for_modifier(objects, modifier_type):
    supported = MODIFIER_OBJECT_TYPES.get(modifier_type, {'MESH'})
    return [o for o in objects if o.type in supported]


booleon_descriptions = {
    'UNION': "Union",
    'DIFFERENCE': "Difference",
    'INTERSECT': "Intersect",
    'SLICE': "Slice"
}

BOOLEAN_OPERATION_ITEMS = (
    ('DIFFERENCE', 'Difference', ''),
    ('UNION', 'Union', ''),
    ('INTERSECT', 'Intersect', ''),
    ('SLICE', 'Slice', ''),
)
# Shared with the Cutter tool. Fast and Manifold switch to suit the mesh, see pick_boolean_solver.
BOOLEAN_SOLVER_ITEMS = (
    ('FAST', 'Fast', ''),
    ('EXACT', 'Exact', ''),
    ('MANIFOLD', 'Manifold', ''),
)

class AddBooleanModifier(bpy.types.Operator):
    bl_description = "Add a boolean modifier"
    bl_idname = "object.add_boolean_modifier_operator"
    bl_label = "Add Boolean"
    bl_options = {'REGISTER', 'UNDO'}

    # Backward compatibility for existing keymaps/UI that set .type directly.
    type: bpy.props.EnumProperty(name="Type", description="", items=BOOLEAN_OPERATION_ITEMS, default='DIFFERENCE') #type:ignore
    solver: bpy.props.EnumProperty(name="Solver", description="", items=BOOLEAN_SOLVER_ITEMS, default='FAST') #type:ignore
    parant: bpy.props.BoolProperty(name="Parent Boolean", description="", default=False) #type:ignore
    apply: bpy.props.BoolProperty(name="Apply", description="", default=False) #type:ignore

    @classmethod
    def poll(cls, context):
        if context.object:
            return context.mode == "OBJECT" and context.object.type == "MESH"

    @classmethod   
    def description(cls, context, operator):
        return booleon_descriptions.get(operator.type, "Add a boolean modifier")
    
    def draw(self, context):
        layout = self.layout
        row = layout.row()
        # booleon type
        row.label( icon_value=get_icon(self.type.lower()))
        row.prop(self, "type", expand=False,text="")
        row = layout.row()
        row.label(text="Boolean Solver")
        row = layout.row()
        row.prop(self, "solver", expand=True)
        row = layout.row()
        row.prop(self, "parant", expand=True)

    # TODO All booelons should be geometry nodes, so we can support cutting holes and booleon any object type like curves/text!
    def execute(self, context):
        active = context.object
        cutters = [obj for obj in bpy.context.selected_objects if obj != active and obj.type == "MESH"]
        if len(cutters) < 1:
            self.report({'WARNING'}, "Select at least 2 Mesh Objects")
            return {'CANCELLED'}

        if not self.properties.is_property_set("solver"):
            # Not chosen by the caller: Manifold for closed meshes, else Fast. Shown in the redo panel.
            self.solver = pick_boolean_solver(context, [active] + cutters, self.solver)
        solver, warning = resolve_boolean_solver(self.solver)
        if warning:
            self.report({'WARNING'}, warning)

        add_boolean_modifiers(context, active, cutters, self.type, solver, parent=self.parant)

        # Slice also passes the active object through (only wire objects get moved, but it is kept visible)
        move_to_cutter_collection(context, cutters + [active] if self.type == 'SLICE' else cutters)

        for obj in context.selected_objects:
            obj.select_set(False)

        cutters[0].select_set(True)
        context.view_layer.objects.active = cutters[0]
        return {'FINISHED'}


# --- Shared boolean helpers -------------------------------------------------
# Used by AddBooleanModifier and the Cutter tool (tools/cutter_tool.py), so
# improvements to how booleans are set up land in both places.

def is_manifold(obj, depsgraph):
    """True when the mesh, with its modifiers, is closed: every edge borders exactly two faces,
    so no holes, open borders or loose edges. About 0.05 s for a million faces, 0.2 s for five."""
    mesh = obj.evaluated_get(depsgraph).data
    corners, edges = len(mesh.loops), len(mesh.edges)
    if not corners or corners != 2 * edges:  # quick no: a closed mesh has two corners per edge
        return False
    # The edge of every face corner. Reading the attribute into a C int buffer is a straight copy,
    # mesh.loops "edge_index" goes element by element and is about a hundred times slower.
    edge_of_corner = np.empty(corners, dtype=np.intc)
    attribute = mesh.attributes.get(".corner_edge")
    if attribute is not None:
        attribute.data.foreach_get("value", edge_of_corner)
    else:
        mesh.loops.foreach_get("edge_index", edge_of_corner)
    faces_per_edge = np.bincount(edge_of_corner, minlength=edges)
    return bool((faces_per_edge == 2).all())


def pick_boolean_solver(context, objects, solver):
    """Switch between Fast and Manifold to suit the meshes: Manifold (fast and robust) when every
    object is a closed manifold mesh and this Blender has it, Fast otherwise. Exact is left as
    the user chose it. Objects without faces yet are skipped."""
    if solver not in {'FAST', 'MANIFOLD'} or BLENDER_VERSION < (4, 5):
        return solver
    depsgraph = context.evaluated_depsgraph_get()
    meshes = [obj for obj in objects if obj.type == 'MESH' and obj.data.polygons]
    return 'MANIFOLD' if meshes and all(is_manifold(obj, depsgraph) for obj in meshes) else 'FAST'


def resolve_boolean_solver(solver):
    """Map a solver name to what this Blender version supports. Returns (solver, warning or None)."""
    if BLENDER_VERSION < (4, 5) and solver == 'MANIFOLD':
        return 'FAST', "Manifold solver is only available in Blender 4.5 and above, falling back to Fast solver"
    if BLENDER_VERSION >= (5, 0, 0) and solver == 'FAST':
        return 'FLOAT', None  # Fast was renamed to Float in 5.0
    return solver, None


def get_cutter_collection(context):
    cutter_collection = bpy.data.collections.get("Cutters")
    if not cutter_collection:
        cutter_collection = bpy.data.collections.new("Cutters")
        cutter_collection.color_tag = "COLOR_01"
        context.scene.collection.children.link(cutter_collection)
    return cutter_collection


def move_to_cutter_collection(context, objs):
    """Move wire display objects into the "Cutters" collection and make sure objs stay visible."""
    cutter_collection = get_cutter_collection(context)

    for obj in objs:
        if obj.display_type == 'WIRE':
            for coll in list(obj.users_collection):
                if coll != cutter_collection:
                    coll.objects.unlink(obj)
            if cutter_collection not in obj.users_collection:
                cutter_collection.objects.link(obj)

    layer_collection = get_layer_collection_for_collection(context, cutter_collection)
    if cutter_collection.hide_viewport or (layer_collection and layer_collection.hide_viewport):
        cutter_collection.hide_viewport = False
        if layer_collection:
            layer_collection.hide_viewport = False
        for obj in cutter_collection.objects:
            obj.hide_set(True)

    for obj in objs:
        obj.hide_set(False)


def add_boolean_modifiers(context, target, cutters, operation, solver, parent=False):
    """Add boolean modifiers on target for every cutter.

    operation: 'DIFFERENCE', 'UNION', 'INTERSECT' or 'SLICE'. Slice duplicates the target per
    cutter (the duplicate gets INTERSECT, the target gets DIFFERENCE).
    solver must already be resolved with resolve_boolean_solver.
    Returns a list of (object, modifier) for every modifier created.
    """
    created = []
    cutters = [obj for obj in cutters if obj != target]

    for obj in cutters:
        if parent:
            context.view_layer.update()
            obj.parent = target
            obj.matrix_parent_inverse = target.matrix_world.inverted()
        toggle_wire_solid_display(context, obj, value='WIRE')

    def new_mod(owner, op, cutter):
        mod = owner.modifiers.new(type='BOOLEAN', name='Boolean')
        mod.operation = op
        mod.solver = solver
        mod.object = cutter
        created.append((owner, mod))

    if operation == 'SLICE':
        # Duplicate first, so no duplicate inherits the DIFFERENCE modifiers added below
        duplicates = []
        for _obj in cutters:
            duplicate = target.copy()
            duplicate.data = target.data.copy()
            target.users_collection[0].objects.link(duplicate)
            duplicates.append(duplicate)
        for duplicate, obj in zip(duplicates, cutters):
            new_mod(duplicate, 'INTERSECT', obj)
            new_mod(target, 'DIFFERENCE', obj)
    else:
        for obj in cutters:
            new_mod(target, operation, obj)

    return created

        
class AddModifier(bpy.types.Operator):
    bl_description = "Add a modifier"
    bl_idname = "keyops.add_modifier"
    bl_label = "Add Modifier"
    bl_options = {'REGISTER', 'UNDO'}

    type: bpy.props.StringProperty(name="Type", description="", default="") #type:ignore
    quad_method: bpy.props.EnumProperty(name="Method", description="", items=(
            ('BEAUTY', 'Beauty', ''),
            ('FIXED', 'Fixed', ''),
            ('FIXED_ALTERNATE', 'Fixed Alternate', ''),
            ('SHORTEST_DIAGONAL', 'Shortest Diagonal', ''),
            ('LONGEST_DIAGONAL', 'Longest Diagonal', ''))) #type:ignore
    minimum_vertices: bpy.props.IntProperty(name="Min Vertices", description="", default=4) #type:ignore
    keep_custom_normals: bpy.props.BoolProperty(name="Keep Normals",description="", default=True) #type:ignore
    keep_sharp: bpy.props.BoolProperty(name="Keep Sharp",description="", default=True) #type:ignore
    merge_threshold: bpy.props.FloatProperty(name="Merge Threshold",description="", default=0.0001, min=0) #type:ignore
    merge_mode: bpy.props.EnumProperty(name="Mode", description="", items=(
            ('CONNECTED', 'Connected', ''),
            ('ALL', 'All', ''))) #type:ignore
    modified: bpy.props.BoolProperty(name="Modified", description="Use final geometry, Edit mode only", default = False) #type:ignore
    individual: bpy.props.BoolProperty(name="Individual", description="Assign individual lattice per object (hold Alt)", options={'SKIP_SAVE'}, default = False) #type:ignore
    mode: bpy.props.EnumProperty(name="Mode",default='KEY_BSPLINE',items=
            (("KEY_LINEAR", "Linear", ""), ("KEY_BSPLINE", "Bspline", ""))) #type:ignore
    lattice_subdivisions: bpy.props.IntProperty(name="Subdivisions", description="Subdivisions", default=1, min=1, max=10) #type:ignore
    min_box: bpy.props.BoolProperty(name="Best Fit", default=False,
                                    description="Fit the lattice as tightly as possible around the objects (Edit Mode: "
                                                "the selected vertices), turned to match them instead of lined up "
                                                "with the world axes") #type:ignore
    cage : bpy.props.BoolProperty(name="Cage", description="Use cage", default=True) #type:ignore
    subdivisions: bpy.props.IntProperty(name="Subdivisions", description="Subdivisions", default=2, min=2, max=64) #type:ignore
    outside: bpy.props.BoolProperty(name="Outside", description="Use outside", default=True) #type:ignore
    shrink_mode: bpy.props.EnumProperty(name="Mode", description="", items=(
            ('NEAREST_SURFACEPOINT', 'Nearest Surface Point', ''),
            ('PROJECT', 'Project', ''),
            ('NEAREST_VERTEX', 'Nearest Vertex', ''),
            ('TARGET_PROJECT', 'Target Project', '')), default="NEAREST_SURFACEPOINT") #type:ignore
    
    @classmethod
    def poll(cls, context):
        # in Edit Mode: the objects being edited (they needn't be selected); otherwise the selected ones
        objs = context.objects_in_mode if context.mode == 'EDIT_MESH' else context.selected_objects
        return any(o.type in {'MESH', 'LATTICE', 'CURVE', 'SURFACE', 'FONT'} for o in objs)
    
    def invoke(self, context, event):
        global ev 
        global started_in_edit_mode
        ev = []
        if event.ctrl:
            ev.append("Ctrl")
        if event.shift:
            ev.append("Shift")
        if event.alt:
            ev.append("Alt")
        if "Alt" in ev:
            self.individual = True
        if "Ctrl" in ev:
            self.modified = True

        started_in_edit_mode = context.mode == 'EDIT_MESH'
        return self.execute(context)
    
    def draw(self, context):
        global started_in_edit_mode

        if self.type == 'TRIANGULATE':
            row = self.layout.row()
            row.label(text="Triangulate", icon="MOD_TRIANGULATE")
            row = self.layout.row()
            row.prop(self, "quad_method")
            if bpy.app.version >= (4, 2, 1):
                row = self.layout.row()
                row.prop(self, "keep_custom_normals")
            row = self.layout.row()
            row.prop(self, "minimum_vertices")

        if self.type == 'WEIGHTED_NORMAL':
            row = self.layout.row()
            row.label(text="Weighted Normal", icon="MOD_NORMALEDIT")

            self.layout.prop(self, "keep_sharp")
        if self.type == 'WELD':
            row = self.layout.row()
            row.label(text="Weld", icon="AUTOMERGE_OFF")

            self.layout.prop(self, "merge_mode")
            self.layout.prop(self, "merge_threshold")
        
        if self.type == 'SHRINKWRAP':
            row = self.layout.row()
            row.label(text="Shrinkwrap", icon="MOD_SHRINKWRAP")

            self.layout.prop(self, "shrink_mode")
            self.layout.label(text="Active object is the target", icon='INFO')

        if self.type == 'LATTICE':
            row = self.layout.row()
            row.label(text="Lattice", icon="MOD_LATTICE")

            row = self.layout.row()
            row.label(text="Interpolation:")
            row.prop(self, "mode", expand=True)
            self.layout.prop(self, "individual")
            self.layout.prop(self, "min_box")
            if started_in_edit_mode:
                self.layout.prop(self, "modified")
            self.layout.prop(self, "subdivisions")
            self.layout.prop(self, "outside")
            row = self.layout.row()
            row.alignment = 'LEFT'
            row.prop(self, "cage", icon='OUTLINER_DATA_MESH')
            if self.cage:
                row.label(text="Can cause preview issues", icon='ERROR')

    def execute(self, context):
        if self.type == 'TRIANGULATE':
            #sort triabgelate before mirror modifier? For better baking?
            for obj in objects_for_modifier(context.selected_objects, 'TRIANGULATE'):
                mod = obj.modifiers.new(type='TRIANGULATE', name='Triangulate')
                mod.quad_method = self.quad_method
                mod.min_vertices = self.minimum_vertices
                if bpy.app.version >= (4, 2, 1):
                    mod.keep_custom_normals = self.keep_custom_normals
                mod.show_in_editmode = False
                if bpy.app.version >= (4, 2, 1):
                    has_pin = False
                    for modifier in obj.modifiers:
                        if modifier.use_pin_to_last:
                            has_pin = True
                            break
                    if has_pin:
                        mod.use_pin_to_last = True
                        active_index = obj.modifiers.find(mod.name)
                        obj.modifiers.move(active_index, len(obj.modifiers) - 1)
                mod.show_in_editmode = True
                
        if self.type == 'WEIGHTED_NORMAL':
            for obj in objects_for_modifier(context.selected_objects, 'WEIGHTED_NORMAL'):
                mod = obj.modifiers.new(type='WEIGHTED_NORMAL', name='Weighted Normal')
                mod.keep_sharp = self.keep_sharp
                if obj.modifiers:
                    for modifier in obj.modifiers:
                        if "Smooth by Angle" in modifier.name or "Auto Smooth" in modifier.name:
                            mod.use_pin_to_last = True
                            #move it to the bottom of the stack
                            active_index = obj.modifiers.find(mod.name)
                            obj.modifiers.move(active_index, len(obj.modifiers) - 1)

        if self.type == 'WELD':
            for obj in objects_for_modifier(context.selected_objects, 'WELD'):
                    weld_modifier = obj.modifiers.new(name="Weld", type='WELD')
                    weld_modifier.mode = self.merge_mode
                    weld_modifier.merge_threshold = self.merge_threshold

        if self.type == 'SHRINKWRAP':
            #selected juts 1 mesh object
            # any supported object can be wrapped; the target (active object) must be a mesh
            selected = objects_for_modifier(context.selected_objects, 'SHRINKWRAP')
            if len(selected) == 1:
                mod = selected[0].modifiers.new(type='SHRINKWRAP', name='Shrinkwrap')
                mod.wrap_method = self.shrink_mode
            else:
                #add the shrinkwrap modifier to the none active object and choose the active object as target
                has_active_object = False
                if context.active_object and context.active_object.type == 'MESH':
                    has_active_object = True
                if has_active_object:
                    for obj in selected:
                        if obj != context.active_object:
                            mod = obj.modifiers.new(type='SHRINKWRAP', name='Shrinkwrap')
                            mod.target = context.active_object
                            mod.wrap_method = self.shrink_mode
                            mod.show_on_cage = True
                            mod.show_in_editmode = True
                else:       
                    self.report({'WARNING'}, "Needs to have one active mesh object (target) and one or more mesh objects selected")
                    return {'CANCELLED'}
                    
        if self.type == 'LATTICE':  
            supported_objects = ["MESH", "CURVE", "SURFACE", "FONT"]
            
            for obj in context.selected_objects:
                if obj.type == 'LATTICE':
                    obj.select_set(False)

            if context.mode != 'EDIT_MESH':
                if self.individual:
                    for obj in [o for o in context.selected_objects if o.type in supported_objects]:
                        lattice_ob = create_lattice_object(self, context)

                        # Get object middle point to compensate for the object pivot offset
                        object_center = (Vector(obj.bound_box[0]) + Vector(obj.bound_box[6])) / 2

                        lattice_ob.location = obj.matrix_world @ object_center
                        lattice_ob.scale = obj.dimensions * 1.01
                        lattice_ob.rotation_euler = obj.rotation_euler
                        if self.min_box:
                            fit_lattice_min_box(lattice_ob, _world_points(obj))

                        lattice_ob.select_set(True)
                        context.view_layer.objects.active = lattice_ob

                        add_lattice_modifier(self, obj, lattice_ob)

                    for obj in context.selected_objects:
                        if obj.type != 'LATTICE':
                            obj.select_set(False)
                            
                if not self.individual:
                    #get bounding box of all selected mesh objects and create a lattice object from it
                    all_bounds = []
                    for obj in [o for o in context.selected_objects if o.type in supported_objects]:
                        obj_bounds = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
                        all_bounds += obj_bounds
                    
                    if not all_bounds: return {"CANCELLED"}

                    x_min = min(c[0] for c in all_bounds)
                    x_max = max(c[0] for c in all_bounds)
                    y_min = min(c[1] for c in all_bounds)
                    y_max = max(c[1] for c in all_bounds)
                    z_min = min(c[2] for c in all_bounds)
                    z_max = max(c[2] for c in all_bounds)
           
                    lattice_ob = create_lattice_object(self, context)
                    
                    lattice_ob.location = (x_min + x_max) / 2, (y_min + y_max) / 2, (z_min + z_max) / 2
                    lattice_ob.scale = (x_max - x_min), (y_max - y_min), (z_max - z_min)
                    lattice_ob.scale = lattice_ob.scale * 1.01
                    if self.min_box:
                        pts = [p for o in context.selected_objects if o.type in supported_objects
                               for p in _world_points(o)]
                        fit_lattice_min_box(lattice_ob, pts)

                    for obj in [o for o in context.selected_objects if o.type in supported_objects]:
                        add_lattice_modifier(self, obj, lattice_ob)

                    for obj in context.selected_objects:
                        if obj.type != 'LATTICE':
                            obj.select_set(False)
                    lattice_ob.select_set(True)
                    context.view_layer.objects.active = lattice_ob
                
                bpy.ops.object.editmode_toggle()
                return {'FINISHED'} 
                    
            elif context.mode == 'EDIT_MESH':
                import bmesh
                # only "Modified" needs the evaluated scene (in a big scene evaluating it is the slow part)
                depsgraph = context.evaluated_depsgraph_get() if self.modified else None
                edited = [o for o in context.objects_in_mode if o.type in supported_objects]

                lattice_groups = {}  # object name -> its new "Lattice" vertex group
                for obj in edited:
                    if obj.data.total_vert_sel > 0:
                        #add vertex group to selected vertices
                        lattice_verts = obj.vertex_groups.new(name='Lattice')
                        lattice_groups[obj.name] = lattice_verts.name
                        group = lattice_verts.index

                        bm = bmesh.from_edit_mesh(obj.data)
                        bm.verts.layers.deform.verify()

                        bm_deform = bm.verts.layers.deform.active
                        selected_vert = [v for v in bm.verts if v.select]

                        for v in selected_vert:
                            v[bm_deform][group] = 1
                        obj.update_from_editmode()

                if self.modified:
                    context.view_layer.update()

                #if in edit mode, add lattice modifier to the current selection if the object has any selction
                if not self.individual:
                    verts = []
                    # Get bounding box of all selected mesh objects and create one big lattice object from it

                    for obj in edited:
                        if obj.data.total_vert_sel > 0:
                            if self.modified:
                                group = len(obj.vertex_groups) - 1
                                m = obj.evaluated_get(depsgraph)
                                me = m.to_mesh()
                                #while using selection instead is way faster, it unforenly does not work in some cases when using modifers if the selction is not propugated
                                verts += [obj.matrix_world @ v.co for v in me.vertices if group in [ vg.group for vg in v.groups]]
                              
                                m.to_mesh_clear()
                            else:
                                verts += _selected_world(obj)
                    if not verts: return {"CANCELLED"}

                    lattice_ob = create_lattice_object(self, context)
                    if self.min_box:
                        fit_lattice_min_box(lattice_ob, verts)
                    else:
                        min_x, max_x, min_y, max_y, min_z, max_z = get_bounding_box(verts)
                        lattice_ob.location = (min_x + max_x) / 2, (min_y + max_y) / 2, (min_z + max_z) / 2
                        lattice_ob.scale = (max_x - min_x), (max_y - min_y), (max_z - min_z)
                        lattice_ob.scale = lattice_ob.scale * 1.01

                    #if the lattice is completely flat, only have 1 subdivision on z axis
                    if lattice_ob.scale.z == 0:
                        lattice_ob.data.points_w = 1
                        lattice_ob.scale.z = 1.0     

                    # every object with selected vertices gets the modifier, on its own vertex group
                    for obj in [o for o in edited if o.name in lattice_groups]:
                        mod = obj.modifiers.new(type='LATTICE', name='Lattice')
                        mod.object = lattice_ob
                        mod.show_in_editmode = self.modified
                        mod.vertex_group = lattice_groups[obj.name]
                        mod.show_on_cage = self.cage
                        if self.cage:
                            mod.show_in_editmode = True

                            
                if self.individual:
                    for obj in edited:
                        verts = []
                        
                        if obj.data.total_vert_sel > 0:
                            lattice_ob = create_lattice_object(self, context)
                            lattice_ob.select_set(True)
                        
                            # verts = [obj.data.vertices[i].co for i in range(len(obj.data.vertices)) if obj.data.vertices[i].select]
                            if self.modified:
                                group = len(obj.vertex_groups) - 1
                                m = obj.evaluated_get(depsgraph)
                                me = m.to_mesh()
                                #while using selection instead is way faster, it unforenly does not work in some cases when using modifers if the selction is not propugated
                                if obj.modifiers:
                                    verts += [Matrix() @ v.co for v in me.vertices if group in [ vg.group for vg in v.groups]]
                                else:
                                    verts = [v.co for v in me.vertices if v.select]
                                    
                                m.to_mesh_clear()
                            else:
                                verts = _selected_world(obj, local=True)
                            if not verts: return {"CANCELLED"}
                            if self.min_box:
                                fit_lattice_min_box(lattice_ob, [obj.matrix_world @ v for v in verts])
                            else:
                                min_x, max_x, min_y, max_y, min_z, max_z = get_bounding_box(verts)
                                lattice_ob.location = (min_x + max_x) / 2, (min_y + max_y) / 2, (min_z + max_z) / 2
                                lattice_ob.scale = (max_x - min_x), (max_y - min_y), (max_z - min_z)

                                #transform the lattice object to fit the selected vertices
                                lattice_ob.rotation_euler = obj.rotation_euler
                                lattice_ob.location = obj.matrix_world @ lattice_ob.location

                                lattice_ob.scale = obj.scale * lattice_ob.scale * 1.01
                                #needs to get the world scale of objects since they can be paranted to another object with diffrent scale
                                obj_scale = obj.matrix_world.to_scale()
                                lattice_ob.scale *= obj_scale * 1.01

                            #if the lattice is completely flat, only have 1 subdivision on z axis
                            if lattice_ob.scale.z == 0:
                                lattice_ob.data.points_w = 1
                                lattice_ob.scale.z = 1.0

                            #add lattice modifier to selected object and assign its own vertex group
                            mod = obj.modifiers.new(type='LATTICE', name='Lattice')
                            mod.object = lattice_ob
                            mod.show_in_editmode = self.modified
                            mod.vertex_group = lattice_groups.get(obj.name, lattice_verts.name)
                            mod.show_on_cage = self.cage
                            if self.cage:
                                mod.show_in_editmode = True

                bpy.ops.object.mode_set(mode='OBJECT')

                if lattice_ob != None:
                    lattice_ob.select_set(True)
                    context.view_layer.objects.active = lattice_ob

                bpy.ops.object.mode_set(mode='EDIT')
                for obj in context.selected_objects:
                    if obj != lattice_ob:
                        obj.select_set(False) 
        return {'FINISHED'}


ACTIVE_MODIFIER_ACTIONS = (
    ('APPLY', "Apply", "Apply the active modifier"),
    ('REMOVE', "Remove", "Remove the active modifier"),
    ('DUPLICATE', "Duplicate", "Duplicate the active modifier"),
    ('MOVE_UP', "Move Up", "Move the active modifier up the stack"),
    ('MOVE_DOWN', "Move Down", "Move the active modifier down the stack"),
)


class ActiveModifier(bpy.types.Operator):
    bl_idname = "keyops.active_modifier"
    bl_label = "Active Modifier"
    bl_description = "Apply, remove, duplicate or move the active object's active modifier"
    bl_options = {'REGISTER', 'UNDO'}

    action: bpy.props.EnumProperty(name="Action", items=ACTIVE_MODIFIER_ACTIONS) #type:ignore

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return context.mode == 'OBJECT' and obj is not None and obj.modifiers.active is not None

    @classmethod
    def description(cls, context, properties):
        return next(desc for ident, _name, desc in ACTIVE_MODIFIER_ACTIONS if ident == properties.action)

    def execute(self, context):
        obj = context.active_object
        name = obj.modifiers.active.name
        # Blender's own modifier operators, given the name: without it they only work from a modifier panel
        ops = {'APPLY': bpy.ops.object.modifier_apply, 'REMOVE': bpy.ops.object.modifier_remove,
               'DUPLICATE': bpy.ops.object.modifier_copy, 'MOVE_UP': bpy.ops.object.modifier_move_up,
               'MOVE_DOWN': bpy.ops.object.modifier_move_down}
        with context.temp_override(object=obj, active_object=obj):
            result = ops[self.action](modifier=name)
        if self.action == 'DUPLICATE' and 'FINISHED' in result:
            obj.modifiers.active = obj.modifiers[obj.modifiers.find(name) + 1]
        return result


def register():
    bpy.utils.register_class(FastBevel)
    bpy.utils.register_class(FastArray)
    bpy.utils.register_class(ActiveModifier)
    bpy.utils.register_class(AddModifierPie)

def unregister():
    bpy.utils.unregister_class(AddModifierPie)
    bpy.utils.unregister_class(ActiveModifier)
    bpy.utils.unregister_class(FastBevel)
    bpy.utils.unregister_class(FastArray)

def create_lattice_object(self, context):
    coll_name = "ML_Gizmo Objects" 

    lattice = bpy.data.lattices.new(name="Lattice_Gizmo")
    lattice_ob = bpy.data.objects.new("Lattice_Gizmo", lattice)

    if bpy.data.collections.get(coll_name):
        lattice_collection = bpy.data.collections[coll_name]
        bpy.data.collections[coll_name].objects.link(lattice_ob)
     
        if lattice_collection.hide_viewport == True or context.view_layer.layer_collection.children[lattice_collection.name].hide_viewport == True:
                lattice_collection.hide_viewport = False
                context.view_layer.layer_collection.children[lattice_collection.name].hide_viewport = False
                for obj in lattice_collection.objects:
                    obj.hide_set(True)
                lattice_ob.hide_set(False)
                lattice_ob.hide_viewport = False
                lattice_ob.select_set(True)
    
    else:
        ml_col = bpy.data.collections.new(coll_name)
        context.scene.collection.children.link(ml_col)
        bpy.data.collections[coll_name].objects.link(lattice_ob)

    lattice_ob.data.interpolation_type_u = self.mode
    lattice_ob.data.interpolation_type_v = self.mode
    lattice_ob.data.interpolation_type_w = self.mode
    lattice_ob.data.points_u = self.subdivisions
    lattice_ob.data.points_v = self.subdivisions
    lattice_ob.data.points_w = self.subdivisions
    lattice_ob.data.use_outside = self.outside

    return lattice_ob

def add_lattice_modifier(self, obj, lattice_ob):
    mod = obj.modifiers.new(type='LATTICE', name='Lattice')
    mod.object = lattice_ob
    mod.show_on_cage = self.cage
    if self.cage:
        mod.show_in_editmode = True

def _selected_world(obj, local=False):
    """Selected vertices of a mesh in Edit Mode (as last written to the mesh), world space (or local), read with
    numpy: fast on big meshes."""
    import numpy as np
    me = obj.data
    n = len(me.vertices)
    if not n:
        return []
    sel = np.empty(n, dtype=bool)
    me.vertices.foreach_get("select", sel)
    co = np.empty(n * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)[sel]
    if not local:
        m = np.array(obj.matrix_world, dtype=np.float64)
        co = co @ m[:3, :3].T + m[:3, 3]
    return [Vector(p) for p in co]


def _world_points(obj):
    """World positions to fit a box around: a mesh's vertices, otherwise its bounding box corners."""
    import numpy as np
    if obj.type == 'MESH' and len(obj.data.vertices):
        me = obj.data
        co = np.empty(len(me.vertices) * 3, dtype=np.float64)
        me.vertices.foreach_get("co", co)
        m = np.array(obj.matrix_world, dtype=np.float64)
        co = co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
        return [Vector(p) for p in co]
    return [obj.matrix_world @ Vector(c) for c in obj.bound_box]


def fit_lattice_min_box(lattice_ob, world_points):
    """Place the lattice on the smallest box around the points, turned to match them."""
    from ..utils.geometry_math_utils import min_oriented_box
    centre, rot, size = min_oriented_box(world_points)
    lattice_ob.location = centre
    lattice_ob.rotation_mode = 'XYZ'
    lattice_ob.rotation_euler = rot.to_euler('XYZ')
    lattice_ob.scale = (size.x * 1.01, size.y * 1.01, size.z * 1.01 if size.z > 1e-6 else 0.0)


def get_bounding_box(verts):
    min_x = min([v.x for v in verts])
    max_x = max([v.x for v in verts])
    min_y = min([v.y for v in verts])
    max_y = max([v.y for v in verts])
    min_z = min([v.z for v in verts])
    max_z = max([v.z for v in verts])
    return min_x, max_x, min_y, max_y, min_z, max_z


class AddModifierPie(Menu):
    bl_idname = "KEYOPS_MT_add_modifier_pie"
    bl_label = "Add Modifier Pie"

    def draw(self, context):
        layout = self.layout
        pie = layout.menu_pie()

        pie.operator("keyops.fast_array", text="Array", icon="MOD_ARRAY")  # LEFT

        pie.operator("keyops.fast_solidify", text="Solidify", icon="MOD_SOLIDIFY")  # RIGHT

        pie.operator("keyops.fast_bevel", text="Bevel", icon="MOD_BEVEL")  # BOTTOM

        op = pie.operator("keyops.add_modifier", text="Weighted Normal", icon="MOD_NORMALEDIT")
        if op is not None:
            op.type = "WEIGHTED_NORMAL"  # TOP

        op = pie.operator("keyops.add_modifier", text="Lattice", icon="MOD_LATTICE")
        if op is not None:
            op.type = "LATTICE"  # LEFT TOP

        op = pie.operator("keyops.add_modifier", text="Weld", icon="AUTOMERGE_OFF")
        if op is not None:
            op.type = "WELD"  # RIGHT TOP

        op = pie.operator("keyops.add_modifier", text="Triangulate", icon="MOD_TRIANGULATE")
        if op is not None:
            op.type = "TRIANGULATE"  # LEFT BOTTOM

        op = pie.operator("keyops.add_modifier", text="Shrinkwrap", icon="MOD_SHRINKWRAP")
        if op is not None:
            op.type = "SHRINKWRAP"  # RIGHT BOTTOM
