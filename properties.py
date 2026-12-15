"""All Scene properties used by the addon, collected in one PropertyGroup, and one more group for the
Window Manager (session state of the UI, never saved).

Access them through ``context.scene.keyops``, e.g. ``context.scene.keyops.fast_mode``, and
``context.window_manager.keyops``. Modules add their own Window Manager fields to KeyOpsWindowProperties
in their register() (and remove them in unregister()), so Key Ops puts exactly one property on each of
Scene and WindowManager (plus Object.keyops_decal, a decal's own data).

Update callbacks live in the modules that own the feature. They are wrapped here with
lazy imports so this file does not pull in every operator module at register time.
Inside a callback, ``self`` is the KeyOpsSceneProperties instance (not the Scene).
"""

import os
import tempfile

import bpy
from bpy.types import PropertyGroup
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)


# ---------------------------------------------------------------------------
# Update callbacks (lazy wrappers)
# ---------------------------------------------------------------------------

def _update_outliner_selection_options(self, context):
    from .operators.outliner_options import enabled_selection_options
    enabled_selection_options(self, context)


def _update_vertex_color(self, context):
    from .operators.toolkit_panel import update_vertex_color
    update_vertex_color(self, context)


# ---------------------------------------------------------------------------
# Nested property groups
# ---------------------------------------------------------------------------

class PolyCountProperties(PropertyGroup):
    polycount_use_selection_only: BoolProperty(  # type: ignore
        name="Use selected only",
        description="Compute stats only for selected objects",
        default=False
    )
    auto_update_polycount: BoolProperty(  # type: ignore
        name="Auto Update",
        description="Auto update the list, might be slow in big scenes",
        default=True
    )
    filter_list_show: EnumProperty(  # type: ignore
        name="List Show",
        description="Show",
        items=[
            ('TRIS', "", "Tris", 'MESH_DATA', 1),
            ('VERT', "", "Vert", 'VERTEXSEL', 2),
            ('EDGE', "", "Edge", 'EDGESEL', 4),
            ('FACE', "", "Face", 'FACESEL', 8),
            ('MS', "", "Show Object Modifier Execution Time", 'MODIFIER', 16)
        ],
        options={'ENUM_FLAG'},
        default={'TRIS', 'VERT', 'MS'}
    )
    show_total_tris: BoolProperty(  # type: ignore
        name="Show Total Tris",
        description="Show Total Tris in the list",
        default=True
    )
    filter_by: EnumProperty(  # type: ignore
        name="Filter",
        description="Filter",
        items=[
            ('ALL', "All", "", 'NONE', 0),
            ('VISIBLE', "Visible", "", 'HIDE_OFF', 1),
            ('COLLECTION', "Collection", "", '', 2)
        ],
        default='ALL'
    )
    my_collection: PointerProperty(name="Collection",type=bpy.types.Collection)  # type: ignore
    child_collection: BoolProperty(name="Child", default=False, description="Show all objects in collections that are children of the current selected collection")  # type: ignore
    show_collection_instances: BoolProperty(  # type: ignore
        name="Collection Instances",
        description="Show collection instances",
        default=False
    )
    round_numbers: BoolProperty(  # type: ignore
        name="Round Numbers",
        description="Round the numbers, slower, but more readable",
        default=True
    )
    show_only_enabled_collections: BoolProperty(  # type: ignore
        name="Show Only Enabled Collections",
        description="Show only enabled collections",
        default=True
    )
    show_obj_type: BoolProperty(  # type: ignore
        name="Show Object Type",
        description="Warning: Slow in big scenes, shows the icon of the object type",
        default=True
    )
    max_list_length: IntProperty(  # type: ignore
        name="Max List Length",
        description="Maximum number of objects to show in the list",
        default=150,
        min=1
    )
    update_rate: IntProperty(  # type: ignore
        name="Update Rate",
        description="Update rate",
        default=1,
        min=1
    )
    show_draw_time: BoolProperty(  # type: ignore
        name="Show Draw Time",
        description="Show the time it took to draw the list",
        default=True
    )
    search: StringProperty(  # type: ignore
        name="Search",
        description="Only list objects whose name contains this (not case sensitive)",
        default="", options={'TEXTEDIT_UPDATE'}
    )


class AutoLODProperties(bpy.types.PropertyGroup):
    suffix: StringProperty(
        name="Suffix", default="_LOD",
        description="Added to the names, followed by the LOD number. "
                    "The original becomes LOD 0")  # type: ignore
    show_options: BoolProperty(name="Options", default=False,
                               description="Show the LOD options")  # type: ignore
    show_normals: BoolProperty(name="Normals", default=False,
                               description="Show the normals settings")  # type: ignore
    show_cleanup: BoolProperty(name="Cleanup", default=False,
                               description="Show the cleanup settings")  # type: ignore
    replace_old_lods: BoolProperty(
        name="Replace Old LODs", default=True,
        description="Delete the LODs an earlier run made for the same object before making new ones")  # type: ignore
    lod_parent_object: BoolProperty(
        name="Parent", default=False,
        description="Parent each LOD to its original object")  # type: ignore
    apply_decimate_modifier: BoolProperty(default=False)  # type: ignore
    amount_of_lods: IntProperty(
        name="LODs", default=3, min=1, soft_max=8,
        description="How many LODs to make for each selected mesh")  # type: ignore
    lod_difference: FloatProperty(
        name="Reduction", default=45.0, min=0.0, max=99.0, subtype='PERCENTAGE', precision=0,
        description="How many faces each LOD removes from the one before it")  # type: ignore
    unlock_normals_on_all_lods: BoolProperty(
        name="Clear Custom Normals", default=False,
        description="Clear the custom normals of the LODs before reducing them")  # type: ignore
    edge_split: BoolProperty(
        name="Edge Split", default=False,
        description="Split edges sharper than the angle before reducing, so hard edges stay hard")  # type: ignore
    edge_split_angle: FloatProperty(
        name="Split Angle", default=60.0, min=0.0, max=180.0, precision=0,
        description="Edges sharper than this angle, in degrees, are split")  # type: ignore
    max_face_size: FloatProperty(
        name="Min Face Area", default=0.0005, min=0.0, precision=5, step=0.01,
        description="Faces smaller than this area are deleted from LOD 1")  # type: ignore
    remove_non_manifold_faces: BoolProperty(
        name="Delete Small Faces", default=False,
        description="Delete tiny faces from each LOD")  # type: ignore
    multipler: FloatProperty(
        name="Growth per LOD", default=2.0, min=1.0, soft_max=10.0,
        description="Each LOD multiplies Min Face Area by this, so lower LODs lose more small faces")  # type: ignore
    delete_loose_edges: BoolProperty(
        name="Delete Loose Edges", default=True,
        description="Delete edges without faces from each LOD")  # type: ignore
    keep_symmetry_X: BoolProperty(
        name="Symmetry X", default=False,
        description="Keep the LODs symmetrical on the X axis")  # type: ignore
    transfere_normals: BoolProperty(
        name="Copy Normals", default=True,
        description="Copy the custom normals from the original to each LOD. "
                    "Weighted Normals replaces them when it is on")  # type: ignore
    transfere_edge_normals: BoolProperty(
        name="Copy Sharp Edges", default=True,
        description="Copy the sharp edges from the original to each LOD")  # type: ignore
    add_weighted_normals: BoolProperty(
        name="Weighted Normals", default=True,
        description="Add a Weighted Normal modifier to each LOD")  # type: ignore


def _get_correct_uvs(self):
    return self.id_data.tool_settings.use_transform_correct_face_attributes


def _set_correct_uvs(self, value):
    # Turning Preserve UVs on also turns on Keep Connected, so UV islands don't tear apart
    tool_settings = self.id_data.tool_settings
    tool_settings.use_transform_correct_face_attributes = value
    if value:
        tool_settings.use_transform_correct_keep_connected = True


# ---------------------------------------------------------------------------
# Main property group
# ---------------------------------------------------------------------------

class KeyOpsSceneProperties(PropertyGroup):
    # Blender's "Correct Face Attributes" transform option, plus Keep Connected when turned on.
    # Not stored: get/set read and write the scene's tool settings directly.
    correct_uvs: BoolProperty(
        name="Preserve UVs",
        description="Keep UVs in place while moving geometry (Correct Face Attributes). "
                    "Turning it on also turns on Keep Connected",
        get=_get_correct_uvs, set=_set_correct_uvs)  # type: ignore

    # --- Nested groups ------------------------------------------------------
    polycount_props: PointerProperty(type=PolyCountProperties)  # type: ignore
    auto_lod_props: PointerProperty(type=AutoLODProperties)  # type: ignore

    # --- Toolkit panel UI (ui/toolkit_paneL_ui.py) ----------------------------
    some_toggle: BoolProperty(  # type: ignore
        name="Toggle Icon Change",
        description="Change enum icon dynamically",
        default=False
    )

    # --- X-Ray select (operators/xray_select.py) -----------------------------
    # One setting per select tool, so each tool remembers its own (like its Mode)
    xray_select_box: BoolProperty(  # type: ignore
        name="X-Ray Select",
        description="Always select through geometry with the Select Box tool",
        default=False,
    )
    xray_select_circle: BoolProperty(  # type: ignore
        name="X-Ray Select",
        description="Always select through geometry with the Select Circle tool",
        default=False,
    )
    xray_select_lasso: BoolProperty(  # type: ignore
        name="X-Ray Select",
        description="Always select through geometry with the Select Lasso tool",
        default=False,
    )

    # --- UV tools (operators/uv_tools.py) ------------------------------------
    smart_uv_sync_enable: BoolProperty(name="Enable", default=True, description="Right Click to Toggle Sync Mode and UV Selection, can be slow on very large meshes")  # type: ignore

    # --- Outliner options (operators/outliner_options.py) --------------------
    select_children: BoolProperty(  # type: ignore
        name="Select Children",
        description="Automatically select children of selected objects",
        default=False,
        update=_update_outliner_selection_options
    )
    collapse_unselected_collections: BoolProperty(  # type: ignore
        name="Collapse Unselected Collections",
        description="Automatically collapse collections that are not related to the selected objects",
        default=False,
        update=_update_outliner_selection_options
    )
    auto_focus_in_outliner: BoolProperty(  # type: ignore
        name="Auto Select in Outliner",
        description="Automatically focus on the selected objects in the outliner, can be slow with many objects",
        default=False,
        update=_update_outliner_selection_options
    )

    # --- Toolkit panel (operators/toolkit_panel.py) --------------------------
    vertex_color: FloatVectorProperty(name="Vertex Color", subtype='COLOR', size=4, min=0.0, max=1.0, update=_update_vertex_color, default=(1.0, 1.0, 1.0, 0.3))  # type: ignore

    # --- CAD Decimate (operators/cad_decimate.py) ----------------------------
    auto_clear_garbage_data: BoolProperty(name="Auto Clear Garbage Data", default=True, description="Auto Clear Mesh Data Blocks (Saves a lot of Memory, but is slower)")  # type: ignore
    preserv_uvs: BoolProperty(name="Preserve UVs",default=True, description="Preserve UVs")  # type: ignore
    cad_decimate_export_path: StringProperty(name="Path",subtype='FILE_PATH',description="Path for exporting files",default=os.path.join(tempfile.gettempdir(),"CAD_Decimate"))  # type: ignore
    decimation_ratio: FloatProperty(name="Decimation Ratio",default=0.2, min=0.0,max=1.0,subtype='FACTOR',description="Decimation Ratio")  # type: ignore
    delete_files_after_import: BoolProperty(name="Delete Files After Import", default=True, description="Delete Files After Import")  # type: ignore
    export_selected_only: BoolProperty(name="Export Selected Only",default=True,description="Export Selected Only")  # type: ignore
    deceimate_type: EnumProperty(name="deceimate_type",  # type: ignore
        items=[('DECIMATE', 'High Quality (Slow)', 'Decimate modifier. Best result and keeps UVs, but slow on huge meshes'),
            ('WELD_DECIMATE', 'Medium Quality - Weld + Decimate', 'Weld (Connected) with an automatic, detail-safe distance does the cheap part of the reduction, then Decimate makes the final step to the target. Best for extremely dense meshes. Does not preserv UVs'),
            ('WELD', 'Low Quality (Fast)', 'Weld modifier only, does not preserv UVs'),
            ('CONNECT', 'Lowest Quality (Fastest)', 'Weld (Connected) only, very fast! But does not preserv UVs')],
        default='DECIMATE',description="Decimate Quality")
    merge_distance: FloatProperty(name="Merge Distance",default=0.02,min=0.001,max=1.0,subtype='FACTOR',description="Merge Distance (higher value = more decimation)")  # type: ignore
    format: EnumProperty(name="format",  # type: ignore
        items=[('OBJ', 'OBJ(Reliable, but slower)', 'OBJ'),
            ('PLY', 'PLY (Faster, but more error prone)', 'PLY'),
            ('COLLADA', 'COLLADA (Fastest, but always triangulated)', 'COLLADA')],
        default='COLLADA',description="Format")
    fast_mode: BoolProperty(default=True, description="Disabling 'Fast Mode' is Slower, but it can handle way more polygons without crashing Blender")  # type: ignore
    procent_or_amount: EnumProperty(name="Procent or Amount",  # type: ignore
        items=[('PROCENT', 'By Procent', 'By Procent'),
            ('AMOUNT', 'By Tris Count', 'By Tris Amount')],
        default='PROCENT',description="Procent or Amount")
    tris_count: IntProperty(name="Target Tris Count",default=10000,min=1,description="Target Tris Count")  # type: ignore


class KeyOpsWindowProperties(PropertyGroup):
    """Key Ops' Window Manager properties: UI state for this session (``context.window_manager.keyops``).
    Empty here: each module adds its own fields when it registers. Inside an update callback ``self`` is
    this group, not the Window Manager."""


# Nested groups must be registered before the group that points to them.
classes = (
    PolyCountProperties,
    AutoLODProperties,
    KeyOpsSceneProperties,
    KeyOpsWindowProperties,
)


# ---------------------------------------------------------------------------
# Scene values saved by Key Ops 0.2
# ---------------------------------------------------------------------------
# 0.2 put each setting straight on the Scene (scene.decimation_ratio). 0.3 keeps the same names in
# scene.keyops. A .blend saved with 0.2 still holds the old values as raw ID properties, so copy each one
# into scene.keyops the first time the file is opened, then remove the old copy so it is done only once.

def _id_store(owner, create=False):
    """Where Blender keeps the saved values of Python-defined properties: bl_system_properties_get()
    from Blender 5.0, the ID properties of the owner itself before that."""
    system = getattr(owner, "bl_system_properties_get", None)
    if system is not None:
        return system(do_create=create)
    return owner


def migrate_scene_values(scene):
    """Copy 0.2 Scene values into scene.keyops, unless the new property is already set. Returns the count."""
    old = _id_store(scene)
    if old is None:
        return 0
    names = [n for n in KeyOpsSceneProperties.__annotations__ if n in old.keys()]
    if not names:
        return 0
    new = _id_store(scene.keyops, create=True)
    copied = 0
    for name in names:
        value = old[name]
        if name not in new.keys():
            # Raw copy: same storage as Blender's own (enums as their index), and no update callbacks
            new[name] = value.to_dict() if hasattr(value, "to_dict") else value
            copied += 1
        del old[name]
    return copied


def migrate_all_scenes():
    copied = 0
    for scene in bpy.data.scenes:
        try:
            copied += migrate_scene_values(scene)
        except (TypeError, KeyError, AttributeError) as e:
            print(f"Key Ops: could not carry over 0.2 settings of scene {scene.name!r}: {e}")
    return copied


@bpy.app.handlers.persistent
def _on_load_post(*_args):
    migrate_all_scenes()


def _migrate_open_file():
    migrate_all_scenes()  # the file open when the add-on is enabled (bpy.data is not ready in register)
    return None


def register_properties():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.keyops = PointerProperty(type=KeyOpsSceneProperties)
    bpy.types.WindowManager.keyops = PointerProperty(type=KeyOpsWindowProperties)
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)
    bpy.app.timers.register(_migrate_open_file, first_interval=0.0)


def unregister_properties():
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    if bpy.app.timers.is_registered(_migrate_open_file):
        bpy.app.timers.unregister(_migrate_open_file)
    if hasattr(bpy.types.WindowManager, "keyops"):
        del bpy.types.WindowManager.keyops
    if hasattr(bpy.types.Scene, "keyops"):
        del bpy.types.Scene.keyops
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
