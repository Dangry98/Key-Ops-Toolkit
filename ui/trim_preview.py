"""Trim sheet preview for Edge Trim modifier: a panel in the 3D View's bottom left corner (above the redo panel) showing the trim's material texture (its
base color, else its normal map, else a grid) with a box over the part of it the trim's UVs use, so it's clear which part of the
sheet the trim uses while tweaking it in the redo panel or the modifier.

Shown for the active Edge Trim modifier object, or the trim just made from the mesh being edited. Drawn with gpu in a
POST_PIXEL handler that only exists while the preview is on. That draw handler returns at once when there is no trim
to preview; the depsgraph handler (re-reads the UVs), the load handler and the redo-panel watcher timer are only added
once it finds one (_listen) and the watcher takes them all out again as soon as there is none (_stop_listening).
"""
import math
from array import array

import blf
import bpy
from ..properties import KeyOpsWindowProperties
import gpu
from gpu_extras.batch import batch_for_shader

_state = {"handle": None, "listening": False, "target": None, "dirty": True, "busy": False, "shader": None, "huds": {},
          # where the preview is (dragged there, in the region: its sheet's bottom left; None: above the redo panel),
          # its size (dragged with the grip in its top right corner), and its frame as last drawn in each region
          # (for the drag): for this session only
          "pos": None, "size": 230.0, "frames": {}}
SIZE_MIN, SIZE_MAX = 120.0, 900.0
GRIP = 14  # the resize grip: this many pixels (x UI scale) in the frame's top right corner
_cache = {"key": None, "fill": None, "wire": None, "lines": None, "texture": None, "image": None, "label": "", "strip": None,
          "rows": (1, False), "texture_display": False}

EDGE = (1.0, 1.0, 1.0, 1.0)  # white over a dark outline: reads on colour maps and normal maps alike
EDGE_SHADOW = (0.0, 0.0, 0.0, 1.0)
DIM = (0.0, 0.0, 0.0, 0.5)
WIRE = (1.0, 1.0, 1.0, 0.12)  # every UV edge, very faint under the box
WIRE_MAX = 40000  # (line ends: a huge trim draws only its first faces' edges)  # over the sheet outside the box: the trim's part stands out
FRAME = (0.06, 0.06, 0.06, 0.92)
OUTLINE = (1.0, 1.0, 1.0, 0.25)
ROW_LINE = (0.75, 0.75, 0.75, 0.55)  # the sheet's trims (rows) where there's no texture: light grey on NO_TEXTURE
NO_TEXTURE = (0.16, 0.16, 0.16, 1.0)


# ---------------------------------------------------------------- what to show

def live_mod(obj):
    """The Edge Trim modifier of `obj`, if it has one."""
    if obj is None or obj.type != 'MESH':
        return None
    from ..operators.edge_trim import is_live_group
    for mod in obj.modifiers:
        if mod.type == 'NODES' and is_live_group(mod.node_group):
            return mod
    return None


def mod_input(mod, name):
    from ..operators.toolkit_panel import gn_input_id
    from ..utils.utilities import BLENDER_VERSION_MAJOR_POINT_MINOR
    ident = gn_input_id(mod, name)
    if ident is None:
        return None
    if BLENDER_VERSION_MAJOR_POINT_MINOR >= 5.2 and hasattr(mod, "properties"):
        return getattr(getattr(mod.properties.inputs, ident), "value", None)
    return mod.get(ident)


def modifier_tab_shows(context, obj, mod):
    """True when a Properties editor in this window shows the Modifiers tab with `mod` (obj's) the active modifier:
    the preview is shown only then, next to the modifier it previews."""
    if obj is None or mod is None or getattr(obj.modifiers, "active", None) != mod:
        return False
    screen = context.screen if context.screen is not None else getattr(context.window, "screen", None)
    for area in (screen.areas if screen is not None else ()):
        if area.type == 'PROPERTIES':
            space = area.spaces.active
            if getattr(space, "context", None) == 'MODIFIER' and getattr(space, "pin_id", None) in (None, obj):
                return True
    return False


TRIM_OPERATORS = ("KEYOPS_OT_edge_trim_live", "KEYOPS_OT_edge_trim")


def redo_panel_shows(context):
    """True while the last operation is an Edge Trim one and its redo panel is open in this view (the trim is still
    being tuned)."""
    ops = context.window_manager.operators
    if not ops or ops[-1].bl_idname not in TRIM_OPERATORS or context.area is None:
        return False
    return any(r.type == 'HUD' and r.width > 1 and r.height > 1 for r in context.area.regions)


def _shown_key():
    """What decides whether the preview shows, per window: redrawn when it changes (switching tabs or modifiers
    doesn't redraw the 3D View by itself)."""
    wm = bpy.context.window_manager
    keys = []
    for win in (wm.windows if wm is not None else ()):
        for area in win.screen.areas:
            if area.type == 'PROPERTIES':
                keys.append((area.as_pointer(), getattr(area.spaces.active, "context", None)))
    obj = bpy.context.view_layer.objects.active if bpy.context.view_layer else None
    mod = getattr(getattr(obj, "modifiers", None), "active", None) if obj is not None else None
    return (tuple(keys), getattr(obj, "name", None), getattr(mod, "name", None))


def target(context):
    """The trim to preview: the active object when it's a Edge Trim modifier, else the one just made from the mesh being
    edited (or the active object)."""
    return _target_for(context.active_object)


def _target_for(obj):
    if live_mod(obj) is not None:
        return obj
    name = _state["target"]
    trim = bpy.data.objects.get(name) if name else None
    mod = live_mod(trim)
    if mod is not None and obj is not None and mod_input(mod, "Source") == obj:
        return trim
    return None


def _image_behind(socket, depth=0):
    """The Image Texture feeding `socket`, looking back through a few nodes (mix, normal map, hue/saturation...)."""
    if socket is None or not socket.is_linked or depth > 4:
        return None
    node = socket.links[0].from_node
    if node.type == 'TEX_IMAGE':
        return node.image
    for inp in node.inputs:
        if inp.type in {'RGBA', 'VECTOR'} or inp.name in {"Color", "Image"}:
            img = _image_behind(inp, depth + 1)
            if img is not None:
                return img
    return None


def texture_aspect(mat):
    """The width / height of the material's trim sheet texture (1 when there's none), from the file's header (not
    loading the image; or from the image when it's loaded or packed)."""
    found = sheet_image(mat)
    img = found[0] if found else None
    if img is None:
        return 1.0
    try:
        if img.has_data or img.packed_file is not None:
            w, h = img.size
            return w / h if w and h else 1.0
        import OpenImageIO as oiio
        inp = oiio.ImageInput.open(bpy.path.abspath(img.filepath, library=img.library))
        if inp:
            spec = inp.spec()
            inp.close()
            if spec.width and spec.height:
                return spec.width / spec.height
    except Exception:  # noqa: BLE001 - no aspect to read: square
        pass
    return 1.0


def sheet_image(mat):
    """(image, what) of the material: its normal map (a trim sheet's shapes read best there), else its base color
    texture, else any image texture."""
    if mat is None or not mat.use_nodes or mat.node_tree is None:
        return None, ""
    nodes = mat.node_tree.nodes
    bsdf = next((n for n in nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if bsdf is not None:
        img = _image_behind(bsdf.inputs.get("Normal"))
        if img is not None:
            return img, "Normal"
        img = _image_behind(bsdf.inputs.get("Base Color"))
        if img is not None:
            return img, "Base Color"
    img = next((n.image for n in nodes if n.type == 'TEX_IMAGE' and n.image is not None), None)
    return img, ("Texture" if img is not None else "")


# ---------------------------------------------------------------- UVs as batches

def _uv_geometry(obj, depsgraph):
    """The part of the sheet the evaluated trim's UVs cover, as a box (its outline as lines), and every UV edge (drawn
    faintly under it): every face moved into the 0-1 tile it starts in (faces along the trim land on the same part of
    the sheet). Returns (wire lines, box lines)."""
    me = obj.evaluated_get(depsgraph).data
    uv = me.uv_layers.get("UVMap") if me is not None else None
    if uv is None or not len(me.polygons):
        return [], []
    n = len(uv.data)
    flat = array('f', [0.0]) * (2 * n)
    uv.data.foreach_get("uv", flat)
    starts = array('i', [0]) * len(me.polygons)
    totals = array('i', [0]) * len(me.polygons)
    me.polygons.foreach_get("loop_start", starts)
    me.polygons.foreach_get("loop_total", totals)
    lo_u = lo_v = math.inf
    hi_u = hi_v = -math.inf
    wire = []
    for s_, t in zip(starts, totals):
        us = [flat[2 * i] for i in range(s_, s_ + t)]
        vs = [flat[2 * i + 1] for i in range(s_, s_ + t)]
        du = math.floor(min(us) + 1e-6)
        dv = math.floor(min(vs) + 1e-6)
        lo_u, hi_u = min(lo_u, min(us) - du), max(hi_u, max(us) - du)
        lo_v, hi_v = min(lo_v, min(vs) - dv), max(hi_v, max(vs) - dv)
        if len(wire) < WIRE_MAX:
            pts = [(u - du, v - dv) for u, v in zip(us, vs)]
            for k in range(t):
                wire += (pts[k], pts[(k + 1) % t])
    corners = ((lo_u, lo_v), (hi_u, lo_v), (hi_u, hi_v), (lo_u, hi_v))
    lines = []
    for k in range(4):
        lines += (corners[k], corners[(k + 1) % 4])
    return wire, lines


@bpy.app.handlers.persistent
def mark_dirty(*_args):
    _state["dirty"] = True


@bpy.app.handlers.persistent
def _on_load(*_args):
    """Another file: nothing cached from the last one (its images are gone)."""
    _state["dirty"] = True
    _cache.update(key=None, fill=None, lines=None, texture=None, image=None, label="")


def _refresh(context, obj, mod):
    mat = mod_input(mod, "Material")
    key = (obj.name, getattr(mat, "name", None))
    if not _state["dirty"] and _cache["key"] == key:
        return
    _state["dirty"] = False
    _cache["key"] = key
    tris, lines = _uv_geometry(obj, context.evaluated_depsgraph_get())
    _cache["wire"], _cache["lines"] = tris, lines
    _cache["fill"] = None  # (no fill: the sheet shows through)
    # the sheet's rows (Trim Count), drawn faintly; along U when the UVs are turned a quarter round
    rows = mod_input(mod, "Trim Count")
    rot = math.pi / 2 if mod_input(mod, "Rotate 90°") else 0.0
    _cache["rows"] = (max(1, int(rows)) if rows else 1, abs(rot - math.pi / 2) < math.pi / 4)
    img, what = sheet_image(mat)
    if img is not _cache["image"]:
        _cache["image"] = img
        _cache["texture"] = None
        if img is not None:
            _start_texture(img)
    if img is not None and _cache["texture"] is None:
        _cache["label"] = f"{what}: {img.name} (loading...)"
    elif img is not None:
        _cache["label"] = f"{what}: {img.name}"
    elif mat is not None:
        _cache["label"] = f"{mat.name}: no image texture"
    else:
        _cache["label"] = "No material"


# Decoding a big trim sheet takes seconds, so the preview never waits for it: an image already in memory is shown
# at once; one on disk is read small (at most THUMB pixels: the preview is about 230 wide) by OpenImageIO
# from a timer on the main thread (add-ons must not start threads), kept for the session, and shown when
# ready, the grid until then. Blender's own image isn't loaded at all for it.
THUMB = 256
_thumbs = {}   # (path, modified time) -> GPUTexture, or None when it couldn't be read
_jobs = {}     # (path, modified time) -> {"done": bool, "data": (w, h, floats, is_float) or None}


def _thumb_key(img):
    if img.packed_file is not None or img.source not in {'FILE'} or img.filepath == "":
        return None
    import os
    path = bpy.path.abspath(img.filepath, library=img.library)
    try:
        return (os.path.normpath(path), os.path.getmtime(path))
    except OSError:
        return None


def _open_small(oiio, path):
    """The image at `path` as an ImageBuf, plus the width and height of its full-size level. When the file
    holds MIP levels (tiled EXR, TX), the smallest level still at least THUMB pixels is read instead of the
    full-size one, so a big sheet isn't decoded whole. Without MIP levels (or on an OpenImageIO that lacks
    any of these calls) the full-size image is read, as before; the result is kept in _thumbs either way, so
    each file is decoded only once per session."""
    try:
        inp = oiio.ImageInput.open(path)
        if inp is None:
            raise RuntimeError("cannot open")
        try:
            spec = inp.spec()
            w, h = spec.width, spec.height
            level = 0
            m = 1
            while inp.seek_subimage(0, m):
                ms = inp.spec()
                if max(ms.width, ms.height) < THUMB:
                    break
                level = m
                m += 1
        finally:
            inp.close()
        if level > 0:
            buf = oiio.ImageBuf(path, 0, level)
            if buf.spec().width > 0:
                return buf, w, h
    except Exception:  # noqa: BLE001 - an older OpenImageIO or an odd file: read it whole, as before
        pass
    buf = oiio.ImageBuf(path)
    spec = buf.spec()
    return buf, spec.width, spec.height


def _decode(path, job):
    """(timer, main thread) The image at `path` read small, RGBA, bottom row first, as floats."""
    try:
        import OpenImageIO as oiio
        buf, w, h = _open_small(oiio, path)
        spec = buf.spec()
        ch = spec.nchannels
        if w <= 0 or h <= 0 or ch <= 0:
            raise ValueError("empty image")
        s = min(1.0, THUMB / max(w, h))
        nw, nh = max(1, round(w * s)), max(1, round(h * s))
        small = oiio.ImageBufAlgo.resample(buf, interpolate=True, roi=oiio.ROI(0, nw, 0, nh, 0, 1, 0, ch))
        order = {1: (0, 0, 0, 1.0), 2: (0, 0, 0, 1), 3: (0, 1, 2, 1.0)}.get(ch, (0, 1, 2, 3))
        rgba = oiio.ImageBufAlgo.flip(oiio.ImageBufAlgo.channels(small, order))
        px = rgba.get_pixels(oiio.FLOAT)
        is_float = str(spec.format) in {"float", "half", "double"}
        job["data"] = (nw, nh, px.reshape(-1).tolist(), is_float)
    except Exception:  # noqa: BLE001 - any file it can't read: the grid stays
        job["data"] = None
    job["done"] = True


def _start_texture(img):
    if img.has_data:  # already in memory (shown somewhere): at once
        _cache["texture"] = gpu.texture.from_image(img)
        _cache["texture_display"] = False
        return
    key = _thumb_key(img)
    if key is None:  # packed or generated: Blender loads it, a moment later (not while the operator runs)
        if not bpy.app.timers.is_registered(_load_texture):
            bpy.app.timers.register(_load_texture, first_interval=0.05)
        return
    if key in _thumbs:
        _cache["texture"] = _thumbs[key][0] if _thumbs[key] else None
        _cache["texture_display"] = _thumbs[key][1] if _thumbs[key] else False
        return
    if key not in _jobs:  # read by _collect on the main thread, one image per tick
        _jobs[key] = {"done": False, "data": None}
    if not bpy.app.timers.is_registered(_collect):
        bpy.app.timers.register(_collect, first_interval=0.05)


def _collect():
    """Read one waiting image per tick, turn read previews into textures, and show the one the preview
    waits for. Everything runs on the main thread (no threads: they are not safe in Blender add-ons)."""
    for key, job in _jobs.items():
        if not job["done"]:
            _decode(key[0], job)
            break
    for key, job in list(_jobs.items()):
        if not job["done"]:
            continue
        del _jobs[key]
        tex = None
        if job["data"] is not None:
            w, h, floats, is_float = job["data"]
            try:
                tex = gpu.types.GPUTexture((w, h), format='RGBA16F', data=gpu.types.Buffer('FLOAT', w * h * 4, floats))
            except (ValueError, TypeError, RuntimeError):
                tex = None
            # (8 and 16 bit files hold display values; float files, linear light)
            _thumbs[key] = (tex, not is_float) if tex is not None else None
        else:
            _thumbs[key] = None
        img = _cache["image"]
        try:
            waiting = img is not None and _cache["texture"] is None and _thumb_key(img) == key
        except ReferenceError:
            waiting = False
        if waiting and tex is not None:
            _cache["texture"] = tex
            _cache["texture_display"] = not job["data"][3]
            _cache["label"] = _cache["label"].replace(" (loading...)", "")
        elif waiting:
            _cache["label"] = _cache["label"].replace(" (loading...)", " (can't read the image)")
        _redraw()
    return 0.05 if _jobs else None


def _redraw():
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def _load_texture():
    """Load the sheet's image for the preview (see _refresh), then draw again."""
    img = _cache["image"]
    try:
        if img is not None and _cache["texture"] is None and img.name in bpy.data.images:
            _cache["texture"] = gpu.texture.from_image(img)
            _cache["texture_display"] = False
            _cache["label"] = _cache["label"].replace(" (loading...)", "")
    except (ReferenceError, RuntimeError, SystemError):
        _cache["texture"] = None
    _redraw()
    return None


# ---------------------------------------------------------------- drawing

def _image_shader():
    """Draws a texture as the viewport shows it: colour images come out of the GPU in linear light (8-bit sRGB
    textures are decoded when sampled), so they are turned back to display sRGB; data (Non-Color) as it is.
    Blender's builtin image shaders don't do this before 5.x, so a small one of our own."""
    if _state["shader"] is None:
        info = gpu.types.GPUShaderCreateInfo()
        info.push_constant('MAT4', "ModelViewProjectionMatrix")
        info.push_constant('FLOAT', "gamma")
        info.sampler(0, 'FLOAT_2D', "image")
        iface = gpu.types.GPUStageInterfaceInfo("keyops_trim_sheet_iface")
        iface.smooth('VEC2', "uv")
        info.vertex_in(0, 'VEC2', "pos")
        info.vertex_in(1, 'VEC2', "texCoord")
        info.vertex_out(iface)
        info.fragment_out(0, 'VEC4', "FragColor")
        info.vertex_source("void main() { uv = texCoord; gl_Position = ModelViewProjectionMatrix * vec4(pos, 0.0, 1.0); }")
        info.fragment_source("void main() { vec4 c = texture(image, uv); "
                             "FragColor = vec4(pow(max(c.rgb, vec3(0.0)), vec3(gamma)), 1.0); }")
        _state["shader"] = gpu.shader.create_from_info(info)
    return _state["shader"]


def _row_shader():
    """Draws the sheet's row lines in a grey that stands out from the texture right under each bit of the line:
    darker over light parts, lighter over dark ones (one fixed grey disappears on some sheets)."""
    if _state.get("row_shader") is None:
        info = gpu.types.GPUShaderCreateInfo()
        info.push_constant('MAT4', "ModelViewProjectionMatrix")
        info.push_constant('FLOAT', "gamma")
        info.sampler(0, 'FLOAT_2D', "image")
        iface = gpu.types.GPUStageInterfaceInfo("keyops_trim_rows_iface")
        iface.smooth('VEC2', "uv")
        info.vertex_in(0, 'VEC2', "pos")
        info.vertex_in(1, 'VEC2', "texCoord")
        info.vertex_out(iface)
        info.fragment_out(0, 'VEC4', "FragColor")
        info.vertex_source("void main() { uv = texCoord; gl_Position = ModelViewProjectionMatrix * vec4(pos, 0.0, 1.0); }")
        info.fragment_source("void main() { vec3 c = pow(max(texture(image, uv).rgb, vec3(0.0)), vec3(gamma)); "
                             "float l = dot(c, vec3(0.2126, 0.7152, 0.0722)); "
                             "float g = l > 0.5 ? l - 0.4 : l + 0.4; "
                             "FragColor = vec4(vec3(g), 0.7); }")
        _state["row_shader"] = gpu.shader.create_from_info(info)
    return _state["row_shader"]


def _is_data(img):
    return img.colorspace_settings.name in {"Non-Color", "Raw", "Generic Data", "Linear Data"} or \
        getattr(img.colorspace_settings, "is_data", False)


def _rect(shader, x0, y0, x1, y1, color):
    batch = batch_for_shader(shader, 'TRI_FAN', {"pos": ((x0, y0), (x1, y0), (x1, y1), (x0, y1))})
    shader.uniform_float("color", color)
    batch.draw(shader)


def _grid(shader, x0, y0, w, h):
    """A plain dark sheet where there's no texture to show (a checker hid the trim lines: its cells lined up with
    them)."""
    _rect(shader, x0, y0, x0 + w, y0 + h, NO_TEXTURE)


def _draw():
    context = bpy.context
    region = context.region
    if region is None or context.area is None or context.area.type != 'VIEW_3D':
        return
    obj = target(context)
    mod = live_mod(obj)
    if mod is not None:
        _listen()  # a trim to preview: follow its changes (and the redo panel) from now on
    if mod is None or not (redo_panel_shows(context) or modifier_tab_shows(context, obj, mod)):
        _state["frames"].pop(region.as_pointer(), None)  # (not shown: its spot takes no clicks)
        return
    _refresh(context, obj, mod)
    scale = context.preferences.view.ui_scale
    size = _state["size"] * scale
    img = _cache["image"]
    tex = _cache["texture"]
    # (the texture's own size: asking the image for its size would load it from disk, see _refresh)
    aspect = (tex.width / tex.height) if tex is not None and tex.height else 1.0
    w, h = (size, size / aspect) if aspect >= 1.0 else (size * aspect, size)
    pad, title_h = 8 * scale, 28 * scale
    # bottom left, just above the redo panel while it's shown; where it was dragged to
    x0, y0 = _corner(context, region, scale, pad) if _state["pos"] is None else _state["pos"]
    # (kept inside the view)
    x0 = min(max(x0, pad), max(pad, region.width - w - pad))
    y0 = min(max(y0, pad), max(pad, region.height - h - title_h))
    frame = (x0 - pad, y0 - pad, x0 + w + pad, y0 + h + title_h)
    _state["frames"][region.as_pointer()] = (frame, (x0, y0), scale)
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    shader.bind()
    _rect(shader, x0 - pad, y0 - pad, x0 + w + pad, y0 + h + title_h, FRAME)
    # the resize grip: a small triangle in the top right corner
    gx, gy, gs = x0 + w + pad, y0 + h + title_h, GRIP * scale * 0.7
    grip = batch_for_shader(shader, 'TRIS', {"pos": ((gx, gy), (gx - gs, gy), (gx, gy - gs))})
    shader.uniform_float("color", (1.0, 1.0, 1.0, 0.35))
    grip.draw(shader)
    if tex is not None:
        ish = _image_shader()
        batch = batch_for_shader(ish, 'TRI_FAN', {"pos": ((x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h)),
                                                  "texCoord": ((0, 0), (1, 0), (1, 1), (0, 1))})
        ish.bind()
        ish.uniform_sampler("image", tex)
        ish.uniform_float("gamma", 1.0 if _is_data(img) or _cache.get("texture_display") else 1.0 / 2.2)
        batch.draw(ish)
        shader.bind()
    else:
        _grid(shader, x0, y0, w, h)
    # the trim's UVs on the sheet, clipped to it
    old_scissor = gpu.state.scissor_get()
    gpu.state.scissor_test_set(True)
    gpu.state.scissor_set(int(x0), int(y0), int(w) + 1, int(h) + 1)  # region pixels, like the drawing
    # the sheet's trims (Trim Count rows), faint, so it's clear how the count cuts it up
    count, along_u = _cache.get("rows", (1, False))
    if 1 < count <= 256:
        grid, coords = [], []
        for k in range(1, count):
            f = k / count
            ends = ((f, 0.0), (f, 1.0)) if along_u else ((0.0, f), (1.0, f))
            coords += ends
            grid += [(x0 + u * w, y0 + v * h) for u, v in ends]
        if tex is not None:  # (a grey that stands out from the sheet under it, bit by bit)
            rsh = _row_shader()
            batch = batch_for_shader(rsh, 'LINES', {"pos": grid, "texCoord": coords})
            rsh.bind()
            rsh.uniform_sampler("image", tex)
            rsh.uniform_float("gamma", 1.0 if _is_data(img) or _cache.get("texture_display") else 1.0 / 2.2)
            batch.draw(rsh)
            shader.bind()
        else:
            batch = batch_for_shader(shader, 'LINES', {"pos": grid})
            shader.uniform_float("color", ROW_LINE)
            batch.draw(shader)
    # only a box over the part of the sheet the trim uses: the sheet stays visible under it
    lines = [(x0 + u * w, y0 + v * h) for u, v in _cache["lines"]]
    if lines:
        # the rest of the sheet darkened, so the box's part stands out on any texture
        bx0, bx1 = max(x0, min(p[0] for p in lines)), min(x0 + w, max(p[0] for p in lines))
        by0, by1 = max(y0, min(p[1] for p in lines)), min(y0 + h, max(p[1] for p in lines))
        if bx1 > bx0 and by1 > by0:
            quads = []
            for ax, ay, cx, cy in ((x0, y0, x0 + w, by0), (x0, by1, x0 + w, y0 + h), (x0, by0, bx0, by1),
                                   (bx1, by0, x0 + w, by1)):
                if cx > ax and cy > ay:
                    quads += [(ax, ay), (cx, ay), (cx, cy), (ax, ay), (cx, cy), (ax, cy)]
            if quads:
                dim = batch_for_shader(shader, 'TRIS', {"pos": quads})
                shader.bind()
                shader.uniform_float("color", DIM)
                dim.draw(shader)
        # wide lines need the polyline shader (a plain line width isn't honoured everywhere): a dark outline, then
        # the white wire on it
        wire = _cache.get("wire")
        if wire:
            wb = batch_for_shader(shader, 'LINES', {"pos": [(x0 + u * w, y0 + v * h) for u, v in wire]})
            shader.bind()
            shader.uniform_float("color", WIRE)
            wb.draw(shader)
        poly = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
        batch = batch_for_shader(poly, 'LINES', {"pos": [(x, y, 0.0) for x, y in lines]})
        poly.bind()
        poly.uniform_float("viewportSize", (region.width, region.height))
        for width, color in ((5.0 * scale, EDGE_SHADOW), (2.0 * scale, EDGE)):
            poly.uniform_float("lineWidth", width)
            poly.uniform_float("color", color)
            batch.draw(poly)
        shader.bind()
    gpu.state.scissor_set(*old_scissor)
    gpu.state.scissor_test_set(False)
    outline = [(x0, y0), (x0 + w, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0 + w, y0 + h), (x0, y0 + h), (x0, y0 + h), (x0, y0)]
    batch = batch_for_shader(shader, 'LINES', {"pos": outline})
    shader.uniform_float("color", OUTLINE)
    batch.draw(shader)
    gpu.state.blend_set('NONE')
    # title: one line, "Trim Preview" and the material, cut short to fit (nothing to overlap)
    font = 0
    blf.size(font, round(11 * scale))
    blf.color(font, 1.0, 1.0, 1.0, 0.9)
    mat = mod_input(mod, "Material") or getattr(obj, "active_material", None)
    title = "Trim Preview" + (f"  ·  {mat.name}" if mat is not None else "")
    while len(title) > 14 and blf.dimensions(font, title)[0] > w:
        title = title[:-2] + "…"
    blf.position(font, x0, y0 + h + 12 * scale, 0)
    blf.draw(font, title)


def _corner(context, region, scale, pad):
    """Where the sheet's bottom left corner goes: above the redo panel (the last operation's settings) when it's
    open, else in the view's bottom left corner, beside the toolbar."""
    left = 0
    if context.preferences.system.use_region_overlap:
        left = sum(r.width for r in context.area.regions if r.type == 'TOOLS' and r.width > 1)
    x, y = left + 12 * scale, 30 * scale
    hud = next((r for r in context.area.regions if r.type == 'HUD' and r.width > 1 and r.height > 1), None)
    if hud is not None:
        x = max(x, hud.x - region.x + pad)
        y = hud.y - region.y + hud.height + pad + 6 * scale
    return x, y


def _watch_hud():
    """The redo panel growing or shrinking (opened, closed, another operator) doesn't redraw the 3D View, so the
    preview would stay where it was, under the panel: redraw the view when the panel's size changes."""
    if _state["handle"] is None:
        _state["huds"].clear()
        return None
    view_layer = bpy.context.view_layer
    if _target_for(view_layer.objects.active if view_layer else None) is None:
        _stop_listening(from_watcher=True)  # nothing to preview: the draw handler adds everything back when there is
        return None
    wm = bpy.context.window_manager
    key = _shown_key()
    if key != _state.get("shown_key"):
        _state["shown_key"] = key
        _tag_views()
    for win in (wm.windows if wm is not None else ()):
        for area in win.screen.areas:
            if area.type != 'VIEW_3D':
                continue
            hud = next((r for r in area.regions if r.type == 'HUD'), None)
            rect = (hud.x, hud.y, hud.width, hud.height) if hud is not None else None
            key = area.as_pointer()
            if _state["huds"].get(key) != rect:
                _state["huds"][key] = rect
                area.tag_redraw()
    return 0.25


def _tag_views():
    wm = bpy.context.window_manager
    for win in (wm.windows if wm is not None else ()):
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


# ---------------------------------------------------------------- moving and resizing

class KEYOPS_OT_trim_preview_drag(bpy.types.Operator):
    """Drag the trim sheet preview to move it; drag its top right corner to resize it; double-click it to put it
    back above the redo panel"""
    bl_idname = "keyops.trim_preview_drag"
    bl_label = "Move Trim Sheet Preview"
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        region = context.region
        hit = _state["frames"].get(region.as_pointer()) if is_on() and region is not None else None
        if hit is None:
            return {'PASS_THROUGH'}
        (fx0, fy0, fx1, fy1), (x0, y0), scale = hit
        mx, my = event.mouse_region_x, event.mouse_region_y
        if not (fx0 <= mx <= fx1 and fy0 <= my <= fy1):
            return {'PASS_THROUGH'}
        if event.value == 'DOUBLE_CLICK':
            _state["pos"] = None
            _state["size"] = 230.0
            region.tag_redraw()
            return {'FINISHED'}
        self.resize = mx >= fx1 - GRIP * scale and my >= fy1 - GRIP * scale
        self.start = (mx, my)
        self.pos0, self.size0, self.at0 = _state["pos"], _state["size"], (x0, y0)
        self.scale = scale
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            dx, dy = event.mouse_region_x - self.start[0], event.mouse_region_y - self.start[1]
            if self.resize:  # (the bottom left corner stays: the top right follows the mouse)
                _state["size"] = min(SIZE_MAX, max(SIZE_MIN, self.size0 + max(dx, dy) / self.scale))
            else:
                _state["pos"] = (self.at0[0] + dx, self.at0[1] + dy)
            context.region.tag_redraw()
        elif event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            return {'FINISHED'}
        elif event.type in {'ESC', 'RIGHTMOUSE'}:
            _state["pos"], _state["size"] = self.pos0, self.size0
            context.region.tag_redraw()
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


_keymaps = []


def _add_keymap():
    kc = bpy.context.window_manager.keyconfigs.addon if bpy.context.window_manager else None
    if kc is None:
        return
    km = kc.keymaps.new(name="3D View", space_type='VIEW_3D')
    for value in ('PRESS', 'DOUBLE_CLICK'):
        _keymaps.append((km, km.keymap_items.new(KEYOPS_OT_trim_preview_drag.bl_idname, 'LEFTMOUSE', value)))


# ---------------------------------------------------------------- on / off

def is_on():
    return _state["handle"] is not None


def show(context, on, trim=None):
    """Turn the preview on (showing `trim`, or whatever target() finds) or off."""
    if trim is not None:
        _state["target"] = trim.name
    _state["dirty"] = True
    wm = context.window_manager
    if wm is not None and hasattr(wm.keyops, "keyops_trim_preview") and wm.keyops.keyops_trim_preview != on:
        _state["busy"] = True  # the toggle's update calls show() again: skip that
        wm.keyops.keyops_trim_preview = on
        _state["busy"] = False
    if on and _state["handle"] is None and not bpy.app.background:
        # only the draw handler: it calls _listen() once there is a trim to preview
        _state["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw, (), 'WINDOW', 'POST_PIXEL')
    elif not on:
        _remove()
    _tag_views()


def _listen():
    """Follow the trim being previewed: its UVs (depsgraph), file loads and the redo panel's size (timer)."""
    if _state["listening"] or _state["handle"] is None:
        return
    _state["listening"] = True
    _state["dirty"] = True  # changes made while not listening were missed
    if mark_dirty not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(mark_dirty)
    if _on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load)
    if not bpy.app.timers.is_registered(_watch_hud):
        bpy.app.timers.register(_watch_hud, first_interval=0.25, persistent=True)


def _stop_listening(from_watcher=False):
    """Nothing to preview: remove the handlers and the watcher, and let go of the cached UVs and image."""
    _state["listening"] = False
    if mark_dirty in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(mark_dirty)
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    if not from_watcher and bpy.app.timers.is_registered(_watch_hud):
        bpy.app.timers.unregister(_watch_hud)  # (the watcher itself stops by returning None)
    _state["huds"].clear()
    _state["frames"].clear()
    _cache.update(key=None, fill=None, lines=None, texture=None, image=None, label="")


def _remove():
    if _state["handle"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_state["handle"], 'WINDOW')
        _state["handle"] = None
    _stop_listening()


def _on_toggle(self, context):
    if not _state["busy"]:
        show(context, self.keyops_trim_preview)


def register():
    bpy.utils.register_class(KEYOPS_OT_trim_preview_drag)
    _add_keymap()
    KeyOpsWindowProperties.keyops_trim_preview = bpy.props.BoolProperty(
        name="Trim Sheet Preview", default=True, update=_on_toggle,
        description="Show the trim sheet in the 3D View with the Edge Trim modifier's UVs on it, while the Modifiers tab "
                    "shows its Edge Trim modifier as the active one")
    if not bpy.app.background:  # (on by default: shown whenever the Modifiers tab shows a trim's modifier)
        bpy.app.timers.register(_start, first_interval=0.5)


def _start():
    wm = bpy.context.window_manager
    if wm is not None and getattr(wm.keyops, "keyops_trim_preview", False) and not is_on():
        show(bpy.context, True)
    return None


def unregister():
    if bpy.app.timers.is_registered(_start):
        bpy.app.timers.unregister(_start)
    for fn in (_load_texture, _collect):
        if bpy.app.timers.is_registered(fn):
            bpy.app.timers.unregister(fn)
    _remove()
    _thumbs.clear()  # GPU textures and read pixels are not kept after the add-on is disabled
    _jobs.clear()
    del KeyOpsWindowProperties.keyops_trim_preview
    for km, kmi in _keymaps:
        try:
            km.keymap_items.remove(kmi)
        except (ReferenceError, RuntimeError):
            pass
    _keymaps.clear()
    bpy.utils.unregister_class(KEYOPS_OT_trim_preview_drag)
