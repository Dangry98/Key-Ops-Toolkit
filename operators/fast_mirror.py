import bpy
from ..properties import KeyOpsWindowProperties
import bmesh
import gpu
from gpu_extras.batch import batch_for_shader
from bpy_extras import view3d_utils
from mathutils import Vector, Matrix
from ..utils.modifier_order import place_shape_modifier, sort_shading_last
from ..utils.utilities import get_blender_key_icon

AXES = "XYZ"
AXIS_COLORS = {
    'X': (1.0, 0.21, 0.33),
    'Y': (0.54, 0.86, 0.0),
    'Z': (0.17, 0.56, 1.0),
}

DEFAULT_MODE = 'MODIFIER_NO_BISECT'

MODE_ITEMS = [
    ('MODIFIER_NO_BISECT', "Mirror", "Add or update a Mirror modifier with clipping, without bisect", 'MOD_MIRROR', 0),
    ('NEW_MODIFIER', "New Mirror", "Always add a new Mirror modifier with bisect and clipping", 'ADD', 1),
    ('BISECT_ONLY', "Bisect", "Cut the mesh in half on the axis plane (applied, no modifier)", 'SNAP_FACE_CENTER', 2),
    ('BISECT', "Bisect + Mirror", "Cut the mesh in half on the axis plane, then add a Mirror modifier with clipping", 'MESH_PLANE', 3),
    ('SYMMETRIZE', "Symmetrize", "Symmetrize the mesh geometry (applied, no modifier)", 'ARROW_LEFTRIGHT', 4),
    ('FLIP', "Flip", "Flip the mesh across the axis plane. Face winding, custom normals and shape keys are kept correct", 'UV_SYNC_SELECT', 5),
]

# kind: what is done, bisect/clip: Mirror modifier settings, modifier: add a Mirror modifier after bisecting
MODE_PRESETS = {
    'BISECT': {'kind': 'BISECT', 'modifier': True, 'clip': True},
    'BISECT_ONLY': {'kind': 'BISECT', 'modifier': False, 'clip': False},
    'MODIFIER_NO_BISECT': {'kind': 'MODIFIER', 'new': False, 'bisect': False, 'clip': True},
    'NEW_MODIFIER': {'kind': 'MODIFIER', 'new': True, 'bisect': True, 'clip': True},
    'SYMMETRIZE': {'kind': 'SYMMETRIZE'},
    'FLIP': {'kind': 'FLIP'},
}

RED = (0.9, 0.3, 0.3)
GREY = (0.5, 0.5, 0.5)

# Preview plane color per mode: red = destructive cut, green = adds, blue = modifier, orange = symmetrize, purple = flip
MODE_COLORS = {
    'BISECT': RED,
    'BISECT_ONLY': RED,
    'MODIFIER_NO_BISECT': (0.3, 0.6, 0.95),
    'NEW_MODIFIER': (0.35, 0.8, 0.4),
    'SYMMETRIZE': (0.95, 0.65, 0.25),
    'FLIP': (0.7, 0.45, 0.9),
}

# Hover preview: only actual bisect cuts warn in red. Modifier-based mirrors stay neutral grey,
# since they do not cut the mesh immediately.
CUTTING_MODES = {'BISECT', 'BISECT_ONLY'}

# Preview block behavior per mode.
# side: draw only the affected side of the mesh bounds
# full: draw the whole mesh bounds
BOX_PREVIEW_KIND = {
    'BISECT': 'side',
    'BISECT_ONLY': 'side',
    'MODIFIER_NO_BISECT': 'side',
    'NEW_MODIFIER': 'side',
    'SYMMETRIZE': 'side',
    'FLIP': 'side',
}

# Modes reachable with modifier keys on a block click, whatever mode is selected: ((ctrl, shift, alt), label, mode)
MODIFIER_MODES = [
    ((True, False, False), "Ctrl", 'BISECT'),
    ((False, True, False), "Shift", 'NEW_MODIFIER'),
    ((False, False, True), "Alt", 'SYMMETRIZE'),
    ((True, True, False), "Ctrl+Shift", 'FLIP'),
]

MODIFIER_EVENT_MAP = {
    'LEFT_CTRL': 'ctrl',
    'RIGHT_CTRL': 'ctrl',
    'LEFT_SHIFT': 'shift',
    'RIGHT_SHIFT': 'shift',
    'LEFT_ALT': 'alt',
    'RIGHT_ALT': 'alt',
}


def get_modifier_mode(ctrl, shift, alt, fallback_mode):
    for (modifier_ctrl, modifier_shift, modifier_alt), _label, mode in MODIFIER_MODES:
        if (ctrl, shift, alt) == (modifier_ctrl, modifier_shift, modifier_alt):
            return mode
    return fallback_mode


def get_preview_mode(wm, ctrl=False, shift=False, alt=False):
    return get_modifier_mode(ctrl, shift, alt, wm.keyops.keyops_fast_mirror_mode)


def get_preview_mode_from_wm_state(wm):
    return get_preview_mode(
        wm,
        getattr(wm.keyops, "keyops_fast_mirror_ctrl", False),
        getattr(wm.keyops, "keyops_fast_mirror_shift", False),
        getattr(wm.keyops, "keyops_fast_mirror_alt", False),
    )


def set_watcher_modifier_state(wm, ctrl=False, shift=False, alt=False):
    wm.keyops.keyops_fast_mirror_ctrl = bool(ctrl)
    wm.keyops.keyops_fast_mirror_shift = bool(shift)
    wm.keyops.keyops_fast_mirror_alt = bool(alt)


def update_watcher_modifier_state_from_event(wm, event):
    key = MODIFIER_EVENT_MAP.get(event.type)
    if key is not None and event.value in {'PRESS', 'RELEASE'}:
        setattr(wm.keyops, f"keyops_fast_mirror_{key}", event.value == 'PRESS')
        return

    # Keep state robust when Blender forwards non-modifier events with updated flags.
    wm.keyops.keyops_fast_mirror_ctrl = bool(event.ctrl)
    wm.keyops.keyops_fast_mirror_shift = bool(event.shift)
    wm.keyops.keyops_fast_mirror_alt = bool(event.alt)


def set_preview_mode(context, mode, redraw=True):
    if context is None:
        return

    wm = context.window_manager
    if wm.keyops.keyops_fast_mirror_preview_mode == mode:
        return

    wm.keyops.keyops_fast_mirror_preview_mode = mode
    if redraw:
        redraw_view3d_areas(context)


def apply_temporary_mode_override(context):
    """Temporarily switch the active mode while modifier keys are held, then restore it."""
    if context is None:
        return

    wm = context.window_manager
    has_modifier = (
        getattr(wm.keyops, "keyops_fast_mirror_ctrl", False)
        or getattr(wm.keyops, "keyops_fast_mirror_shift", False)
        or getattr(wm.keyops, "keyops_fast_mirror_alt", False)
    )

    override_active = getattr(wm.keyops, "keyops_fast_mirror_mode_override_active", False)
    base_mode = getattr(wm.keyops, "keyops_fast_mirror_mode_before_override", wm.keyops.keyops_fast_mirror_mode)

    if not has_modifier:
        if override_active:
            wm.keyops.keyops_fast_mirror_mode = base_mode
            wm.keyops.keyops_fast_mirror_mode_override_active = False
        return

    target_mode = get_modifier_mode(
        wm.keyops.keyops_fast_mirror_ctrl,
        wm.keyops.keyops_fast_mirror_shift,
        wm.keyops.keyops_fast_mirror_alt,
        base_mode if override_active else wm.keyops.keyops_fast_mirror_mode,
    )

    if not override_active:
        if target_mode != wm.keyops.keyops_fast_mirror_mode:
            wm.keyops.keyops_fast_mirror_mode_before_override = wm.keyops.keyops_fast_mirror_mode
            wm.keyops.keyops_fast_mirror_mode_override_active = True
            wm.keyops.keyops_fast_mirror_mode = target_mode
        return

    if target_mode == base_mode:
        wm.keyops.keyops_fast_mirror_mode = base_mode
        wm.keyops.keyops_fast_mirror_mode_override_active = False
        return

    if wm.keyops.keyops_fast_mirror_mode != target_mode:
        wm.keyops.keyops_fast_mirror_mode = target_mode


def build_fast_mirror_status_text(wm):
    shortcuts = [f"{label}: {get_mode_label(mode)}" for _keys, label, mode in MODIFIER_MODES]
    shortcuts += ["D: Options Menu"]
    return "Fast Mirror | " + " | ".join(shortcuts)


def update_fast_mirror_status_text(context):
    if context is None or context.workspace is None:
        return

    wm = context.window_manager
    if getattr(wm.keyops, "keyops_fast_mirror_gizmo", False):
        context.workspace.status_text_set(build_fast_mirror_status_text(wm))
    else:
        context.workspace.status_text_set(None)


def redraw_view3d_areas(context):
    if context is None or context.screen is None:
        return
    for area in context.screen.areas:
        if area.type == 'VIEW_3D':
            area.tag_redraw()


def find_view3d_override(context):
    """Return an override dict targeting a VIEW_3D WINDOW region, or None."""
    if context is None:
        return None

    wm = context.window_manager
    windows = []
    if context.window is not None:
        windows.append(context.window)
    windows.extend(window for window in wm.windows if window not in windows)

    for window in windows:
        screen = window.screen
        if screen is None:
            continue
        for area in screen.areas:
            if area.type != 'VIEW_3D':
                continue
            region = next((region for region in area.regions if region.type == 'WINDOW'), None)
            if region is None:
                continue
            return {
                "window": window,
                "screen": screen,
                "area": area,
                "region": region,
            }
    return None


def invoke_fast_mirror_preview_watcher(context):
    """Start the watcher from a guaranteed VIEW_3D context."""
    if context is None:
        return False

    wm = context.window_manager
    # A stale flag can survive if Blender interrupts modal flow; allow restart.
    wm.keyops.keyops_fast_mirror_modal_running = False

    override = find_view3d_override(context)
    if override is None:
        return False

    try:
        with context.temp_override(**override):
            result = bpy.ops.keyops.fast_mirror_preview_watcher('INVOKE_DEFAULT')
    except RuntimeError:
        return False

    return 'RUNNING_MODAL' in result or 'FINISHED' in result


def on_fast_mirror_mode_changed(_self, context):
    if context is not None:
        wm = context.window_manager
        set_preview_mode(context, wm.keyops.keyops_fast_mirror_mode, redraw=False)
    update_fast_mirror_status_text(context)
    redraw_view3d_areas(context)


# (gizmo, axis_index, keep_negative) of the current gizmo group, read by the draw handlers
active_arrows = []
last_hovered_arrow = None
last_modal_hovered_arrow = None

# Handler handles live in driver_namespace so they survive module reloads and stale handlers can be removed
HANDLERS_KEY = "keyops_fast_mirror_handlers"

registered_fast_mirror_classes = []


def get_mode_label(mode):
    for identifier, name, *_ in MODE_ITEMS:
        if identifier == mode:
            return name
    return mode


def get_target_objects(context):
    if context.mode == 'EDIT_MESH':
        return [obj for obj in context.objects_in_mode_unique_data if obj.type == 'MESH']

    objs = [obj for obj in context.selected_objects if obj.type == 'MESH']
    active = context.active_object
    if active is not None and active.type == 'MESH' and active not in objs:
        objs.append(active)
    return objs


def get_preview_mesh_object(context):
    """Return a mesh object to anchor gizmo/preview drawing."""
    active = context.active_object
    if active is not None and active.type == 'MESH':
        return active

    targets = get_target_objects(context)
    return targets[0] if targets else None


def get_mirror_origin_object(context, targets=None):
    """Return the object used as mirror origin in object mode, if any."""
    if context.mode != 'OBJECT':
        return None

    active = context.active_object
    if active is None:
        return None

    if targets is None:
        targets = get_target_objects(context)

    # Non-mesh active object (Empty, Curve, etc.) can be the origin for mesh targets.
    if active.type != 'MESH' and targets:
        return active

    # Multiple selected meshes: active mesh acts as origin for the other selected meshes.
    if active.type == 'MESH' and len(targets) > 1 and active in targets:
        return active

    return None


def move_before_weighted_normal(obj, mod):
    """Above the shading modifiers (Triangulate, Weighted Normal, Smooth by Angle) and pinned ones."""
    place_shape_modifier(obj, mod)
    sort_shading_last(obj)


def get_or_create_mirror_modifier(obj, new_modifier, mirror_object):
    if not new_modifier:
        # Reuse the most recent Mirror modifier that uses the same mirror object.
        for mod in list(obj.modifiers)[::-1]:
            if mod.type == 'MIRROR' and mod.mirror_object == mirror_object:
                return mod

    mod = obj.modifiers.new("Mirror", 'MIRROR')
    for i in range(3):
        mod.use_axis[i] = False
    mod.use_clip = True
    mod.mirror_object = mirror_object
    mod.show_on_cage = False
    move_before_weighted_normal(obj, mod)
    return mod


def set_modifier_axis(mod, axis_index, keep_negative, use_bisect, toggle=True):
    """Enable the axis on the modifier. Clicking the same state again turns the axis off."""
    already_set = (
        mod.use_axis[axis_index]
        and mod.use_bisect_axis[axis_index] == use_bisect
        and mod.use_bisect_flip_axis[axis_index] == (keep_negative and use_bisect)
    )
    if toggle and already_set:
        mod.use_axis[axis_index] = False
        mod.use_bisect_axis[axis_index] = False
        mod.use_bisect_flip_axis[axis_index] = False
        return

    mod.use_axis[axis_index] = True
    mod.use_bisect_axis[axis_index] = use_bisect
    mod.use_bisect_flip_axis[axis_index] = keep_negative and use_bisect


def edit_mesh_geometry(obj, is_edit_mode, operation):
    """Run operation(bm) on the mesh of obj and write the result back."""
    me = obj.data
    if is_edit_mode:
        bm = bmesh.from_edit_mesh(me)
    else:
        bm = bmesh.new()
        bm.from_mesh(me)

    operation(bm)

    if is_edit_mode:
        bmesh.update_edit_mesh(me, destructive=True)
    else:
        bm.to_mesh(me)
        bm.free()
        me.update()


def world_plane_to_object_space(obj, plane_co_world, plane_no_world):
    matrix_inv = obj.matrix_world.inverted_safe()
    plane_co_local = matrix_inv @ plane_co_world
    plane_no_local = (matrix_inv.transposed().to_3x3() @ plane_no_world).normalized()
    return plane_co_local, plane_no_local


# Bisect thresholds, tried in order until the cut leaves at least one face (see bisect_mesh)
BISECT_DISTANCES = (1e-5, 1e-6, 1e-7, 1e-8, 0.0)
# The threshold is at most this fraction of the mesh's largest dimension
BISECT_SIZE_FACTOR = 1e-3


def bisect_mesh(obj, axis_index, keep_negative, is_edit_mode, plane_co=None, plane_no=None):
    if plane_co is None:
        plane_co = Vector((0.0, 0.0, 0.0))
    if plane_no is None:
        plane_no = Vector((0.0, 0.0, 0.0))
        plane_no[axis_index] = 1.0

    def cut(bm, dist):
        geom = list(bm.verts) + list(bm.edges) + list(bm.faces)
        bmesh.ops.bisect_plane(
            bm,
            geom=geom,
            dist=dist,
            plane_co=plane_co,
            plane_no=plane_no,
            clear_inner=not keep_negative,
            clear_outer=keep_negative,
        )

    def operation(bm):
        # The threshold never exceeds a small fraction of the mesh size: on a tiny mesh a fixed threshold
        # treats every vertex as lying on the plane, so nothing gets cut.
        size = 0.0
        if bm.verts:
            for i in range(3):
                values = [v.co[i] for v in bm.verts]
                size = max(size, max(values) - min(values))
        limit = size * BISECT_SIZE_FACTOR
        distances = [d for d in BISECT_DISTANCES if d <= limit] or [0.0]
        if limit < BISECT_DISTANCES[0] and limit not in distances:
            distances.insert(0, limit)

        dist = distances[0]
        if bm.faces:
            # A very small mesh (or one far smaller than its object scale) can lose every face at the
            # default threshold. Try each threshold on a copy first and keep the first one that leaves faces.
            # If none does, the mesh really lies on the removed side and the first threshold is used.
            for candidate in distances:
                trial = bm.copy()
                try:
                    cut(trial, candidate)
                    has_faces = len(trial.faces) > 0
                finally:
                    trial.free()
                if has_faces:
                    dist = candidate
                    break
        cut(bm, dist)

    edit_mesh_geometry(obj, is_edit_mode, operation)


def symmetrize_mesh(obj, axis_index, keep_negative, is_edit_mode):
    direction = ("-" if keep_negative else "") + AXES[axis_index]

    def operation(bm):
        geom = list(bm.verts) + list(bm.edges) + list(bm.faces)
        bmesh.ops.symmetrize(bm, input=geom, direction=direction, dist=0.00001)

    edit_mesh_geometry(obj, is_edit_mode, operation)


def flip_objects(objs, axis_index, is_edit_mode):
    """Flip the geometry across the local axis plane.

    The mesh is transformed with a reflection and the face winding is reversed afterwards, so
    face normals, custom normals, UVs and shape keys all stay consistent.
    """
    scale = Vector((1.0, 1.0, 1.0, 1.0))
    scale[axis_index] = -1.0
    matrix = Matrix.Diagonal(scale)

    if is_edit_mode:
        bpy.ops.object.mode_set(mode='OBJECT')
    try:
        processed = set()
        for obj in objs:
            me = obj.data
            pointer = me.as_pointer()
            if pointer in processed:
                continue
            processed.add(pointer)

            me.transform(matrix, shape_keys=True)
            me.flip_normals()
            me.update()
    finally:
        if is_edit_mode:
            bpy.ops.object.mode_set(mode='EDIT')


# ---------------------------------------------------------------------------
# Hover preview
# ---------------------------------------------------------------------------

LINE_WIDTH = 1.5


def _draw_batches(shader, line_shader, color, fill_batch, line_batch, fill_alpha, line_alpha):
    shader.bind()
    shader.uniform_float("color", (color[0], color[1], color[2], fill_alpha))
    fill_batch.draw(shader)
    if line_batch is not None:
        # Polyline shader gives smooth (anti-aliased) edges
        region = bpy.context.region
        line_shader.bind()
        line_shader.uniform_float("viewportSize", (region.width, region.height))
        line_shader.uniform_float("lineWidth", LINE_WIDTH)
        line_shader.uniform_float("color", (color[0], color[1], color[2], line_alpha))
        line_batch.draw(line_shader)


def draw_box(shader, line_shader, lo, hi, color, fill_alpha=0.03, line_alpha=0.12):
    verts = [
        Vector((hi[0] if i & 1 else lo[0], hi[1] if i & 2 else lo[1], hi[2] if i & 4 else lo[2]))
        for i in range(8)
    ]
    tris = []
    for axis in range(3):
        for side in (0, 1):
            i0, i1, i2, i3 = [i for i in range(8) if ((i >> axis) & 1) == side]
            tris += [(i0, i1, i3), (i0, i3, i2)]
    edges = [(a, b) for a in range(8) for b in range(a + 1, 8) if bin(a ^ b).count("1") == 1]
    fill = batch_for_shader(shader, 'TRIS', {"pos": verts}, indices=tris)
    lines = batch_for_shader(line_shader, 'LINES', {"pos": verts}, indices=edges)
    _draw_batches(shader, line_shader, color, fill, lines, fill_alpha, line_alpha)


def get_hovered_gizmo():
    """Return (gizmo, axis_index, keep_negative) of the highlighted gizmo, or None."""
    for gizmo, axis_index, keep_negative in active_arrows:
        try:
            if gizmo.is_highlight:
                return gizmo, axis_index, keep_negative
        except ReferenceError:
            active_arrows.clear()
            return None
    return None


def get_hovered_arrow():
    """Return (axis_index, keep_negative) of the highlighted gizmo, or None."""
    hovered = get_hovered_gizmo()
    return None if hovered is None else hovered[1:]


def is_preview_modifier_active(wm):
    return (
        getattr(wm.keyops, "keyops_fast_mirror_ctrl", False)
        or getattr(wm.keyops, "keyops_fast_mirror_shift", False)
        or getattr(wm.keyops, "keyops_fast_mirror_alt", False)
    )


def update_watcher_mouse_state(wm, event):
    mouse_x = getattr(event, "mouse_region_x", -1)
    mouse_y = getattr(event, "mouse_region_y", -1)
    wm.keyops.keyops_fast_mirror_mouse_x = int(mouse_x)
    wm.keyops.keyops_fast_mirror_mouse_y = int(mouse_y)


def get_hovered_arrow_from_mouse(context, wm, max_distance_px=64.0):
    region = context.region
    rv3d = context.region_data
    if region is None or rv3d is None:
        return None

    mouse = Vector((
        float(getattr(wm.keyops, "keyops_fast_mirror_mouse_x", -1)),
        float(getattr(wm.keyops, "keyops_fast_mirror_mouse_y", -1)),
    ))
    if mouse.x < 0.0 or mouse.y < 0.0:
        return None

    best = None
    best_distance = max_distance_px
    for gizmo, axis_index, keep_negative in active_arrows:
        try:
            world_pos = gizmo.matrix_basis.translation
        except ReferenceError:
            continue

        screen_pos = view3d_utils.location_3d_to_region_2d(region, rv3d, world_pos)
        if screen_pos is None:
            continue

        distance = (screen_pos - mouse).length
        if distance <= best_distance:
            best_distance = distance
            best = (axis_index, keep_negative)
    return best


def get_hovered_arrow_from_mouse_coords(region, rv3d, mouse_x, mouse_y, max_distance_px=64.0):
    if region is None or rv3d is None:
        return None
    if mouse_x < 0 or mouse_y < 0:
        return None

    mouse = Vector((float(mouse_x), float(mouse_y)))
    best = None
    best_distance = max_distance_px
    for gizmo, axis_index, keep_negative in active_arrows:
        try:
            world_pos = gizmo.matrix_basis.translation
        except ReferenceError:
            continue

        screen_pos = view3d_utils.location_3d_to_region_2d(region, rv3d, world_pos)
        if screen_pos is None:
            continue

        distance = (screen_pos - mouse).length
        if distance <= best_distance:
            best_distance = distance
            best = (axis_index, keep_negative)
    return best


def draw_plane(shader, line_shader, axis_index, lo, hi, color, fill_alpha=0.2, line_alpha=0.8):
    b, c = [i for i in range(3) if i != axis_index]
    margin = [(hi[i] - lo[i]) * 0.1 for i in range(3)]
    corners = (
        (lo[b] - margin[b], lo[c] - margin[c]),
        (hi[b] + margin[b], lo[c] - margin[c]),
        (hi[b] + margin[b], hi[c] + margin[c]),
        (lo[b] - margin[b], hi[c] + margin[c]),
    )
    verts = []
    for vb, vc in corners:
        v = Vector((0.0, 0.0, 0.0))
        v[b], v[c] = vb, vc
        verts.append(v)
    fill = batch_for_shader(shader, 'TRIS', {"pos": verts}, indices=[(0, 1, 2), (0, 2, 3)])
    lines = batch_for_shader(line_shader, 'LINES', {"pos": verts}, indices=[(0, 1), (1, 2), (2, 3), (3, 0)])
    _draw_batches(shader, line_shader, color, fill, lines, fill_alpha, line_alpha)


def _box_with_axis_range(bb_min, bb_max, axis_index, a, b):
    lo, hi = bb_min.copy(), bb_max.copy()
    lo[axis_index], hi[axis_index] = min(a, b), max(a, b)
    return lo, hi


def draw_fast_mirror_visuals():
    global last_hovered_arrow, last_modal_hovered_arrow

    context = bpy.context
    wm = context.window_manager
    if not wm.keyops.keyops_fast_mirror_gizmo:
        last_hovered_arrow = None
        return

    hovered = get_hovered_arrow()
    if hovered is not None:
        last_hovered_arrow = hovered
    elif is_preview_modifier_active(wm):
        hovered = last_modal_hovered_arrow or last_hovered_arrow
        if hovered is None:
            hovered = get_hovered_arrow_from_mouse(context, wm)
            if hovered is not None:
                last_hovered_arrow = hovered

    preview_obj = get_preview_mesh_object(context)
    if hovered is None or preview_obj is None:
        return

    origin_obj = get_mirror_origin_object(context)
    draw_obj = origin_obj if origin_obj is not None else preview_obj

    preview_mode = getattr(wm.keyops, "keyops_fast_mirror_preview_mode", wm.keyops.keyops_fast_mirror_mode)
    axis_index, keep_negative = hovered
    corners = [Vector(corner) for corner in preview_obj.bound_box]
    source_bb_min = Vector((min(c[i] for c in corners) for i in range(3)))
    source_bb_max = Vector((max(c[i] for c in corners) for i in range(3)))

    # Keep preview size from the mesh target, but center it on the mirror origin object.
    if origin_obj is not None and origin_obj != preview_obj:
        half = (source_bb_max - source_bb_min) * 0.5
        bb_min = -half
        bb_max = half
    else:
        bb_min = source_bb_min
        bb_max = source_bb_max

    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    line_shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    rv3d = context.region_data

    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    gpu.state.face_culling_set('NONE')
    gpu.matrix.push()
    gpu.matrix.multiply_matrix(draw_obj.matrix_world)

    # Keep block/cube preview neutral: red only when the active preview mode performs a cut.
    preview_box_color = RED if preview_mode in CUTTING_MODES else GREY
    box_kind = BOX_PREVIEW_KIND.get(preview_mode, 'side')
    if preview_mode in CUTTING_MODES:
        box_fill_alpha, box_line_alpha = 0.05, 0.2
    else:
        box_fill_alpha, box_line_alpha = 0.035, 0.12

    if box_kind == 'full':
        draw_box(shader, line_shader, bb_min, bb_max, preview_box_color, fill_alpha=box_fill_alpha, line_alpha=box_line_alpha)
    else:
        if keep_negative and bb_max[axis_index] > 0.0:
            lo, hi = _box_with_axis_range(bb_min, bb_max, axis_index, 0.0, bb_max[axis_index])
            draw_box(shader, line_shader, lo, hi, preview_box_color, fill_alpha=box_fill_alpha, line_alpha=box_line_alpha)
        elif not keep_negative and bb_min[axis_index] < 0.0:
            lo, hi = _box_with_axis_range(bb_min, bb_max, axis_index, bb_min[axis_index], 0.0)
            draw_box(shader, line_shader, lo, hi, preview_box_color, fill_alpha=box_fill_alpha, line_alpha=box_line_alpha)

    color = MODE_COLORS.get(preview_mode, AXIS_COLORS[AXES[axis_index]])
    if rv3d is not None:
        center = Vector((sum(corner[i] for corner in preview_obj.bound_box) / 8.0 for i in range(3)))
        if origin_obj is not None and origin_obj != preview_obj:
            center = Vector((0.0, 0.0, 0.0))
        normal = Vector((0.0, 0.0, 0.0))
        normal[axis_index] = 1.0 if keep_negative else -1.0
        normal = draw_obj.matrix_world.to_3x3() @ normal

        view_matrix = rv3d.view_matrix.inverted()
        camera_loc = view_matrix.translation
        view_dir = (center - camera_loc)
        if view_dir.length_squared > 0.0:
            view_dir.normalize()
        else:
            view_dir = Vector((0.0, 0.0, 1.0))

        facing = normal.dot(view_dir)
        color = tuple(channel * (0.55 + 0.45 * max(0.0, min(1.0, (facing * 0.5 + 0.5)))) for channel in color)
        if facing <= 0.0:
            fill_alpha, line_alpha = 0.08, 0.22
        else:
            fill_alpha, line_alpha = 0.18, 0.7
    else:
        fill_alpha, line_alpha = 0.18, 0.7

    draw_plane(shader, line_shader, axis_index, bb_min, bb_max, color, fill_alpha=fill_alpha, line_alpha=line_alpha)

    gpu.matrix.pop()
    gpu.state.blend_set('NONE')


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

class FastMirrorApply(bpy.types.Operator):
    bl_idname = "keyops.fast_mirror_apply"
    bl_label = "Fast Mirror"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def description(cls, context, properties):
        side = "-" if properties.keep_negative else "+"
        axis = properties.axis
        lines = [f"Mirror on {axis}, keeping the {side}{axis} side"]
        lines.append(f"Click: {get_mode_label(context.window_manager.keyops.keyops_fast_mirror_mode)}")
        lines += [f"{label}: {get_mode_label(mode)}" for _keys, label, mode in MODIFIER_MODES]
        return "\n".join(lines)

    axis: bpy.props.EnumProperty(name="Axis", items=[('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")], default='X') # type: ignore
    keep_negative: bpy.props.BoolProperty(name="Keep Negative Side", description="Keep the negative side and mirror it onto the positive side", default=False) # type: ignore
    mode: bpy.props.EnumProperty(name="Mode", items=MODE_ITEMS, default=DEFAULT_MODE) # type: ignore

    @classmethod
    def poll(cls, context):
        return context.mode in {'OBJECT', 'EDIT_MESH'} and bool(get_target_objects(context))

    def invoke(self, context, event):
        wm = context.window_manager
        self.mode = getattr(wm.keyops, "keyops_fast_mirror_mode_before_override", wm.keyops.keyops_fast_mirror_mode) if getattr(wm.keyops, "keyops_fast_mirror_mode_override_active", False) else wm.keyops.keyops_fast_mirror_mode

        # Modifier keys override the mode, whatever mode is currently selected.
        self.mode = get_modifier_mode(event.ctrl, event.shift, event.alt, self.mode)
        wm.keyops.keyops_fast_mirror_preview_mode = self.mode

        result = self.execute(context)

        # Hide the gizmo after use, Alt X brings it back
        wm.keyops.keyops_fast_mirror_gizmo = False
        update_fast_mirror_status_text(context)
        redraw_view3d_areas(context)
        return result

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "axis")
        layout.prop(self, "keep_negative")
        layout.prop(self, "mode")

    def execute(self, context):
        objs = get_target_objects(context)
        if not objs:
            self.report({'WARNING'}, "No mesh object to mirror")
            return {'CANCELLED'}

        is_edit_mode = context.mode == 'EDIT_MESH'
        axis_index = AXES.index(self.axis)
        preset = MODE_PRESETS[self.mode]
        mirror_object = get_mirror_origin_object(context, objs)

        if preset['kind'] == 'MODIFIER':
            new_modifier = preset['new']
            targets = objs

            # If the mirror origin is also a mesh target, skip self-mirroring.
            if mirror_object is not None and mirror_object in objs:
                targets = [obj for obj in objs if obj != mirror_object]

            for obj in targets:
                mod = get_or_create_mirror_modifier(obj, new_modifier, mirror_object)
                set_modifier_axis(mod, axis_index, self.keep_negative, preset['bisect'], toggle=not new_modifier)
            return {'FINISHED'}

        if preset['kind'] == 'FLIP':
            flip_objects(objs, axis_index, is_edit_mode)
            return {'FINISHED'}

        targets = objs
        plane_co_world = None
        plane_no_world = None
        use_shared_pivot = (
            preset['kind'] == 'BISECT'
            and context.mode == 'OBJECT'
            and mirror_object is not None
            and len(objs) > 1
        )

        if use_shared_pivot:
            targets = [obj for obj in objs if obj != mirror_object]
            plane_co_world = mirror_object.matrix_world.translation.copy()
            plane_no_world = Vector((0.0, 0.0, 0.0))
            plane_no_world[axis_index] = 1.0
            plane_no_world = (mirror_object.matrix_world.to_3x3() @ plane_no_world).normalized()

        processed = set()
        for obj in targets:
            pointer = obj.data.as_pointer()
            if pointer in processed:
                continue
            processed.add(pointer)

            if preset['kind'] == 'BISECT':
                if use_shared_pivot:
                    plane_co_local, plane_no_local = world_plane_to_object_space(obj, plane_co_world, plane_no_world)
                    bisect_mesh(obj, axis_index, self.keep_negative, is_edit_mode, plane_co=plane_co_local, plane_no=plane_no_local)
                else:
                    bisect_mesh(obj, axis_index, self.keep_negative, is_edit_mode)
                if preset['modifier']:
                    mod = get_or_create_mirror_modifier(obj, False, mirror_object if use_shared_pivot else None)
                    set_modifier_axis(mod, axis_index, False, False, toggle=False)
            elif preset['kind'] == 'SYMMETRIZE':
                symmetrize_mesh(obj, axis_index, self.keep_negative, is_edit_mode)

        return {'FINISHED'}


class FastMirror(bpy.types.Operator):
    bl_idname = "keyops.fast_mirror"
    bl_label = "Fast Mirror"
    bl_description = "Fast interactive Mirror Tool."
    bl_options = {'REGISTER'}

    def execute(self, context):
        wm = context.window_manager
        enabling = not wm.keyops.keyops_fast_mirror_gizmo
        wm.keyops.keyops_fast_mirror_gizmo = enabling

        if enabling:
            wm.keyops.keyops_fast_mirror_mode_before_override = wm.keyops.keyops_fast_mirror_mode
            wm.keyops.keyops_fast_mirror_mode_override_active = False
            set_watcher_modifier_state(wm, ctrl=False, shift=False, alt=False)

        set_preview_mode(context, wm.keyops.keyops_fast_mirror_mode, redraw=False)
        update_fast_mirror_status_text(context)

        if enabling:
            if not invoke_fast_mirror_preview_watcher(context):
                self.report({'WARNING'}, "Fast Mirror preview watcher could not start (no 3D view context)")
        else:
            wm.keyops.keyops_fast_mirror_modal_running = False
            wm.keyops.keyops_fast_mirror_mode = wm.keyops.keyops_fast_mirror_mode_before_override
            wm.keyops.keyops_fast_mirror_mode_override_active = False

        redraw_view3d_areas(context)
        return {'FINISHED'}


class FastMirrorPreviewWatcher(bpy.types.Operator):
    bl_idname = "keyops.fast_mirror_preview_watcher"
    bl_label = "Fast Mirror Event Watcher"
    bl_description = "Handle Fast Mirror temporary preview mode from modifier keys"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

    def _stop(self, context):
        global last_hovered_arrow, last_modal_hovered_arrow

        wm = context.window_manager
        wm.keyops.keyops_fast_mirror_modal_running = False
        set_watcher_modifier_state(wm, ctrl=False, shift=False, alt=False)
        apply_temporary_mode_override(context)
        wm.keyops.keyops_fast_mirror_mouse_x = -1
        wm.keyops.keyops_fast_mirror_mouse_y = -1
        last_hovered_arrow = None
        last_modal_hovered_arrow = None
        set_preview_mode(context, wm.keyops.keyops_fast_mirror_mode, redraw=True)

    def modal(self, context, event):
        wm = context.window_manager
        if not wm.keyops.keyops_fast_mirror_gizmo or context.mode not in {'OBJECT', 'EDIT_MESH'}:
            self._stop(context)
            return {'CANCELLED'}

        if event.type == 'WINDOW_DEACTIVATE':
            set_watcher_modifier_state(wm, ctrl=False, shift=False, alt=False)
            apply_temporary_mode_override(context)
            set_preview_mode(context, wm.keyops.keyops_fast_mirror_mode, redraw=True)
            return {'PASS_THROUGH'}

        update_watcher_mouse_state(wm, event)
        update_watcher_modifier_state_from_event(wm, event)
        apply_temporary_mode_override(context)

        modal_hovered = get_hovered_arrow_from_mouse_coords(
            context.region,
            context.region_data,
            wm.keyops.keyops_fast_mirror_mouse_x,
            wm.keyops.keyops_fast_mirror_mouse_y,
        )
        if modal_hovered is not None:
            global last_modal_hovered_arrow
            last_modal_hovered_arrow = modal_hovered

        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            wm.keyops.keyops_fast_mirror_gizmo = False
            set_preview_mode(context, wm.keyops.keyops_fast_mirror_mode, redraw=False)
            update_fast_mirror_status_text(context)
            redraw_view3d_areas(context)
            self._stop(context)
            return {'FINISHED'}

        if event.type == 'D' and event.value == 'PRESS':
            bpy.ops.keyops.fast_mirror_options('INVOKE_DEFAULT')
            return {'RUNNING_MODAL'}

        set_preview_mode(context, get_preview_mode_from_wm_state(wm), redraw=True)
        return {'PASS_THROUGH'}

    def invoke(self, context, event):
        wm = context.window_manager
        if wm.keyops.keyops_fast_mirror_modal_running:
            return {'CANCELLED'}

        wm.keyops.keyops_fast_mirror_modal_running = True
        update_watcher_mouse_state(wm, event)
        set_watcher_modifier_state(wm, ctrl=event.ctrl, shift=event.shift, alt=event.alt)
        set_preview_mode(context, get_preview_mode_from_wm_state(wm), redraw=True)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}


class FastMirrorCancel(bpy.types.Operator):
    bl_idname = "keyops.fast_mirror_cancel"
    bl_label = "Cancel Fast Mirror"
    bl_description = "Close the Fast Mirror gizmo"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return context.window_manager.keyops.keyops_fast_mirror_gizmo

    def execute(self, context):
        wm = context.window_manager
        wm.keyops.keyops_fast_mirror_gizmo = False
        set_preview_mode(context, wm.keyops.keyops_fast_mirror_mode, redraw=False)
        update_fast_mirror_status_text(context)
        redraw_view3d_areas(context)
        return {'FINISHED'}


class FastMirrorOptions(bpy.types.Operator):
    bl_idname = "keyops.fast_mirror_options"
    bl_label = "Fast Mirror Options"
    bl_description = "Show all Fast Mirror options (only while the Mirror gizmo is active)"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return context.window_manager.keyops.keyops_fast_mirror_gizmo

    def invoke(self, context, event):
        bpy.ops.wm.call_panel('INVOKE_DEFAULT', name=FastMirrorOptionsPanel.bl_idname, keep_open=True)
        return {'FINISHED'}


def draw_fast_mirror_options(layout, wm, compact=False):
    """Draw every option at once, independent of the selected mode."""
    if compact:
        row = layout.row(align=True)
        row.prop(wm.keyops, "keyops_fast_mirror_mode", text="")
        return

    col = layout.column(align=True)
    col.label(text="Mode")
    col.prop(wm.keyops, "keyops_fast_mirror_mode", expand=True)
    col = layout.column(align=True)
    col.label(text="Shortcuts:")
    col = layout.column(align=True)
    for _keys, label, mode in MODIFIER_MODES:
        row = col.row(align=True)
        row.scale_x = 1.25
        row.active = False
        for key_name in label.split('+'):
            icon_name = get_blender_key_icon(key_name.strip())
            if icon_name:
                row.label(icon=icon_name)
            else:
                row.label(text=key_name.strip())
        row.label(text=f"  {get_mode_label(mode)}")


def draw_fast_mirror_tool_header(layout, wm):
    """Mirror options for the active tool settings header (top left of the viewport)."""
    row = layout.row(align=True)
    row.label(text="Mirror", icon='MOD_MIRROR')
    row.prop(wm.keyops, "keyops_fast_mirror_mode", expand=True)


_original_tool_settings_draw = None


def _tool_settings_draw_with_mirror(self, context):
    wm = context.window_manager
    if getattr(wm.keyops, "keyops_fast_mirror_gizmo", False):
        draw_fast_mirror_tool_header(self.layout, wm)
        return
    _original_tool_settings_draw(self, context)


def patch_toolbar():
    """Replace the active tool settings in the tool header with the mirror options while the gizmo is active."""
    global _original_tool_settings_draw
    header = bpy.types.VIEW3D_HT_tool_header
    if _original_tool_settings_draw is None:
        _original_tool_settings_draw = header.draw_tool_settings
    header.draw_tool_settings = _tool_settings_draw_with_mirror


def unpatch_toolbar():
    global _original_tool_settings_draw
    if _original_tool_settings_draw is not None:
        bpy.types.VIEW3D_HT_tool_header.draw_tool_settings = _original_tool_settings_draw
        _original_tool_settings_draw = None


class FastMirrorOptionsPanel(bpy.types.Panel):
    bl_idname = "KEYOPS_PT_fast_mirror_options"
    bl_label = "Fast Mirror"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'HEADER'

    def draw(self, context):
        layout = self.layout
        layout.ui_units_x = 9
        draw_fast_mirror_options(layout, context.window_manager)


def _block_shapes_data(length=0.1, half=0.05):
    """Triangles and outline lines of the block gizmo, pointing along +Z (stem is built per draw)."""
    corners = [
        (half if i & 1 else -half, half if i & 2 else -half, length + (half if i & 4 else -half))
        for i in range(8)
    ]
    tris = []
    for axis in range(3):
        for side in (0, 1):
            i0, i1, i2, i3 = [i for i in range(8) if ((i >> axis) & 1) == side]
            tris += [corners[i0], corners[i1], corners[i3], corners[i0], corners[i3], corners[i2]]

    edges = [(a, b) for a in range(8) for b in range(a + 1, 8) if bin(a ^ b).count("1") == 1]
    lines = [corners[i] for edge in edges for i in edge]
    return tris, lines


BLOCK_LENGTH = 0.075
BLOCK_HALF = 0.0458
STEM_DARKEN = 0.65
STEM_ALPHA = 0.8


# Set by the gizmo group each frame; the first block gizmo drawn clears it after drawing all stems.
stems_pending = False


def _bind_polyline_shader(context):
    """Anti-aliased line shader, bound and ready for a color uniform."""
    region = context.region
    shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    shader.bind()
    shader.uniform_float("viewportSize", (region.width, region.height))
    shader.uniform_float("lineWidth", LINE_WIDTH * context.preferences.system.ui_scale)
    return shader


class FastMirrorBlockGizmo(bpy.types.Gizmo):
    """Block with a stem running back to the object origin. Outline drawn as smooth lines so edges are anti-aliased."""
    bl_idname = "KEYOPS_GT_fast_mirror_block"

    def setup(self):
        tris, lines = _block_shapes_data(BLOCK_LENGTH, BLOCK_HALF)
        self.fill_shape = self.new_custom_shape('TRIS', tris)
        # Outline + stem are drawn with the polyline shader (anti-aliased), not as a custom shape.
        self.outline_local = [Vector(v) for v in lines]
        # World-space point the stem connects to, set by the gizmo group in draw_prepare.
        self.stem_target = None

    def _color(self):
        if self.is_highlight:
            return self.color_highlight, self.alpha_highlight
        return self.color, self.alpha

    def draw(self, context):
        global stems_pending
        shader = _bind_polyline_shader(context)

        # The first block drawn each frame draws every stem, so all blocks always cover all stems.
        if stems_pending:
            stems_pending = False
            for gizmo, _axis_index, _keep_negative in active_arrows:
                if gizmo.stem_target is None:
                    continue
                # Stem goes from the object origin to the base of the block, darker and fainter than the block.
                rgb, alpha = gizmo._color()
                stem = [gizmo.stem_target.copy(), gizmo.matrix_world @ Vector((0.0, 0.0, BLOCK_LENGTH - BLOCK_HALF))]
                shader.uniform_float("color", (rgb[0] * STEM_DARKEN, rgb[1] * STEM_DARKEN, rgb[2] * STEM_DARKEN, alpha * STEM_ALPHA))
                batch_for_shader(shader, 'LINES', {"pos": stem}).draw(shader)

        self.draw_custom_shape(self.fill_shape)

        shader = _bind_polyline_shader(context)
        rgb, alpha = self._color()
        matrix = self.matrix_world
        shader.uniform_float("color", (*rgb, alpha))
        batch_for_shader(shader, 'LINES', {"pos": [matrix @ v for v in self.outline_local]}).draw(shader)

    def draw_select(self, context, select_id):
        self.draw_custom_shape(self.fill_shape, select_id=select_id)


GIZMO_GAP_PX = 40.0   # blocks sit this many pixels outside the object's bounding box
GIZMO_MIN_PX = 45.0   # and at least this far from its origin on screen (axes pointing at the view)
GIZMO_EDGE_PX = 30.0  # kept this far inside the viewport
GIZMO_MAX_FRACTION = 0.35  # blocks sit at most this fraction of the viewport's half size from the origin
GIZMO_SCALE = 2.0          # block size, the same at every zoom level


class FastMirrorGizmoGroup(bpy.types.GizmoGroup):
    bl_idname = "KEYOPS_GGT_fast_mirror"
    bl_label = "Fast Mirror Gizmo"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_options = {'3D', 'PERSISTENT'}

    @classmethod
    def poll(cls, context):
        return (
            context.window_manager.keyops.keyops_fast_mirror_gizmo
            and bool(get_target_objects(context))
            and context.mode in {'OBJECT', 'EDIT_MESH'}
        )

    @staticmethod
    def _apply_axis_color(gizmo, axis, keep_negative):
        color = AXIS_COLORS[axis]
        factor = 0.55 if keep_negative else 1.0
        gizmo.color = (color[0] * factor, color[1] * factor, color[2] * factor)
        gizmo.alpha = 0.9

    @staticmethod
    def _in_front_of_view(context, rv3d, point):
        """The point, moved forward along the view axis if it is behind (or almost at) the perspective eye.

        Keeps every projection and unprojection valid, so the blocks never land behind the camera, where they
        used to vanish or fly across the screen when zooming in close.
        """
        if not rv3d.is_perspective:
            return point
        view_point = rv3d.view_matrix @ point
        clip_start = getattr(context.space_data, "clip_start", 0.01)
        min_depth = max(clip_start * 4.0, 1e-4)
        if -view_point.z >= min_depth:
            return point
        view_point.z = -min_depth
        return rv3d.view_matrix.inverted() @ view_point

    @staticmethod
    def _to_region_2d(region, rv3d, point):
        """Region pixel position of a point that is in front of the view (see _in_front_of_view)."""
        clip = rv3d.perspective_matrix @ point.to_4d()
        w = clip.w if abs(clip.w) > 1e-12 else 1e-12
        return Vector(((clip.x / w + 1.0) * 0.5 * region.width, (clip.y / w + 1.0) * 0.5 * region.height))

    @staticmethod
    def _from_region_2d(region, rv3d, coord, depth_point):
        """World point under a region pixel, at the view depth of depth_point (exact inverse of _to_region_2d).

        Not view3d_utils.region_2d_to_location_3d: in orthographic views that one is off by however far
        depth_point is from the middle of the screen, which pushed blocks past the viewport edge.
        """
        persmat = rv3d.perspective_matrix
        clip = persmat @ depth_point.to_4d()
        w = clip.w if abs(clip.w) > 1e-12 else 1e-12
        ndc = Vector((2.0 * coord.x / region.width - 1.0, 2.0 * coord.y / region.height - 1.0, clip.z / w, 1.0))
        world = persmat.inverted_safe() @ ndc
        return world.xyz / (world.w if abs(world.w) > 1e-12 else 1e-12)

    @staticmethod
    def _visible_rect(context, region):
        """(min_x, max_x, min_y, max_y) of the viewport part not covered by overlapping headers, toolbar or
        sidebar, shrunk by GIZMO_EDGE_PX, in region pixels."""
        left, right, bottom, top = 0.0, float(region.width), 0.0, float(region.height)
        area = context.area
        for other in (area.regions if area is not None else ()):
            if other == region or other.width <= 1 or other.height <= 1:
                continue
            # only regions drawn on top of the viewport (region overlap) take space away from it
            if not (region.x <= other.x < region.x + region.width and region.y <= other.y < region.y + region.height):
                continue
            if other.type in {'HEADER', 'TOOL_HEADER'}:
                if other.y - region.y + other.height * 0.5 > region.height * 0.5:
                    top = min(top, float(other.y - region.y))
                else:
                    bottom = max(bottom, float(other.y - region.y + other.height))
            elif other.type == 'TOOLS':
                left = max(left, float(other.x - region.x + other.width))
            elif other.type == 'UI':
                right = min(right, float(other.x - region.x))
        min_x, max_x = left + GIZMO_EDGE_PX, max(left + GIZMO_EDGE_PX, right - GIZMO_EDGE_PX)
        min_y, max_y = bottom + GIZMO_EDGE_PX, max(bottom + GIZMO_EDGE_PX, top - GIZMO_EDGE_PX)
        return min_x, max_x, min_y, max_y

    @staticmethod
    def _place_on_axis(center_2d, direction_2d, distance, rect):
        """Point on the block's own axis ray (center_2d + t * direction_2d, t >= 0) at the given distance, pulled
        back toward the origin along the ray (never sideways, never further out) until it is inside the padded
        viewport. None when that is not possible, because the ray never crosses the viewport or only crosses it
        further out than the given distance (the block is hidden then)."""
        min_x, max_x, min_y, max_y = rect
        t_low, t_high = 0.0, float("inf")
        for value, origin, low, high in (
            (direction_2d.x, center_2d.x, min_x, max_x),
            (direction_2d.y, center_2d.y, min_y, max_y),
        ):
            if abs(value) < 1e-9:
                if not low <= origin <= high:
                    return None
                continue
            t_a, t_b = (low - origin) / value, (high - origin) / value
            if t_a > t_b:
                t_a, t_b = t_b, t_a
            t_low, t_high = max(t_low, t_a), min(t_high, t_b)
        if t_low > t_high or distance < t_low:
            return None
        return center_2d + direction_2d * min(distance, t_high)

    def _compute_gizmo_position(self, context, matrix_world, center, axis_index, keep_negative, placement_extent):
        """(world position or None, capped) of one block, worked out on screen so zooming never changes how it looks.

        The block sits a fixed number of pixels outside the object's bounding box along the projected axis, is
        kept inside the viewport by sliding it along that axis only, and is placed at the depth of the object's
        center. The position is None when the axis never crosses the visible viewport. Its size comes from the
        gizmo's own draw scale (constant pixels, like Blender's gizmos).

        When zoomed in so far that the bounding box fills the view, the distance is capped to a fraction of the
        viewport, so the blocks stay a compact cross around the origin instead of spreading to the screen edges.
        capped is True when that cap was applied.
        """
        region = context.region
        rv3d = context.region_data

        local_pos = center.copy()
        local_pos[axis_index] = center[axis_index] + ((-placement_extent) if keep_negative else placement_extent)
        center_world = matrix_world @ center
        face_world = matrix_world @ local_pos

        if region is None or rv3d is None or region.width <= 0 or region.height <= 0:
            return face_world, False

        center_safe = self._in_front_of_view(context, rv3d, center_world)
        center_2d = self._to_region_2d(region, rv3d, center_safe)
        face_2d = self._to_region_2d(region, rv3d, self._in_front_of_view(context, rv3d, face_world))

        offset_2d = face_2d - center_2d
        base_screen_distance = offset_2d.length
        if base_screen_distance < 1e-3:
            # axis points straight at the view (or the object is flat along it): use the direction of a tiny step
            direction_world = (face_world - center_world)
            if direction_world.length_squared <= 1e-12:
                direction_world = matrix_world.to_3x3() @ Vector([1.0 if i == axis_index else 0.0 for i in range(3)])
                if keep_negative:
                    direction_world.negate()
            step = self._in_front_of_view(context, rv3d, center_safe + direction_world.normalized() * 1e-3)
            offset_2d = self._to_region_2d(region, rv3d, step) - center_2d
            if offset_2d.length_squared <= 1e-12:
                offset_2d = Vector((0.0, -1.0 if keep_negative else 1.0))

        rect = self._visible_rect(context, region)
        max_screen_distance = max(GIZMO_MIN_PX, GIZMO_MAX_FRACTION * min(rect[1] - rect[0], rect[3] - rect[2]) * 0.5)
        target_screen_distance = max(base_screen_distance + GIZMO_GAP_PX, GIZMO_MIN_PX)
        capped = target_screen_distance > max_screen_distance
        target_screen_distance = min(target_screen_distance, max_screen_distance)
        target_2d = self._place_on_axis(center_2d, offset_2d.normalized(), target_screen_distance, rect)
        if target_2d is None:
            return None, capped

        return self._from_region_2d(region, rv3d, target_2d, center_safe), capped

    def setup(self, context):
        self.arrows = []
        for axis_index, axis in enumerate(AXES):
            for keep_negative in (False, True):
                gizmo = self.gizmos.new(FastMirrorBlockGizmo.bl_idname)
                gizmo.use_draw_modal = False
                gizmo.use_draw_scale = True
                gizmo.scale_basis = GIZMO_SCALE
                gizmo.line_width = 3.0
                gizmo.color_highlight = (1.0, 1.0, 1.0)
                gizmo.alpha_highlight = 1.0

                self._apply_axis_color(gizmo, axis, keep_negative)

                props = gizmo.target_set_operator("keyops.fast_mirror_apply")
                props.axis = axis
                props.keep_negative = keep_negative

                self.arrows.append((gizmo, axis_index, keep_negative))

    def draw_prepare(self, context):
        preview_obj = get_preview_mesh_object(context)
        if preview_obj is None:
            return

        origin_obj = get_mirror_origin_object(context)
        draw_obj = origin_obj if origin_obj is not None else preview_obj

        corners = [Vector(corner) for corner in preview_obj.bound_box]
        bb_min = Vector((min(c[i] for c in corners) for i in range(3)))
        bb_max = Vector((max(c[i] for c in corners) for i in range(3)))
        center = Vector((0.0, 0.0, 0.0))
        extents = bb_max - bb_min
        half_extent = max(extents.x, extents.y, extents.z) * 0.5
        placement_extent = max(half_extent, 0.05)

        matrix_world = draw_obj.matrix_world
        rotation = matrix_world.to_quaternion()
        active_arrows.clear()

        for gizmo, axis_index, keep_negative in self.arrows:
            self._apply_axis_color(gizmo, AXES[axis_index], keep_negative)

            direction = Vector((0.0, 0.0, 0.0))
            direction[axis_index] = -1.0 if keep_negative else 1.0
            direction = rotation @ direction

            position, _capped = self._compute_gizmo_position(
                context,
                matrix_world,
                center,
                axis_index,
                keep_negative,
                placement_extent,
            )
            # hidden blocks stay out of active_arrows, so they get no stem and no mouse hover
            gizmo.hide = position is None
            if position is None:
                continue
            active_arrows.append((gizmo, axis_index, keep_negative))
            gizmo.matrix_basis = Matrix.Translation(position) @ direction.to_track_quat('Z', 'Y').to_matrix().to_4x4()
            gizmo.stem_target = matrix_world @ center

        global stems_pending
        stems_pending = True


def remove_draw_handlers():
    handlers = bpy.app.driver_namespace.pop(HANDLERS_KEY, ())
    for handler in handlers:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(handler, 'WINDOW')
        except ValueError:
            pass


def register():
    wm_type = KeyOpsWindowProperties
    wm_type.keyops_fast_mirror_gizmo = bpy.props.BoolProperty(name="Mirror Gizmo", description="Show the Fast Mirror gizmo", default=False) # type: ignore
    wm_type.keyops_fast_mirror_mode = bpy.props.EnumProperty(name="Mirror Mode", items=MODE_ITEMS, default=DEFAULT_MODE, update=on_fast_mirror_mode_changed) # type: ignore
    wm_type.keyops_fast_mirror_preview_mode = bpy.props.EnumProperty(name="Mirror Preview Mode", items=MODE_ITEMS, default=DEFAULT_MODE) # type: ignore
    wm_type.keyops_fast_mirror_modal_running = bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'}) # type: ignore
    wm_type.keyops_fast_mirror_ctrl = bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'}) # type: ignore
    wm_type.keyops_fast_mirror_shift = bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'}) # type: ignore
    wm_type.keyops_fast_mirror_alt = bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'}) # type: ignore
    wm_type.keyops_fast_mirror_mouse_x = bpy.props.IntProperty(default=-1, options={'HIDDEN', 'SKIP_SAVE'}) # type: ignore
    wm_type.keyops_fast_mirror_mouse_y = bpy.props.IntProperty(default=-1, options={'HIDDEN', 'SKIP_SAVE'}) # type: ignore
    wm_type.keyops_fast_mirror_mode_before_override = bpy.props.EnumProperty(name="Mirror Base Mode", items=MODE_ITEMS, default=DEFAULT_MODE, options={'HIDDEN', 'SKIP_SAVE'}) # type: ignore
    wm_type.keyops_fast_mirror_mode_override_active = bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'}) # type: ignore

    registered_fast_mirror_classes.clear()
    for cls in (FastMirrorApply, FastMirror, FastMirrorPreviewWatcher, FastMirrorCancel, FastMirrorOptionsPanel, FastMirrorOptions, FastMirrorBlockGizmo, FastMirrorGizmoGroup):
        bpy.utils.register_class(cls)
        registered_fast_mirror_classes.append(cls)

    patch_toolbar()

    remove_draw_handlers()
    handler = bpy.types.SpaceView3D.draw_handler_add(draw_fast_mirror_visuals, (), 'WINDOW', 'POST_VIEW')
    bpy.app.driver_namespace[HANDLERS_KEY] = (handler,)


def unregister():
    global last_hovered_arrow, last_modal_hovered_arrow

    # no workspace while Blender restricts the context (e.g. switched off while another add-on registers)
    workspace = getattr(bpy.context, "workspace", None)
    if workspace is not None:
        workspace.status_text_set(None)

    remove_draw_handlers()
    active_arrows.clear()
    last_hovered_arrow = None
    last_modal_hovered_arrow = None

    unpatch_toolbar()

    for cls in reversed(registered_fast_mirror_classes):
        bpy.utils.unregister_class(cls)
    registered_fast_mirror_classes.clear()

    wm_type = KeyOpsWindowProperties
    for name in (
        "keyops_fast_mirror_gizmo",
        "keyops_fast_mirror_mode",
        "keyops_fast_mirror_preview_mode",
        "keyops_fast_mirror_modal_running",
        "keyops_fast_mirror_ctrl",
        "keyops_fast_mirror_shift",
        "keyops_fast_mirror_alt",
        "keyops_fast_mirror_mouse_x",
        "keyops_fast_mirror_mouse_y",
        "keyops_fast_mirror_mode_before_override",
        "keyops_fast_mirror_mode_override_active",
    ):
        if hasattr(wm_type, name):
            delattr(wm_type, name)
