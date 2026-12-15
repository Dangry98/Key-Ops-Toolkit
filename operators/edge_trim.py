"""Edge trims: L-shaped trim strips (two flanges) along edges, with UVs laid out for a trim sheet.

Both operators make the same trim, from one Geometry Nodes group (resources/node_groups.blend, built by
scripts/build_node_groups.py):
- Make Edge Trim modifier: a new object whose modifier follows the mesh and updates whenever it changes.
- Make Edge Trim: the same trim as plain geometry (the modifier made in world space and applied).
Their settings are one definition (TrimSettings), drawn by one function and passed to the modifier by one function
(new_trim), so the operators and the modifier always offer the same options.

Each flange lies on the face beside the edge, at whatever angle the faces meet; border edges get one flange
standing up. The trim keeps at least Offset clear of the surface, stops where the surface under a flange ends, and
meets other trims at a corner in a mitre. U runs along the trim, V across the chosen strip of the sheet.
"""

import math

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty

from ..utils.node_groups import load_before_redo

LIVE_GROUP = "Edge Trim"
LIVE_MOD = "Edge Trim"
# The node group's version, "major.minor", stored on it as the "keyops_version" custom property (groups from before
# versions were stored are 1.0). Raise it in small steps (1.1, 1.2...) with EDGE_TRIM_VERSION in
# scripts/build_node_groups.py whenever the group changes: files whose trims use an older build are then asked to
# update them (upgrade_modifier keeps every setting the new group still has).
LIVE_VERSION = (1, 6)


# ---------------------------------------------------------------- versions and updates

def live_version(group):
    """The version of an Edge Trim modifier node group as a tuple; (1, 0), the oldest, when it has none (groups
    from early development builds)."""
    value = group.get("keyops_version")
    if value is None or not isinstance(value, str):
        return (1, 0)
    try:
        return tuple(int(x) for x in str(value).split("."))
    except ValueError:
        return (1, 0)


def _shipped_build():
    """The fingerprint of the Edge Trim modifier group this add-on ships (resources/edge_trim_build.txt), or None."""
    import os
    from ..utils.node_groups import RESOURCES
    path = os.path.join(RESOURCES, "edge_trim_build.txt")
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip() or None
    except OSError:
        return None


LIVE_BUILD = _shipped_build()


def is_outdated(group):
    """An older Edge Trim modifier group: an older version, or another build of this one (the add-on's group changed
    without the version number going up, as between development builds)."""
    if live_version(group) < LIVE_VERSION:
        return True
    return LIVE_BUILD is not None and group.get("keyops_build") != LIVE_BUILD


def version_text(version):
    """1.2 for (1, 2)."""
    return ".".join(str(x) for x in version[:2])


def is_live_group(group):
    return group is not None and group.bl_idname == 'GeometryNodeTree' and group.name.startswith(LIVE_GROUP)


def live_mod(obj):
    """The Edge Trim modifier of `obj`, if it has one."""
    if obj is None or obj.type != 'MESH':
        return None
    for mod in obj.modifiers:
        if mod.type == 'NODES' and is_live_group(mod.node_group):
            return mod
    return None


def outdated_live_mods():
    """(object, modifier) for every Edge Trim modifier in this file on an older group that the update can move:
    on a local object (not linked from another file or overridden from one) using a local group."""
    out = []
    for obj in bpy.data.objects:
        if obj.library is not None or obj.override_library is not None:
            continue
        for mod in obj.modifiers:
            group = getattr(mod, "node_group", None) if mod.type == 'NODES' else None
            if is_live_group(group) and group.library is None and is_outdated(group):
                out.append((obj, mod))
    return out


def outdated_live_groups():
    """The older Edge Trim modifier groups that local trims in this file still use (each once)."""
    seen = []
    for _obj, mod in outdated_live_mods():
        if mod.node_group not in seen:
            seen.append(mod.node_group)
    return seen


def live_mod_name(version=LIVE_VERSION):
    return f"{LIVE_MOD} v{version_text(version)}"


def latest_live_group():
    """The add-on's current Edge Trim modifier group. An older one in the file is renamed out of the way (its trims
    keep using it until they are updated) so the current build is appended next to it."""
    from ..utils.node_groups import get_node_group
    group = bpy.data.node_groups.get(LIVE_GROUP)
    if group is not None and group.library is None and is_outdated(group):
        group.name = f"{LIVE_GROUP} v{version_text(live_version(group))} (older build)"
    return get_node_group(LIVE_GROUP)


def get_live_input(mod, name):
    """The value of the modifier's input `name` (None when the group has no such input)."""
    from .toolkit_panel import gn_input_id
    from ..utils.utilities import BLENDER_VERSION_MAJOR_POINT_MINOR
    ident = gn_input_id(mod, name)
    if ident is None:
        return None
    if BLENDER_VERSION_MAJOR_POINT_MINOR >= 5.2 and hasattr(mod, "properties"):
        return getattr(getattr(mod.properties.inputs, ident), "value", None)
    return mod.get(ident)


def set_live_menu(mod, name, items, value):
    """Set a menu input of the modifier to the item `value`; `items`: the menu's items in the order the group made
    them (older Blender stores a menu value by that index)."""
    from .toolkit_panel import gn_input_id
    from ..utils.utilities import BLENDER_VERSION_MAJOR_POINT_MINOR
    ident = gn_input_id(mod, name)
    if ident is None:
        return False
    if BLENDER_VERSION_MAJOR_POINT_MINOR >= 5.2 and hasattr(mod, "properties"):
        getattr(mod.properties.inputs, ident).value = value
    else:
        mod[ident] = items.index(value)
    return True


def set_live_mode(mod, by_angle):
    """Mode menu: Attribute (marked edges) or Angle (every edge sharper than Angle)."""
    return set_live_menu(mod, "Mode", ("Attribute", "Angle"), "Angle" if by_angle else "Attribute")


def _input_values(mod):
    """{name: (socket type, value)} of every input the modifier's group has (Geometry aside)."""
    out = {}
    for it in mod.node_group.interface.items_tree:
        if it.item_type == 'SOCKET' and it.in_out == 'INPUT' and it.socket_type != 'NodeSocketGeometry':
            out[it.name] = (it.socket_type, get_live_input(mod, it.name))
    return out


def upgrade_modifier(mod, new_group):
    """Move one modifier to `new_group`, keeping its settings: every input the new group still has (same name and
    kind) gets the value it had; inputs that are gone are dropped, new ones start at their defaults. (Nothing is
    released yet, so no version needs its old settings converted; matching by name keeps an update safe whatever
    changed between the groups: inputs added, removed, moved or turned into another kind.)"""
    from .toolkit_panel import set_gn_input
    before = _input_values(mod)
    mod.node_group = new_group
    for name, (kind, value) in _input_values(mod).items():
        old = before.get(name)
        if old is None or old[0] != kind or old[1] is None or old[1] == value:
            continue
        try:
            set_gn_input(mod, name, old[1])
        except (TypeError, ValueError, AttributeError, KeyError, RuntimeError):
            pass  # a value the new input can't take (e.g. a menu item that's gone): its default
    if mod.name.startswith(LIVE_MOD):
        mod.name = live_mod_name()
    mod.show_group_selector = False


def update_live_trims():
    """Move every local Edge Trim modifier on an older group to the current one. Old groups nothing uses any
    more are removed. Returns how many modifiers were updated."""
    mods = outdated_live_mods()
    if not mods:
        return 0
    old = outdated_live_groups()
    new = latest_live_group()
    for _obj, mod in mods:
        upgrade_modifier(mod, new)
    for group in old:
        if group.use_fake_user and group.users == 1:
            group.use_fake_user = False
        if group.users == 0:
            bpy.data.node_groups.remove(group)
    return len(mods)


# A newer add-on doesn't touch the Edge Trim modifiers already in a file: they keep their own version of the group,
# and a new trim gets the current one next to it (latest_live_group). Moving older ones over is up to the user
# (Update Edge Trim Modifiers, from the search menu).


# ---------------------------------------------------------------- the settings, shared by both operators

LENGTH_MODES = {"PER_METRE": "Per Metre", "FIT": "Fit to Sheet", "ASPECT": "Keep Aspect"}


def strip_range(strips, strip):
    """V range of a strip on a trim sheet cut into `strips` equal rows, counted from the top."""
    strips = max(1, strips)
    strip = min(max(1, strip), strips)
    return 1.0 - strip / strips, 1.0 - (strip - 1) / strips


class TrimSettings:
    """The trim's settings, the same in both operators (and, by name, in the modifier)."""
    by_angle: BoolProperty(name="By Angle", default=True, options={'SKIP_SAVE'},
                           description="Trim every edge sharper than Angle; off: the selected edges (Edit Mode only). "
                                       "Chosen each time: the selected edges when some are selected in Edit Mode, "
                                       "else by angle") # type: ignore

    def pick_edges(self, context):
        """By angle, or the selected edges: the selection whenever edges are selected in Edit Mode (unless a shortcut
        or button says otherwise); by angle in Object Mode or with nothing selected."""
        if self.properties.is_property_set("by_angle"):
            return
        if context.mode != 'EDIT_MESH':
            self.by_angle = True
            return
        objs = [o for o in (context.objects_in_mode_unique_data or [context.edit_object]) if o and o.type == 'MESH']
        self.by_angle = not any(o.data.total_edge_sel for o in objs)
    angle: FloatProperty(name="Angle", default=0.6981317, min=0.0, max=3.1415927, subtype='ANGLE',
                         description="Edges whose faces meet at this angle or more get the trim") # type: ignore
    width: FloatProperty(name="Width", default=0.05, min=0.0, soft_min=0.001, soft_max=1.0, subtype='DISTANCE',
                         description="Width of the flanges, in metres in the scene") # type: ignore
    offset: FloatProperty(name="Offset", default=0.0002, soft_min=-0.1, soft_max=0.1, subtype='DISTANCE',
                          description="Gap between the trim and the surface: the trim always keeps at least this "
                                      "far above it") # type: ignore
    mitre: BoolProperty(name="Mitre Corners", default=False,
                        description="Cut the trims' ends where they meet at a corner along its bisector, like a "
                                    "picture frame (off: square ends, straight rectangles that overlap)") # type: ignore
    fit: BoolProperty(name="Fit Tight Spots", default=True,
                      description="By angle: where a face between two trimmed edges is too narrow for two whole "
                                  "flanges (a thin plate's side, a narrow strip), the trims there get narrower and meet "
                                  "halfway instead of overlapping") # type: ignore
    tolerance: FloatProperty(name="Stick Out Tolerance", default=1.0, min=0.0, max=1.0, subtype='FACTOR',
                             description="How far a flange's end may float off the surface, as a share of Width, before "
                                         "the flange is shortened (higher: wider trims, which may stand off a curved "
                                         "surface a little; 0: strict). Clipping into the surface doesn't shorten it "
                                         "(add Extra Edge Loops to clip less)") # type: ignore
    connect: FloatProperty(name="Connect Distance", default=0.0, min=0.0, soft_max=0.05, subtype='DISTANCE',
                           description="Join trim points closer together than this, so trims that nearly meet (at a "
                                       "corner, where separate trims touch) are connected (0: off). The UVs stay as "
                                       "they were") # type: ignore
    edge_loops: IntProperty(name="Extra Edge Loops", default=0, min=0, soft_max=8, max=32,
                            description="Extra loops across each flange, so it can bend over the surface beside its "
                                        "face instead of cutting into it") # type: ignore
    material: StringProperty(name="Material", default="",
                             description="Material of the trim (empty: the source's own)") # type: ignore
    strips: IntProperty(name="Trim Count", default=8, min=1, soft_max=32, max=256,
                        description="How many trims the sheet has (equal rows)") # type: ignore
    strip: IntProperty(name="Trim Index", default=1, min=1, soft_max=32, max=256,
                       description="Which of the sheet's trims to use, counted from the top") # type: ignore
    uv_width: FloatProperty(name="UV Width", default=1.0, min=0.0, soft_max=2.0,
                            description="How much of the strip the trim covers across (1: all of it), around the "
                                        "strip's middle: squeeze or widen the texture across the trim") # type: ignore
    u_mode: EnumProperty(name="Length", default="ASPECT", items=(
        ("ASPECT", "Keep Aspect", "No stretching: a metre along the trim gets as much of the sheet as the trim's "
                                  "width gets across it (square texels)"),
        ("FIT", "Fit to Sheet", "Each trim spans the sheet once, from left to right"),
        ("PER_METRE", "Per Metre", "The texture repeats UV per Metre times a metre along the trim"))) # type: ignore
    uv_scale: FloatProperty(name="UV per Metre", default=1.0, soft_min=0.0, soft_max=10.0,
                            description="How often the texture repeats along the trim, per metre") # type: ignore
    offset_x: FloatProperty(name="Offset X", default=0.0, soft_min=-1.0, soft_max=1.0,
                            description="Move the trim's UVs left and right on the sheet") # type: ignore
    offset_y: FloatProperty(name="Offset Y", default=0.0, soft_min=-1.0, soft_max=1.0,
                            description="Move the trim's UVs up and down on the sheet") # type: ignore
    exact: BoolProperty(name="Exact", default=False,
                        description="Run the passes that follow the surface over bends and keep every point above it: "
                                    "the exact trim, about twice as slow. Off: quicker, but on curved or uneven "
                                    "surfaces a flange may stand off or clip into the surface a little") # type: ignore
    uv_rotation: BoolProperty(name="Rotate 90°", default=False,
                               description="Turn the UVs (90 degrees for a sheet with vertical strips)") # type: ignore

    SHARED = ("by_angle", "angle", "width", "offset", "mitre", "fit", "tolerance", "connect", "edge_loops", "material", "exact", "strips", "strip", "uv_width", "u_mode",
              "uv_scale", "offset_x", "offset_y", "uv_rotation")

    def draw_settings(self, layout, context, preview=False, extra=None):
        """The settings laid out like the modifier: the everyday ones, the trim sheet, and a folded Advanced
        section; only what applies is shown (UV per Metre for Per Metre). `extra(layout)` adds an operator's own settings to Advanced."""
        layout.use_property_split = True
        layout.use_property_decorate = False
        col = layout.column(heading="Edges")
        if context.mode == 'EDIT_MESH':
            col.prop(self, "by_angle")
        if self.by_angle or context.mode != 'EDIT_MESH':
            col.prop(self, "angle")
        col = layout.column()
        col.prop(self, "width")
        col.prop(self, "offset")
        col.prop_search(self, "material", bpy.data, "materials")
        col.prop(self, "exact")
        box = layout.box()
        col = box.column()
        col.label(text="Trim Sheet")
        if preview:
            col.prop(self, "preview")
        sub = col.column(align=True)
        sub.prop(self, "strips")
        sub.prop(self, "strip")
        col.prop(self, "u_mode")
        if self.u_mode == "PER_METRE":
            col.prop(self, "uv_scale")
        col.prop(self, "uv_width")
        sub = col.column(align=True)
        sub.prop(self, "offset_x")
        sub.prop(self, "offset_y")
        col.prop(self, "uv_rotation")
        header, body = layout.panel(f"keyops_trim_advanced_{type(self).__name__}", default_closed=True)
        header.label(text="Advanced")
        if body is not None:
            col = body.column()
            col.prop(self, "edge_loops")
            col.prop(self, "mitre")
            if self.by_angle or context.mode != 'EDIT_MESH':
                col.prop(self, "fit")
            col.prop(self, "tolerance", slider=True)
            col.prop(self, "connect", slider=True)
            if extra is not None:
                extra(col)


def new_trim(src, group, name, settings, attribute=None, parent=True, collection=None):
    """A new object whose Edge Trim modifier follows `src` with `settings` (a TrimSettings): along the edges
    marked by the boolean edge attribute `attribute`, or every edge sharper than Angle when None. It goes in the
    source's collections and, with `parent`, under the source's parent (staying in place: the modifier works in
    world space). Its material: the settings' material, else the source's."""
    from .toolkit_panel import set_gn_input
    trim_me = bpy.data.meshes.new(name)
    trim = bpy.data.objects.new(name, trim_me)
    for coll in ([collection] if collection is not None else src.users_collection):
        coll.objects.link(trim)
    if parent and src.parent is not None:
        trim.parent = src.parent
        trim.parent_type = 'OBJECT'
        trim.matrix_parent_inverse = src.parent.matrix_world.inverted()  # (so it stays at the world origin)
    mod = trim.modifiers.new(live_mod_name(), 'NODES')
    mod.node_group = group
    s = settings
    set_gn_input(mod, "Source", src)
    set_live_mode(mod, attribute is None)
    if attribute is not None:
        set_gn_input(mod, "Edge Attribute", attribute)
    for key, value in (("Angle", s.angle), ("Width", s.width), ("Offset", s.offset), ("Mitre Corners", s.mitre), ("Fit Tight Spots", s.fit),
                       ("Stick Out Tolerance", s.tolerance), ("Connect Distance", s.connect),
                       ("Extra Edge Loops", s.edge_loops), ("Trim Count", s.strips), ("Trim Index", s.strip), ("UV Width", s.uv_width),
                       ("UV per Metre", s.uv_scale), ("Offset X", s.offset_x), ("Offset Y", s.offset_y),
                       ("Rotate 90°", s.uv_rotation), ("Exact", s.exact)):
        set_gn_input(mod, key, value)
    set_live_menu(mod, "Length", ("Per Metre", "Fit to Sheet", "Keep Aspect"), LENGTH_MODES[s.u_mode])
    mat = bpy.data.materials.get(s.material) if s.material else None
    if mat is None:
        mat = src.active_material or next((m for m in src.data.materials if m is not None), None)
    # Keep Aspect on a sheet that isn't square: the texture's own width / height
    from ..ui.trim_preview import texture_aspect
    set_gn_input(mod, "Texture Aspect", texture_aspect(mat))
    if mat is not None:
        set_gn_input(mod, "Material", mat)
        trim_me.materials.append(mat)
    mod.show_group_selector = False
    return trim


def mark_selected_edges(src):
    """A new edge attribute on `src`'s mesh holding its selected edges as weights (1.0, the rest 0.0); returns its
    name. A weight scales the trim's Width on its edge, like a bevel weight: lower it later (Mesh > Set Attribute)
    for a narrower trim there. In Edit Mode it goes straight into the mesh being edited, so nothing leaves Edit Mode
    (which takes long in a big scene)."""
    me = src.data
    if me.is_editmode:
        bm = bmesh.from_edit_mesh(me)
        taken = set(me.attributes.keys()) | set(bm.edges.layers.float.keys()) | set(bm.edges.layers.int.keys())
    else:
        taken = set(me.attributes.keys())
    n = 1
    while f"keyops_trim_{n}" in taken:
        n += 1
    name = f"keyops_trim_{n}"
    if me.is_editmode:
        layer = bm.edges.layers.float.new(name)
        for e in bm.edges:
            e[layer] = 1.0 if e.select else 0.0
        bmesh.update_edit_mesh(me, loop_triangles=False, destructive=True)
    else:
        attr = me.attributes.new(name=name, type='FLOAT', domain='EDGE')
        attr.data.foreach_set("value", [1.0 if e.select else 0.0 for e in me.edges])
    return name


def unmark_edges(src, name):
    """Remove an edge attribute mark_selected_edges made (in Edit Mode or not)."""
    me = src.data
    if me.is_editmode:
        bm = bmesh.from_edit_mesh(me)
        if name in bm.edges.layers.float:
            bm.edges.layers.float.remove(bm.edges.layers.float[name])
            bmesh.update_edit_mesh(me, loop_triangles=False, destructive=True)
    elif name in me.attributes:
        me.attributes.remove(me.attributes[name])


# (the settings are kept for the session the way Blender keeps every operator's: its last used values, the redo
# panel's included. Nothing is written to disk)


def set_preview(context, on, trim=None):
    """Turn the trim sheet preview on or off, showing `trim` (see ui/trim_preview.py)."""
    from ..ui import trim_preview
    trim_preview.show(context, on, trim)


def show_modifier_tab(context):
    """The Properties editor on the Modifiers tab, so the new trim's modifier is right there (where the screen has a
    Properties editor and the tab can be shown)."""
    screen = context.screen
    for area in (screen.areas if screen is not None else ()):
        if area.type == 'PROPERTIES':
            try:
                area.spaces.active.context = 'MODIFIER'
            except (TypeError, AttributeError):
                pass  # (no Modifiers tab for what's active)


def _sources(context):
    """The mesh objects to trim in Object Mode (not trims themselves), the active one first."""
    sources = [o for o in context.selected_objects if o.type == 'MESH' and live_mod(o) is None]
    if context.active_object in sources:
        sources.remove(context.active_object)
        sources.insert(0, context.active_object)
    return sources


# ---------------------------------------------------------------- operators

class KEYOPS_OT_edge_trim_live(TrimSettings, bpy.types.Operator):
    """Make a Edge Trim modifier: a new object whose Geometry Nodes modifier sweeps the trim along edges of the mesh and
    updates whenever it changes. Every edge sharper than Angle (By Angle, and in Object Mode), or the selected
    edges. Its settings are kept for the rest of the session; all stay editable in its modifier"""
    bl_idname = "keyops.edge_trim_live"
    bl_label = "Add Edge Trim Modifier"
    bl_options = {'REGISTER', 'UNDO'}

    preview: BoolProperty(name="Preview", default=True,
                          description="Show the trim sheet in the 3D View with the trim's UVs on it") # type: ignore

    @classmethod
    def poll(cls, context):
        obj = context.active_object if context.mode == 'OBJECT' else context.edit_object
        return context.mode in {'EDIT_MESH', 'OBJECT'} and obj is not None and obj.type == 'MESH'

    def invoke(self, context, event):
        self.pick_edges(context)
        load_before_redo(LIVE_GROUP, latest_live_group)
        return self.execute(context)

    def draw(self, context):
        self.draw_settings(self.layout, context, preview=True)

    def execute(self, context):
        try:
            group = latest_live_group()  # before anything changes: nothing to undo if it's missing
        except (KeyError, OSError) as e:
            self.report({'ERROR'}, f"Edge Trim modifier: {e}")
            return {'CANCELLED'}
        if context.mode == 'OBJECT':
            sources = _sources(context)
            if not sources:
                self.report({'WARNING'}, "Select the mesh objects to put the trim on")
                return {'CANCELLED'}
            trims = [new_trim(src, group, f"{src.name}_Trim", self) for src in sources]
            for o in context.selected_objects:
                o.select_set(False)
            for t in trims:
                t.select_set(True)
            context.view_layer.objects.active = trims[0]
            made = trims[0]
            msg = f"Edge Trim modifier on every edge sharper than {round(math.degrees(self.angle))}°"
        else:
            src = context.edit_object
            if not self.by_angle and src.data.total_edge_sel == 0:
                self.report({'WARNING'}, "Select the edges to put the trim on, or turn on By Angle")
                return {'CANCELLED'}
            # (the edges are marked in the mesh being edited: no leaving Edit Mode, the trim follows the edits)
            name = None if self.by_angle else mark_selected_edges(src)
            made = new_trim(src, group, f"{src.name}_Trim", self, name)
            msg = (f"Edge Trim modifier on {made.name} (edges marked as {name})" if name else
                   f"Edge Trim modifier on {made.name} (edges sharper than {round(math.degrees(self.angle))}°)")
        set_preview(context, self.preview, made)
        if made is not None and context.mode == 'OBJECT':
            show_modifier_tab(context)
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class KEYOPS_OT_edge_trim(TrimSettings, bpy.types.Operator):
    bl_idname = "keyops.edge_trim"
    bl_label = "Make Edge Trim"
    bl_description = ("Make the same trim as Edge Trim modifier, as plain geometry: along every edge sharper than Angle "
                      "(By Angle, and in Object Mode) or the selected edges, into its own object or into the mesh")
    bl_options = {'REGISTER', 'UNDO'}

    smooth: BoolProperty(name="Smooth Shading", default=True,
                         description="Shade the trim smooth, with no sharp edges. Off: flat, with the corner of the "
                                     "L marked sharp") # type: ignore
    separate: BoolProperty(name="Separate Object", default=True, description="Put the trims in their own object") # type: ignore
    clear_modifiers: BoolProperty(name="Remove Modifiers", default=True,
                                  description="The trim object starts without the modifiers of the mesh it came from") # type: ignore

    @classmethod
    def poll(cls, context):
        if context.mode == 'EDIT_MESH':
            return True
        obj = context.active_object
        return context.mode == 'OBJECT' and obj is not None and obj.type == 'MESH'

    def invoke(self, context, event):
        self.pick_edges(context)
        load_before_redo(LIVE_GROUP, latest_live_group)
        return self.execute(context)

    def draw(self, context):
        self.draw_settings(self.layout, context, extra=self._draw_result)

    def _draw_result(self, col):
        col.prop(self, "smooth")
        col.prop(self, "separate")
        if self.separate:
            col.prop(self, "clear_modifiers")

    def execute(self, context):
        try:
            group = latest_live_group()
        except (KeyError, OSError) as e:
            self.report({'ERROR'}, f"Make Edge Trim: {e}")
            return {'CANCELLED'}
        if self.width <= 1e-6:
            self.report({'WARNING'}, "Width is 0: no trim to make")
            return {'CANCELLED'}
        edit = context.mode == 'EDIT_MESH'
        if edit:
            objs = [o for o in (context.objects_in_mode_unique_data or [context.edit_object]) if o.type == 'MESH']
            if not self.by_angle and not any(o.data.total_edge_sel for o in objs):
                self.report({'WARNING'}, "Select the edges (or faces) to put trims on, or turn on By Angle")
                return {'CANCELLED'}
        else:
            objs = _sources(context)
            if not objs:
                self.report({'WARNING'}, "Select the mesh objects to put trims on")
                return {'CANCELLED'}
        made = []
        # the trims are worked out in a small scene of their own, holding only the temporary trims (their modifiers
        # bring in the meshes they read): evaluating them there doesn't touch the rest of the user's scene, which
        # takes long with thousands of objects. All of them at once: Blender evaluates them side by side
        work = bpy.data.scenes.new(".keyops_edge_trim")
        selected = edit and not self.by_angle
        temps = []  # (source, temporary trim object, the edge attribute marked on the source or None)
        try:
            for obj in objs:
                if selected and not (obj.data.total_edge_sel if obj.data.is_editmode else
                                     any(e.select for e in obj.data.edges)):
                    continue
                attr = mark_selected_edges(obj) if selected else None
                temps.append((obj, new_trim(obj, group, ".keyops_trim_temp", self, attr, parent=False,
                                            collection=work.collection), attr))
            if temps:
                with bpy.context.temp_override(scene=work, view_layer=work.view_layers[0]):
                    depsgraph = bpy.context.evaluated_depsgraph_get()
                    for obj, temp, _attr in temps:
                        me = self._finish_mesh(obj, bpy.data.meshes.new_from_object(temp.evaluated_get(depsgraph)))
                        if me is not None:
                            made.append((obj, me))
        finally:
            for obj, _temp, attr in temps:
                if attr is not None:
                    unmark_edges(obj, attr)
            # (one batch: removing them one by one looks through the whole file each time)
            bpy.data.batch_remove([work] + [t for _o, t, _a in temps] + [t.data for _o, t, _a in temps])
        if not made:
            self.report({'WARNING'}, "No trim: select the edges (or faces) to put trims on")
            return {'CANCELLED'}
        for obj, me in made:
            self._place(obj, me, edit)
        return {'FINISHED'}

    def _finish_mesh(self, obj, me):
        """The applied trim of `obj` (a Edge Trim modifier made in world space: widths are metres in the scene, whatever
        the object's scale) moved into the object's space and finished; None when there is no trim."""
        if not len(me.polygons):
            bpy.data.meshes.remove(me)
            return None
        uv = me.uv_layers.get("UVMap") or (me.uv_layers[0] if len(me.uv_layers) else None)
        if uv is not None:  # (applied from the modifier it comes without an active UV map)
            me.uv_layers.active = uv
            uv.active_render = True
        mw = obj.matrix_world
        me.transform(mw.inverted())
        if mw.to_3x3().determinant() < 0:
            me.flip_normals()  # a mirrored object mirrors the trim back: keep its faces facing out
        if not self.smooth:  # flat, with the corner of the L marked sharp
            bm = bmesh.new()
            bm.from_mesh(me)
            for f in bm.faces:
                f.smooth = False
            for e in bm.edges:
                if len(e.link_faces) == 2 and e.calc_face_angle(0.0) > 0.5:
                    e.smooth = False
            bm.to_mesh(me)
            bm.free()
        me.name = f"{obj.name}_Trim"
        return me

    def _place(self, obj, me, edit):
        """The trim mesh: its own object (a copy of the source: same place, parent and settings), or into the
        source."""
        if self.separate:
            new = obj.copy()
            new.data = me
            new.name = f"{obj.name}_Trim"
            if self.clear_modifiers:
                new.modifiers.clear()
            for coll in obj.users_collection:
                coll.objects.link(new)
            new.select_set(False)  # (else, selected, it would join Edit Mode and get trimmed itself next time)
            return
        # into the source: its material slots, then the faces appended to its mesh
        slots = list(obj.data.materials)
        remap = []
        for mat in me.materials:
            if mat not in slots:
                obj.data.materials.append(mat)
                slots.append(mat)
            remap.append(slots.index(mat))
        if remap:
            idx = [0] * len(me.polygons)
            me.polygons.foreach_get("material_index", idx)
            me.polygons.foreach_set("material_index", [remap[i] if i < len(remap) else i for i in idx])
        if edit:
            bm = bmesh.from_edit_mesh(obj.data)
            bm.from_mesh(me)
            bmesh.update_edit_mesh(obj.data, loop_triangles=True, destructive=True)
        else:
            bm = bmesh.new()
            bm.from_mesh(obj.data)
            bm.from_mesh(me)
            bm.to_mesh(obj.data)
            bm.free()
        bpy.data.meshes.remove(me)


class KEYOPS_OT_edge_trim_live_update(bpy.types.Operator):
    """Update this file's Edge Trim modifiers to the latest version, keeping their settings"""
    bl_idname = "keyops.edge_trim_live_update"
    bl_label = "Update Edge Trim Modifiers"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(outdated_live_mods())

    def invoke(self, context, event):
        return context.window_manager.invoke_popup(self, width=380)

    def draw(self, context):
        old = outdated_live_groups()
        versions = ", ".join(sorted({f"v{version_text(live_version(g))}" for g in old}))
        col = self.layout.column(align=True)
        col.label(text=f"{len(outdated_live_mods())} Edge Trim modifier(s) here use an older version ({versions}).",
                  icon='ERROR')
        col.label(text=f"Update them to v{version_text(LIVE_VERSION)}? Their settings are kept.")
        row = self.layout.row()
        row.operator_context = 'EXEC_DEFAULT'
        row.operator(self.bl_idname, text="Update", icon='FILE_REFRESH')
        row.operator("keyops.edge_trim_update_skip", text="Skip")

    def execute(self, context):
        try:
            count = update_live_trims()
        except (KeyError, OSError) as e:
            self.report({'ERROR'}, f"Edge Trim modifier: {e}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Updated {count} Edge Trim modifier(s) to v{version_text(LIVE_VERSION)}")
        return {'FINISHED'}


def other_copies():
    """Other copies of Key Ops loaded in this Blender (module name, folder): one loaded besides this one can take over
    its tools and menus, so the user keeps seeing an old version whatever they install."""
    import os
    import sys
    this = __package__.rsplit(".", 1)[0]
    found = []
    for name, mod in list(sys.modules.items()):
        if name.endswith(".operators.edge_trim") and name.rsplit(".", 2)[0] != this:
            found.append((name.rsplit(".", 2)[0], os.path.dirname(os.path.dirname(getattr(getattr(mod, "__spec__", None), "origin", None) or ""))))
    return found


def _warn_other_copies():
    copies = other_copies()
    if not copies:
        return None
    text = ["Another copy of Key Ops is loaded and can replace this one's tools (an older version):"]
    text += [f"  {name}: {folder}" for name, folder in copies]
    text.append("Disable or remove it in Preferences > Add-ons (or Get Extensions), then restart Blender.")
    print("Key Ops:\n" + "\n".join(text))
    wm = bpy.context.window_manager
    if wm is not None and wm.windows:
        def draw(menu, _context):
            for ln in text:
                menu.layout.label(text=ln)
        with bpy.context.temp_override(window=wm.windows[0]):
            wm.popup_menu(draw, title="Key Ops: two copies loaded", icon='ERROR')
    return None


class KEYOPS_OT_edge_trim_update_skip(bpy.types.Operator):
    """Leave this file's Edge Trim modifiers as they are (not asked again until the file is opened again)"""
    bl_idname = "keyops.edge_trim_update_skip"
    bl_label = "Skip"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        return {'FINISHED'}


def register():
    from ..ui import trim_preview
    trim_preview.register()
    bpy.utils.register_class(KEYOPS_OT_edge_trim)
    bpy.utils.register_class(KEYOPS_OT_edge_trim_live)
    bpy.utils.register_class(KEYOPS_OT_edge_trim_live_update)
    bpy.utils.register_class(KEYOPS_OT_edge_trim_update_skip)
    if not bpy.app.background:
        bpy.app.timers.register(_warn_other_copies, first_interval=2.0)


def unregister():
    if bpy.app.timers.is_registered(_warn_other_copies):
        bpy.app.timers.unregister(_warn_other_copies)
    from ..ui import trim_preview
    trim_preview.unregister()
    bpy.utils.unregister_class(KEYOPS_OT_edge_trim_update_skip)
    bpy.utils.unregister_class(KEYOPS_OT_edge_trim_live_update)
    bpy.utils.unregister_class(KEYOPS_OT_edge_trim_live)
    bpy.utils.unregister_class(KEYOPS_OT_edge_trim)
