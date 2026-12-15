"""Attribute operations in the mesh Attributes panel (Edit Mode): assign, remove, select and deselect by the
active attribute, and new vertex / edge / face groups.

Assign, Remove and Select on booleans use Blender's own attribute operators: they are written in C and were
measured about 4x faster than a Python bmesh loop on a million faces (36 ms against 137 ms). Deselect and
selecting by value (which Blender has no operator for) work on the edit mesh directly (bmesh layers), as do
types an older Blender's operator can't set. Works on every mesh in Edit Mode that has the attribute, for
boolean, integer, float, vector, 2D vector and both color types, on points, edges, faces and face corners.
"""

import time

import bmesh
import bpy.types
from ..properties import KeyOpsWindowProperties

from ..utils.pref_utils import feature_on
from . import atri_overlay as O
from . import atri_view as V

# attribute data type -> (bmesh layer collection name, kind of value)
LAYERS = {
    'BOOLEAN': ("bool", "BOOL"),
    'INT': ("int", "INT"),
    'FLOAT': ("float", "FLOAT"),
    'FLOAT_VECTOR': ("float_vector", "VECTOR"),
    'FLOAT_COLOR': ("float_color", "COLOR"),
    'BYTE_COLOR': ("color", "COLOR"),
    'FLOAT2': ("float_vector", "VECTOR2"),  # not exposed by every Blender's bmesh: then reported as unsupported
}
DOMAINS = {'POINT': "verts", 'EDGE': "edges", 'FACE': "faces", 'CORNER': "loops"}
SELECT_MODES = {'POINT': (True, False, False), 'EDGE': (False, True, False), 'FACE': (False, False, True)}


def _edit_objects(context):
    """Meshes in Edit Mode, one per mesh (also right after a mode switch, when the context list is stale)."""
    objs = [o for o in (context.objects_in_mode_unique_data or ()) if o.type == 'MESH']
    if not objs:
        seen = set()
        for o in context.view_layer.objects:
            if o.type == 'MESH' and o.mode == 'EDIT' and o.data not in seen:
                seen.add(o.data)
                objs.append(o)
    return objs


def _active_attribute(context):
    obj = context.active_object
    return obj.data.attributes.active if obj and obj.type == 'MESH' else None


def _layer(bm, attr):
    """The bmesh layer for a mesh attribute, or None when this Blender's bmesh doesn't expose it."""
    kind = LAYERS.get(attr.data_type)
    domain = DOMAINS.get(attr.domain)
    if kind is None or domain is None:
        return None, None
    seq = bm.loops if domain == "loops" else getattr(bm, domain)
    layers = getattr(seq.layers, kind[0], None)
    if attr.data_type == 'FLOAT2' and domain == "loops":
        layers = getattr(seq.layers, "uv", layers)
    layer = layers.get(attr.name) if layers is not None else None
    return layer, kind[1]


def _elements(bm, attr, selected):
    """Elements of the attribute's domain: the selected ones (corners of selected faces), or all."""
    domain = DOMAINS[attr.domain]
    if domain == "loops":
        return [l for f in bm.faces if (f.select or not selected) for l in f.loops]
    seq = getattr(bm, domain)
    return [e for e in seq if e.select] if selected else list(seq)


def _value(context, kind, assign):
    wm = context.window_manager
    if kind == "BOOL":
        return assign
    if kind == "INT":
        return wm.keyops.integer_value if assign else 0
    if kind == "FLOAT":
        return wm.keyops.float_value if assign else 0.0
    if kind == "COLOR":
        return tuple(wm.keyops.float_color_value) if assign else (0.0, 0.0, 0.0, 0.0)
    if kind == "VECTOR":
        return tuple(wm.keyops.keyops_vector_value) if assign else (0.0, 0.0, 0.0)
    if kind == "VECTOR2":
        return tuple(wm.keyops.keyops_vector_value)[:2] if assign else (0.0, 0.0)
    return None


def _matches(stored, value, kind):
    if kind in ("BOOL", "INT"):
        return stored == value
    if kind == "FLOAT":
        return abs(stored - value) < 1e-5
    if kind == "VECTOR2" and hasattr(stored, "uv"):
        stored = stored.uv
    return all(abs(a - b) < 1e-5 for a, b in zip(stored, value))


def _set(elem, layer, value, kind):
    if kind == "VECTOR2" and hasattr(elem[layer], "uv"):
        elem[layer].uv = value
    else:
        elem[layer] = value


# kind of value -> the attribute_set operator's argument for it
OP_ARGS = {"BOOL": "value_bool", "INT": "value_int", "FLOAT": "value_float", "VECTOR": "value_float_vector_3d",
           "VECTOR2": "value_float_vector_2d"}


def _op_assign(context, attr, kind, action):
    """Blender's attribute_set (C, fast) when it can set this type; False when it can't."""
    arg = OP_ARGS.get(kind)
    if kind == "COLOR":
        arg = "value_byte_color" if attr.data_type == 'BYTE_COLOR' else "value_color"
    props = bpy.ops.mesh.attribute_set.get_rna_type().properties
    if arg is None or arg not in props:
        return False
    try:
        bpy.ops.mesh.attribute_set(**{arg: _value(context, kind, action == "ASSIGN")})
    except (RuntimeError, TypeError):
        return False
    return True


def run(context, action, name=None):
    """Assign / Remove / Select / Deselect on every mesh in Edit Mode with the active attribute's name (or the
    given one). Returns (meshes done, elements touched, error or None)."""
    attr = _active_attribute(context)
    if name is not None:
        obj = context.active_object
        attr = obj.data.attributes.get(name) if obj is not None else None
    if attr is None:
        return 0, 0, "No active attribute"
    name, data_type, domain = attr.name, attr.data_type, attr.domain
    if data_type not in LAYERS:
        return 0, 0, f"{data_type.replace('_', ' ').title()} attributes aren't supported"
    if action in ("SELECT", "DESELECT") and domain == 'CORNER':
        return 0, 0, "Face corner attributes can't be selected by"
    kind = LAYERS[data_type][1]
    if action in ("ASSIGN", "REMOVE") and attr == _active_attribute(context) and _op_assign(context, attr, kind, action):
        return len(_edit_objects(context)), 0, None
    if action == "SELECT" and kind == "BOOL" and domain in SELECT_MODES and attr == _active_attribute(context):
        context.tool_settings.mesh_select_mode = SELECT_MODES[domain]
        bpy.ops.mesh.select_by_attribute()
        return len(_edit_objects(context)), 0, None
    done = touched = 0
    for obj in _edit_objects(context):
        a = obj.data.attributes.get(name)
        if a is None or a.data_type != data_type or a.domain != domain:
            continue
        bm = bmesh.from_edit_mesh(obj.data)
        layer, kind = _layer(bm, a)
        if layer is None and data_type == 'BOOLEAN':
            # Blender 4.2's bmesh has no boolean layers: Blender's own attribute operators do it there
            return _run_boolean_fallback(context, action, domain)
        if layer is None:
            return done, touched, f"This Blender can't edit {data_type.replace('_', ' ').lower()} attributes directly"
        if action in ("ASSIGN", "REMOVE"):
            value = _value(context, kind, action == "ASSIGN")
            for e in _elements(bm, a, selected=True):
                _set(e, layer, value, kind)
                touched += 1
        else:  # select / deselect what is set (booleans) or holds the current value
            value = True if kind == "BOOL" else _value(context, kind, True)
            on = action == "SELECT"
            for e in _elements(bm, a, selected=False):
                if _matches(e[layer], value, kind):
                    e.select_set(on)
                    touched += 1
            bm.select_flush_mode()
        done += 1
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
    if action in ("SELECT", "DESELECT") and domain in SELECT_MODES:
        # show what was picked in the attribute's own select mode
        mode = SELECT_MODES[domain]
        if action == "SELECT" and tuple(context.tool_settings.mesh_select_mode) != mode:
            context.tool_settings.mesh_select_mode = mode
    return done, touched, None


def _selected_keys(context):
    keys = {}
    for obj in _edit_objects(context):
        bm = bmesh.from_edit_mesh(obj.data)
        keys[obj.name] = ({v.index for v in bm.verts if v.select}, {e.index for e in bm.edges if e.select},
                          {f.index for f in bm.faces if f.select})
    return keys


def _run_boolean_fallback(context, action, domain):
    """Boolean attributes where bmesh can't reach them (Blender 4.2): Blender's attribute operators, on the
    meshes in Edit Mode. Deselect is select-by-attribute, then the rest of the old selection is put back."""
    if action in ("ASSIGN", "REMOVE"):
        bpy.ops.mesh.attribute_set(value_bool=(action == "ASSIGN"))
        return 1, 0, None
    old_mode = tuple(context.tool_settings.mesh_select_mode)
    if domain in SELECT_MODES:
        context.tool_settings.mesh_select_mode = SELECT_MODES[domain]
    before = _selected_keys(context)
    if action == "DESELECT":
        bpy.ops.mesh.select_all(action='DESELECT')
    bpy.ops.mesh.select_by_attribute()
    if action == "DESELECT":
        hit = _selected_keys(context)
        for obj in _edit_objects(context):
            bm = bmesh.from_edit_mesh(obj.data)
            old, new = before.get(obj.name), hit.get(obj.name)
            if old is None:
                continue
            for seq, keep in ((bm.verts, old[0] - new[0]), (bm.edges, old[1] - new[1]), (bm.faces, old[2] - new[2])):
                for e in seq:
                    e.select = e.index in keep
            bm.select_flush_mode()
            bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
        context.tool_settings.mesh_select_mode = old_mode
    return 1, 0, None


_quiet = {"on": False}  # set while Key Ops itself changes the value field: don't assign it to the selection


_edited = {"t": 0.0}  # when the user last changed the value field
EDIT_HOLD = 1.0  # seconds the field ignores the mesh after an edit, so a drag isn't pulled back to stored values


def _live_update(self, context):
    """Changing the value field applies it to the selection right away, like before."""
    if _quiet["on"]:
        return
    _edited["t"] = time.monotonic()
    if context.mode == 'EDIT_MESH' and _active_attribute(context) is not None:
        run(context, "ASSIGN")
        V.mark_dirty()


# ---- the value fields follow a Geometry Nodes input that reads the active attribute (min, max, units)
VALUE_PROPS = {"INT": "integer_value", "FLOAT": "float_value", "COLOR": "float_color_value",
               "VECTOR": "keyops_vector_value", "VECTOR2": "keyops_vector_value"}
_spec_now = {"key": None}


def _define_value_props(spec=None):
    """(Re)define the value fields; with spec, using a Geometry Nodes input's min, max and subtype."""
    wm_type = KeyOpsWindowProperties
    spec = spec or {}
    lo, hi, sub = spec.get("min"), spec.get("max"), spec.get("subtype", 'NONE')
    sock = spec.get("socket", "")

    def lim(kw, as_int=False):
        if lo is not None and hi is not None and lo <= hi:
            if as_int:
                kw.update(min=max(int(lo), -2**31), max=min(int(hi), 2**31 - 1))
            else:
                kw.update(min=float(lo), max=float(hi))
        return kw

    def make(factory, kw, subtype):
        try:
            return factory(**kw, subtype=subtype)
        except (TypeError, ValueError):
            return factory(**kw)

    fkw = lim({"name": spec.get("name", "Float Value"), "default": 1.0, "update": _live_update}) \
        if sock == "NodeSocketFloat" else {"name": "Float Value", "default": 1.0, "update": _live_update}
    wm_type.float_value = make(bpy.props.FloatProperty, fkw, sub if sock == "NodeSocketFloat" else 'NONE')
    ikw = lim({"name": spec.get("name", "Integer Value"), "default": 0, "update": _live_update}, True) \
        if sock == "NodeSocketInt" else {"name": "Integer Value", "default": 0, "update": _live_update}
    wm_type.integer_value = make(bpy.props.IntProperty, ikw, sub if sock == "NodeSocketInt" else 'NONE')
    vkw = lim({"name": spec.get("name", "Vector Value"), "size": 3, "default": (0.0, 0.0, 0.0), "update": _live_update}) \
        if sock == "NodeSocketVector" else {"name": "Vector Value", "size": 3, "default": (0.0, 0.0, 0.0), "update": _live_update}
    wm_type.keyops_vector_value = make(bpy.props.FloatVectorProperty, vkw, sub if sock == "NodeSocketVector" else 'NONE')


def _spec_key(spec):
    return None if spec is None else (spec["socket"], spec["subtype"], spec["min"], spec["max"], spec["name"])


def _apply_spec(spec):
    """Timer: redefine the fields for a new Geometry Nodes input, keeping (clamped) values, without assigning."""
    wm = bpy.context.window_manager
    keep = {p: (tuple(getattr(wm.keyops, p)) if p in ("float_color_value", "keyops_vector_value") else getattr(wm.keyops, p))
            for p in ("float_value", "integer_value", "keyops_vector_value")}
    _define_value_props(spec)
    _quiet["on"] = True
    try:
        for p, v in keep.items():
            try:
                setattr(wm.keyops, p, v)  # a property's own min / max clamp the old value
            except (TypeError, ValueError, OverflowError):
                pass
    finally:
        _quiet["on"] = False
    _spec_now["key"] = _spec_key(spec)
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == 'PROPERTIES':
                area.tag_redraw()
    return None


_pending = {"spec": None, "field": None}  # what the one-shot timers below still have to do


def _apply_pending_spec():
    spec, _pending["spec"] = _pending["spec"], None
    return None if spec is None else _apply_spec(spec)


def _set_pending_field():
    field, _pending["field"] = _pending["field"], None
    return None if field is None else _set_field(*field)


def _follow_socket(spec):
    if _spec_key(spec) != _spec_now["key"]:
        _pending["spec"] = spec
        if not bpy.app.timers.is_registered(_apply_pending_spec):
            bpy.app.timers.register(_apply_pending_spec, first_interval=0.0)


_shown = {"data": None}


def _follow_selection(data, kind):
    """When a new snapshot of the mesh comes in, put its active value in the field (in a timer: a draw can't
    write), without assigning it to anything."""
    if data is None or data is _shown["data"]:
        return
    _shown["data"] = data
    if time.monotonic() - _edited["t"] < EDIT_HOLD:
        return  # this snapshot comes from the user's own edit: the field already holds what they set
    value = V.active_value(data)
    if value is None:
        return
    _pending["field"] = (kind, value)
    if not bpy.app.timers.is_registered(_set_pending_field):
        bpy.app.timers.register(_set_pending_field, first_interval=0.0)


def _set_field(kind, value):
    """Put a value in the Value field without assigning it to the selection. Skipped while the user is editing
    the field, and when the field already holds about this value (a byte color stores steps of 1/255)."""
    if time.monotonic() - _edited["t"] < EDIT_HOLD:
        return None
    wm = bpy.context.window_manager
    cur = getattr(wm.keyops, VALUE_PROPS[kind])
    new = [float(x) for x in (value if hasattr(value, "__len__") else (value,))]
    old = list(cur) if hasattr(cur, "__len__") else [float(cur)]
    tol = 0.5 / 255 + 1e-6 if kind == "COLOR" else 1e-6
    if all(abs(a - b) <= tol for a, b in zip(old, new)):
        return None
    _quiet["on"] = True
    try:
        if kind in ("INT", "FLOAT"):
            setattr(wm.keyops, VALUE_PROPS[kind], (int if kind == "INT" else float)(value))
        elif kind == "VECTOR2":
            cur = list(wm.keyops.keyops_vector_value)
            cur[:2] = [float(x) for x in value[:2]]
            wm.keyops.keyops_vector_value = cur
        else:
            setattr(wm.keyops, VALUE_PROPS[kind], [float(x) for x in value])
    except (TypeError, ValueError, OverflowError):
        pass
    finally:
        _quiet["on"] = False
    return None


def _show_toggles(row, wm):
    """Icon toggles: show the attribute in the viewport, and its values as text."""
    sub = row.row(align=True)
    sub.prop(wm.keyops, "keyops_atri_show", text="", icon='HIDE_OFF')
    sub.prop(wm.keyops, "keyops_atri_labels", text="", icon='SMALL_CAPS')
    scope = row.row(align=True)  # one toggle: selected elements only, or every element
    scope.active = wm.keyops.keyops_atri_show or wm.keyops.keyops_atri_labels
    scope.prop(wm.keyops, "keyops_atri_selected_only", text="", icon='RESTRICT_SELECT_OFF')


def draw_custom_button(self, context):
    if not feature_on("atri_op"):
        return
    wm = context.window_manager
    obj = context.active_object
    if obj is None or obj.mode != 'EDIT':
        return
    layout = self.layout
    attr = obj.data.attributes.active
    # laid out like Blender's own Vertex Groups panel in Edit Mode: Assign / Remove and Select / Deselect on
    # one row, the value below it (like the Weight field)
    row = layout.row()
    if attr is not None and attr.data_type in LAYERS:
        kind = LAYERS[attr.data_type][1]
        # the value field follows a Geometry Nodes input reading this attribute (its min, max and units)
        spec = V.attribute_spec(obj, attr.name) if kind in ("INT", "FLOAT", "VECTOR") else None
        _follow_socket(spec)
        sub = row.row(align=True)
        sub.operator("keyops.atri_op", text="Assign").type = "Assign"
        sub.operator("keyops.atri_op", text="Remove").type = "Remove"
        if attr.domain != 'CORNER':
            sub = row.row(align=True)
            sub.operator("keyops.atri_op", text="Select").type = "Select"
            sub.operator("keyops.atri_op", text="Deselect").type = "Deselect"
    has_value = attr is not None and attr.data_type in LAYERS and kind != "BOOL"
    if has_value:
        # the field shows the active element's value (or the one the selection shares), like Blender's own
        # Bevel Weight field; changing it assigns it to the selection. The viewport toggles sit beside it.
        _follow_selection(V.snapshot(context), kind)
        row = layout.row()
        row.prop(wm.keyops, VALUE_PROPS[kind], text="Value")
    if attr is not None:
        _show_toggles(row, wm)

    row = layout.row(align=True)
    row.operator("keyops.atri_op", text="Vertex", icon="VERTEXSEL").type = "Vertex"
    row.operator("keyops.atri_op", text="Edge", icon="EDGESEL").type = "Edge"
    row.operator("keyops.atri_op", text="Face", icon="FACESEL").type = "Face"


class AtriOP(bpy.types.Operator):
    bl_idname = "keyops.atri_op"
    bl_label = "KeyOps: Atri OP"
    bl_description = "Attribute Operations"
    bl_options = {'REGISTER', 'UNDO'}

    type: bpy.props.StringProperty(default="") # type:ignore

    @classmethod
    def description(cls, context, props):
        return {
            "Assign": "Set the active attribute on the selection (booleans: on; others: the Value below)",
            "Remove": "Clear the active attribute on the selection (off, or zero)",
            "Select": "Select what has the active attribute set (booleans), or holds the Value below",
            "Deselect": "Deselect what has the active attribute set (booleans), or holds the Value below",
            "Vertex": "New boolean point attribute, set on the selected vertices",
            "Edge": "New boolean edge attribute, set on the selected edges",
            "Face": "New boolean face attribute, set on the selected faces",
        }.get(props.type, cls.bl_description) if props else cls.bl_description

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH'

    def execute(self, context):
        if self.type in ("Vertex", "Edge", "Face"):
            domain = {"Vertex": 'POINT', "Edge": 'EDGE', "Face": 'FACE'}[self.type]
            name = f"{self.type}_Group"
            objs = _edit_objects(context)
            bpy.ops.object.mode_set(mode='OBJECT')  # adding an attribute needs the meshes out of Edit Mode
            try:
                for obj in objs:
                    attr = obj.data.attributes.new(name=name, type='BOOLEAN', domain=domain)
                    obj.data.attributes.active = attr
                    name = attr.name  # the same name in every mesh
            finally:  # never leave the meshes out of Edit Mode, even if one can't take the attribute
                bpy.ops.object.mode_set(mode='EDIT')
            for obj in objs:  # Edit Mode can reset the active attribute: make the new group active again
                attr = obj.data.attributes.get(name)
                if attr is not None:
                    obj.data.attributes.active = attr
            done, touched, err = run(context, "ASSIGN", name)
        else:
            action = self.type.upper()
            if action not in ("ASSIGN", "REMOVE", "SELECT", "DESELECT"):
                return {'CANCELLED'}
            done, touched, err = run(context, action)
        V.mark_dirty()
        if err:
            self.report({'WARNING'}, err)
            return {'CANCELLED'}
        if not done:
            self.report({'WARNING'}, "No mesh in Edit Mode has this attribute")
            return {'CANCELLED'}
        return {'FINISHED'}


def register():
    bpy.utils.register_class(AtriOP)
    O.register()
    bpy.types.DATA_PT_mesh_attributes.append(draw_custom_button)
    KeyOpsWindowProperties.float_color_value = bpy.props.FloatVectorProperty(size=4, subtype="COLOR", name="Float Color Value", default=(1.0, 1.0, 1.0, 1.0), min=0.0, max=1.0, update=_live_update)
    _define_value_props()
    _spec_now["key"] = None
    V.register()


def unregister():
    for timer in (_apply_pending_spec, _set_pending_field):  # never run after the add-on is gone
        if bpy.app.timers.is_registered(timer):
            bpy.app.timers.unregister(timer)
    _pending.update(spec=None, field=None)
    V.unregister()
    O.unregister()
    bpy.utils.unregister_class(AtriOP)
    bpy.types.DATA_PT_mesh_attributes.remove(draw_custom_button)
    del KeyOpsWindowProperties.float_value
    del KeyOpsWindowProperties.float_color_value
    del KeyOpsWindowProperties.integer_value
    del KeyOpsWindowProperties.keyops_vector_value
