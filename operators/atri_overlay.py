"""Viewport overlay for the active attribute: every element colored by its value, the value written next to it,
and a legend. Works for every attribute type the Attributes panel edits (boolean, integer, float, vector,
2D vector, both color types) on points, edges, faces and face corners, in any shading mode.

The geometry comes from the cached snapshot in atri_view (read with numpy, refreshed after the mesh changes),
so drawing never walks the mesh in Python. GPU batches are rebuilt only when a new snapshot comes in, and the
label layout only when the view or the snapshot changes.
"""

import blf
import bpy
from ..properties import KeyOpsWindowProperties
import gpu
from ..utils.lazy_numpy import np
from gpu_extras.batch import batch_for_shader

from ..utils.draw_utils import point_flat_shader, point_shader
from . import atri_view as V

MAX_LABELS = 400
LABEL_SAMPLE = 40_000  # most elements looked at when laying out labels
# boolean label colours: desaturated green and red, in the soft tones Blender's own UI uses for states
BOOL_TRUE = (0.55, 0.80, 0.50, 1.0)
BOOL_FALSE = (0.90, 0.47, 0.45, 1.0)

_handlers = []
_cache = {"data": None, "batches": None, "range": None, "rgba": None, "labels_key": None, "labels": None}


# ---------------------------------------------------------------- values to colors

def _to_display(c):
    """Linear color values (how color attributes are stored) to the sRGB the overlay shaders draw."""
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1.0 / 2.4) - 0.055)


def _colors(data, opacity):
    """(n, 4) display colors for the attribute's elements, the way Geometry Nodes' Viewer shows them: a number
    is its own grey value (0 black, 1 white), a vector its own red, green, blue, a boolean white or black, a
    color itself; all read as linear values, like the Viewer. Also the (low, high) range for the legend."""
    vals, dt = data["values"], data["type"]
    n = len(vals)
    rgba = np.zeros((n, 4), dtype=np.float32)
    rng = None
    if dt in ('FLOAT_COLOR', 'BYTE_COLOR'):
        rgba[:, :3] = _to_display(vals[:, :3])
        rgba[:, 3] = np.clip(vals[:, 3], 0.0, 1.0)
    elif dt == 'BOOLEAN':
        rgba[:, :3] = vals.astype(np.float32)[:, None]
        rgba[:, 3] = 1.0
    elif vals.ndim == 1:
        f = vals.astype(np.float32)
        rng = (float(f.min()), float(f.max())) if n else None
        rgba[:, :3] = _to_display(f)[:, None]
        rgba[:, 3] = 1.0
    else:
        k = min(3, vals.shape[1])
        rgba[:, :k] = _to_display(vals[:, :k].astype(np.float64))
        rgba[:, 3] = 1.0
    rgba[:, 3] *= opacity
    if data["domain"] == 'EDGE' and dt not in ('FLOAT_COLOR', 'BYTE_COLOR') and n:
        # like crease, bevel weight or seams: an edge without a value is not drawn at all
        zero = (vals == 0) if vals.ndim == 1 else ~np.any(vals != 0, axis=1)
        rgba[zero, 3] = 0.0
    return rgba, rng


# ---------------------------------------------------------------- batches

def _selected_only():
    wm = bpy.context.window_manager
    return getattr(wm.keyops, "keyops_atri_selected_only", False)


def _build(data, opacity, selected_only=False):
    rgba, rng = _colors(data, opacity)
    if selected_only:  # (Selected: the others not drawn)
        rgba[~data["sel"].astype(bool), 3] = 0.0
    out = []
    if data["domain"] == 'EDGE':
        if len(data["edges"]):
            sh = gpu.shader.from_builtin('POLYLINE_SMOOTH_COLOR')
            co = np.ascontiguousarray(data["edges"].reshape(-1, 3), dtype=np.float32)
            col = np.ascontiguousarray(np.repeat(rgba, 2, axis=0))
            out.append(("LINES", sh, batch_for_shader(sh, 'LINES', {"pos": co, "color": col})))
    else:
        tris = data["tris"]
        if len(tris["loop"]):
            # indexed: a vertex attribute is drawn on the mesh's vertices, the others on its corners
            sh = gpu.shader.from_builtin('SMOOTH_COLOR')
            if data["domain"] == 'POINT':
                co, col, idx = data["co"], rgba, tris["vert"]
            else:
                co = data["corner_co"]
                col = np.take(rgba, data["loop_face"], axis=0) if data["domain"] == 'FACE' else rgba
                idx = tris["loop"]
            out.append(("TRIS", sh, batch_for_shader(
                sh, 'TRIS', {"pos": np.ascontiguousarray(co, dtype=np.float32), "color": np.ascontiguousarray(col)},
                indices=_indices(idx, 3))))
        if data["domain"] == 'POINT' and len(data["pos"]):
            sh = point_flat_shader()
            pc = rgba.copy()
            pc[:, 3] = np.where(pc[:, 3] > 0, 1.0, 0.0)
            out.append(("POINTS", sh, batch_for_shader(sh, 'POINTS', {
                "pos": np.ascontiguousarray(data["pos"], dtype=np.float32), "color": np.ascontiguousarray(pc)})))
    co = np.ascontiguousarray(data["co"], dtype=np.float32) if data.get("co") is not None else None
    if data["domain"] != 'EDGE' and co is not None and len(data["ev"]):
        sh = gpu.shader.from_builtin('UNIFORM_COLOR')
        out.append(("WIRE", sh, batch_for_shader(sh, 'LINES', {"pos": co}, indices=_indices(data["ev"], 2))))
    # the edit-mode selection on top, in the theme's selection colours, so it shows through the colors
    sel_tris, sel_edges, sel_verts = data.get("sel_tris"), data.get("sel_edges"), data.get("sel_verts")
    if sel_tris is not None and len(sel_tris):
        sh = gpu.shader.from_builtin('UNIFORM_COLOR')
        out.append(("SEL_FACES", sh, batch_for_shader(sh, 'TRIS', {"pos": co}, indices=_indices(sel_tris, 3))))
    if sel_edges is not None and len(sel_edges):
        sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
        out.append(("SEL_EDGES", sh, batch_for_shader(sh, 'LINES', {
            "pos": np.ascontiguousarray(sel_edges, dtype=np.float32)})))
    if sel_verts is not None and len(sel_verts):
        sh = point_shader()
        out.append(("SEL_VERTS", sh, batch_for_shader(sh, 'POINTS', {
            "pos": np.ascontiguousarray(sel_verts, dtype=np.float32)})))
    return out, rng, rgba


def _indices(idx, per):
    """An index list for batch_for_shader: C ints, one row per line or triangle."""
    return np.ascontiguousarray(np.asarray(idx).reshape(-1, per), dtype=np.intc)


def _theme_rgba(name, alpha=1.0):
    """A colour of the 3D View theme as RGBA (some theme colours have no alpha of their own)."""
    c = getattr(bpy.context.preferences.themes[0].view_3d, name, None)
    if c is None:
        return (1.0, 0.5, 0.0, alpha)
    return (c[0], c[1], c[2], c[3] if len(c) > 3 else alpha)


def _current(context):
    """The snapshot to draw (with positions), or None."""
    obj = context.active_object
    if obj is None or obj.type != 'MESH':
        return None, None
    data = V.snapshot(context, want_positions=True)
    if data is None or data.get("pos") is None:
        return obj, None
    # the Viewer's own opacity (viewport Overlays > Viewer Node), so both previews look the same
    overlay = getattr(context.space_data, "overlay", None)
    opacity = float(getattr(overlay, "viewer_attribute_opacity", 1.0))
    only = _selected_only()
    if _cache["data"] is not data or _cache.get("opacity") != opacity or _cache.get("only") != only:
        _cache["batches"], _cache["range"], _cache["rgba"] = _build(data, opacity, only)
        _cache["data"], _cache["opacity"], _cache["only"], _cache["labels_key"] = data, opacity, only, None
    return obj, data


# ---------------------------------------------------------------- drawing: the colored mesh

def _edge_width(context):
    """The width Blender draws edit-mode edges (creases, seams, bevel weights) with: the theme's Edge Width at
    the UI pixel size, plus the pixel of smoothing Blender's own edge shader adds."""
    theme = context.preferences.themes[0].view_3d
    width = max(1.0, float(getattr(theme, "edge_width", 1)))
    return width * context.preferences.system.pixel_size + 1.0


def _draw_view():
    context = bpy.context
    wm = context.window_manager
    if not getattr(wm.keyops, "keyops_atri_show", False):
        return
    obj, data = _current(context)
    if data is None:
        return
    space = context.space_data
    xray = space.shading.type == 'WIREFRAME' or space.shading.show_xray
    rv3d = context.region_data
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_mask_set(False)
    gpu.state.depth_test_set('NONE' if xray else 'LESS_EQUAL')
    try:
        # pull the overlay a little toward the viewer so it doesn't fight the mesh's own depth (like Blender's
        # polygon offset): in perspective a fixed share of the depth, about 0.1 %, which this offset gives when
        # scaled by the near clip distance; in orthographic a tiny fixed step
        proj = gpu.matrix.get_projection_matrix().copy()
        if rv3d.is_perspective:
            near = space.clip_start
            if rv3d.view_perspective == 'CAMERA' and context.scene.camera is not None                 and context.scene.camera.type == 'CAMERA':
                near = context.scene.camera.data.clip_start
            proj[2][3] -= 2.0 * near * 0.001
        else:
            proj[2][3] -= 1e-5
        with gpu.matrix.push_pop_projection():
            gpu.matrix.load_projection_matrix(proj)
            with gpu.matrix.push_pop():
                gpu.matrix.multiply_matrix(obj.matrix_world)
                region = context.region
                edit = obj.mode == 'EDIT'
                vert_mode = edit and context.tool_settings.mesh_select_mode[0]
                for kind, sh, batch in _cache["batches"] or ():
                    if kind in ("WIRE", "SEL_FACES", "SEL_EDGES") and not edit:
                        continue
                    if kind == "SEL_VERTS" and not vert_mode:
                        continue
                    sh.bind()
                    if kind == "WIRE":
                        sh.uniform_float("color", (0.0, 0.0, 0.0, 0.45))
                    elif kind == "SEL_FACES":
                        sh.uniform_float("color", _theme_rgba("face_select", 0.2))
                    elif kind == "SEL_EDGES":
                        sh.uniform_float("color", _theme_rgba("edge_select"))
                        sh.uniform_float("viewportSize", (region.width, region.height))
                        sh.uniform_float("lineWidth", _edge_width(context))
                    elif kind == "SEL_VERTS":
                        sh.uniform_float("color", _theme_rgba("vertex_select"))
                        theme = context.preferences.themes[0].view_3d
                        gpu.state.point_size_set(
                            float(getattr(theme, "vertex_size", 3)) * context.preferences.system.pixel_size * 2.0)
                    elif kind == "LINES":
                        sh.uniform_float("viewportSize", (region.width, region.height))
                        sh.uniform_float("lineWidth", _edge_width(context))
                    elif kind == "POINTS":
                        gpu.state.point_size_set(6.0)
                    batch.draw(sh)
    finally:
        # the GPU state is shared with the rest of the viewport: always put it back, even after an error
        gpu.state.depth_test_set('NONE')
        gpu.state.blend_set('NONE')


# ---------------------------------------------------------------- drawing: labels and legend

def _short(v, dt):
    if dt == 'BOOLEAN':
        return "True" if v else "False"
    if dt in ('FLOAT_COLOR', 'BYTE_COLOR'):  # hex like Blender's color picker (display values), alpha when not 1
        rgb = _to_display(np.asarray(v[:3], dtype=np.float64))
        s = "#" + "".join(f"{int(round(c * 255)):02X}" for c in rgb)
        return s if v[3] >= 0.999 else f"{s} {float(v[3]):.2f}"
    if np.ndim(v):
        if dt in ('INT32_2D',):
            return "(" + ", ".join(str(int(x)) for x in v) + ")"
        return "(" + ", ".join(f"{float(x):.3f}" for x in v) + ")"
    if dt in ('INT', 'INT8'):
        return str(int(v))
    return f"{float(v):.3f}"


def _layout_labels(context, obj, data, cell_w, cell_h):
    """Screen positions and text of the labels: Selected, the selected elements; All, every element; only those facing the view and on screen, nearest first, one per screen cell (as wide
    as a label) so they never pile up."""
    region, rv3d = context.region, context.region_data
    only = _selected_only()
    key = (id(data), tuple(map(tuple, rv3d.perspective_matrix)), tuple(map(tuple, obj.matrix_world)),
           region.width, region.height, cell_w, cell_h, only)
    if key == _cache["labels_key"]:
        return _cache["labels"]
    pos, sel = data["pos"], data["sel"]
    if only:
        idx = np.flatnonzero(sel)
    else:
        idx = np.arange(len(pos))
    if len(idx) > LABEL_SAMPLE:  # a dense mesh: an even spread is plenty for a few hundred labels, and keeps
        idx = idx[::-(-len(idx) // LABEL_SAMPLE)]  # orbiting smooth (the layout is redone on every view change)
    labels = []
    if len(idx):
        mw = np.array(obj.matrix_world, dtype=np.float64)
        p = pos[idx].astype(np.float64)
        wp = p @ mw[:3, :3].T + mw[:3, 3]
        m = np.array(rv3d.perspective_matrix, dtype=np.float64)
        clip = wp @ m[:, :3].T + m[:, 3]
        w = clip[:, 3]
        ok = w > 1e-6
        ws = np.where(ok, w, 1.0)
        x = (clip[:, 0] / ws * 0.5 + 0.5) * region.width
        y = (clip[:, 1] / ws * 0.5 + 0.5) * region.height
        ok &= (x >= 0) & (x < region.width) & (y >= 0) & (y < region.height)
        nrm = data.get("nrm")
        if nrm is not None:
            n = nrm[idx].astype(np.float64) @ np.linalg.pinv(mw[:3, :3])  # normals to world space (pinv: a zero-scale object has no inverse)
            vi = np.array(rv3d.view_matrix.inverted(), dtype=np.float64)
            to_eye = (vi[:3, 3] - wp) if rv3d.is_perspective else vi[:3, 2]
            facing = (n * to_eye).sum(axis=1)
            ok &= (facing > 0) | (np.abs(n).sum(axis=1) < 1e-9)
        keep = np.flatnonzero(ok)
        keep = keep[np.argsort(w[keep], kind="stable")]
        # nearest in each screen cell (one integer per cell: much faster than unique rows)
        cells = (x[keep] // cell_w).astype(np.int64) * (region.height // max(cell_h, 1) + 2)             + (y[keep] // cell_h).astype(np.int64)
        _u, first = np.unique(cells, return_index=True)
        keep = keep[np.sort(first)][:MAX_LABELS * 4]
        # nearest first: a label is placed only when no placed label in the cells around it is too close
        placed, taken = {}, []
        for k in keep:
            cx, cy = int(x[k] // cell_w), int(y[k] // cell_h)
            if any(abs(px - x[k]) < cell_w and abs(py - y[k]) < cell_h
                   for i in (-1, 0, 1) for j in (-1, 0, 1) for px, py in placed.get((cx + i, cy + j), ())):
                continue
            placed.setdefault((cx, cy), []).append((x[k], y[k]))
            taken.append(k)
            if len(taken) >= MAX_LABELS:
                break
        vals, dt = data["values"], data["type"]
        labels = [(float(x[k]), float(y[k]), _short(vals[idx[k]], dt), _label_color(vals[idx[k]], dt, idx[k]))
                  for k in taken]
    _cache["labels_key"], _cache["labels"] = key, labels
    return labels


def _theme_text():
    """The 3D View's overlay text colour from the theme (what Blender writes its own viewport text in)."""
    try:
        c = bpy.context.preferences.themes[0].view_3d.view_overlay
        return (c[0], c[1], c[2], 1.0)
    except (AttributeError, IndexError, TypeError):
        return (1.0, 1.0, 1.0, 1.0)


def _label_color(v, dt, i):
    """A value's text colour: like Blender's own viewport text (the theme's overlay text colour, outlined so it
    reads on any surface); a color attribute in its own color; a boolean in a muted green (True) or red (False)."""
    if dt in ('FLOAT_COLOR', 'BYTE_COLOR'):
        rgb = tuple(float(c) for c in _to_display(np.asarray(v[:3], dtype=np.float64)))
        return (*rgb, 1.0)
    if dt == 'BOOLEAN':
        return BOOL_TRUE if v else BOOL_FALSE
    return _theme_text()


def _text(font, x, y, s, color=(1.0, 1.0, 1.0, 1.0)):
    blf.position(font, x, y, 0)
    blf.color(font, *color)
    blf.draw(font, s)


def _draw_pixel():
    context = bpy.context
    wm = context.window_manager
    if not (getattr(wm.keyops, "keyops_atri_show", False) or getattr(wm.keyops, "keyops_atri_labels", False)):
        return
    obj, data = _current(context)
    scale = context.preferences.view.ui_scale
    font = 0
    blf.size(font, round(11 * scale))
    # outlined like Blender's own viewport text (measurements, indices): a soft dark halo, no boxes
    blf.enable(font, blf.SHADOW)
    blf.shadow(font, 5, 0.0, 0.0, 0.0, 0.85)
    blf.shadow_offset(font, 0, 0)
    try:
        if data is not None and getattr(wm.keyops, "keyops_atri_labels", False):
            text_h = blf.dimensions(font, "0")[1]
            vals = data["values"]
            widest = max((blf.dimensions(font, _short(vals[i], data["type"]))[0]
                          for i in (0, len(vals) // 2, len(vals) - 1)), default=0) if len(vals) else 0
            cell_w = round(widest + 12 * scale)
            labels = _layout_labels(context, obj, data, cell_w, round(text_h + 8 * scale))
            for x, y, s, color in labels:
                _text(font, x - blf.dimensions(font, s)[0] / 2, y - text_h / 2, s, color)
        _draw_legend(context, obj, data, font, scale)
    finally:
        # font 0 is shared with Blender and other add-ons: never leave the shadow on, even after an error
        blf.disable(font, blf.SHADOW)


def _draw_legend(context, obj, data, font, scale):
    left = 16 * scale
    if context.preferences.system.use_region_overlap:  # the toolbar sits over the view: start right of it
        left += sum(r.width for r in context.area.regions if r.type == 'TOOLS' and r.width > 1)
    y = 22 * scale
    attr = obj.data.attributes.active if obj is not None and obj.type == 'MESH' else None
    if attr is None:
        _text(font, left, y, "No active attribute", _theme_text())
        return
    if attr.data_type not in V.READ:
        _text(font, left, y, f"{attr.name}: this type can't be shown", _theme_text())
        return
    dom = {'POINT': "Vertex", 'EDGE': "Edge", 'FACE': "Face", 'CORNER': "Face Corner"}.get(attr.domain, attr.domain)
    kind = attr.data_type.replace("_", " ").title().replace("Float2", "2D Vector").replace("Int32 2D", "2D Integer")
    title = f"{attr.name}  ·  {dom}  ·  {kind}" + ("" if data is not None else "  ·  reading...")
    if data is not None and data["type"] == attr.data_type and data["domain"] == attr.domain:
        rng = _cache["range"]
        if rng is not None:
            title += f"  ·  {_short(rng[0], data['type'])} to {_short(rng[1], data['type'])}"
        elif data["type"] == 'BOOLEAN':
            on = int(data["values"].sum())
            title += f"  ·  {on} of {len(data['values'])} set"
    if _selected_only():
        title += "  ·  selected"
    _text(font, left, y, title, _theme_text())


# ---------------------------------------------------------------- switching on and off

def _tag_views():
    wm = bpy.context.window_manager
    for win in wm.windows if wm is not None else ():
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def set_shown(on):
    if on and not _handlers:
        _handlers.append(bpy.types.SpaceView3D.draw_handler_add(_draw_view, (), 'WINDOW', 'POST_VIEW'))
        _handlers.append(bpy.types.SpaceView3D.draw_handler_add(_draw_pixel, (), 'WINDOW', 'POST_PIXEL'))
        V.mark_dirty()
    elif not on and _handlers:
        bpy.types.SpaceView3D.draw_handler_remove(_handlers[0], 'WINDOW')
        bpy.types.SpaceView3D.draw_handler_remove(_handlers[1], 'WINDOW')
        _handlers.clear()
        _cache.update(data=None, batches=None, range=None, rgba=None, labels_key=None, labels=None)
    _tag_views()


def _sync(wm):
    """The draw handlers run while the colors or the values (or both) are shown; each toggle works alone."""
    set_shown(bool(wm.keyops.keyops_atri_show or wm.keyops.keyops_atri_labels))


def _on_show(self, context):
    _sync(context.window_manager)


def _on_labels(self, context):
    _sync(context.window_manager)


def _on_scope(self, context):
    _cache["labels_key"] = None
    _tag_views()


def register():
    KeyOpsWindowProperties.keyops_atri_show = bpy.props.BoolProperty(
        name="Show in Viewport", default=False, update=_on_show,
        description="Color the mesh in the viewport by the active attribute")
    KeyOpsWindowProperties.keyops_atri_labels = bpy.props.BoolProperty(
        name="Values", default=False, update=_on_labels,
        description="Write the values of the active attribute in the viewport next to their elements, with or "
                    "without the colors")
    KeyOpsWindowProperties.keyops_atri_selected_only = bpy.props.BoolProperty(
        name="Selected Only", default=False, update=_on_scope,
        description="Color and write the values of the selected elements only (off: every element)")


def unregister():
    set_shown(False)
    del KeyOpsWindowProperties.keyops_atri_selected_only
    del KeyOpsWindowProperties.keyops_atri_labels
    del KeyOpsWindowProperties.keyops_atri_show
