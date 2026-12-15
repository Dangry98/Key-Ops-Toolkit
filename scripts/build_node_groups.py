"""Build Key Ops' Geometry Nodes groups into resources/node_groups.blend (and newer per-version files).

Run in the OLDEST Blender the add-on supports (see blender_manifest.toml), so every newer Blender can read it:
    blender -b resources/node_groups.blend --python scripts/build_node_groups.py
and for each newer file in VERSIONED (at the bottom), in exactly that Blender version:
    blender-4.3 -b --factory-startup --python scripts/build_node_groups.py   -> resources/node_groups_4_3.blend
Each group is rebuilt from scratch (replacing an older copy of itself), given a fake user, and the file is
saved in place. Groups that aren't built here are left exactly as they are.
"""

import math

import bpy

TRIPLANAR = "Triplanar UV"


class G:
    """A tiny helper for wiring node groups from Python."""

    def __init__(self, tree):
        self.t = tree
        self.x = 0
        self.current = None
        self.stages = []  # stage names, in the order they were started
        self.stage_of = {}  # node name -> stage

    def stage(self, name):
        """Nodes made from here on belong to `name` (arrange() lays each stage out in its own frame)."""
        self.current = name
        if name not in self.stages:
            self.stages.append(name)

    def node(self, kind, x=None, y=0, **props):
        n = self.t.nodes.new(kind)
        n.location = (x if x is not None else self.x, y)
        for k, v in props.items():
            setattr(n, k, v)
        if self.current is not None:
            self.stage_of[n.name] = self.current
        return n

    def link(self, out, inp):
        if isinstance(out, (bool, int, float, tuple)):  # (a constant: folded, see switch())
            inp.default_value = out
            return
        self.t.links.new(out, inp)

    def math(self, op, a=None, b=None, x=0, y=0):
        n = self.node("ShaderNodeMath", x, y, operation=op)
        for i, v in enumerate((a, b)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            else:
                self.link(v, n.inputs[i])
        return n.outputs[0]

    def vmath(self, op, a=None, b=None, x=0, y=0):
        n = self.node("ShaderNodeVectorMath", x, y, operation=op)
        for i, v in enumerate((a, b)):
            if v is None:
                continue
            if isinstance(v, (tuple, list)):
                n.inputs[i].default_value = v
            else:
                self.link(v, n.inputs[i])
        return n.outputs[0] if op not in ('DOT_PRODUCT', 'LENGTH', 'DISTANCE') else n.outputs[1]

    def scale(self, v, factor, x=0, y=0):
        """Vector times a number (a float, or a socket)."""
        n = self.node("ShaderNodeVectorMath", x, y, operation='SCALE')
        self.link(v, n.inputs[0])
        if isinstance(factor, (int, float)):
            n.inputs["Scale"].default_value = factor
        else:
            self.link(factor, n.inputs["Scale"])
        return n.outputs[0]

    def switch(self, kind, cond, false, true, x=0, y=0):
        if isinstance(cond, bool):  # a fixed choice: no node
            return true if cond else false
        n = self.node("GeometryNodeSwitch", x, y, input_type=kind)
        self.link(cond, n.inputs[0])
        for sock, v in ((n.inputs[1], false), (n.inputs[2], true)):
            if hasattr(v, "is_output"):
                self.link(v, sock)
            else:
                sock.default_value = v
        return n.outputs[0]

    def compare(self, op, a, b, x=0, y=0):
        n = self.node("FunctionNodeCompare", x, y, data_type='FLOAT', operation=op)
        self.link(a, n.inputs[0])
        if isinstance(b, (int, float)):
            n.inputs[1].default_value = b
        else:
            self.link(b, n.inputs[1])
        return n.outputs[0]

    def boolean(self, op, a, b=None, x=0, y=0):
        # (fixed inputs folded: no node where the answer is known)
        if op == 'NOT' and isinstance(a, bool):
            return not a
        if isinstance(a, bool) and not isinstance(b, bool):
            a, b = b, a
        if isinstance(b, bool):
            if isinstance(a, bool):
                return {'AND': a and b, 'OR': a or b, 'XOR': a != b}[op]
            if op == 'AND':
                return a if b else False
            if op == 'OR':
                return True if b else a
            if op == 'XOR':
                return self.boolean('NOT', a, None, x, y) if b else a
        n = self.node("FunctionNodeBooleanMath", x, y, operation=op)
        self.link(a, n.inputs[0])
        if b is not None:
            self.link(b, n.inputs[1])
        return n.outputs[0]

    def sep(self, v, x=0, y=0):
        n = self.node("ShaderNodeSeparateXYZ", x, y)
        self.link(v, n.inputs[0])
        return n.outputs

    def capture(self, geo, items, domain='POINT', x=0, y=0):
        """Evaluate several fields together, once (one Capture Attribute with an item each): fields that share
        work (e.g. one lookup feeding many values) are computed one time instead of once per node that stores
        them. items: (name, attribute kind, field). Returns the geometry and the captured fields."""
        n = self.node("GeometryNodeCaptureAttribute", x, y, domain=domain)
        kinds = {'FLOAT_VECTOR': 'VECTOR', 'FLOAT': 'FLOAT', 'BOOLEAN': 'BOOLEAN', 'INT': 'INT'}
        for name, kind, _value in items:
            n.capture_items.new(kinds[kind], name)
        self.link(geo, n.inputs["Geometry"])
        for name, _kind, value in items:
            self.link(value, n.inputs[name])
        return n.outputs["Geometry"], [n.outputs[name] for name, _k, _v in items]

    def comb(self, a, b, c=0.0, x=0, y=0):
        n = self.node("ShaderNodeCombineXYZ", x, y)
        for i, v in enumerate((a, b, c)):
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            else:
                self.link(v, n.inputs[i])
        return n.outputs[0]


def arrange(g, tree, col_w=230, row_gap=24, stage_gap=200, max_rows=8):
    """Lay the node tree out readably: stages left to right, each in a labelled frame; inside a stage, its nodes in
    flow order (their longest path from the group input) filled into columns (at least `max_rows` tall), so each
    stage is a roughly square block."""
    nodes = [n for n in tree.nodes if n.bl_idname != 'NodeFrame']
    feeds = {n.name: [] for n in nodes}
    for link in tree.links:
        if link.to_node.name in feeds:
            feeds[link.to_node.name].append(link.from_node.name)
    depth = {}

    def depth_of(name):
        stack = [name]
        while stack:
            cur = stack[-1]
            if cur in depth:
                stack.pop()
                continue
            todo = [f for f in feeds.get(cur, ()) if f not in depth]
            if todo:
                stack.extend(todo)
                continue
            depth[cur] = 1 + max((depth[f] for f in feeds.get(cur, ())), default=-1)
            stack.pop()
        return depth[name]
    for n in nodes:
        depth_of(n.name)

    def height(n):  # a node's height isn't known without drawing it: estimated from its visible sockets
        rows = sum(1 for s in n.inputs if s.enabled and not s.hide) + sum(1 for s in n.outputs if s.enabled and not s.hide)
        return 70 + 24 * rows  # (header, an operation menu on most nodes, the sockets)

    # each stage's frame: a numbered title saying what it's for, coloured by kind (reading the source, building
    # the trim, keeping it on the surface, UVs, the result), its nodes inside it (move the frame, they come along)
    about = {
        "Source": ("reads the source mesh, in world space", (0.20, 0.30, 0.45)),
        "Edge data": ("each trimmed edge's faces and normals", (0.20, 0.30, 0.45)),
        "Chains": ("trimmed edges joined into chains, their weights", (0.20, 0.38, 0.30)),
        "Segments": ("each stretch of a chain once", (0.20, 0.38, 0.30)),
        "Ends and support": ("chain ends, how far the surface holds a flange", (0.45, 0.33, 0.18)),
        "Gizmos": ("viewport arrows for Width and Offset", (0.30, 0.30, 0.30)),
        "Profile": ("the L profile swept along the chains", (0.20, 0.38, 0.30)),
        "Flange offsets": ("where each flange goes: width, lift, mitres", (0.20, 0.38, 0.30)),
        "Keep above the surface": ("pushes the trim out to Offset everywhere", (0.45, 0.33, 0.18)),
        "UVs": ("the trim sheet strip, measured from the finished shape", (0.36, 0.25, 0.45)),
        "Finish": ("faces, shading, material, cleanup", (0.30, 0.30, 0.30)),
    }
    stages = list(g.stages) + ["Other"]
    by_stage = {name: [] for name in stages}
    for n in nodes:
        by_stage[g.stage_of.get(n.name, "Other")].append(n)
    x = 0.0
    number = 0
    for name in stages:
        members = by_stage[name]
        if not members:
            continue
        number += 1
        # in flow order (then as made, top to bottom), filled into columns of a few rows: a compact block that
        # reads left to right, instead of one column per step of a long chain
        members.sort(key=lambda n: (depth[n.name], -n.location.y))
        # (about as tall as wide: a node is ~150 px tall and a column 230 wide)
        per_col = max(max_rows, round(math.sqrt(len(members) * col_w / 150.0)))
        col, y, tallest, rows = 0, 0.0, 0.0, 0
        for n in members:
            h = height(n)
            if rows >= per_col:
                col, y, rows = col + 1, 0.0, 0
            n.location = (x + col * col_w, y)
            y -= h + row_gap
            rows += 1
            tallest = max(tallest, -y)
        width = (col + 1) * col_w
        what, colour = about.get(name, ("", (0.3, 0.3, 0.3)))
        frame = tree.nodes.new("NodeFrame")
        frame.label = f"{number}  {name}" + (f"  -  {what}" if what else "")
        frame.label_size = 28
        frame.use_custom_color = True
        frame.color = colour
        frame.shrink = True
        frame.location = (x - 40, 80)
        for n in members:
            # (a node in a frame is placed relative to it)
            here = n.location.copy()
            n.parent = frame
            n.location = (here.x - frame.location.x, here.y - frame.location.y)
        x += width + stage_gap
    for n in tree.nodes:
        n.select = False  # (opens with nothing selected)


SUBS = {}  # the nested node groups made in this build: name -> tree
SUB_PREFIX = ".Edge Trim "  # (a name starting with a dot: Blender keeps it out of the way in its lists)


def sub_group(name, ins, outs, body, desc=""):
    """A nested node group for a part used several times (once, however often it's used): `ins` and `outs` are
    (name, socket type) pairs; body(g, inputs) wires it with its own G and returns {output name: socket}."""
    full = SUB_PREFIX + name
    if full in SUBS:
        return SUBS[full]
    old = bpy.data.node_groups.get(full)
    if old is not None:
        bpy.data.node_groups.remove(old)
    tree = bpy.data.node_groups.new(full, 'GeometryNodeTree')
    tree.description = desc
    for n, kind in ins:
        socket(tree, n, kind)
    for n, kind in outs:
        socket(tree, n, kind, out=True)
    gg = G(tree)
    gg.stage(name)
    gi = gg.node("NodeGroupInput", -400, 0)
    go = gg.node("NodeGroupOutput", 400, 0)
    inputs = {s.name: gi.outputs[s.identifier] for s in tree.interface.items_tree
              if s.item_type == 'SOCKET' and s.in_out == 'INPUT'}
    result = body(gg, inputs)
    for s in tree.interface.items_tree:
        if s.item_type == 'SOCKET' and s.in_out == 'OUTPUT':
            gg.link(result[s.name], go.inputs[s.identifier])
    arrange(gg, tree, max_rows=6)
    SUBS[full] = tree
    return tree


def use(g, tree, values, x=0, y=0):
    """A Group node of nested group `tree` in `g`'s tree, its inputs from `values` (name: socket or constant); returns
    {output name: socket}."""
    n = g.node("GeometryNodeGroup", x, y)
    n.node_tree = tree
    for k, v in values.items():
        g.link(v, n.inputs[k])
    return {o.name: o for o in n.outputs}


def socket(tree, name, kind, default=None, panel=None, desc="", minv=None, maxv=None, subtype=None, out=False):
    s = tree.interface.new_socket(name=name, in_out='OUTPUT' if out else 'INPUT', socket_type=kind, parent=panel)
    s.description = desc
    if default is not None:
        s.default_value = default
    if minv is not None:
        s.min_value = minv
    if maxv is not None:
        s.max_value = maxv
    if subtype is not None and hasattr(s, "subtype"):
        try:
            s.subtype = subtype
        except (TypeError, AttributeError):
            pass
    return s


def build_triplanar():
    old = bpy.data.node_groups.get(TRIPLANAR)
    if old is not None:
        bpy.data.node_groups.remove(old)
    t = bpy.data.node_groups.new(TRIPLANAR, 'GeometryNodeTree')
    t.use_fake_user = True
    t.description = ("Box / triplanar UVs: each face gets the UVs of the axis it faces most, upright and never "
                     "mirrored on any side")
    if hasattr(t, "is_modifier"):
        t.is_modifier = True

    socket(t, "Geometry", 'NodeSocketGeometry', out=True)
    socket(t, "Geometry", 'NodeSocketGeometry')
    socket(t, "Selection", 'NodeSocketBool', True, desc="Faces that get the new UVs")
    socket(t, "UV Map", 'NodeSocketString', "UVMap", desc="The UV map to write")
    socket(t, "Texture Size", 'NodeSocketFloat', 1.0, desc="How many metres one UV tile covers", minv=0.0001,
           subtype='DISTANCE')
    socket(t, "Rotation", 'NodeSocketFloat', 0.0, desc="Turn the UVs on every side", subtype='ANGLE')
    p_space = t.interface.new_panel("Space", default_closed=False)
    socket(t, "World Scale", 'NodeSocketBool', True, p_space,
           "The texture keeps its size when the object is scaled (same texel density on every object)")
    socket(t, "World Rotation", 'NodeSocketBool', False, p_space,
           "Project along the world axes instead of the object's own (the texture stays put when the object turns)")
    socket(t, "World Offset", 'NodeSocketBool', False, p_space,
           "The texture stays put when the object moves, instead of moving with it")
    p_off = t.interface.new_panel("Offset", default_closed=True)
    socket(t, "Offset X", 'NodeSocketFloat', 0.0, p_off, "Slide the UVs along U")
    socket(t, "Offset Y", 'NodeSocketFloat', 0.0, p_off, "Slide the UVs along V")
    p_adv = t.interface.new_panel("Per Axis", default_closed=True)
    socket(t, "Axis Scale", 'NodeSocketVector', (1.0, 1.0, 1.0), p_adv,
           "Stretch the texture along the X, Y and Z axes separately")
    socket(t, "Rotation X", 'NodeSocketFloat', 0.0, p_adv, "Extra turn on the faces facing X", subtype='ANGLE')
    socket(t, "Rotation Y", 'NodeSocketFloat', 0.0, p_adv, "Extra turn on the faces facing Y", subtype='ANGLE')
    socket(t, "Rotation Z", 'NodeSocketFloat', 0.0, p_adv, "Extra turn on the faces facing Z (tops and bottoms)",
           subtype='ANGLE')

    g = G(t)
    gi = g.node("NodeGroupInput", -1400, 0)
    go = g.node("NodeGroupOutput", 1600, 0)
    I = {s.name: gi.outputs[s.identifier] for s in t.interface.items_tree
         if s.item_type == 'SOCKET' and s.in_out == 'INPUT'}

    selfobj = g.node("GeometryNodeSelfObject", -1400, -600)
    info = g.node("GeometryNodeObjectInfo", -1200, -600, transform_space='ORIGINAL')
    g.link(selfobj.outputs[0], info.inputs[0])
    loc, rot, scl = info.outputs["Location"], info.outputs["Rotation"], info.outputs["Scale"]

    pos = g.node("GeometryNodeInputPosition", -1200, 200).outputs[0]
    nrm_node = g.node("GeometryNodeInputNormal", -1200, -200)
    face_n = g.node("GeometryNodeFieldOnDomain", -1000, -200, domain='FACE', data_type='FLOAT_VECTOR')
    g.link(nrm_node.outputs[0], face_n.inputs[0])
    nrm = face_n.outputs[0]

    # positions in the chosen space
    p_scaled = g.switch('VECTOR', I["World Scale"], pos, g.vmath('MULTIPLY', pos, scl, -900, 300), -750, 300)
    rot_p = g.node("ShaderNodeVectorRotate", -600, 300, rotation_type='EULER_XYZ')
    g.link(p_scaled, rot_p.inputs["Vector"])
    g.link(rot, rot_p.inputs["Rotation"])
    p_rot = g.switch('VECTOR', I["World Rotation"], p_scaled, rot_p.outputs[0], -450, 300)
    p_world = g.switch('VECTOR', I["World Offset"], p_rot, g.vmath('ADD', p_rot, loc, -350, 400), -250, 300)
    # texture size and per-axis scale
    size_v = g.vmath('MULTIPLY', I["Axis Scale"], g.comb(I["Texture Size"], I["Texture Size"], I["Texture Size"], -400, 100), -250, 100)
    p = g.vmath('DIVIDE', p_world, size_v, -100, 300)

    # normals in the same space (non-uniform scale bends normals the inverse way)
    n_scaled = g.switch('VECTOR', I["World Scale"], nrm, g.vmath('NORMALIZE', g.vmath('DIVIDE', nrm, scl, -900, -300), None, -800, -300), -650, -300)
    rot_n = g.node("ShaderNodeVectorRotate", -500, -300, rotation_type='EULER_XYZ')
    g.link(n_scaled, rot_n.inputs["Vector"])
    g.link(rot, rot_n.inputs["Rotation"])
    n = g.switch('VECTOR', I["World Rotation"], n_scaled, rot_n.outputs[0], -350, -300)

    nx, ny, nz = g.sep(n, -200, -300)
    ax, ay, az = (g.math('ABSOLUTE', c, None, -50, -250 - 60 * i) for i, c in enumerate((nx, ny, nz)))
    is_x = g.boolean('AND', g.compare('GREATER_EQUAL', ax, ay, 100, -200), g.compare('GREATER_EQUAL', ax, az, 100, -260), 250, -220)
    is_y = g.boolean('AND', g.boolean('NOT', is_x, None, 250, -300), g.compare('GREATER_EQUAL', ay, az, 100, -340), 400, -300)
    sx = g.math('SIGN', nx, None, 100, -420)
    sy = g.math('SIGN', ny, None, 100, -480)
    sz = g.math('SIGN', nz, None, 100, -540)
    # a face exactly sideways along an axis has sign 0 in the others: count it as positive
    sx = g.switch('FLOAT', g.compare('EQUAL', sx, 0.0, 250, -420), sx, 1.0, 400, -420)
    sy = g.switch('FLOAT', g.compare('EQUAL', sy, 0.0, 250, -480), sy, 1.0, 400, -480)
    sz = g.switch('FLOAT', g.compare('EQUAL', sz, 0.0, 250, -540), sz, 1.0, 400, -540)

    px, py, pz = g.sep(p, 100, 300)
    # upright on every side, never mirrored: +X (y, z) -X (-y, z) +Y (-x, z) -Y (x, z) +Z (x, y) -Z (x, -y)
    uv_x = g.comb(g.math('MULTIPLY', py, sx, 300, 450), pz, 0.0, 500, 450)
    uv_y = g.comb(g.math('MULTIPLY', g.math('MULTIPLY', px, sy, 300, 350), -1.0, 400, 350), pz, 0.0, 500, 350)
    uv_z = g.comb(px, g.math('MULTIPLY', py, sz, 300, 250), 0.0, 500, 250)
    uv = g.switch('VECTOR', is_x, g.switch('VECTOR', is_y, uv_z, uv_y, 650, 330), uv_x, 800, 380)

    # rotation: the global angle plus the face's axis
    ang_axis = g.switch('FLOAT', is_x, g.switch('FLOAT', is_y, I["Rotation Z"], I["Rotation Y"], 650, 100), I["Rotation X"], 800, 100)
    ang = g.math('ADD', I["Rotation"], ang_axis, 950, 100)
    u, v, _w = g.sep(uv, 950, 380)
    c = g.math('COSINE', ang, None, 1100, 150)
    s_ = g.math('SINE', ang, None, 1100, 90)
    ru = g.math('SUBTRACT', g.math('MULTIPLY', u, c, 1200, 450), g.math('MULTIPLY', v, s_, 1200, 400), 1300, 430)
    rv = g.math('ADD', g.math('MULTIPLY', u, s_, 1200, 340), g.math('MULTIPLY', v, c, 1200, 290), 1300, 320)
    final = g.comb(g.math('ADD', ru, I["Offset X"], 1400, 430), g.math('ADD', rv, I["Offset Y"], 1400, 330), 0.0, 1500, 380)

    store = g.node("GeometryNodeStoreNamedAttribute", 1450, 0, data_type='FLOAT2', domain='CORNER')
    g.link(I["Geometry"], store.inputs["Geometry"])
    g.link(I["Selection"], store.inputs["Selection"])
    g.link(I["UV Map"], store.inputs["Name"])
    g.link(final, store.inputs["Value"])
    g.link(store.outputs[0], go.inputs[0])
    return t


EDGE_TRIM = "Edge Trim"
# "major.minor", raised in small steps (1.1, 1.2...) when the group changes, together with LIVE_VERSION in
# operators/edge_trim.py: files whose trims use an older build are offered an update. Stored on the group as the
# "keyops_version" custom property.
EDGE_TRIM_VERSION = "1.6"


def _build_id():
    """A fingerprint of this script (so of the groups it builds): stamped on the Edge Trim modifier group as keyops_build
    and written to resources/edge_trim_build.txt, so the add-on knows a file's group is an older build even when the
    version number wasn't raised (it then offers the update, as for an older version)."""
    import hashlib
    with open(__file__, "rb") as f:
        return hashlib.sha1(f.read()).hexdigest()[:12]


EDGE_TRIM_BUILD = _build_id()


def add_trim_gizmos(g, I, curve):
    """Blender 4.3+: arrows in the viewport for Width and Offset, at the trim's first point, each
    pointing the way its flange (or the gap) grows."""
    def at_start(field, kind, x, y):
        smp = g.node("GeometryNodeSampleIndex", x, y, data_type=kind, domain='POINT')
        g.link(curve, smp.inputs[0])
        g.link(field, smp.inputs["Value"])
        smp.inputs["Index"].default_value = 0
        return smp.outputs[0]

    def named(name, kind, x, y):
        n = g.node("GeometryNodeInputNamedAttribute", x, y, data_type=kind)
        n.inputs["Name"].default_value = name
        return n.outputs["Attribute"]
    x, y = 1400, -1800
    p0 = at_start(g.node("GeometryNodeInputPosition", x - 150, y).outputs[0], 'FLOAT_VECTOR', x, y)
    t0 = at_start(named("trim_tn", 'FLOAT_VECTOR', x - 150, y - 80), 'FLOAT_VECTOR', x, y - 80)
    n0 = at_start(named("trim_nn", 'FLOAT_VECTOR', x - 150, y - 160), 'FLOAT_VECTOR', x, y - 160)
    # the same frame as the profile (offset_for below)
    N = n0
    dA = at_start(named("trim_an", 'FLOAT_VECTOR', x - 150, y - 320), 'FLOAT_VECTOR', x, y - 320)
    lifted = g.vmath('ADD', p0, g.scale(N, I["Offset"], x + 800, y - 340), x + 900, y - 340)
    for k, (value, direction, pos, style, color) in enumerate((
            (I["Width"], dA, lifted, 'ARROW', 'PRIMARY'),
            (I["Offset"], N, p0, 'BOX', 'SECONDARY'))):
        gz = g.node("GeometryNodeGizmoLinear", x + 1100, y - 120 * k, draw_style=style, color_id=color)
        g.link(value, gz.inputs["Value"])
        g.link(pos, gz.inputs["Position"])
        g.link(direction, gz.inputs["Direction"])


def _held(g, S):
    """How wide a flange the surface holds up from a point: its end at full width (lifted by Offset) past an open
    border or a drop-off is that much further from the surface than Offset, and the flange is cut short by that
    much; or the flange lifts off the surface (it lies in a narrow face's plane, tilted from the face it runs over)
    and stops where it would float more than a little above it. 1e9: no limit."""
    src, here, d, h, widest, lift_abs = (S[k] for k in ("Source", "Point", "Direction", "Normal", "Width", "Lift"))
    yy = 0
    tip = g.vmath('ADD', here, g.vmath('ADD', g.scale(d, widest, 1450, yy), g.scale(h, lift_abs, 1450, yy - 30),
                                       1500, yy), 1550, yy)
    prox = g.node("GeometryNodeProximity", 1600, yy, target_element='FACES')
    g.link(src, prox.inputs[0])
    g.link(tip, prox.inputs["Sample Position"])
    # (only an end outside the surface counts: one that sinks into it, at an inside corner, just clips a little)
    face_n = g.node("GeometryNodeFieldOnDomain", domain='FACE', data_type='FLOAT_VECTOR')
    g.link(g.node("GeometryNodeInputNormal").outputs[0], face_n.inputs[0])
    sn = g.node("GeometryNodeSampleNearestSurface", data_type='FLOAT_VECTOR')
    g.link(src, sn.inputs["Mesh"])
    g.link(face_n.outputs[0], sn.inputs["Value"])
    g.link(tip, sn.inputs["Sample Position"])
    inside = g.compare('LESS_THAN', g.vmath('DOT_PRODUCT', g.vmath('SUBTRACT', tip, prox.outputs["Position"]),
                                            sn.outputs["Value"]), 0.0)
    gap = g.switch('FLOAT', inside, prox.outputs["Distance"], 0.0)
    over = g.math('SQRT', g.math('MAXIMUM', g.math('SUBTRACT', g.math('MULTIPLY', gap, gap, 1650, yy),
                                                           g.math('MULTIPLY', lift_abs, lift_abs, 1650, yy - 30),
                                                           1700, yy), 0.0, 1750, yy), None, 1800, yy)
    hangs = g.compare('GREATER_THAN', gap, g.math('MULTIPLY', lift_abs, 1.5, 1650, yy - 60), 1850, yy - 60)
    standing = g.compare('GREATER_THAN', g.math('ABSOLUTE', g.vmath('DOT_PRODUCT', d, h, 1650, yy - 90), None,
                                                1700, yy - 90), 0.9, 1750, yy - 90)
    # or it lifts off it (it lies in the plane of a narrow face beside the edge, a chamfer, tilted from the
    # face it runs over): its end rises steadily, so it stops where it would float more than a little above the
    # surface (twice Offset, or 2% of its width)
    rise = g.math('MAXIMUM', g.math('SUBTRACT', gap, lift_abs, 1650, yy - 150), 1e-9, 1700, yy - 150)
    float_ok = g.math('MAXIMUM', lift_abs, g.math('MULTIPLY', widest, S["Tolerance"], 1650, yy - 180), 1700, yy - 180)
    lifts = g.math('MULTIPLY', widest, g.math('DIVIDE', float_ok, rise, 1750, yy - 160), 1800, yy - 160)
    cut = g.math('MINIMUM', g.math('SUBTRACT', widest, over, 1850, yy), lifts, 1870, yy - 20)
    width = g.switch('FLOAT', g.boolean('AND', hangs, g.boolean('NOT', standing, None, 1800, yy - 90), 1850, yy - 75),
                     1e9, g.math('MAXIMUM', cut, g.math('MULTIPLY', widest, 0.05, 1850, yy - 120), 1900, yy),
                     1950, yy)  # (some width stays: no collapsed faces)
    # Runs In: whether a square flange end (Mitre Corners off) at a chain's end would run into the surface (as at an
    # inside corner, where the next face rises across it) or hang off it (the face ends before the square end's
    # corner). The square flange's outer corner is this same tip, so it reads the same two lookups (one probe for
    # both: the surface lookups are most of the modifier's time). That end is cut along the corner anyway
    behind = g.compare('LESS_THAN', g.vmath('DOT_PRODUCT', g.vmath('SUBTRACT', tip, prox.outputs["Position"], 1700, yy - 220),
                                            sn.outputs["Value"], 1750, yy - 220),
                       g.math('MULTIPLY', lift_abs, -0.25, 1750, yy - 230), 1800, yy - 220)
    close = g.compare('LESS_THAN', prox.outputs["Distance"], g.math('MULTIPLY', lift_abs, 0.5, 1700, yy - 250),
                      1800, yy - 250)
    # or hang off it: the face ends before the square end's corner (it meets the edge at less than 90 degrees): a
    # trim never sticks out past the surface
    off = g.compare('GREATER_THAN', prox.outputs["Distance"], g.math('MULTIPLY', lift_abs, 1.5, 1700, yy - 270),
                    1800, yy - 270)
    runs_in = g.boolean('OR', g.boolean('OR', behind, close, 1830, yy - 220), off, 1850, yy - 220)
    return {"Width": width, "Runs In": runs_in}


def _reach(g, S):
    """How far the solid goes under a face, away from the edge: a ray just under the face (0.1 mm), from a point a
    little in from the edge (Step In) along the flange, leaves the solid there (a thin plate: its thickness). A flange
    never runs past it (it would stick out into the air). Negative where it ends at a sharp fold (the face there
    turned Angle or more from the flange's own, as a thin plate's bottom past its side): another trim is there, and
    Fit Tight Spots shares the face with it. 1e9: the ray leaves nothing."""
    src, at, d, h, step_in, angle = (S[k] for k in ("Source", "Point", "Direction", "Normal", "Step In", "Angle"))
    start = g.vmath('ADD', at, g.vmath('SUBTRACT', g.scale(d, step_in), g.scale(h, 1e-4)))
    rc = g.node("GeometryNodeRaycast")
    g.link(src, rc.inputs["Target Geometry"])
    g.link(start, rc.inputs["Source Position"])
    g.link(d, rc.inputs["Ray Direction"])
    # (only as far as it can matter: a flange is never wider than Width, so a reach further than Length, which the
    # caller sets well past that, cuts nothing; a short ray is much quicker on a big mesh)
    g.link(S["Length"], rc.inputs["Ray Length"])
    sharp_exit = g.compare('LESS_THAN', g.vmath('DOT_PRODUCT', rc.outputs["Hit Normal"], h), g.math('COSINE', angle))
    dist = g.math('ADD', rc.outputs["Hit Distance"], step_in)
    signed = g.switch('FLOAT', sharp_exit, 1e9, g.math('MULTIPLY', dist, -1.0))
    # (a gentle bend, under Angle, doesn't stop a flange: it carries on over it, its width first; an end that floats
    # off too far is shortened later, see Pull In)
    return {"Reach": g.switch('FLOAT', rc.outputs["Is Hit"], 1e9, signed)}


def _pull_in(g, S):
    """Never stick out, one pass: a flange whose end floats off the surface is shortened towards its corner, every
    point of it alike, until its end is no more than a little above the surface (the other flange keeps its width;
    see the Keep above stage)."""
    mesh, src, steps = S["Mesh"], S["Source"], S["Steps"]
    I = {"Offset": S["Offset"], "Width": S["Width"]}
    X0 = 0

    def attr(name, kind, x, y):
        n = g.node("GeometryNodeInputNamedAttribute", x, y, data_type=kind)
        n.inputs["Name"].default_value = name
        return n.outputs["Attribute"]
    lift_abs2 = g.math('MAXIMUM', g.math('ABSOLUTE', I["Offset"], None, X0 + 2000, -2400), 1e-5, X0 + 2050, -2400)
    float_ok2 = g.math('MAXIMUM', lift_abs2, g.math('MULTIPLY', g.math('ABSOLUTE', I["Width"], None, X0 + 2000, -2440),
                                                    S["Tolerance"], X0 + 2050, -2440), X0 + 2100, -2420)
    pid_k = attr("trim_id", 'FLOAT', X0 + 2000, -2500)
    idx_k = g.node("GeometryNodeInputIndex", X0 + 2000, -2540).outputs[0]
    first_k = g.math('SUBTRACT', idx_k, pid_k, X0 + 2050, -2520)
    corner_k = g.math('ADD', first_k, steps, X0 + 2100, -2520)
    src_n_k = g.node("GeometryNodeFieldOnDomain", X0 + 2000, -2700, domain='FACE', data_type='FLOAT_VECTOR')
    g.link(g.node("GeometryNodeInputNormal", X0 + 1900, -2700).outputs[0], src_n_k.inputs[0])
    x = 0
    p_k = g.node("GeometryNodeInputPosition", x, -2650).outputs[0]
    # each point's height above the surface (signed: below it, negative), and the face's normal there
    sn_k = g.node("GeometryNodeSampleNearestSurface", x + 50, -2700, data_type='FLOAT_VECTOR')
    g.link(src, sn_k.inputs["Mesh"])
    g.link(src_n_k.outputs[0], sn_k.inputs["Value"])
    g.link(p_k, sn_k.inputs["Sample Position"])
    prox_k = g.node("GeometryNodeProximity", x + 50, -2750, target_element='FACES')
    g.link(src, prox_k.inputs[0])
    g.link(p_k, prox_k.inputs["Sample Position"])
    # (its distance from the surface, negative behind it: next to an edge two faces are equally near, and the one
    # whose normal comes back may be the other face, at an angle to the way the point is off the surface)
    behind_k = g.compare('LESS_THAN', g.vmath('DOT_PRODUCT', g.vmath('SUBTRACT', p_k, prox_k.outputs["Position"],
                                                                     x + 100, -2700),
                                              sn_k.outputs["Value"], x + 150, -2700), -1e-6, x + 200, -2700)
    h_k = g.switch('FLOAT', behind_k, prox_k.outputs["Distance"],
                   g.math('MULTIPLY', prox_k.outputs["Distance"], -1.0, x + 200, -2740), x + 250, -2720)

    def sample(field, kind, i, yy):
        n = g.node("GeometryNodeSampleIndex", x + 200, yy, data_type=kind, domain='POINT')
        g.link(mesh, n.inputs["Geometry"])
        g.link(field, n.inputs["Value"])
        g.link(i, n.inputs["Index"])
        return n.outputs[0]
    corner_p = sample(p_k, 'FLOAT_VECTOR', corner_k, -2780)
    # how much of its flange to keep (1: all) if this point is the flange's end, so the end isn't more than a little
    # above the surface: worked out once per point (captured), then read at the profile's two ends
    out_v = g.vmath('SUBTRACT', p_k, corner_p)
    mid_n = g.node("GeometryNodeSampleNearestSurface", data_type='FLOAT_VECTOR')
    g.link(src, mid_n.inputs["Mesh"])
    g.link(src_n_k.outputs[0], mid_n.inputs["Value"])
    g.link(g.vmath('ADD', corner_p, g.scale(out_v, 0.5)), mid_n.inputs["Sample Position"])
    # (the face under the flange's middle: a flange standing up has it at right angles)
    lying = g.compare('LESS_THAN', g.math('ABSOLUTE', g.vmath('DOT_PRODUCT', g.vmath('NORMALIZE', out_v),
                                                              mid_n.outputs["Value"])), 0.5)
    rise_k = g.math('SUBTRACT', h_k, lift_abs2)
    floats = g.boolean('AND', g.compare('GREATER_THAN', h_k, g.math('ADD', lift_abs2, float_ok2)), lying)
    own = g.switch('FLOAT', floats, 1.0, g.math('MAXIMUM', g.math('DIVIDE', float_ok2, g.math('MAXIMUM', rise_k, 1e-9)),
                                                0.05))  # (some of it stays: no collapsed faces)
    # (only read at the profile's two ends, so only worked out there: the surface lookups are most of the time)
    at_ends = g.boolean('OR', g.compare('LESS_THAN', pid_k, 0.5),
                        g.compare('GREATER_THAN', pid_k, g.math('SUBTRACT', g.math('MULTIPLY', steps, 2.0), 0.5)))
    st = g.node("GeometryNodeStoreNamedAttribute", x + 300, 200, data_type='FLOAT', domain='POINT')
    st.inputs["Name"].default_value = "trim_po"
    g.link(mesh, st.inputs["Geometry"])
    g.link(at_ends, st.inputs["Selection"])
    g.link(own, st.inputs["Value"])
    mesh = st.outputs[0]
    own_c = attr("trim_po", 'FLOAT', x + 250, -2650)
    # each flange by what its own end needs (the other side of the edge keeps its width)
    on_b = g.compare('GREATER_THAN', pid_k, steps)
    keep = g.switch('FLOAT', on_b, sample(own_c, 'FLOAT', first_k, -2700),
                    sample(own_c, 'FLOAT', g.math('ADD', first_k, g.math('MULTIPLY', steps, 2.0)), -2800))
    moved_k = g.vmath('ADD', corner_p, g.scale(g.vmath('SUBTRACT', p_k, corner_p), keep))
    pull = g.node("GeometryNodeSetPosition", x + 550, 200)
    g.link(mesh, pull.inputs["Geometry"])
    g.link(g.boolean('AND', g.compare('LESS_THAN', keep, 0.9999), g.compare('NOT_EQUAL', pid_k, steps)),
           pull.inputs["Selection"])
    g.link(moved_k, pull.inputs["Position"])
    mesh = pull.outputs[0]
    return {"Mesh": mesh}


def _keep_above(g, S):
    """Keep above the surface, one pass: any point closer to the source than Offset (or behind it, where a flange
    runs into neighbouring faces) moves out to Offset from the nearest point on it. Only the points in Selection are
    looked at (a point that a pass left where it was stays put in the next one too: it is checked once); the points
    this pass moves get trim_km set, for the next pass."""
    mesh, src, cand = S["Mesh"], S["Source"], S["Selection"]
    I = {"Offset": S["Offset"]}
    X0 = 0

    def attr(name, kind, x, y):
        n = g.node("GeometryNodeInputNamedAttribute", x, y, data_type=kind)
        n.inputs["Name"].default_value = name
        return n.outputs["Attribute"]

    def store(geo, name, kind, value, selection, x, y):
        n = g.node("GeometryNodeStoreNamedAttribute", x, y, data_type=kind, domain='POINT')
        n.inputs["Name"].default_value = name
        g.link(geo, n.inputs["Geometry"])
        g.link(selection, n.inputs["Selection"])
        g.link(value, n.inputs["Value"])
        return n.outputs[0]
    size = g.node("GeometryNodeAttributeDomainSize", X0 + 2300, -1100, component='MESH')
    g.link(src, size.inputs[0])
    has_faces = g.compare('GREATER_THAN', size.outputs["Face Count"], 0.5, X0 + 2450, -1100)
    src_face_n = g.node("GeometryNodeFieldOnDomain", X0 + 2300, -1200, domain='FACE', data_type='FLOAT_VECTOR')
    g.link(g.node("GeometryNodeInputNormal", X0 + 2150, -1200).outputs[0], src_face_n.inputs[0])
    lift_on = g.boolean('AND', has_faces, g.compare('GREATER_THAN', I["Offset"], 0.0, X0 + 2450, -1160), X0 + 2600, -1120)
    x = 0
    here_p = g.node("GeometryNodeInputPosition", x, -1300).outputs[0]
    prox = g.node("GeometryNodeProximity", x + 150, -1300, target_element='FACES')
    g.link(src, prox.inputs[0])
    g.link(here_p, prox.inputs["Sample Position"])
    sn = g.node("GeometryNodeSampleNearestSurface", x + 150, -1450, data_type='FLOAT_VECTOR')
    g.link(src, sn.inputs["Mesh"])
    g.link(src_face_n.outputs[0], sn.inputs["Value"])
    g.link(here_p, sn.inputs["Sample Position"])
    # the surface lookups once per point (they are most of the modifier's time), for the selected points only: the
    # nearest point, its distance and the face's normal there, kept together in one matrix attribute
    pq, pn = g.sep(prox.outputs["Position"], x + 250, -1300), g.sep(sn.outputs["Value"], x + 250, -1450)
    pack = g.node("FunctionNodeCombineMatrix", x + 350, -1350)
    for k in range(3):
        g.link(pq[k], pack.inputs[k])
        g.link(pn[k], pack.inputs[4 + k])
    g.link(prox.outputs["Distance"], pack.inputs[3])
    mesh = store(mesh, "trim_ka", 'FLOAT4X4', pack.outputs[0], cand, x + 450, 200)
    unpack = g.node("FunctionNodeSeparateMatrix", x + 500, -1350)
    g.link(attr("trim_ka", 'FLOAT4X4', x + 450, -1350), unpack.inputs[0])
    q = g.comb(unpack.outputs[0], unpack.outputs[1], unpack.outputs[2], x + 550, -1300)
    d = unpack.outputs[3]
    n = g.comb(unpack.outputs[4], unpack.outputs[5], unpack.outputs[6], x + 550, -1450)
    delta = g.vmath('SUBTRACT', here_p, q, x + 300, -1300)
    # inside or out: behind the nearest face, and a ray from the point first hits a face from behind (as from
    # inside a closed mesh). The ray settles the cases where the nearest face can't tell: next to a sharp edge two
    # faces are equally near, and the point can sit behind one of them while outside the mesh (cast only from points
    # behind their nearest face: in front of it, the point is outside whatever the ray finds)
    behind_nearest = g.compare('LESS_THAN', g.vmath('DOT_PRODUCT', delta, n, x + 400, -1350), -1e-6, x + 500, -1350)
    ray = (0.31, 0.57, 0.76)
    rc = g.node("GeometryNodeRaycast", x + 150, -1650)
    g.link(src, rc.inputs["Target Geometry"])
    g.link(here_p, rc.inputs["Source Position"])
    rc.inputs["Ray Direction"].default_value = ray
    rc.inputs["Ray Length"].default_value = 1e4
    hits_back = g.boolean('AND', rc.outputs["Is Hit"], g.compare(
        'GREATER_THAN', g.vmath('DOT_PRODUCT', rc.outputs["Hit Normal"], ray, x + 300, -1650), 0.0, x + 400, -1650),
        x + 500, -1650)
    mesh = store(mesh, "trim_kh", 'BOOLEAN', hits_back, g.boolean('AND', cand, behind_nearest, x + 550, -1600),
                 x + 600, 200)
    inside = g.boolean('AND', behind_nearest, attr("trim_kh", 'BOOLEAN', x + 550, -1650), x + 700, -1650)
    outside = g.boolean('NOT', inside, None, x + 750, -1350)
    # (at Offset within float noise is far enough: pushing such a point by the wrong face's normal, next to an edge,
    # would throw it well out)
    far = g.compare('GREATER_EQUAL', d, g.math('MULTIPLY', I["Offset"], 0.999, x + 350, -1420), x + 400, -1400)
    keep = g.boolean('OR', g.boolean('AND', outside, far, x + 550, -1400),
                     g.boolean('NOT', lift_on, None, x + 550, -1450), x + 650, -1400)
    # away from the nearest point; along the face normal when on the surface or behind it
    # (clearly away only: a point on the surface comes back with float noise, whose direction means nothing)
    away = g.boolean('AND', outside, g.compare('GREATER_THAN', d, g.math('MULTIPLY', I["Offset"], 0.25, x + 300, -1500),
                                               x + 400, -1480), x + 550, -1500)
    direction = g.switch('VECTOR', away, n, g.vmath('NORMALIZE', delta, None, x + 450, -1550), x + 650, -1500)
    moved_out = g.vmath('ADD', q, g.scale(direction, I["Offset"], x + 700, -1500), x + 800, -1450)
    # rather along the point's own lift, far enough to clear the nearest face's plane by Offset: the flange
    # stays parallel to its own face (a flange end overhanging the next face doesn't tilt its whole edge).
    # Only where that lift really leaves the face; a wall straight ahead takes the nearest face's normal
    lift_v = attr("trim_lift", 'FLOAT_VECTOR', x + 150, -1900)
    lift_dot = g.vmath('DOT_PRODUCT', lift_v, n, x + 300, -1900)
    # (its height: outside, its distance from the surface; the nearest face's normal may be the other face's, next
    # to an edge, at an angle to the way the point is off it)
    height = g.switch('FLOAT', inside, d, g.math('MULTIPLY', d, -1.0, x + 300, -2000), x + 400, -1950)
    travel = g.math('DIVIDE', g.math('SUBTRACT', I["Offset"], height, x + 500, -1950),
                    g.math('MAXIMUM', lift_dot, 0.25, x + 500, -1900), x + 600, -1920)
    moved_lift = g.vmath('ADD', here_p, g.scale(lift_v, travel, x + 700, -1920), x + 800, -1920)
    # in a narrow inside corner (the nearest face faces the point's own face): along the corner's bisector, as
    # far as it takes to clear the nearest face too (lifting off one face alone lands behind the other)
    bisector = g.vmath('NORMALIZE', g.vmath('ADD', lift_v, n, x + 300, -2100), None, x + 400, -2100)
    up_n = g.math('MAXIMUM', g.vmath('DOT_PRODUCT', bisector, n, x + 500, -2100), 0.05, x + 600, -2100)
    moved_wedge = g.vmath('ADD', here_p, g.scale(bisector, g.math('MINIMUM', g.math(
        'DIVIDE', g.math('SUBTRACT', I["Offset"], height, x + 500, -2150), up_n, x + 650, -2150),
        g.math('MULTIPLY', I["Offset"], 20.0, x + 600, -2200), x + 700, -2150), x + 750, -2120), x + 800, -2100)
    # (inside it only: at a sharp outside tip the two faces also face apart, but the point is out in the open)
    in_wedge = g.boolean('AND', g.compare('LESS_THAN', lift_dot, -0.3, x + 500, -2050), inside, x + 550, -2050)
    moved = g.switch('VECTOR', g.compare('GREATER_THAN', lift_dot, 0.25, x + 500, -1850),
                     g.switch('VECTOR', in_wedge, moved_out, moved_wedge, x + 850, -1700), moved_lift, x + 900, -1600)
    # (the points this pass moves, kept for the next pass: worked out before they move)
    mesh = store(mesh, "trim_km", 'BOOLEAN', g.boolean('AND', cand, g.boolean('NOT', keep, None, x + 750, -1400),
                                                      x + 800, -1400), True, x + 750, 200)
    push = g.node("GeometryNodeSetPosition", x + 850, 200)
    g.link(mesh, push.inputs["Geometry"])
    g.link(attr("trim_km", 'BOOLEAN', x + 800, -1450), push.inputs["Selection"])
    g.link(moved, push.inputs["Position"])
    mesh = push.outputs[0]
    return {"Mesh": mesh}


def _mitre_end(g, S):
    """At the end of a chain (a corner where it meets the face's next edge, or another trim), with Mitre Corners
    the flange's end is cut along the corner's bisector, like a picture frame's mitre (else it ends square): its width stays even (also on a skewed
    mesh), two trims meeting there don't overlap, and at a sharp corner it doesn't stick out past the next
    edge. Returns the direction to scale by the flange's width (straight across where there's no corner)."""
    d, e, must, end_in, at_end, end_seg, widest_all = (S[k] for k in (
        "Direction", "Next Edge", "Must", "End In", "At End", "End Length", "Width"))
    I = {"Mitre Corners": S["Mitre Corners"]}
    X0, yy = 0, 0
    bis_raw = g.vmath('ADD', e, end_in, X0 + 650, yy)
    bis = g.vmath('NORMALIZE', bis_raw, None, X0 + 700, yy)
    across = g.vmath('DOT_PRODUCT', bis, d, X0 + 750, yy)
    wanted = g.boolean('OR', I["Mitre Corners"], g.compare('GREATER_THAN', must, 0.5, X0 + 680, yy - 10), X0 + 700, yy - 10)
    mitred = g.boolean('AND', g.boolean('AND', g.compare('GREATER_THAN', at_end, 0.5, X0 + 700, yy - 30),
                                        wanted, X0 + 720, yy - 20),
                       g.boolean('AND', g.compare('GREATER_THAN', g.vmath('LENGTH', bis_raw, None, X0 + 700, yy - 60),
                                                  0.17, X0 + 750, yy - 60),
                                 g.compare('GREATER_THAN', across, 0.05, X0 + 750, yy - 90), X0 + 800, yy - 75),
                       X0 + 850, yy - 50)
    # (at most 5 widths along the bisector: a very sharp corner's flange narrows towards the tip)
    full = g.scale(bis, g.math('DIVIDE', 1.0, g.math('MAXIMUM', across, 0.2, X0 + 800, yy), X0 + 850, yy), X0 + 900, yy)
    # the mitre shifts the flange's end along the chain: by no more than 45% of the segment it sits on (a wide
    # flange on a short segment would fold back over it; a one-segment chain has an end at both of its ends):
    # towards a square end, its width across unchanged
    shift = g.math('ABSOLUTE', g.math('MULTIPLY', g.vmath('DOT_PRODUCT', full, end_in, X0 + 850, yy - 120),
                                      widest_all, X0 + 900, yy - 120), None, X0 + 950, yy - 120)
    share = g.math('MINIMUM', g.math('DIVIDE', g.math('MULTIPLY', end_seg, 0.45, X0 + 900, yy - 160),
                                     g.math('MAXIMUM', shift, 1e-9, X0 + 1000, yy - 160), X0 + 1050, yy - 160),
                   1.0, X0 + 1100, yy - 160)
    blended = g.vmath('ADD', d, g.scale(g.vmath('SUBTRACT', full, d, X0 + 1000, yy - 200), share, X0 + 1100, yy - 200),
                      X0 + 1150, yy - 200)
    return {"Direction": g.switch('VECTOR', mitred, d, blended, X0 + 1200, yy)}


def _flange_offset(g, S, MITRE_END):
    """This vertex's offset from the edge in one segment's frame (along flange A, the corner, along flange B).
    Each flange lies on the face beside the edge, at whatever angle the faces meet (DA, DB: the directions in
    those faces, HA, HB: their normals); Offset lifts each flange straight off the face under it. XA, XB: how far
    the solid goes under each face; a flange is cut short there."""
    F, DA, DB, HA, HB, XA, XB = (S[k] for k in ("Fold", "Dir A", "Dir B", "Normal A", "Normal B", "Reach A", "Reach B"))
    t_a, t_b, held_a, held_b, w_eff, end_a, end_b, sq_a, sq_b = (S[k] for k in (
        "Along A", "Along B", "Held A", "Held B", "Point Width", "End A", "End B", "Square A", "Square B"))
    end_in, at_end, end_seg = S["End In"], S["At End"], S["End Length"]
    I = {"Width": S["Width"], "Offset": S["Offset"], "Mitre Corners": S["Mitre Corners"]}
    widest_all = g.math('ABSOLUTE', I["Width"])
    X0, y = 0, 0
    dA, dB, ha, hb = DA, DB, HA, HB
    # the corner: Offset from both faces (where the two lifted planes meet). On a very sharp outside edge at
    # most 4 x Offset out (no spike); in a narrow inside corner (a V notch) as deep as it takes to clear both faces
    cos_ab = g.vmath('DOT_PRODUCT', ha, hb, X0 + 600, y - 280)
    floor = g.switch('FLOAT', g.compare('GREATER_THAN', F, 0.0, X0 + 600, y - 360), 0.125, 0.0025, X0 + 650, y - 360)
    corner = g.scale(g.vmath('ADD', ha, hb, X0 + 650, y - 300),
                     g.math('DIVIDE', 1.0, g.math('MAXIMUM', g.math('ADD', cos_ab, 1.0, X0 + 650, y - 340), floor,
                                                  X0 + 700, y - 340), X0 + 750, y - 340), X0 + 800, y - 300)
    lift_dir = g.switch('VECTOR', g.compare('GREATER_THAN', t_a, 0.0, X0 + 750, y - 380),
                        g.switch('VECTOR', g.compare('GREATER_THAN', t_b, 0.0, X0 + 750, y - 420), corner, hb,
                                 X0 + 850, y - 400), ha, X0 + 900, y - 380)
    lift = g.scale(lift_dir, I["Offset"], X0 + 1050, y - 420)
    # stop 2 Offsets short of where the solid ends, so the flange stays over its own face (clear of the next one)
    # (at most half of it, so a flange on a tiny face keeps some width)
    margin = g.math('MULTIPLY', g.math('ABSOLUTE', I["Offset"], None, X0 + 400, y - 540), 2.0, X0 + 450, y - 540)

    def short(x, yy):
        return g.math('SUBTRACT', x, g.math('MINIMUM', margin, g.math('MULTIPLY', x, 0.5, X0 + 500, yy - 20),
                                            X0 + 550, yy - 20), X0 + 600, yy)
    # (Fit Tight Spots, Angle mode: where the solid ends at a sharp fold, the edge there gets a trim too: half the
    # face each. XA / XB come negative there)
    fitting = S["Fitting"]

    def room(x, yy):
        halve = g.switch('FLOAT', g.boolean('AND', fitting, g.compare('LESS_THAN', x, 0.0, X0 + 420, yy - 30),
                                            X0 + 450, yy - 30), 1.0, 0.5, X0 + 480, yy - 30)
        return short(g.math('MULTIPLY', g.math('ABSOLUTE', x, None, X0 + 500, yy), halve, X0 + 550, yy), yy)
    xa = room(XA, y - 520)
    xb = room(XB, y - 560)
    # and no further than the surface under it goes (an open mesh's border, a drop-off: it would hang in the air)
    xa = g.math('MINIMUM', xa, held_a, X0 + 650, y - 520)
    xb = g.math('MINIMUM', xb, held_b, X0 + 650, y - 560)
    # no further than the solid goes
    wa = g.math('MINIMUM', w_eff, xa, X0 + 650, y - 520)
    wb = g.math('MINIMUM', w_eff, xb, X0 + 650, y - 560)
    ends = {"End In": end_in, "At End": at_end, "End Length": end_seg, "Width": widest_all,
            "Mitre Corners": I["Mitre Corners"]}
    a_dir = use(g, MITRE_END, {"Direction": dA, "Next Edge": end_a, "Must": sq_a, **ends}, X0 + 800, y - 800)["Direction"]
    b_dir = use(g, MITRE_END, {"Direction": dB, "Next Edge": end_b, "Must": sq_b, **ends}, X0 + 800, y - 880)["Direction"]
    a = g.scale(a_dir, g.math('MULTIPLY', wa, t_a, X0 + 850, y), X0 + 900, y)
    b = g.scale(b_dir, g.math('MULTIPLY', wb, t_b, X0 + 850, y - 60), X0 + 900, y - 60)
    o = g.vmath('ADD', a, b, X0 + 1100, y)  # the corner: neither

    def kept(w_eff, w, yy):  # the part of the flange kept (1: all), for its UVs
        safe = g.switch('FLOAT', g.compare('LESS_THAN', g.math('ABSOLUTE', w, None, X0 + 800, yy), 1e-9, X0 + 850, yy),
                        w, 1.0, X0 + 900, yy)
        return g.math('DIVIDE', w_eff, safe, X0 + 950, yy)
    return {"Offset": g.vmath('ADD', o, lift, X0 + 1200, y), "Lift": lift_dir, "Kept A": kept(wa, I["Width"], y - 640),
            "Kept B": kept(wb, I["Width"], y - 680)}


def _unfold(g, S):
    """No folds: where a trim bends tightly (the inside of a sharp turn, a fan of thin faces) a profile's flange can
    cross its neighbour's, and the faces between them fold over (the trim clips into itself). Each pair of
    neighbouring profiles along a trim is checked: where their flanges cross, both are shortened to a little short
    of the crossing (their ends stay in order along the trim, evenly spaced), each flange on its own."""
    mesh, steps = S["Mesh"], S["Steps"]

    def attr(name, kind):
        n = g.node("GeometryNodeInputNamedAttribute", data_type=kind)
        n.inputs["Name"].default_value = name
        return n.outputs["Attribute"]

    def sample(field, kind, i):
        n = g.node("GeometryNodeSampleIndex", data_type=kind, domain='POINT')
        g.link(mesh, n.inputs["Geometry"])
        g.link(field, n.inputs["Value"])
        g.link(i, n.inputs["Index"])
        return n.outputs[0]
    pos = g.node("GeometryNodeInputPosition").outputs[0]
    along_l = attr("trim_l", 'FLOAT')  # (how far along its chain: the next profile on the same trim has more)
    pid = attr("trim_id", 'FLOAT')
    first = g.math('SUBTRACT', g.node("GeometryNodeInputIndex").outputs[0], pid)
    size = g.math('ADD', g.math('MULTIPLY', steps, 2.0), 1.0)
    corner_i = g.math('ADD', first, steps)
    c0 = sample(pos, 'FLOAT_VECTOR', corner_i)
    l0 = sample(along_l, 'FLOAT', corner_i)
    keep = {0.0: None, 2.0: None}  # per flange (A, B): each side on its own
    for sign in (1.0, -1.0):
        other = g.math('ADD', first, g.math('MULTIPLY', size, sign))
        o_corner = g.math('ADD', other, steps)
        c1 = sample(pos, 'FLOAT_VECTOR', o_corner)
        l1 = sample(along_l, 'FLOAT', o_corner)
        same = g.boolean('AND', g.compare('GREATER_EQUAL', other, 0.0),
                         g.compare('GREATER_THAN', g.math('MULTIPLY', g.math('SUBTRACT', l1, l0), sign), 1e-7))
        a = g.vmath('SUBTRACT', c1, c0)
        aa = g.vmath('DOT_PRODUCT', a, a)
        for t in (0.0, 2.0):
            off = g.math('MULTIPLY', steps, t)
            d0 = g.vmath('SUBTRACT', sample(pos, 'FLOAT_VECTOR', g.math('ADD', first, off)), c0)
            d1 = g.vmath('SUBTRACT', sample(pos, 'FLOAT_VECTOR', g.math('ADD', other, off)), c1)
            # the two flanges' ends meet (in order along the trim) at this share of their length: crossed when
            # under 1
            closing = g.math('MULTIPLY', g.vmath('DOT_PRODUCT', g.vmath('SUBTRACT', d1, d0), a), -1.0)
            meet = g.math('DIVIDE', aa, g.math('MAXIMUM', closing, 1e-12))
            crossed = g.boolean('AND', same, g.compare('GREATER_THAN', closing, aa))
            f = g.switch('FLOAT', crossed, 1.0, g.math('MAXIMUM', g.math('MULTIPLY', meet, 0.9), 0.05))
            keep[t] = f if keep[t] is None else g.math('MINIMUM', keep[t], f)
    keep = g.switch('FLOAT', g.compare('GREATER_THAN', pid, steps), keep[0.0], keep[2.0])
    moved = g.vmath('ADD', c0, g.scale(g.vmath('SUBTRACT', pos, c0), keep))
    sp = g.node("GeometryNodeSetPosition")
    g.link(mesh, sp.inputs["Geometry"])
    g.link(g.boolean('AND', g.compare('LESS_THAN', keep, 0.9999), g.compare('NOT_EQUAL', pid, steps)),
           sp.inputs["Selection"])
    g.link(moved, sp.inputs["Position"])
    return {"Mesh": sp.outputs[0]}


def _follow(g, S):
    """Follow the surface: each flange point walks out from its corner along the surface, in a few steps, to as far
    as it was going (its share of the flange's length), each step landing back on the surface at Offset. On a flat
    face nothing changes; over a bend the flange wraps onto the next face instead of floating off it (the object's
    outline never changes; between the steps it may clip a little through an angular bend: Extra Edge Loops add
    points); past an open border it stops at the border. A flange standing up from a border is left as it is."""
    mesh, src, steps, lift = S["Mesh"], S["Source"], S["Steps"], S["Offset"]

    def attr(name, kind):
        n = g.node("GeometryNodeInputNamedAttribute", data_type=kind)
        n.inputs["Name"].default_value = name
        return n.outputs["Attribute"]

    def sample(field, kind, i):
        n = g.node("GeometryNodeSampleIndex", data_type=kind, domain='POINT')
        g.link(mesh, n.inputs["Geometry"])
        g.link(field, n.inputs["Value"])
        g.link(i, n.inputs["Index"])
        return n.outputs[0]
    face_n = g.node("GeometryNodeFieldOnDomain", domain='FACE', data_type='FLOAT_VECTOR')
    g.link(g.node("GeometryNodeInputNormal").outputs[0], face_n.inputs[0])

    def onto(x):
        """x moved onto the surface, Offset above it; and the surface's normal there."""
        prox = g.node("GeometryNodeProximity", target_element='FACES')
        g.link(src, prox.inputs[0])
        g.link(x, prox.inputs["Sample Position"])
        sn = g.node("GeometryNodeSampleNearestSurface", data_type='FLOAT_VECTOR')
        g.link(src, sn.inputs["Mesh"])
        g.link(face_n.outputs[0], sn.inputs["Value"])
        g.link(x, sn.inputs["Sample Position"])
        n = g.vmath('NORMALIZE', sn.outputs["Value"])
        # (already at Offset above the surface, as anywhere on a flat face: it stays exactly where it is; next to a
        # corner several faces are as near, and the one whose normal comes back may be another's)
        there = g.compare('LESS_THAN', g.math('ABSOLUTE', g.math('SUBTRACT', prox.outputs["Distance"], lift)),
                          g.math('MAXIMUM', g.math('MULTIPLY', g.math('ABSOLUTE', lift), 0.25), 1e-5))
        return g.switch('VECTOR', there, g.vmath('ADD', prox.outputs["Position"], g.scale(n, lift)), x), n
    pos = g.node("GeometryNodeInputPosition").outputs[0]
    pid = attr("trim_id", 'FLOAT')
    corner_i = g.math('ADD', g.math('SUBTRACT', g.node("GeometryNodeInputIndex").outputs[0], pid), steps)
    c = sample(pos, 'FLOAT_VECTOR', corner_i)
    v = g.vmath('SUBTRACT', pos, c)
    length = g.vmath('LENGTH', v)
    d = g.vmath('NORMALIZE', v)
    # (only a flange lying on the surface: one standing up from an open border has the face under its middle at
    # right angles to it)
    _q, mid_n = onto(g.vmath('ADD', c, g.scale(v, 0.5)))
    lying = g.compare('LESS_THAN', g.math('ABSOLUTE', g.vmath('DOT_PRODUCT', d, mid_n)), 0.5)
    step = g.math('MULTIPLY', length, 1.0 / FOLLOW_STEPS)
    q, heading = c, d
    for _k in range(FOLLOW_STEPS):
        nxt, n = onto(g.vmath('ADD', q, g.scale(heading, step)))
        # (on along the surface: the way the step went, flattened onto the surface there)
        went = g.vmath('SUBTRACT', nxt, q)
        flat = g.vmath('SUBTRACT', went, g.scale(n, g.vmath('DOT_PRODUCT', went, n)))
        heading = g.switch('VECTOR', g.compare('GREATER_THAN', g.vmath('LENGTH', flat), 1e-9), heading,
                           g.vmath('NORMALIZE', flat))
        q = nxt
    # (lying looked up only for the points that may move: not a profile's corner)
    walks = g.boolean('AND', g.compare('NOT_EQUAL', pid, steps), g.compare('GREATER_THAN', length, 1e-7))
    st = g.node("GeometryNodeStoreNamedAttribute", data_type='BOOLEAN', domain='POINT')
    st.inputs["Name"].default_value = "trim_fl"
    g.link(mesh, st.inputs["Geometry"])
    g.link(walks, st.inputs["Selection"])
    g.link(lying, st.inputs["Value"])
    sp = g.node("GeometryNodeSetPosition")
    g.link(st.outputs[0], sp.inputs["Geometry"])
    g.link(g.boolean('AND', attr("trim_fl", 'BOOLEAN'), walks), sp.inputs["Selection"])
    g.link(q, sp.inputs["Position"])
    return {"Mesh": sp.outputs[0]}


FOLLOW_STEPS = 4  # steps each flange point takes along the surface (more: closer over bends, slower)


def build_edge_trim(gizmos=False):
    """Live Make Edge Trim: reads the source object, takes the edges marked with a boolean edge attribute, and
    sweeps an L profile (two flanges) along them with trim-sheet UVs. Updates whenever the source changes.
    gizmos (Blender 4.3+): viewport arrows for Width and Offset."""
    old = bpy.data.node_groups.get(EDGE_TRIM)
    if old is not None:
        bpy.data.node_groups.remove(old)
    SUBS.clear()
    for ng in [ng for ng in bpy.data.node_groups if ng.name.startswith(SUB_PREFIX)]:
        bpy.data.node_groups.remove(ng)
    probe_ins = [("Source", 'NodeSocketGeometry'), ("Point", 'NodeSocketVector'), ("Direction", 'NodeSocketVector'),
                 ("Normal", 'NodeSocketVector'), ("Width", 'NodeSocketFloat'), ("Lift", 'NodeSocketFloat')]
    HELD = sub_group("Held", probe_ins + [("Tolerance", 'NodeSocketFloat')],
                     [("Width", 'NodeSocketFloat'), ("Runs In", 'NodeSocketBool')], _held,
                     "How wide a flange the surface under it holds up from a point (1e9: no limit), and whether a "
                     "square end there would run into the surface or hang off it")
    REACH = sub_group("Reach", [("Source", 'NodeSocketGeometry'), ("Point", 'NodeSocketVector'),
                                ("Direction", 'NodeSocketVector'), ("Normal", 'NodeSocketVector'),
                                ("Step In", 'NodeSocketFloat'), ("Angle", 'NodeSocketFloat'),
                                ("Length", 'NodeSocketFloat')],
                      [("Reach", 'NodeSocketFloat')], _reach,
                      "How far the solid goes under a face along a flange (negative: it ends at a sharp fold)")
    PULL_IN = sub_group("Pull In", [("Mesh", 'NodeSocketGeometry'), ("Source", 'NodeSocketGeometry'),
                                    ("Offset", 'NodeSocketFloat'), ("Width", 'NodeSocketFloat'), ("Steps", 'NodeSocketFloat'),
                                    ("Tolerance", 'NodeSocketFloat')],
                        [("Mesh", 'NodeSocketGeometry')], _pull_in,
                        "Never stick out: flanges whose ends float off the surface shortened towards their corners")
    KEEP_ABOVE = sub_group("Keep Above", [("Mesh", 'NodeSocketGeometry'), ("Source", 'NodeSocketGeometry'),
                                          ("Offset", 'NodeSocketFloat'), ("Selection", 'NodeSocketBool')],
                           [("Mesh", 'NodeSocketGeometry')], _keep_above,
                           "Points closer to the surface than Offset (or behind it) moved out to Offset")
    V, F_, B_ = 'NodeSocketVector', 'NodeSocketFloat', 'NodeSocketBool'
    MITRE_END = sub_group("Mitre End", [("Direction", V), ("Next Edge", V), ("Must", F_), ("End In", V),
                                        ("At End", F_), ("End Length", F_), ("Width", F_), ("Mitre Corners", B_)],
                          [("Direction", V)], _mitre_end,
                          "A flange's direction at a chain's end: along the corner's bisector where it's mitred")
    FLANGE_OFFSET = sub_group(
        "Flange Offset",
        [("Fold", F_), ("Dir A", V), ("Dir B", V), ("Normal A", V), ("Normal B", V), ("Reach A", F_), ("Reach B", F_),
         ("Along A", F_), ("Along B", F_), ("Held A", F_), ("Held B", F_), ("Point Width", F_), ("End A", V),
         ("End B", V), ("Square A", F_), ("Square B", F_), ("End In", V), ("At End", F_), ("End Length", F_),
         ("Width", F_), ("Offset", F_), ("Mitre Corners", B_), ("Fitting", B_)],
        [("Offset", V), ("Lift", V), ("Kept A", F_), ("Kept B", F_)],
        lambda gg, S: _flange_offset(gg, S, MITRE_END),
        "A profile point's offset from the edge in one segment's frame: each flange on its face, lifted by Offset, "
        "as wide as the surface holds, its end mitred at a corner")
    UNFOLD = sub_group("Unfold", [("Mesh", 'NodeSocketGeometry'), ("Steps", 'NodeSocketFloat')],
                       [("Mesh", 'NodeSocketGeometry')], _unfold,
                       "Neighbouring profiles whose flanges cross (a tight bend) shortened to just before the crossing")
    FOLLOW = sub_group("Follow Surface", [("Mesh", 'NodeSocketGeometry'), ("Source", 'NodeSocketGeometry'),
                                          ("Offset", 'NodeSocketFloat'), ("Steps", 'NodeSocketFloat')],
                       [("Mesh", 'NodeSocketGeometry')], _follow,
                       "Each flange point walks out along the surface: the flange wraps over bends instead of floating off")
    t = bpy.data.node_groups.new(EDGE_TRIM, 'GeometryNodeTree')
    t.use_fake_user = True
    t.description = (f"Key Ops Edge Trim modifier v{EDGE_TRIM_VERSION}: an L-shaped trim along marked or sharp edges "
                     "of another object, kept up to date as it changes")
    t["keyops_version"] = EDGE_TRIM_VERSION
    t["keyops_build"] = EDGE_TRIM_BUILD
    if hasattr(t, "is_modifier"):
        t.is_modifier = True
    socket(t, "Geometry", 'NodeSocketGeometry', out=True)
    socket(t, "Geometry", 'NodeSocketGeometry')
    socket(t, "Source", 'NodeSocketObject', desc="The object whose edges get the trim")
    mode = socket(t, "Mode", 'NodeSocketMenu', desc="Attribute: the edges marked by Edge Attribute. Angle: every "
                                                     "edge whose faces meet at Angle or more")
    socket(t, "Edge Attribute", 'NodeSocketString', "keyops_trim", desc="Edge attribute, 0 to 1, like a bevel weight: "
           "edges above 0 get the trim, and the value scales Width there (1: all of it). A true/false attribute works "
           "too, and so does bevel_weight_edge")
    socket(t, "Angle", 'NodeSocketFloat', math.radians(40.0), desc="Edges whose faces meet at this angle or more get "
           "the trim (Angle mode)", minv=0.0, maxv=math.pi, subtype='ANGLE')
    socket(t, "Width", 'NodeSocketFloat', 0.05, desc="Width of each flange, in metres (whatever the objects' scale)",
           minv=0.0, subtype='DISTANCE')
    socket(t, "Offset", 'NodeSocketFloat', 0.0002, desc="Gap between the trim and the surface", subtype='DISTANCE')
    socket(t, "Material", 'NodeSocketMaterial', desc="Material of the trim (the operator sets the source's)")
    # the trim sheet: Trim Count equal rows, one of them used
    p_uv = t.interface.new_panel("Trim Sheet", default_closed=False)
    socket(t, "Trim Count", 'NodeSocketInt', 8, p_uv, "How many trims the sheet has (equal rows)", minv=1, maxv=256)
    socket(t, "Trim Index", 'NodeSocketInt', 1, p_uv, "Which of the sheet's trims to use, counted from the top",
           minv=1, maxv=256)
    socket(t, "Length", 'NodeSocketMenu', None, p_uv, "Per Metre: the texture repeats UV per Metre times a metre. "
           "Fit to Sheet: each trim spans the sheet once. Keep Aspect: no stretching (square texels)")
    socket(t, "UV per Metre", 'NodeSocketFloat', 1.0, p_uv, "How often the texture repeats along the trim, per metre")
    socket(t, "UV Width", 'NodeSocketFloat', 1.0, p_uv, "How much of the strip the trim covers across (1: all of it), "
           "around the strip's middle: squeeze or widen the texture across the trim", minv=0.0)
    socket(t, "Offset X", 'NodeSocketFloat', 0.0, p_uv, "Move the trim's UVs left and right on the sheet")
    socket(t, "Offset Y", 'NodeSocketFloat', 0.0, p_uv, "Move the trim's UVs up and down on the sheet")
    socket(t, "Rotate 90°", 'NodeSocketBool', False, p_uv, "Turn the UVs a quarter turn (a sheet with vertical strips)")

    # Advanced, closed: what most trims never need
    p_adv = t.interface.new_panel("Advanced", default_closed=True)
    socket(t, "Extra Edge Loops", 'NodeSocketInt', 0, p_adv, "Edge loops across each flange, so a flange that runs "
           "past its face can bend over the surface beside it instead of cutting into it", minv=0, maxv=32)
    # Mitre Corners: where a trim ends at a corner (meeting the next edge's trim) its flanges are cut along the
    # corner's bisector like a picture frame; off (the default), they end square: plain rectangles that overlap
    socket(t, "Mitre Corners", 'NodeSocketBool', False, p_adv, "Cut the trims' ends where they meet at a corner along "
           "its bisector, like a picture frame (off: square ends, straight rectangles that overlap; an end that would "
           "stick out past the surface is cut anyway)")
    # Fit Tight Spots (Angle mode): where a face between two trimmed edges is narrower than two flanges, each flange
    # takes half of it, so the two trims meet instead of overlapping (an automatic weight, as Attribute mode's by hand)
    socket(t, "Fit Tight Spots", 'NodeSocketBool', True, p_adv, "Angle mode: where a face between two trimmed edges is "
           "too narrow for two whole flanges (a thin plate's side, a narrow strip), the trims there get narrower and "
           "meet halfway instead of overlapping")
    # Stick Out Tolerance: how far a flange's end may float off the surface (a share of Width) before the flange is
    # shortened: higher keeps the width over curved surfaces (an end may stand off a little), 0 is strict
    socket(t, "Stick Out Tolerance", 'NodeSocketFloat', 1.0, p_adv, "How far a flange's end may float off the "
           "surface, as a share of Width, before the flange is shortened (higher: wider trims, which may stand off a "
           "curved surface a little; 0: strict). Clipping into the surface doesn't shorten it (add Extra Edge Loops "
           "to clip less)", minv=0.0, maxv=1.0, subtype='FACTOR')
    # Connect Distance: trim points this close together are joined into one (where trims meet at a corner, ends that
    # nearly touch): after the UVs, which stay each face's own
    socket(t, "Connect Distance", 'NodeSocketFloat', 0.0, p_adv, "Join trim points closer together than this, so "
           "trims that nearly meet (at a corner, where separate trims touch) are connected (0: off). The UVs stay as "
           "they were", minv=0.0, subtype='DISTANCE')
    # Texture Aspect: set by the operator from the material's texture (Keep Aspect: square texels on a sheet that isn't
    # square); here to change by hand after switching materials
    socket(t, "Texture Aspect", 'NodeSocketFloat', 1.0, p_adv, "The trim sheet texture's width divided by its height, "
           "set automatically from the material's texture when the trim is made: Keep Aspect keeps the texels square "
           "on a sheet that isn't square", minv=0.01, maxv=100.0)
    # Exact (off by default): run the surface passes after the flanges are laid out (follow the surface over bends,
    # shorten ends that float off, unfold tight bends, keep above the surface). They cost more than half the time;
    # without them the flanges still lie on their faces, sized by what the surface holds up
    socket(t, "Exact", 'NodeSocketBool', False, p_adv, "Run the passes that follow the surface over bends and keep "
           "every point above it: the exact trim, about twice as slow. Off: quicker, but on curved or uneven surfaces "
           "a flange may stand off or clip into the surface a little")

    g = G(t)
    g.stage("Source")
    gi = g.node("NodeGroupInput", -1800, 0)
    go = g.node("NodeGroupOutput", 1900, 0)
    I = {s.name: gi.outputs[s.identifier] for s in t.interface.items_tree
         if s.item_type == 'SOCKET' and s.in_out == 'INPUT'}

    info = g.node("GeometryNodeObjectInfo", -1700, 200, transform_space='RELATIVE')
    g.link(I["Source"], info.inputs["Object"])
    # a mirrored source (negative scale, relative to the trim) comes in with its faces wound the other way, so its
    # normals point inside: turn them back. Mirrored = the transformed axes are left-handed (no determinant node
    # in 4.2)
    axes = []
    for k, axis in enumerate(((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))):
        td = g.node("FunctionNodeTransformDirection", -1700, 500 + 60 * k)
        td.inputs["Direction"].default_value = axis
        g.link(info.outputs["Transform"], td.inputs["Transform"])
        axes.append(td.outputs[0])
    det = g.vmath('DOT_PRODUCT', axes[0], g.vmath('CROSS_PRODUCT', axes[1], axes[2], -1550, 560), -1450, 560)
    # the trim is built in world space, so Width and Offset are metres whatever the trim object's own (or its
    # parent's) scale: the source comes in relative to the trim, goes out to the world here and back at the end
    me_info = g.node("GeometryNodeObjectInfo", -1700, 760, transform_space='ORIGINAL')
    g.link(g.node("GeometryNodeSelfObject", -1800, 760).outputs[0], me_info.inputs["Object"])
    to_world = me_info.outputs["Transform"]
    me_axes = []
    for k, axis in enumerate(((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))):
        td = g.node("FunctionNodeTransformDirection", -1600, 760 + 60 * k)
        td.inputs["Direction"].default_value = axis
        g.link(to_world, td.inputs["Transform"])
        me_axes.append(td.outputs[0])
    me_mirrored = g.compare('LESS_THAN', g.vmath('DOT_PRODUCT', me_axes[0], g.vmath('CROSS_PRODUCT', me_axes[1], me_axes[2],
                                                                                    -1500, 820), -1400, 820), 0.0, -1300, 820)
    unmirror = g.node("GeometryNodeFlipFaces", -1550, 200)
    g.link(info.outputs["Geometry"], unmirror.inputs["Mesh"])
    # (mirrored in the world: mirrored against the trim, or the trim itself mirrored)
    g.link(g.boolean('XOR', g.compare('LESS_THAN', det, 0.0, -1350, 560), me_mirrored, -1250, 600), unmirror.inputs["Selection"])
    world = g.node("GeometryNodeSetPosition", -1450, 200)
    g.link(unmirror.outputs[0], world.inputs["Geometry"])
    tp_w = g.node("FunctionNodeTransformPoint", -1550, 700)
    g.link(g.node("GeometryNodeInputPosition", -1650, 700).outputs[0], tp_w.inputs["Vector"])
    g.link(to_world, tp_w.inputs["Transform"])
    g.link(tp_w.outputs[0], world.inputs["Position"])
    src = world.outputs[0]
    # each edge's normal: the average of its faces' normals (Normal read on the edge domain)
    edge_n = g.node("GeometryNodeFieldOnDomain", -1500, -100, domain='EDGE', data_type='FLOAT_VECTOR')
    g.link(g.node("GeometryNodeInputNormal", -1650, -100).outputs[0], edge_n.inputs[0])
    st_n = g.node("GeometryNodeStoreNamedAttribute", -1350, 200, data_type='FLOAT_VECTOR', domain='EDGE')
    st_n.inputs["Name"].default_value = "trim_n"
    g.link(src, st_n.inputs["Geometry"])
    g.link(edge_n.outputs[0], st_n.inputs["Value"])
    # the edge attribute as a weight, 0 to 1 (like a bevel weight; true/false reads as 1/0): above 0 gets a trim
    marked = g.node("GeometryNodeInputNamedAttribute", -1350, -150, data_type='FLOAT')
    g.link(I["Edge Attribute"], marked.inputs["Name"])
    weight = g.math('MINIMUM', g.math('MAXIMUM', marked.outputs["Attribute"], 0.0, -1300, -120), 1.0, -1250, -120)
    marked_on = g.compare('GREATER_THAN', weight, 1e-4, -1250, -170)
    edge_angle = g.node("GeometryNodeInputMeshEdgeAngle", -1500, -250).outputs["Unsigned Angle"]
    sharp = g.compare('GREATER_EQUAL', edge_angle, I["Angle"], -1350, -250)
    # (one menu switch for the Mode menu: linked to two, Blender 5 can't tell the menu's items)
    by_angle = g.node("GeometryNodeMenuSwitch", -1250, -150, data_type='BOOLEAN')
    by_angle.enum_items[0].name = "Attribute"  # menu value 0: what v1 trims did
    by_angle.enum_items[1].name = "Angle"
    g.link(I["Mode"], by_angle.inputs["Menu"])
    by_angle.inputs["Attribute"].default_value = False
    by_angle.inputs["Angle"].default_value = True
    selected = g.switch('BOOLEAN', by_angle.outputs[0], marked_on, sharp, -1150, -150)
    # how much of Width each edge gets: its weight (Attribute mode), all of it (Angle mode)
    edge_w = g.switch('FLOAT', by_angle.outputs[0], weight, 1.0, -1150, -320)
    # each edge's two faces, exactly (from the topology, not by sampling the surface): their normals and centres,
    # and how many faces the edge has (2, 1 on a border, 0 for a wire edge)
    geo = st_n.outputs[0]
    g.stage("Edge data")
    face_count = g.node("GeometryNodeInputMeshEdgeNeighbors", -1500, -900).outputs["Face Count"]
    face_n = g.node("GeometryNodeInputNormal", -1500, -980).outputs[0]
    face_p = g.node("GeometryNodeInputPosition", -1500, -1040).outputs[0]
    per_face = {}
    for k in (0, 1):
        y0 = -1100 - 300 * k
        coe = g.node("GeometryNodeCornersOfEdge", -1450, y0)
        coe.inputs["Sort Index"].default_value = k
        foc = g.node("GeometryNodeFaceOfCorner", -1300, y0)
        g.link(coe.outputs["Corner Index"], foc.inputs["Corner Index"])
        smp = g.node("GeometryNodeSampleIndex", -1150, y0, data_type='FLOAT_VECTOR', domain='FACE')
        g.link(st_n.outputs[0], smp.inputs[0])
        g.link(face_n, smp.inputs["Value"])
        g.link(foc.outputs["Face Index"], smp.inputs["Index"])
        per_face["n" + str(k)] = smp.outputs[0]
        # into the face: the face's normal crossed with the edge as the face runs it (counter-clockwise), which
        # points inside the face even when the face is concave (its centre can lie outside it)
        ends = []
        for j, offset in enumerate((0, 1)):
            corner = coe.outputs["Corner Index"]
            if offset:
                oc = g.node("GeometryNodeOffsetCornerInFace", -1300, y0 - 120)
                g.link(corner, oc.inputs["Corner Index"])
                oc.inputs["Offset"].default_value = 1
                corner = oc.outputs["Corner Index"]
            voc = g.node("GeometryNodeVertexOfCorner", -1150, y0 - 60 - 60 * j)
            g.link(corner, voc.inputs["Corner Index"])
            sp = g.node("GeometryNodeSampleIndex", -1000, y0 - 60 - 60 * j, data_type='FLOAT_VECTOR', domain='POINT')
            g.link(st_n.outputs[0], sp.inputs[0])
            g.link(face_p, sp.inputs["Value"])
            g.link(voc.outputs["Vertex Index"], sp.inputs["Index"])
            ends.append(sp.outputs[0])
        run = g.vmath('SUBTRACT', ends[1], ends[0], -850, y0 - 90)
        per_face["i" + str(k)] = g.vmath('NORMALIZE', g.vmath('CROSS_PRODUCT', per_face["n" + str(k)], run, -750, y0),
                                         None, -650, y0)
        # the face's next edges at both ends of this one (from each end, along the face's border, away from this edge):
        # where a trim ends, a flange follows that edge rather than overshoot it at a sharp corner
        far = []
        for j, offset in enumerate((-1, 2)):
            oc = g.node("GeometryNodeOffsetCornerInFace", -1300, y0 - 180 - 60 * j)
            g.link(coe.outputs["Corner Index"], oc.inputs["Corner Index"])
            oc.inputs["Offset"].default_value = offset
            voc = g.node("GeometryNodeVertexOfCorner", -1150, y0 - 180 - 60 * j)
            g.link(oc.outputs["Corner Index"], voc.inputs["Corner Index"])
            sp = g.node("GeometryNodeSampleIndex", -1000, y0 - 180 - 60 * j, data_type='FLOAT_VECTOR', domain='POINT')
            g.link(st_n.outputs[0], sp.inputs[0])
            g.link(face_p, sp.inputs["Value"])
            g.link(voc.outputs["Vertex Index"], sp.inputs["Index"])
            far.append(sp.outputs[0])
        per_face["s" + str(k)] = ends[0]
        per_face["es" + str(k)] = g.vmath('NORMALIZE', g.vmath('SUBTRACT', far[0], ends[0], -850, y0 - 180), None, -750, y0 - 180)
        per_face["et" + str(k)] = g.vmath('NORMALIZE', g.vmath('SUBTRACT', far[1], ends[1], -850, y0 - 240), None, -750, y0 - 240)
    one = g.compare('LESS_THAN', face_count, 1.5, -1000, -1800)  # a border edge: its one face both times
    for name in ("n", "i", "s", "es", "et"):
        per_face[name + "1"] = g.switch('VECTOR', one, per_face[name + "1"], per_face[name + "0"], -900, -1800)
    edge_items = (("trim_n0", per_face["n0"], 'FLOAT_VECTOR'), ("trim_n1", per_face["n1"], 'FLOAT_VECTOR'),
                              ("trim_i0", per_face["i0"], 'FLOAT_VECTOR'), ("trim_i1", per_face["i1"], 'FLOAT_VECTOR'),
                              ("trim_s0", per_face["s0"], 'FLOAT_VECTOR'), ("trim_s1", per_face["s1"], 'FLOAT_VECTOR'),
                              ("trim_es0", per_face["es0"], 'FLOAT_VECTOR'), ("trim_es1", per_face["es1"], 'FLOAT_VECTOR'),
                              ("trim_et0", per_face["et0"], 'FLOAT_VECTOR'), ("trim_et1", per_face["et1"], 'FLOAT_VECTOR'),
                              ("trim_fc", face_count, 'FLOAT'))
    geo, edge_caps = g.capture(geo, [(name, kind, value) for name, value, kind in edge_items], 'EDGE', -1300, 600)
    for (name, _value, kind), value in zip(edge_items, edge_caps):
        st = g.node("GeometryNodeStoreNamedAttribute", -1250, 400, data_type=kind, domain='EDGE')
        st.inputs["Name"].default_value = name
        g.link(geo, st.inputs["Geometry"])
        g.link(value, st.inputs["Value"])
        geo = st.outputs[0]
    g.stage("Chains")
    sep = g.node("GeometryNodeSeparateGeometry", -1150, 200, domain='EDGE')
    g.link(geo, sep.inputs["Geometry"])
    g.link(selected, sep.inputs["Selection"])
    sel_geo = sep.outputs["Selection"]
    # each trim point's share of Width: the weights of its trimmed edges, averaged (a point between two weights
    # blends them)
    st_w = g.node("GeometryNodeStoreNamedAttribute", -1050, 200, data_type='FLOAT', domain='POINT')
    st_w.inputs["Name"].default_value = "trim_w"
    g.link(sel_geo, st_w.inputs["Geometry"])
    g.link(edge_w, st_w.inputs["Value"])
    m2c = g.node("GeometryNodeMeshToCurve", -950, 200)
    g.link(st_w.outputs[0], m2c.inputs["Mesh"])
    curve = m2c.outputs[0]

    # remember, per curve point, what the profile needs: position, normal, tangent, length along and total
    def store(geo, name, kind, value, x, y):
        n = g.node("GeometryNodeStoreNamedAttribute", x, y, data_type=kind, domain='POINT')
        n.inputs["Name"].default_value = name
        g.link(geo, n.inputs["Geometry"])
        g.link(value, n.inputs["Value"])
        return n.outputs[0]
    def attr_early(name, x, y):  # (a float attribute of the curve's points)
        n = g.node("GeometryNodeInputNamedAttribute", x, y, data_type='FLOAT')
        n.inputs["Name"].default_value = name
        return n.outputs["Attribute"]
    pos = g.node("GeometryNodeInputPosition", -900, -50).outputs[0]
    curve = store(curve, "trim_p", 'FLOAT_VECTOR', pos, -750, 200)
    spl = g.node("GeometryNodeSplineParameter", -600, -50)
    curve = store(curve, "trim_l", 'FLOAT', spl.outputs["Length"], -450, 200)
    slen = g.node("GeometryNodeSplineLength", -450, -50)
    curve = store(curve, "trim_len", 'FLOAT', slen.outputs["Length"], -300, 200)
    # closed loops (their UVs wrap round where the loop closes)
    cyclic = g.node("GeometryNodeInputSplineCyclic", -300, -100).outputs[0]
    curve = store(curve, "trim_cyc", 'FLOAT', g.switch('FLOAT', cyclic, 0.0, 1.0, -200, -100), -150, 200)

    # neighbours along the curve: previous / next point (none at the ends of an open chain)
    def neighbour(offset, y):
        n = g.node("GeometryNodeOffsetPointInCurve", -300, y)
        n.inputs["Offset"].default_value = offset
        smp = g.node("GeometryNodeSampleIndex", -150, y, data_type='FLOAT_VECTOR', domain='POINT')
        g.link(curve, smp.inputs[0])
        g.link(g.node("GeometryNodeInputPosition", -300, y - 80).outputs[0], smp.inputs["Value"])
        g.link(n.outputs["Point Index"], smp.inputs["Index"])
        return smp.outputs[0], n.outputs["Is Valid Offset"]
    p_prev, has_prev = neighbour(-1, -150)
    p_next, has_next = neighbour(1, -300)
    here = g.node("GeometryNodeInputPosition", -150, -450).outputs[0]
    n_attr = g.node("GeometryNodeInputNamedAttribute", -150, -520, data_type='FLOAT_VECTOR')
    n_attr.inputs["Name"].default_value = "trim_n"
    n_avg = g.vmath('NORMALIZE', n_attr.outputs["Attribute"], None, 0, -520)

    face_normal = g.node("GeometryNodeFieldOnDomain", -150, -700, domain='FACE', data_type='FLOAT_VECTOR')
    g.link(g.node("GeometryNodeInputNormal", -300, -700).outputs[0], face_normal.inputs[0])

    edges_geo = sel_geo  # the marked edges, with their face data

    def edge_value(name, kind, idx, x, y):
        attr = g.node("GeometryNodeInputNamedAttribute", x, y, data_type=kind)
        attr.inputs["Name"].default_value = name
        smp = g.node("GeometryNodeSampleIndex", x + 150, y, data_type=kind, domain='EDGE')
        g.link(edges_geo, smp.inputs[0])
        g.link(attr.outputs["Attribute"], smp.inputs["Value"])
        g.link(idx, smp.inputs["Index"])
        return smp.outputs[0]

    def seg_normal(a, b, y):
        """Segment a-b: its tangent, the edge normal, whether the edge is concave (fold +1) or convex (-1), and the
        directions lying in the two faces beside it, away from the edge (on the +side and on the -side). From the
        edge's own faces: exact, also next to narrow faces (a bevel)."""
        t = g.vmath('NORMALIZE', g.vmath('SUBTRACT', b, a, 0, y), None, 100, y)
        mid = g.scale(g.vmath('ADD', a, b, 200, y - 60), 0.5, 300, y - 60)
        near = g.node("GeometryNodeSampleNearest", 400, y - 60, domain='EDGE')
        g.link(edges_geo, near.inputs["Geometry"])
        g.link(mid, near.inputs["Sample Position"])
        idx = near.outputs["Index"]
        n0 = edge_value("trim_n0", 'FLOAT_VECTOR', idx, 550, y)
        n1 = edge_value("trim_n1", 'FLOAT_VECTOR', idx, 550, y - 60)
        i0 = edge_value("trim_i0", 'FLOAT_VECTOR', idx, 550, y - 120)
        i1 = edge_value("trim_i1", 'FLOAT_VECTOR', idx, 550, y - 180)
        fc = edge_value("trim_fc", 'FLOAT', idx, 550, y - 240)
        wire = g.compare('LESS_THAN', fc, 0.5, 800, y - 240)
        border = g.compare('LESS_THAN', fc, 1.5, 800, y - 280)
        n_sum = g.vmath('ADD', n0, n1, 800, y)
        navg0 = g.vmath('NORMALIZE', n_sum, None, 900, y)
        # two faces with opposite normals (flipped winding across the edge) cancel out: take the first one's
        navg0 = g.switch('VECTOR', g.compare('LESS_THAN', g.vmath('LENGTH', n_sum, None, 850, y + 60), 1e-3, 900, y + 60),
                         navg0, n0, 950, y)
        n = g.switch('VECTOR', wire, navg0, (0.0, 0.0, 1.0), 1000, y)
        side = g.vmath('NORMALIZE', g.vmath('CROSS_PRODUCT', t, n, 1000, y - 60), None, 1100, y - 60)
        # which face lies on the +side
        first_plus = g.compare('GREATER_THAN', g.vmath('DOT_PRODUCT', i0, side, 1200, y - 120), 0.0, 1300, y - 120)
        n_plus = g.switch('VECTOR', first_plus, n1, n0, 1400, y)
        d_plus = g.switch('VECTOR', first_plus, i1, i0, 1400, y - 80)
        d_minus = g.switch('VECTOR', first_plus, i0, i1, 1400, y - 120)
        # a border edge: the second flange stands up from its one face; a wire edge: upright
        d_minus = g.switch('VECTOR', border, d_minus, n, 2200, y - 160)
        d_plus = g.switch('VECTOR', wire, d_plus, side, 2200, y)
        concave = g.compare('LESS_THAN', g.vmath('DOT_PRODUCT', n_plus, side, 1500, y - 300), 0.0, 1600, y - 300)
        fold = g.switch('FLOAT', concave, -1.0, 1.0, 1700, y - 300)
        # the normals of the faces the flanges lie on (what each flange lifts along); a flange standing up from a
        # border, or on a wire edge, lifts along the edge normal
        h_minus = g.switch('VECTOR', border, g.switch('VECTOR', first_plus, n0, n1, 1400, y - 200), n, 2200, y - 220)
        h_plus = g.switch('VECTOR', wire, n_plus, n, 2200, y - 260)
        h_minus = g.switch('VECTOR', wire, h_minus, n, 2300, y - 220)
        # how far the solid goes under each face, away from the edge: a ray just under the face, along the flange,
        # leaves the solid there (a thin plate: its thickness). A flange never reaches past it (into the air)
        # (it starts a little in from the edge, 2% of Width, and 0.1 mm under the face: next to a sharp edge the
        # solid is thinner than that, and a ray starting outside it would measure nothing)
        step_in = g.math('ADD', g.math('MULTIPLY', g.math('ABSOLUTE', I["Width"], None, 2100, y - 520), 0.02, 2150, y - 520),
                         1e-4, 2200, y - 520)

        # (the ray goes only as far as a reach can matter: a flange is cut to at most Width, also after Fit Tight
        # Spots halves a reach and the 2 x Offset margin comes off it, so twice that is plenty)
        ray_len = g.math('ADD', g.math('MULTIPLY', g.math('ADD', g.math('ABSOLUTE', I["Width"], None, 2100, y - 560),
                                                         g.math('MULTIPLY', g.math('ABSOLUTE', I["Offset"], None,
                                                                                   2100, y - 600), 2.0, 2150, y - 600),
                                                         2200, y - 580), 4.0, 2250, y - 580), 1e-3, 2300, y - 580)

        def reach(d, h, k, at=None):
            return use(g, REACH, {"Source": src, "Point": mid if at is None else at, "Direction": d, "Normal": h,
                                  "Step In": step_in, "Angle": I["Angle"], "Length": ray_len},
                       2600, y - 400 - 60 * k)["Reach"]
        # measured in the middle and near each end of the segment (2% in) (a face narrowing towards one end, a trapezoid or a
        # triangle, holds less there): each end takes the nearer of its own and the middle's (signed: the closer one)
        near_a = g.vmath('ADD', g.scale(a, 0.98, 2200, y - 700), g.scale(b, 0.02, 2200, y - 730), 2250, y - 710)
        near_b = g.vmath('ADD', g.scale(a, 0.02, 2200, y - 760), g.scale(b, 0.98, 2200, y - 790), 2250, y - 770)

        def closer(p_, q_, yy):
            return g.switch('FLOAT', g.compare('LESS_THAN', g.math('ABSOLUTE', q_, None, 2850, yy),
                                               g.math('ABSOLUTE', p_, None, 2850, yy - 20), 2870, yy), p_, q_, 2890, yy)

        def reaches(d, h, k):
            return reach(d, h, k + 2, near_a), reach(d, h, k + 4, near_b)
        rp_a, rp_b = reaches(d_plus, h_plus, 0)
        rm_a, rm_b = reaches(d_minus, h_minus, 1)
        # a flange standing up from a border, or on a wire edge, has no face under it
        x_plus = g.switch('FLOAT', wire, rp_a, 1e9, 2900, y - 400)
        x_minus = g.switch('FLOAT', border, rm_a, 1e9, 2900, y - 460)
        x_plus_b = g.switch('FLOAT', wire, rp_b, 1e9, 2900, y - 430)
        x_minus_b = g.switch('FLOAT', border, rm_b, 1e9, 2900, y - 490)
        # each face's next edge at the segment's two ends (a, b); none where no face lies under the flange
        seg_len = g.vmath('LENGTH', g.vmath('SUBTRACT', b, a, 2300, y - 560), None, 2400, y - 560)
        nexts = {}
        for k in (0, 1):
            sk = edge_value(f"trim_s{k}", 'FLOAT_VECTOR', idx, 550, y - 600 - 200 * k)
            es = edge_value(f"trim_es{k}", 'FLOAT_VECTOR', idx, 550, y - 660 - 200 * k)
            et = edge_value(f"trim_et{k}", 'FLOAT_VECTOR', idx, 550, y - 720 - 200 * k)
            for end_name, X in (("a", a), ("b", b)):
                at_s = g.compare('LESS_THAN', g.vmath('DISTANCE', X, sk, 2500, y - 600 - 200 * k),
                                 g.math('MULTIPLY', seg_len, 0.5, 2500, y - 640), 2600, y - 600 - 200 * k)
                nexts[end_name + str(k)] = g.switch('VECTOR', at_s, et, es, 2700, y - 600 - 200 * k)
        zero_v = (0.0, 0.0, 0.0)
        e_plus = {e: g.switch('VECTOR', wire, g.switch('VECTOR', first_plus, nexts[e + "1"], nexts[e + "0"], 2800, y - 600),
                              zero_v, 2900, y - 600) for e in ("a", "b")}
        e_minus = {e: g.switch('VECTOR', border, g.switch('VECTOR', first_plus, nexts[e + "0"], nexts[e + "1"], 2800, y - 660),
                               zero_v, 2900, y - 660) for e in ("a", "b")}
        return (t, n, fold, d_plus, d_minus, h_plus, h_minus, x_plus, x_minus, e_plus["a"], e_plus["b"], e_minus["a"],
                e_minus["b"], x_plus_b, x_minus_b)

    g.stage("Segments")
    # each segment once: the one ahead of every point (here to the next point), kept on the point; the segment
    # behind a point is the one ahead of the point before it, read back from there (looking up the mesh edges twice
    # per point was most of the modifier's time)
    seg_kinds = ('FLOAT_VECTOR', 'FLOAT_VECTOR', 'FLOAT', 'FLOAT_VECTOR', 'FLOAT_VECTOR', 'FLOAT_VECTOR', 'FLOAT_VECTOR',
                 'FLOAT', 'FLOAT', 'FLOAT_VECTOR', 'FLOAT_VECTOR', 'FLOAT_VECTOR', 'FLOAT_VECTOR', 'FLOAT', 'FLOAT')
    seg_names = [f"trim_seg{k}" for k in range(len(seg_kinds))]
    curve, ahead_vals = g.capture(curve, list(zip(seg_names, seg_kinds, seg_normal(here, p_next, -1100))), 'POINT',
                                  1000, -1900)
    before = g.node("GeometryNodeOffsetPointInCurve", 1000, -2600)
    before.inputs["Offset"].default_value = -1
    behind_vals = []
    for k, (kind, val) in enumerate(zip(seg_kinds, ahead_vals)):
        smp = g.node("GeometryNodeSampleIndex", 1150, -2650 - 50 * k, data_type=kind, domain='POINT')
        g.link(curve, smp.inputs[0])
        g.link(val, smp.inputs["Value"])
        g.link(before.outputs["Point Index"], smp.inputs["Index"])
        behind_vals.append(smp.outputs[0])
    # (the segment behind ends here: its reach measured near its end; the one ahead starts here)
    (t_prev, n_prev, f_prev, a_prev, b_prev, ha_prev, hb_prev, _xa, _xb,
     _epa, epb_prev, _ema, emb_prev, xa_prev, xb_prev) = behind_vals
    (t_next, n_next, f_next, a_next, b_next, ha_next, hb_next, xa_next, xb_next,
     epa_next, _epb, ema_next, _emb, _xae, _xbe) = ahead_vals
    g.stage("Ends and support")
    # how wide a flange the surface under it holds up, at this point: its end (at full width, lifted by Offset) from
    # either segment is that much further from the surface than Offset past an open mesh's border or over a drop-off;
    # the flange is cut short by that much (it never hangs in the air past the surface)
    w_here = g.math('MULTIPLY', I["Width"], attr_early("trim_w", 1250, -2000), 1290, -2000)  # (Width x the edge's weight)
    widest = g.math('ABSOLUTE', w_here, None, 1300, -2000)
    lift_abs = g.math('MAXIMUM', g.math('ABSOLUTE', I["Offset"], None, 1300, -2080), 1e-5, 1400, -2080)

    def held(d, h, yy):
        return use(g, HELD, {"Source": src, "Point": here, "Direction": d, "Normal": h, "Width": widest,
                             "Lift": lift_abs, "Tolerance": I["Stick Out Tolerance"]}, 1600, yy)

    # (only the segments there are: at a chain's end there is no segment past it)
    # a square end (Mitre Corners off) that would run into the surface, as at an inside corner where the next face
    # rises across the flange's end, or hang off it: that end is cut along the corner's bisector anyway (square ends
    # may overlap other trims, but not go into the mesh or stick out of it). Probed where the square flange's outer
    # corner would be: the same probe as the width held up, so the one lookup gives both
    def held_both(d_prev, h_prev, d_next, h_next, yy):
        pp, pn = held(d_prev, h_prev, yy), held(d_next, h_next, yy - 100)
        hp = g.switch('FLOAT', has_prev, 1e9, pp["Width"], 1960, yy)
        hn = g.switch('FLOAT', has_next, 1e9, pn["Width"], 1960, yy - 100)
        # (at a chain's end only one segment is there: the one behind at its last point, ahead at its first)
        square = g.switch('FLOAT', g.switch('BOOLEAN', has_prev, pn["Runs In"], pp["Runs In"], 1950, yy - 150),
                          0.0, 1.0, 2000, yy - 150)
        return g.math('MINIMUM', hp, hn, 2000, yy - 50), square
    held_plus, sq_plus = held_both(a_prev, ha_prev, a_next, ha_next, -2150)
    held_minus, sq_minus = held_both(b_prev, hb_prev, b_next, hb_next, -2350)
    # (worked out together, once: each probe gives a width and a square end)
    probe_items = (("trim_hp", 'FLOAT', held_plus), ("trim_hm", 'FLOAT', held_minus), ("trim_sqa", 'FLOAT', sq_plus),
                   ("trim_sqb", 'FLOAT', sq_minus))
    curve, probe_vals = g.capture(curve, list(probe_items), 'POINT', 1300, -950)
    for (name, _kind, _value), val, yy in zip(probe_items, probe_vals, (-950, -1000, -1025, -1050)):
        curve = store(curve, name, 'FLOAT', val, 1350, yy)
    # an end of an open chain: the faces' next edges there, and the way into the chain
    end_ea = g.switch('VECTOR', has_prev, epa_next, epb_prev, 1150, -1640)
    end_eb = g.switch('VECTOR', has_prev, ema_next, emb_prev, 1150, -1700)
    end_in = g.switch('VECTOR', has_prev, t_next, g.scale(t_prev, -1.0, 1100, -1760), 1150, -1760)
    is_end = g.switch('FLOAT', g.boolean('AND', has_prev, has_next, 1100, -1820), 1.0, 0.0, 1150, -1820)
    # the segment an end sits on: how far its mitre may shift along the chain
    end_len = g.switch('FLOAT', has_prev, g.vmath('DISTANCE', here, p_next, 1050, -1880),
                       g.vmath('DISTANCE', here, p_prev, 1050, -1920), 1150, -1880)
    # an end of an open chain uses the one segment it has
    t_prev = g.switch('VECTOR', has_prev, t_next, t_prev, 1150, -800)
    n_prev = g.switch('VECTOR', has_prev, n_next, n_prev, 1150, -860)
    t_next = g.switch('VECTOR', has_next, t_prev, t_next, 1250, -1100)
    n_next = g.switch('VECTOR', has_next, n_prev, n_next, 1250, -1160)
    f_prev = g.switch('FLOAT', has_prev, f_next, f_prev, 1150, -920)
    f_next = g.switch('FLOAT', has_next, f_prev, f_next, 1250, -1220)
    a_prev = g.switch('VECTOR', has_prev, a_next, a_prev, 1150, -980)
    b_prev = g.switch('VECTOR', has_prev, b_next, b_prev, 1150, -1040)
    a_next = g.switch('VECTOR', has_next, a_prev, a_next, 1250, -1280)
    b_next = g.switch('VECTOR', has_next, b_prev, b_next, 1250, -1340)
    ha_prev = g.switch('VECTOR', has_prev, ha_next, ha_prev, 1150, -1400)
    hb_prev = g.switch('VECTOR', has_prev, hb_next, hb_prev, 1150, -1460)
    ha_next = g.switch('VECTOR', has_next, ha_prev, ha_next, 1250, -1400)
    hb_next = g.switch('VECTOR', has_next, hb_prev, hb_next, 1250, -1460)
    xa_prev = g.switch('FLOAT', has_prev, xa_next, xa_prev, 1150, -1520)
    xb_prev = g.switch('FLOAT', has_prev, xb_next, xb_prev, 1150, -1580)
    xa_next = g.switch('FLOAT', has_next, xa_prev, xa_next, 1250, -1520)
    xb_next = g.switch('FLOAT', has_next, xb_prev, xb_next, 1250, -1580)
    for name, val, y in (("trim_tp", t_prev, 150), ("trim_np", n_prev, 100), ("trim_tn", t_next, 50), ("trim_nn", n_next, 0)):
        curve = store(curve, name, 'FLOAT_VECTOR', val, 1350, y)
    for name, val, y in (("trim_fp", f_prev, -50), ("trim_fn", f_next, -100)):
        curve = store(curve, name, 'FLOAT', val, 1350, y)
    for name, val, y in (("trim_ap", a_prev, -150), ("trim_bp", b_prev, -200), ("trim_an", a_next, -250),
                         ("trim_bn", b_next, -300), ("trim_hap", ha_prev, -350), ("trim_hbp", hb_prev, -400),
                         ("trim_han", ha_next, -450), ("trim_hbn", hb_next, -500)):
        curve = store(curve, name, 'FLOAT_VECTOR', val, 1350, y)
    for name, val, y in (("trim_xap", xa_prev, -550), ("trim_xbp", xb_prev, -600), ("trim_xan", xa_next, -650),
                         ("trim_xbn", xb_next, -700)):
        curve = store(curve, name, 'FLOAT', val, 1350, y)
    for name, val, kind, y in (("trim_ea", end_ea, 'FLOAT_VECTOR', -750), ("trim_eb", end_eb, 'FLOAT_VECTOR', -800),
                               ("trim_ef", end_in, 'FLOAT_VECTOR', -850), ("trim_end", is_end, 'FLOAT', -900),
                               ("trim_el", end_len, 'FLOAT', -925)):
        curve = store(curve, name, kind, val, 1350, y)

    g.stage("Gizmos")
    if gizmos:
        add_trim_gizmos(g, I, curve)

    g.stage("Profile")
    # the profile: flange A end, its cuts, the corner, flange B's cuts, flange B end; numbered from 0. k points
    # per flange, so the corner is point k
    line = g.node("GeometryNodeCurvePrimitiveLine", -600, -1400)
    res = g.node("GeometryNodeResampleCurve", -450, -1400)
    steps = g.math('ADD', g.math('MAXIMUM', I["Extra Edge Loops"], 0.0, -750, -1500), 1.0, -650, -1500)  # k
    g.link(g.math('ADD', g.math('MULTIPLY', steps, 2.0, -600, -1550), 1.0, -500, -1550), res.inputs["Count"])
    g.link(line.outputs[0], res.inputs["Curve"])
    prof = store(res.outputs[0], "trim_id", 'FLOAT', g.node("GeometryNodeInputIndex", -450, -1550).outputs[0], -300, -1400)

    c2m = g.node("GeometryNodeCurveToMesh", 1500, 200)
    g.link(curve, c2m.inputs["Curve"])
    g.link(prof, c2m.inputs["Profile Curve"])
    mesh = c2m.outputs[0]

    def attr(name, kind, x, y):
        n = g.node("GeometryNodeInputNamedAttribute", x, y, data_type=kind)
        n.inputs["Name"].default_value = name
        return n.outputs["Attribute"]
    g.stage("Flange offsets")
    X0 = 1600
    P = attr("trim_p", 'FLOAT_VECTOR', X0, -200)
    pid = attr("trim_id", 'FLOAT', X0, -260)
    # how far along each flange this profile point is: 1 at its end, 0 at the corner (and on the other flange)
    t_a = g.math('MAXIMUM', g.math('DIVIDE', g.math('SUBTRACT', steps, pid, X0 + 50, -260), steps, X0 + 100, -260),
                 0.0, X0 + 150, -260)
    t_b = g.math('MAXIMUM', g.math('DIVIDE', g.math('SUBTRACT', pid, steps, X0 + 50, -320), steps, X0 + 100, -320),
                 0.0, X0 + 150, -320)

    end_a, end_b = attr("trim_ea", 'FLOAT_VECTOR', X0, -1000), attr("trim_eb", 'FLOAT_VECTOR', X0, -1040)
    end_in, at_end = attr("trim_ef", 'FLOAT_VECTOR', X0, -1080), attr("trim_end", 'FLOAT', X0, -1120)
    end_seg = attr("trim_el", 'FLOAT', X0, -1240)
    widest_all = g.math('ABSOLUTE', I["Width"], None, X0 - 100, -1280)
    sq_a, sq_b = attr("trim_sqa", 'FLOAT', X0, -1210), attr("trim_sqb", 'FLOAT', X0, -1220)
    held_a, held_b = attr("trim_hp", 'FLOAT', X0, -1160), attr("trim_hm", 'FLOAT', X0, -1200)
    # this point's width: Width x its edges' weight (Attribute mode; 1 in Angle mode)
    w_eff = g.math('MULTIPLY', I["Width"], attr("trim_w", 'FLOAT', X0, -1230), X0 + 50, -1230)

    def offset_for(F, DA, DB, HA, HB, XA, XB, y):
        """This point's offset from the edge in one segment's frame, with how it was lifted and the part of each
        flange kept (see the Flange Offset group)."""
        out = use(g, FLANGE_OFFSET, {
            "Fold": F, "Dir A": DA, "Dir B": DB, "Normal A": HA, "Normal B": HB, "Reach A": XA, "Reach B": XB,
            "Along A": t_a, "Along B": t_b, "Held A": held_a, "Held B": held_b, "Point Width": w_eff,
            "End A": end_a, "End B": end_b, "Square A": sq_a, "Square B": sq_b, "End In": end_in, "At End": at_end,
            "End Length": end_seg, "Width": I["Width"], "Offset": I["Offset"], "Mitre Corners": I["Mitre Corners"],
            "Fitting": g.boolean('AND', I["Fit Tight Spots"], by_angle.outputs[0], X0 + 400, y - 580)}, X0 + 900, y)
        return out["Offset"], out["Lift"], out["Kept A"], out["Kept B"]

    tp, np_ = attr("trim_tp", 'FLOAT_VECTOR', X0, -400), attr("trim_np", 'FLOAT_VECTOR', X0, -450)
    tn, nn = attr("trim_tn", 'FLOAT_VECTOR', X0, -700), attr("trim_nn", 'FLOAT_VECTOR', X0, -750)
    o_prev, l_prev, ka_prev, kb_prev = offset_for(
        attr("trim_fp", 'FLOAT', X0, -500), attr("trim_ap", 'FLOAT_VECTOR', X0, -540),
        attr("trim_bp", 'FLOAT_VECTOR', X0, -580), attr("trim_hap", 'FLOAT_VECTOR', X0, -600),
        attr("trim_hbp", 'FLOAT_VECTOR', X0, -620), attr("trim_xap", 'FLOAT', X0, -640), attr("trim_xbp", 'FLOAT', X0, -660), -400)
    o_next, l_next, ka_next, kb_next = offset_for(
        attr("trim_fn", 'FLOAT', X0, -800), attr("trim_an", 'FLOAT_VECTOR', X0, -840),
        attr("trim_bn", 'FLOAT_VECTOR', X0, -880), attr("trim_han", 'FLOAT_VECTOR', X0, -900),
        attr("trim_hbn", 'FLOAT_VECTOR', X0, -920), attr("trim_xan", 'FLOAT', X0, -940), attr("trim_xbn", 'FLOAT', X0, -960), -700)
    # mitre: where the previous segment's line through o_prev meets the next segment's line through o_next
    b_ = g.vmath('DOT_PRODUCT', tp, tn, X0 + 1300, -500)
    w0 = g.vmath('SUBTRACT', o_prev, o_next, X0 + 1300, -560)
    d_ = g.vmath('DOT_PRODUCT', tp, w0, X0 + 1400, -560)
    e_ = g.vmath('DOT_PRODUCT', tn, w0, X0 + 1400, -620)
    denom = g.math('SUBTRACT', 1.0, g.math('MULTIPLY', b_, b_, X0 + 1400, -500), X0 + 1500, -500)
    straight = g.compare('LESS_THAN', denom, 1e-4, X0 + 1600, -500)
    safe = g.math('MAXIMUM', denom, 1e-4, X0 + 1600, -440)
    tpar = g.math('DIVIDE', g.math('SUBTRACT', g.math('MULTIPLY', b_, e_, X0 + 1500, -620), d_, X0 + 1600, -620), safe, X0 + 1700, -600)
    spar = g.math('DIVIDE', g.math('SUBTRACT', e_, g.math('MULTIPLY', b_, d_, X0 + 1500, -700), X0 + 1600, -700), safe, X0 + 1700, -700)
    m1 = g.vmath('ADD', o_prev, g.scale(tp, tpar, X0 + 1800, -600), X0 + 1900, -600)
    m2 = g.vmath('ADD', o_next, g.scale(tn, spar, X0 + 1800, -700), X0 + 1900, -700)
    # the two lines can pass each other (the flanges of the two segments lie on faces that aren't flat to each other,
    # e.g. where a loop turns onto a bevel's corner). Their midpoint, unless it would sink under one flange's plane:
    # then the point on one of the lines that sits on or above both
    below1 = g.math('MINIMUM', g.vmath('DOT_PRODUCT', g.vmath('SUBTRACT', m1, o_next, X0 + 1950, -760), l_next,
                                       X0 + 2000, -760), 0.0, X0 + 2050, -760)
    below2 = g.math('MINIMUM', g.vmath('DOT_PRODUCT', g.vmath('SUBTRACT', m2, o_prev, X0 + 1950, -800), l_prev,
                                       X0 + 2000, -800), 0.0, X0 + 2050, -800)
    side = g.switch('VECTOR', g.compare('GREATER_EQUAL', below1, below2, X0 + 2100, -780), m2, m1, X0 + 2150, -700)
    middle = g.scale(g.vmath('ADD', m1, m2, X0 + 2000, -650), 0.5, X0 + 2050, -650)
    sinks = g.compare('LESS_THAN', g.math('MINIMUM',
                                          g.vmath('DOT_PRODUCT', g.vmath('SUBTRACT', middle, o_prev, X0 + 2050, -840), l_prev,
                                                  X0 + 2100, -840),
                                          g.vmath('DOT_PRODUCT', g.vmath('SUBTRACT', middle, o_next, X0 + 2050, -880), l_next,
                                                  X0 + 2100, -880), X0 + 2150, -860),
                   g.math('MULTIPLY', g.math('ABSOLUTE', I["Offset"], None, X0 + 2100, -920), -0.5, X0 + 2150, -920),
                   X0 + 2200, -860)
    # (more than half the gap: with no gap, Offset 0, the trim lies on the surface and the midpoint is the closest)
    sinks = g.boolean('AND', sinks, g.compare('GREATER_THAN', I["Offset"], 0.0, X0 + 2200, -920), X0 + 2250, -880)
    mitre = g.switch('VECTOR', sinks, middle, side, X0 + 2250, -650)
    avg = g.scale(g.vmath('ADD', o_prev, o_next, X0 + 2000, -500), 0.5, X0 + 2100, -500)
    # at a sharp turn the mitre runs far out: no further past the average than the point's own offset from the edge
    # (a right angle needs 0.71 of it): a flange's outer edge may go out by a width, its corner only by its lift
    limit = g.math('ADD', g.math('MAXIMUM', g.vmath('LENGTH', o_prev, None, X0 + 2000, -800),
                                 g.vmath('LENGTH', o_next, None, X0 + 2000, -840), X0 + 2050, -820), 1e-6, X0 + 2150, -840)
    excess = g.vmath('SUBTRACT', mitre, avg, X0 + 2150, -720)
    capped = g.vmath('ADD', avg, g.scale(g.vmath('NORMALIZE', excess, None, X0 + 2200, -720),
                                         g.math('MINIMUM', g.vmath('LENGTH', excess, None, X0 + 2200, -780), limit,
                                                X0 + 2250, -800), X0 + 2300, -740), X0 + 2350, -700)
    off = g.switch('VECTOR', straight, capped, avg, X0 + 2200, -550)
    # all that the two segments' frames give each point, worked out together, once: the offset, which way it was
    # lifted (the push below moves along it, so a flange stays parallel to its face)
    along = g.vmath('NORMALIZE', g.vmath('ADD', tp, tn, X0 + 2200, -620), None, X0 + 2250, -620)
    mesh, (cap_off, cap_al, cap_lift) = g.capture(mesh, [
        ("off", 'FLOAT_VECTOR', off),
        # which way the trim runs here: the UVs measure each point's place across and along the trim from where it
        # ends up, so the texture keeps its size wherever a flange is cut short or a mitre moves a point
        ("al", 'FLOAT_VECTOR', along),
        ("lift", 'FLOAT_VECTOR', g.vmath('NORMALIZE', g.vmath('ADD', l_prev, l_next, X0 + 2300, -380), None, X0 + 2400, -380)),
    ], 'POINT', X0 + 2250, 200)
    setp = g.node("GeometryNodeSetPosition", X0 + 2300, 200)
    g.link(mesh, setp.inputs["Geometry"])
    g.link(g.vmath('ADD', P, cap_off, X0 + 2300, -300), setp.inputs["Position"])
    mesh = setp.outputs[0]
    for name, val, kind in (("trim_lift", cap_lift, 'FLOAT_VECTOR'), ("trim_al", cap_al, 'FLOAT_VECTOR')):
        st = g.node("GeometryNodeStoreNamedAttribute", X0 + 2450, 200, data_type=kind, domain='POINT')
        st.inputs["Name"].default_value = name
        g.link(mesh, st.inputs["Geometry"])
        g.link(val, st.inputs["Value"])
        mesh = st.outputs[0]

    g.stage("Keep above the surface")
    # never stick out: a flange whose end floats off the surface (it runs on past where the surface curves or falls
    # away, a mitred end out along the corner's bisector, a flange tilted from the face it runs over) is shortened
    # towards its corner, every point of it alike (it stays straight), until its end is no more than a little above
    # the surface (twice Offset, or 2% of Width). Its height above the surface taken as growing steadily from the
    # corner out; three times, as the surface may fall away faster than that. A flange standing up from an open border, and
    # an end behind the surface (the push below takes that), are left as they are
    # follow the surface: each flange point walks out along it (the flange wraps over a bend instead of floating
    # off: the object's outline never changes), then anything still floating is shortened (once)
    laid_out = mesh  # (Exact off: straight on from here, see the switch after these passes)
    mesh = use(g, FOLLOW, {"Mesh": mesh, "Source": src, "Offset": I["Offset"], "Steps": steps}, X0 + 2100, 200)["Mesh"]
    mesh = use(g, PULL_IN, {"Mesh": mesh, "Source": src, "Offset": I["Offset"], "Width": I["Width"],
                            "Steps": steps, "Tolerance": I["Stick Out Tolerance"]}, X0 + 2200, 200)["Mesh"]
    # and no folds: flanges crossing their neighbours' at a tight bend shortened to just before the crossing
    mesh = use(g, UNFOLD, {"Mesh": mesh, "Steps": steps}, X0 + 3100, 200)["Mesh"]
    # keep above the surface: any point closer to the source than Offset (or behind it, where a flange runs into
    # neighbouring faces) moves out to Offset from the nearest point on it. Twice, for inside corners (the second
    # time only the points the first one moved: the others stay where they were)
    for k in range(2):
        mesh = use(g, KEEP_ABOVE, {"Mesh": mesh, "Source": src, "Offset": I["Offset"],
                                   "Selection": True if k == 0 else attr("trim_km", 'BOOLEAN', X0 + 3300, -100)},
                   X0 + 3200 + 300 * k, 200)["Mesh"]
    # Exact off: the laid-out flanges as they are. (A geometry switch only works out the side it picks, so none of
    # the passes above run)
    mesh = g.switch('GEOMETRY', I["Exact"], laid_out, mesh, X0 + 3800, 200)

    g.stage("UVs")
    # UVs: V by profile point (split at the corner by flange width), U by length along the trim; on a closed
    # loop, the face that wraps round gets the full length added on its start corners
    wa = g.math('ABSOLUTE', I["Width"], None, 300, -700)
    wb = wa
    frac = g.math('DIVIDE', wa, g.math('MAXIMUM', g.math('ADD', wa, wb, 450, -730), 1e-9, 550, -730), 650, -720)
    # the V range: trim Trim Index of Trim Count equal rows, counted from the top of the sheet
    rows = g.math('MAXIMUM', I["Trim Count"], 1.0, 100, -1100)
    row = g.math('MINIMUM', g.math('MAXIMUM', I["Trim Index"], 1.0, 100, -1160), rows, 200, -1160)
    v_lo = g.math('SUBTRACT', 1.0, g.math('DIVIDE', row, rows, 300, -1120), 400, -1120)
    v_hi = g.math('SUBTRACT', 1.0, g.math('DIVIDE', g.math('SUBTRACT', row, 1.0, 250, -1180), rows, 300, -1180),
                  400, -1180)
    # UV Width: around the strip's middle
    v_mid = g.math('MULTIPLY', g.math('ADD', v_lo, v_hi, 550, -1300), 0.5, 600, -1300)
    v_half = g.math('MULTIPLY', g.math('MULTIPLY', g.math('SUBTRACT', v_hi, v_lo, 550, -1340), 0.5, 600, -1340),
                    I["UV Width"], 650, -1340)
    v_lo = g.math('SUBTRACT', v_mid, v_half, 700, -1300)
    v_hi = g.math('ADD', v_mid, v_half, 700, -1340)
    v_corner = g.math('ADD', v_lo, g.math('MULTIPLY', g.math('SUBTRACT', v_hi, v_lo, 650, -800), frac, 750, -780), 850, -760)
    # where each point ended up on its profile (the profiles' points come one profile after another, the corner
    # in the middle): across the trim, how far out on its flange it is, so a flange cut short or pushed shows the
    # part of its strip from the corner out and the texture keeps its size; along it, how far a mitre moved it
    pos = g.node("GeometryNodeInputPosition", 300, -560).outputs[0]
    pid_uv = attr("trim_id", 'FLOAT', 300, -600)
    corner_i = g.math('ADD', g.math('SUBTRACT', g.node("GeometryNodeInputIndex", 300, -640).outputs[0], pid_uv, 400, -620),
                      steps, 500, -620)
    al = attr("trim_al", 'FLOAT_VECTOR', 550, -680)
    P_uv = attr("trim_p", 'FLOAT_VECTOR', 700, -980)

    def across_of(rel, y):
        """A vector's length across the trim (its part along the trim left out)."""
        d = g.vmath('DOT_PRODUCT', rel, al, 700, y)
        return g.math('SQRT', g.math('MAXIMUM', g.math('SUBTRACT', g.vmath('DOT_PRODUCT', rel, rel, 750, y),
                                                       g.math('MULTIPLY', d, d, 750, y - 40), 800, y), 0.0, 850, y),
                      None, 900, y)
    # each point's distance from its corner along its flange: the profile's steps added up (across the trim only),
    # so a flange bent over the surface by Extra Edge Loops is measured along the bend
    index = g.node("GeometryNodeInputIndex", 300, -700).outputs[0]
    prev_pos = g.node("GeometryNodeSampleIndex", 550, -700, data_type='FLOAT_VECTOR', domain='POINT')
    g.link(mesh, prev_pos.inputs["Geometry"])
    g.link(pos, prev_pos.inputs["Value"])
    g.link(g.math('SUBTRACT', index, 1.0, 450, -720), prev_pos.inputs["Index"])
    step = g.switch('FLOAT', g.compare('GREATER_THAN', pid_uv, 0.5, 550, -760), 0.0,
                    across_of(g.vmath('SUBTRACT', pos, prev_pos.outputs[0], 650, -700), -700), 700, -740)
    group = g.math('SUBTRACT', index, pid_uv, 400, -780)  # (the profile's first point)
    acc = g.node("GeometryNodeAccumulateField", 750, -740, data_type='FLOAT', domain='POINT')
    g.link(step, acc.inputs[0])
    g.link(group, acc.inputs[1])
    run = acc.outputs["Leading"]

    def run_at(i, y):
        n = g.node("GeometryNodeSampleIndex", 850, y, data_type='FLOAT', domain='POINT')
        g.link(mesh, n.inputs["Geometry"])
        g.link(run, n.inputs["Value"])
        g.link(i, n.inputs["Index"])
        return n.outputs[0]
    at_c = run_at(corner_i, -780)
    at_last = run_at(g.math('ADD', corner_i, steps, 800, -840), -840)
    # a flange fills its part of the strip at Width (one cut short fills less: the texture keeps its size), or at
    # its whole length where that's longer (the lifted corner and a bend add a little)
    on_a = g.compare('GREATER_THAN', t_a, 0.0, 700, -720)
    on_b = g.compare('GREATER_THAN', t_b, 0.0, 700, -760)
    kept = []
    for on_flange, w, dist, full, y in ((on_a, wa, g.math('SUBTRACT', at_c, run, 950, -720), at_c, -720),
                                        (on_b, wb, g.math('SUBTRACT', run, at_c, 950, -780),
                                         g.math('SUBTRACT', at_last, at_c, 950, -820), -780)):
        k = g.math('DIVIDE', dist, g.math('MAXIMUM', g.math('MAXIMUM', w, full, 1000, y - 20), 1e-9, 1050, y - 20),
                   1100, y)
        kept.append(g.switch('FLOAT', on_flange, 0.0, k, 1200, y))
    # along: how far a mitre moved the point along the trim
    shift = g.vmath('DOT_PRODUCT', g.vmath('SUBTRACT', pos, P_uv, 800, -980), al, 850, -980)
    # all worked out per point, once (the UVs are stored on face corners, where Index counts corners)
    mesh, (t_a_kept, t_b_kept, shift) = g.capture(mesh, [("ka", 'FLOAT', kept[0]), ("kb", 'FLOAT', kept[1]),
                                                         ("shift", 'FLOAT', shift)], 'POINT', 1250, 200)
    v = g.math('ADD', v_corner, g.math('ADD', g.math('MULTIPLY', g.math('SUBTRACT', v_hi, v_corner, 850, -650), t_a_kept, 950, -650),
                                       g.math('MULTIPLY', g.math('SUBTRACT', v_lo, v_corner, 850, -700), t_b_kept, 950, -700),
                                       1000, -680), 1050, -700)
    L = attr("trim_l", 'FLOAT', 300, -900)
    Ltot = attr("trim_len", 'FLOAT', 300, -950)
    face_avg = g.node("GeometryNodeFieldOnDomain", 450, -1000, domain='FACE', data_type='FLOAT')
    g.link(L, face_avg.inputs[0])
    # the face where a closed loop wraps round runs from its last point back to its first: those first corners
    # (far behind the face's average along the loop) go on past the loop's length, so U keeps counting up there
    wraps = g.boolean('AND', g.compare('GREATER_THAN', attr("trim_cyc", 'FLOAT', 450, -880), 0.5, 600, -880),
                      g.compare('LESS_THAN', L, g.math('SUBTRACT', face_avg.outputs[0], g.math('MULTIPLY', Ltot, 0.25, 450, -950),
                                                       600, -950), 700, -930), 750, -900)
    L2 = g.switch('FLOAT', wraps, L, g.math('ADD', L, Ltot, 750, -1000), 900, -930)
    # along the trim: per metre, once across the sheet per trim, or as much of the sheet per metre as the trim's
    # width gets across (square texels)
    u_rate = g.node("GeometryNodeMenuSwitch", 900, -1100, data_type='FLOAT')
    u_rate.enum_items[0].name = "Per Metre"  # menu value 0
    u_rate.enum_items[1].name = "Fit to Sheet"
    u_rate.enum_items.new("Keep Aspect")
    g.link(I["Length"], u_rate.inputs["Menu"])
    g.link(I["UV per Metre"], u_rate.inputs["Per Metre"])
    g.link(g.math('DIVIDE', 1.0, g.math('MAXIMUM', Ltot, 1e-6, 800, -1150), 850, -1150), u_rate.inputs["Fit to Sheet"])
    # (square texels: across, the strip's share of the sheet's height per metre of the trim's width; along, as
    # many pixels per metre, so on a sheet Texture Aspect times wider than tall that share divided by it)
    g.link(g.math('DIVIDE', g.math('DIVIDE', g.math('ABSOLUTE', g.math('SUBTRACT', v_hi, v_lo, 700, -1200), None, 750, -1200),
                                   g.math('MAXIMUM', g.math('ADD', wa, wb, 700, -1240), 1e-6, 750, -1240), 850, -1220),
                  # (turned a quarter: the trim runs along the sheet's height, so the other way round)
                  g.switch('FLOAT', I["Rotate 90°"], g.math('MAXIMUM', I["Texture Aspect"], 0.01, 800, -1260),
                           g.math('DIVIDE', 1.0, g.math('MAXIMUM', I["Texture Aspect"], 0.01, 800, -1280), 820, -1280),
                           840, -1260), 880, -1240),
           u_rate.inputs["Keep Aspect"])
    # (plus how far a mitre moved this point along the trim: a mitred end isn't sheared)
    u = g.math('MULTIPLY', g.math('ADD', L2, shift, 950, -960), u_rate.outputs[0], 1000, -930)
    # Rotate 90°: a quarter turn (u, v) -> (-v, u)
    ru = g.switch('FLOAT', I["Rotate 90°"], u, g.math('MULTIPLY', v, -1.0, 1250, -950), 1350, -920)
    rv = g.switch('FLOAT', I["Rotate 90°"], v, u, 1350, -1020)
    uvs = g.node("GeometryNodeStoreNamedAttribute", 1450, 200, data_type='FLOAT2', domain='CORNER')
    uvs.inputs["Name"].default_value = "UVMap"
    g.link(mesh, uvs.inputs["Geometry"])
    # Offset X and Y: on the sheet, after Rotate 90°
    g.link(g.comb(g.math('ADD', ru, I["Offset X"], 1400, -920), g.math('ADD', rv, I["Offset Y"], 1400, -1020), 0.0,
                  1450, -950), uvs.inputs["Value"])
    g.stage("Finish")
    flip = g.node("GeometryNodeFlipFaces", 1600, 200)
    g.link(uvs.outputs[0], flip.inputs["Mesh"])
    # (the profile winds its faces inwards: all turned round, to face out)
    smooth = g.node("GeometryNodeSetShadeSmooth", 1750, 200)
    g.link(flip.outputs[0], smooth.inputs[0])
    setmat = g.node("GeometryNodeSetMaterial", 1800, 260)
    g.link(smooth.outputs[0], setmat.inputs["Geometry"])
    g.link(I["Material"], setmat.inputs["Material"])
    smooth = setmat
    # Connect Distance: the ends of different trims that nearly meet joined (in the world, so in metres): only the
    # points of chain-end profiles take part (a trim never merges into itself along its length); faces left with no
    # area go. Joined points sit where their group's points were on average, so they're kept above the surface again
    end_pts = g.compare('GREATER_THAN', attr("trim_end", 'FLOAT', 1800, 520), 0.5, 1820, 520)
    # (only like points: corner with corner, a flange's end with a flange's end: one merge each, of those points only)
    ring = g.math('ABSOLUTE', g.math('SUBTRACT', attr("trim_id", 'FLOAT', 1800, 560), steps, 1810, 560), None, 1820, 560)
    geo_c = smooth.outputs[0]
    for which in ('corner', 'end'):
        like = g.compare('LESS_THAN', ring, 0.5, 1830, 580) if which == 'corner' else \
            g.compare('GREATER_THAN', ring, g.math('SUBTRACT', steps, 0.5, 1830, 600), 1840, 600)
        merge = g.node("GeometryNodeMergeByDistance", 1870, 420)
        g.link(geo_c, merge.inputs["Geometry"])
        g.link(g.boolean('AND', end_pts, like, 1850, 590), merge.inputs["Selection"])
        g.link(I["Connect Distance"], merge.inputs["Distance"])
        geo_c = merge.outputs[0]
    # (looked at again: the chain-end profiles' points, where the joins are, and the points the last pass moved; the
    # rest stay where the last pass left them. With Exact off no pass ran before: every point)
    again = g.boolean('OR', end_pts, attr("trim_km", 'BOOLEAN', 1850, 480), 1860, 480)
    merged = use(g, KEEP_ABOVE, {"Mesh": geo_c, "Source": src, "Offset": I["Offset"],
                                 "Selection": g.boolean('OR', again, g.boolean('NOT', I["Exact"], None, 1850, 500),
                                                        1865, 490)},
                 1875, 440)["Mesh"]
    joined = g.node("GeometryNodeSwitch", 1880, 380, input_type='GEOMETRY')
    g.link(g.compare('GREATER_THAN', I["Connect Distance"], 0.0, 1860, 460), joined.inputs[0])
    g.link(smooth.outputs[0], joined.inputs[1])
    g.link(merged, joined.inputs[2])
    # drop the helper attributes (all named trim_...) so the trim object stays clean
    rm = g.node("GeometryNodeRemoveAttribute", 1850, 350)
    g.link(joined.outputs[0], rm.inputs[0])
    if hasattr(rm, "pattern_mode"):
        rm.pattern_mode = 'WILDCARD'
    else:
        rm.inputs["Pattern Mode"].default_value = "Wildcard"
    rm.inputs["Name"].default_value = "trim_*"
    # back from the world to the trim object's space
    back = g.node("GeometryNodeSetPosition", 1900, 350)
    g.link(rm.outputs[0], back.inputs["Geometry"])
    inv = g.node("FunctionNodeInvertMatrix", 1850, 500)
    g.link(to_world, inv.inputs[0])
    tp_b = g.node("FunctionNodeTransformPoint", 1900, 500)
    g.link(g.node("GeometryNodeInputPosition", 1850, 560).outputs[0], tp_b.inputs["Vector"])
    g.link(inv.outputs[0], tp_b.inputs["Transform"])
    g.link(tp_b.outputs[0], back.inputs["Position"])
    out = back.outputs[0]  # (the faces keep their winding: shown through a mirrored trim they face out again)
    # Width 0: no trim at all (rather than faces with no area)
    none = g.compare('LESS_EQUAL', I["Width"], 1e-6, 1900, 650)
    out = g.node("GeometryNodeSwitch", 1950, 350, input_type='GEOMETRY')
    g.link(none, out.inputs[0])
    g.link(back.outputs[0], out.inputs[1])
    out = out.outputs[0]
    g.link(out, go.inputs[0])
    arrange(g, t)
    return t


FACE_TRIM = "Face Trim"


def build_face_trim():
    """Face Trim, in four plain steps: separate the faces marked with a boolean face attribute from the source and
    lift them by Offset (like a decal); extrude their border outward over the faces beside it, Width long, in
    1 + Extra Edge Loops steps; put every new point on the surface (the closest point to where the step ends) and
    lift it by the same Offset, so the trim never clips into the surface; then UVs, one strip in one trim sheet row:
    the wall unrolled along the row, then the copied faces."""
    old = bpy.data.node_groups.get(FACE_TRIM)
    if old is not None:
        bpy.data.node_groups.remove(old)
    t = bpy.data.node_groups.new(FACE_TRIM, 'GeometryNodeTree')
    t.use_fake_user = True
    t.description = "A copy of marked faces of another object, lifted off it, with a wall over the faces beside them"
    t["keyops_build"] = EDGE_TRIM_BUILD  # (the fingerprint of this script: operators/face_trim.py spots older groups)
    if hasattr(t, "is_modifier"):
        t.is_modifier = True
    socket(t, "Geometry", 'NodeSocketGeometry', out=True)
    socket(t, "Geometry", 'NodeSocketGeometry')
    socket(t, "Source", 'NodeSocketObject', desc="The object whose faces get the trim")
    socket(t, "Face Attribute", 'NodeSocketString', "keyops_face_trim", desc="Boolean face attribute marking the faces")
    socket(t, "Width", 'NodeSocketFloat', 0.05, desc="How far the wall runs from the faces' border over the faces "
                                                     "beside them", minv=0.0, subtype='DISTANCE')
    socket(t, "Offset", 'NodeSocketFloat', 0.002, desc="Gap between the trim and the surface", minv=0.0,
           subtype='DISTANCE')
    socket(t, "Material", 'NodeSocketMaterial', desc="Material of the trim (the operator sets the source's)")
    p_uv = t.interface.new_panel("Trim Sheet", default_closed=False)
    socket(t, "Trim Count", 'NodeSocketInt', 8, p_uv, "How many rows the trim sheet has", minv=1, maxv=256)
    socket(t, "Trim Index", 'NodeSocketInt', 0, p_uv, "The row the trim uses, from the bottom (0)", minv=0, maxv=255)
    length = socket(t, "Length", 'NodeSocketMenu', None, p_uv, "How the strip runs along the row")
    socket(t, "UV per Metre", 'NodeSocketFloat', 1.0, p_uv, "Tile per Metre: how often the texture repeats along "
                                                            "the wall, per metre", minv=0.0)
    socket(t, "UV Width", 'NodeSocketFloat', 1.0, p_uv, "How much of the row's height the strip uses", minv=0.0,
           maxv=1.0, subtype='FACTOR')
    socket(t, "Offset X", 'NodeSocketFloat', 0.0, p_uv, "Slide the UVs along the row")
    socket(t, "Offset Y", 'NodeSocketFloat', 0.0, p_uv, "Slide the UVs across the row")
    socket(t, "Rotate 90°", 'NodeSocketBool', False, p_uv, "Turn the UVs 90 degrees (for a sheet with columns)")
    p_adv = t.interface.new_panel("Advanced", default_closed=True)
    socket(t, "Extra Edge Loops", 'NodeSocketInt', 0, p_adv, "More edge loops across the wall: the wall then follows "
                                                              "a curved surface (a bevel) closer", minv=0, maxv=32)
    socket(t, "Wall on Flat Borders", 'NodeSocketBool', True, p_adv, "Also run the wall where the face beside the "
                                                                    "marked ones carries on flat (at the trim's open "
                                                                    "ends); off: no wall there")

    g = G(t)
    gi = g.node("NodeGroupInput", -2400, 0)
    go = g.node("NodeGroupOutput", 4000, 0)
    I = {s.name: gi.outputs[s.identifier] for s in t.interface.items_tree
         if s.item_type == 'SOCKET' and s.in_out == 'INPUT'}

    def A(name, kind='FLOAT_VECTOR', x=0, y=0):
        n = g.node("GeometryNodeInputNamedAttribute", x, y, data_type=kind)
        n.inputs["Name"].default_value = name
        return n.outputs["Attribute"]

    def store(geo, name, kind, value, domain='POINT', x=0, y=0, selection=None):
        n = g.node("GeometryNodeStoreNamedAttribute", x, y, data_type=kind, domain=domain)
        n.inputs["Name"].default_value = name
        g.link(geo, n.inputs["Geometry"])
        if selection is not None:
            g.link(selection, n.inputs["Selection"])
        if hasattr(value, "is_output"):
            g.link(value, n.inputs["Value"])
        else:
            n.inputs["Value"].default_value = value
        return n.outputs[0]

    def on(domain, value, kind='FLOAT_VECTOR', x=0, y=0):
        """value evaluated on domain, read in the current context (the mean over the elements around it)"""
        n = g.node("GeometryNodeFieldOnDomain", x, y, domain=domain, data_type=kind)
        g.link(value, n.inputs[0])
        return n.outputs[0]

    def pos(x=0, y=0):
        return g.node("GeometryNodeInputPosition", x, y).outputs[0]

    def as_float(b, x=0, y=0):
        return g.switch('FLOAT', b, 0.0, 1.0, x, y)

    # 1. the source, with what every later step needs stored on it
    info = g.node("GeometryNodeObjectInfo", -2200, 200, transform_space='RELATIVE')
    g.link(I["Source"], info.inputs["Object"])
    src = info.outputs["Geometry"]
    marked_attr = g.node("GeometryNodeInputNamedAttribute", -2200, -100, data_type='BOOLEAN')
    g.link(I["Face Attribute"], marked_attr.inputs["Name"])
    marked = marked_attr.outputs["Attribute"]
    face_n = on('FACE', g.node("GeometryNodeInputNormal", -2200, -200).outputs[0], 'FLOAT_VECTOR', -2050, -200)
    # every point's lift: Offset away from all the faces around it (a mitre: exactly Offset off each of them on a
    # box corner), so the copy and the wall sit Offset off the surface everywhere
    mean_n = on('FACE', face_n, 'FLOAT_VECTOR', -1900, -300)
    lift = g.scale(mean_n, g.math('DIVIDE', I["Offset"], g.math('MAXIMUM', g.vmath('DOT_PRODUCT', mean_n, mean_n,
                                                                                   -1800, -350), 0.1, -1700, -350),
                                  -1600, -350), -1500, -300)
    geo = store(src, "ft_lift", 'FLOAT_VECTOR', lift, 'POINT', -1400, 200)
    surface = geo  # what the new points are put on (with the lift on its points, interpolated between them)

    # the border: edges between a marked and an unmarked face. Per border edge, the direction lying in the
    # unmarked face, away from the edge (that face's normal crossed with the edge as the face runs it)
    marked_f = as_float(marked, -1900, -500)
    fc = g.node("GeometryNodeInputMeshEdgeNeighbors", -1900, -600).outputs["Face Count"]
    mean_marked = on('FACE', marked_f, 'FLOAT', -1750, -500)
    border = g.boolean('AND', g.compare('EQUAL', fc, 2.0, -1600, -600),
                       g.compare('LESS_THAN', g.math('ABSOLUTE', g.math('SUBTRACT', mean_marked, 0.5, -1600, -500),
                                                     None, -1500, -500), 0.1, -1400, -500), -1300, -550)
    per = []
    for k in (0, 1):
        y0 = -800 - 400 * k
        coe = g.node("GeometryNodeCornersOfEdge", -1900, y0)
        coe.inputs["Sort Index"].default_value = k
        foc = g.node("GeometryNodeFaceOfCorner", -1750, y0)
        g.link(coe.outputs["Corner Index"], foc.inputs["Corner Index"])

        def at_face(value, kind, yy):
            smp = g.node("GeometryNodeSampleIndex", -1600, yy, data_type=kind, domain='FACE')
            g.link(src, smp.inputs[0])
            g.link(value, smp.inputs["Value"])
            g.link(foc.outputs["Face Index"], smp.inputs["Index"])
            return smp.outputs[0]
        n_k = at_face(face_n, 'FLOAT_VECTOR', y0)
        m_k = at_face(marked_f, 'FLOAT', y0 - 60)
        ends = []
        for j in (0, 1):
            corner = coe.outputs["Corner Index"]
            if j:
                oc = g.node("GeometryNodeOffsetCornerInFace", -1750, y0 - 150)
                g.link(corner, oc.inputs["Corner Index"])
                oc.inputs["Offset"].default_value = 1
                corner = oc.outputs["Corner Index"]
            voc = g.node("GeometryNodeVertexOfCorner", -1600, y0 - 120 - 60 * j)
            g.link(corner, voc.inputs["Corner Index"])
            sp = g.node("GeometryNodeSampleIndex", -1450, y0 - 120 - 60 * j, data_type='FLOAT_VECTOR', domain='POINT')
            g.link(src, sp.inputs[0])
            g.link(pos(-1600, y0 - 250), sp.inputs["Value"])
            g.link(voc.outputs["Vertex Index"], sp.inputs["Index"])
            ends.append(sp.outputs[0])
        run = g.vmath('SUBTRACT', ends[1], ends[0], -1300, y0 - 120)
        d_k = g.vmath('NORMALIZE', g.vmath('CROSS_PRODUCT', n_k, run, -1200, y0), None, -1100, y0)
        per.append((m_k, d_k, n_k))
    first_unmarked = g.compare('LESS_THAN', per[0][0], 0.5, -1000, -900)
    db = g.switch('VECTOR', first_unmarked, per[1][1], per[0][1], -900, -900)
    nb = g.switch('VECTOR', first_unmarked, per[1][2], per[0][2], -900, -850)
    # (Wall on Flat Borders off: no wall where the face beside carries on flat from the marked face)
    na = g.switch('VECTOR', first_unmarked, per[0][2], per[1][2], -900, -800)
    flat_border = g.compare('GREATER_THAN', g.vmath('DOT_PRODUCT', na, nb, -800, -800), 0.9999, -700, -800)
    border = g.boolean('AND', border, g.boolean('OR', I["Wall on Flat Borders"],
                                                g.boolean('NOT', flat_border, None, -650, -800), -600, -800),
                       -550, -800)
    border_f = as_float(border, -900, -1000)
    # per point, over its border edges: the mean direction; its length gives the mitre where two meet at an angle
    # (the corner reaches 1 / cos(half the angle) = 1 / |their mean|)
    cnt = g.math('MAXIMUM', on('EDGE', border_f, 'FLOAT', -800, -1000), 1e-6, -700, -1000)
    d_mean = g.scale(on('EDGE', g.scale(db, border_f, -800, -900), 'FLOAT_VECTOR', -700, -900),
                     g.math('DIVIDE', 1.0, cnt, -600, -1000), -500, -900)
    mitre = g.math('DIVIDE', 1.0, g.math('MAXIMUM', g.vmath('LENGTH', d_mean, None, -400, -1000), 0.5,
                                         -300, -1000), -200, -1000)
    geo = store(geo, "ft_border", 'BOOLEAN', border, 'EDGE', -1200, 200)
    geo = store(geo, "ft_db", 'FLOAT_VECTOR', db, 'EDGE', -1100, 200)  # per border edge: into the face beside it
    geo = store(geo, "ft_nb", 'FLOAT_VECTOR', nb, 'EDGE', -1050, 200)  # and that face's normal
    geo = store(geo, "ft_dir", 'FLOAT_VECTOR', g.vmath('NORMALIZE', d_mean, None, -400, -900), 'POINT', -1000, 200)
    geo = store(geo, "ft_m", 'FLOAT', mitre, 'POINT', -600, 200)
    geo = store(geo, "ft_p", 'FLOAT_VECTOR', pos(-600, 100), 'POINT', -400, 200)  # the point on the surface
    geo = store(geo, "ft_d", 'FLOAT', 0.0, 'POINT', -350, 200)  # how far across the wall
    geo = store(geo, "ft_wall", 'BOOLEAN', False, 'FACE', -300, 200)

    # the border as curves: the length along them, for the wall's U (each loop after the ones before it)
    sep_e = g.node("GeometryNodeSeparateGeometry", -200, 200, domain='EDGE')
    g.link(geo, sep_e.inputs["Geometry"])
    g.link(A("ft_border", 'BOOLEAN', -400, 100), sep_e.inputs["Selection"])
    m2c = g.node("GeometryNodeMeshToCurve", 0, 200)
    g.link(sep_e.outputs["Selection"], m2c.inputs["Mesh"])
    slen = g.node("GeometryNodeSplineLength", 0, 0).outputs["Length"]
    acc = g.node("GeometryNodeAccumulateField", 150, 0, data_type='FLOAT', domain='CURVE')
    g.link(slen, acc.inputs["Value"])
    spar = g.node("GeometryNodeSplineParameter", 150, -100).outputs["Length"]
    curve = store(m2c.outputs[0], "ft_l", 'FLOAT', g.math('ADD', acc.outputs["Trailing"], spar, 300, -50), 'POINT',
                  300, 200)
    curve = store(curve, "ft_len", 'FLOAT', slen, 'POINT', 450, 200)
    wall_len_stat = g.node("GeometryNodeAttributeStatistic", 600, 400, data_type='FLOAT', domain='POINT')
    g.link(curve, wall_len_stat.inputs["Geometry"])
    g.link(g.math('ADD', acc.outputs["Trailing"], slen, 450, 400), wall_len_stat.inputs["Attribute"])
    wall_len = wall_len_stat.outputs["Max"]

    # 2. the copy: the marked faces, lifted by Offset
    sep_f = g.node("GeometryNodeSeparateGeometry", 800, 600, domain='FACE')
    g.link(geo, sep_f.inputs["Geometry"])
    g.link(marked, sep_f.inputs["Selection"])
    copy = sep_f.outputs["Selection"]
    lifted = g.node("GeometryNodeSetPosition", 1200, 600)
    g.link(copy, lifted.inputs["Geometry"])
    g.link(A("ft_lift", 'FLOAT_VECTOR', 1100, 450), lifted.inputs["Offset"])
    copy = lifted.outputs[0]
    copy_only = copy  # (for the copy's UVs)

    # 3. the wall. Its columns start on the border: at each border point three, running into the face beside the
    # edge before it, mitred, and into the face beside the edge after it (on a sharp corner they're the same and get
    # merged; round a bevelled corner they fan over it, and along an edge the wall runs straight between columns
    # that keep to its own faces)
    X = 1400
    border_mesh = sep_e.outputs["Selection"]
    for name, nname, off, yy in (("ft_dp", "ft_np", -1, -200), ("ft_dn", "ft_nn", 1, -400)):
        o = g.node("GeometryNodeOffsetPointInCurve", X, yy)
        o.inputs["Offset"].default_value = off
        o_p = g.node("GeometryNodeSampleIndex", X + 100, yy, data_type='FLOAT_VECTOR', domain='POINT')
        g.link(curve, o_p.inputs[0])
        g.link(pos(X, yy - 50), o_p.inputs["Value"])
        g.link(o.outputs["Point Index"], o_p.inputs["Index"])
        mid = g.scale(g.vmath('ADD', pos(X + 100, yy - 100), o_p.outputs[0], X + 200, yy - 50), 0.5, X + 250, yy - 50)
        ne = g.node("GeometryNodeSampleNearest", X + 300, yy, domain='EDGE')
        g.link(border_mesh, ne.inputs["Geometry"])
        g.link(mid, ne.inputs["Sample Position"])
        e_d = g.node("GeometryNodeSampleIndex", X + 400, yy, data_type='FLOAT_VECTOR', domain='EDGE')
        g.link(border_mesh, e_d.inputs[0])
        g.link(A("ft_db", 'FLOAT_VECTOR', X + 300, yy - 50), e_d.inputs["Value"])
        g.link(ne.outputs["Index"], e_d.inputs["Index"])
        curve = store(curve, name, 'FLOAT_VECTOR', g.switch('VECTOR', o.outputs["Is Valid Offset"],
                                                            A("ft_dir", 'FLOAT_VECTOR', X + 400, yy - 100),
                                                            e_d.outputs[0], X + 500, yy), 'POINT', X + 600, 200)
        e_n = g.node("GeometryNodeSampleIndex", X + 400, yy - 150, data_type='FLOAT_VECTOR', domain='EDGE')
        g.link(border_mesh, e_n.inputs[0])
        g.link(A("ft_nb", 'FLOAT_VECTOR', X + 300, yy - 200), e_n.inputs["Value"])
        g.link(ne.outputs["Index"], e_n.inputs["Index"])
        curve = store(curve, nname, 'FLOAT_VECTOR', g.switch('VECTOR', o.outputs["Is Valid Offset"], (0.0, 0.0, 0.0),
                                                             e_n.outputs[0], X + 500, yy - 150), 'POINT', X + 600, 200)
    cop = g.node("GeometryNodeCurveOfPoint", X + 600, 0)
    curve = store(curve, "ft_spl", 'INT', cop.outputs["Curve Index"], 'POINT', X + 650, 200)
    curve = store(curve, "ft_pi", 'INT', cop.outputs["Index in Curve"], 'POINT', X + 700, 200)
    c_pts = g.node("GeometryNodeCurveToPoints", X + 750, 200, mode='EVALUATED')
    g.link(curve, c_pts.inputs["Curve"])
    # how many columns fan over the corner: where the faces before and after it face different ways and the walk
    # turns, enough that no face across the fan sags more than half the Offset (each spans at most
    # 2 acos(1 - Offset / (2 Width))); elsewhere h = 1: three columns that merge into one
    dp, dn = A("ft_dp", 'FLOAT_VECTOR', X + 700, 400), A("ft_dn", 'FLOAT_VECTOR', X + 700, 350)
    turn_ang = g.math('ARCCOSINE', g.math('MINIMUM', g.math('MAXIMUM', g.vmath('DOT_PRODUCT', dp, dn, X + 750, 400),
                                                             -1.0, X + 800, 400), 1.0, X + 850, 400), None, X + 900, 400)
    sag = g.math('DIVIDE', I["Offset"], g.math('MAXIMUM', g.math('MULTIPLY', I["Width"], 2.0, X + 700, 500), 1e-9,
                                                X + 750, 500), X + 800, 500)
    max_ang = g.math('MAXIMUM', g.math('MULTIPLY', g.math('ARCCOSINE', g.math('MAXIMUM', g.math(
        'SUBTRACT', 1.0, sag, X + 850, 500), -1.0, X + 900, 500), None, X + 950, 500), 2.0, X + 1000, 500), 1e-3,
        X + 1050, 500)
    folds_round = g.compare('LESS_THAN', g.vmath('DOT_PRODUCT', A("ft_np", 'FLOAT_VECTOR', X + 700, 300),
                                                 A("ft_nn", 'FLOAT_VECTOR', X + 700, 250), X + 750, 300),
                            0.9999, X + 800, 300)
    half = g.switch('FLOAT', folds_round, 1.0, g.math('MINIMUM', g.math('MAXIMUM', g.math('CEIL', g.math(
        'DIVIDE', g.math('MULTIPLY', turn_ang, 0.5, X + 950, 450), max_ang, X + 1100, 450), None, X + 1150, 450),
        1.0, X + 1200, 450), 8.0, X + 1250, 450), X + 1300, 400)
    c_pts2 = store(c_pts.outputs["Points"], "ft_h", 'FLOAT', half, 'POINT', X + 800, 200)
    trio = g.node("GeometryNodeDuplicateElements", X + 850, 200, domain='POINT')
    g.link(c_pts2, trio.inputs["Geometry"])
    g.link(g.math('ADD', g.math('MULTIPLY', A("ft_h", 'FLOAT', X + 800, 100), 2.0, X + 820, 100), 1.0, X + 840, 100),
           trio.inputs["Amount"])
    k3 = trio.outputs["Duplicate Index"]
    h_f = A("ft_h", 'FLOAT', X + 850, -300)
    before = g.compare('LESS_THAN', k3, h_f, X + 900, -300)  # between the edge before and the mitre
    # w_side: how much of the edge's own direction (1 at the fan's ends, 0 at the mitre)
    w_side = g.switch('FLOAT', before, g.math('DIVIDE', g.math('SUBTRACT', k3, h_f, X + 900, -400), h_f, X + 950, -400),
                      g.math('DIVIDE', g.math('SUBTRACT', h_f, k3, X + 900, -350), h_f, X + 950, -350), X + 1000, -350)
    mitre_d = A("ft_dir", 'FLOAT_VECTOR', X + 900, -450)
    side_d = g.switch('VECTOR', before, dn, dp, X + 950, -500)
    fan_d = g.vmath('NORMALIZE', g.vmath('ADD', g.scale(side_d, w_side, X + 1050, -500),
                                         g.scale(mitre_d, g.math('SUBTRACT', 1.0, w_side, X + 1050, -550), X + 1100,
                                                 -550), X + 1150, -500), None, X + 1200, -500)
    cols = store(trio.outputs["Geometry"], "ft_dir", 'FLOAT_VECTOR', fan_d, 'POINT', X + 1000, 200)
    cols = store(cols, "ft_m", 'FLOAT', g.math('ADD', w_side, g.math('MULTIPLY', g.math('SUBTRACT', 1.0, w_side,
                                                                                         X + 1100, -600),
                                                                      A("ft_m", 'FLOAT', X + 1050, -650), X + 1150, -600),
                                               X + 1200, -600), 'POINT', X + 1050, 200)
    p2c = g.node("GeometryNodePointsToCurves", X + 1100, 200)
    g.link(cols, p2c.inputs["Points"])
    g.link(A("ft_spl", 'INT', X + 1000, 100), p2c.inputs["Curve Group ID"])
    g.link(g.math('ADD', g.math('MULTIPLY', A("ft_pi", 'INT', X + 1000, 50), 32.0, X + 1050, 50), k3, X + 1100, 50),
           p2c.inputs["Weight"])
    cyc = g.node("GeometryNodeSampleIndex", X + 1100, -100, data_type='BOOLEAN', domain='CURVE')
    g.link(curve, cyc.inputs[0])
    g.link(g.node("GeometryNodeInputSplineCyclic", X + 1000, -150).outputs[0], cyc.inputs["Value"])
    g.link(g.node("GeometryNodeInputIndex", X + 1000, -200).outputs[0], cyc.inputs["Index"])
    set_cyc = g.node("GeometryNodeSetSplineCyclic", X + 1200, 200)
    g.link(p2c.outputs["Curves"], set_cyc.inputs["Geometry"])
    g.link(cyc.outputs[0], set_cyc.inputs["Cyclic"])
    wire = g.node("GeometryNodeCurveToMesh", X + 1300, 200)
    g.link(set_cyc.outputs[0], wire.inputs["Curve"])
    start = g.node("GeometryNodeSetPosition", X + 1400, 200)  # on the copy's border points exactly
    g.link(wire.outputs[0], start.inputs["Geometry"])
    g.link(g.vmath('ADD', A("ft_p", 'FLOAT_VECTOR', X + 1300, 100), A("ft_lift", 'FLOAT_VECTOR', X + 1300, 50),
                   X + 1350, 100), start.inputs["Position"])
    wall0 = store(start.outputs[0], "ft_front", 'BOOLEAN', True, 'EDGE', X + 1500, 200)

    # then outward one step of Width / steps at a time. Each step goes on the way the last one went (at first: into
    # the face beside the border), its end is put on the surface (the closest point) and lifted by Offset there
    X = 3000
    # steps: 1 + Extra Edge Loops; where the surface folds within the wall's reach (a point of a face beside the
    # border, not on it, closer than Width), enough that each step is at most 8 x Offset, so a face spanning a fold
    # doesn't dip into the surface. A box or a cylinder has no such point: one step
    touches = g.compare('GREATER_THAN', on('FACE', as_float(g.boolean('NOT', marked, None, X - 400, 700), X - 350, 700),
                                            'FLOAT', X - 300, 700), 1e-3, X - 250, 700)
    px_b = g.node("GeometryNodeProximity", X - 300, 600, target_element='EDGES')
    g.link(border_mesh, px_b.inputs["Geometry"])
    within = g.boolean('AND', g.compare('LESS_THAN', px_b.outputs["Distance"], I["Width"], X - 200, 600),
                       g.compare('GREATER_THAN', px_b.outputs["Distance"],
                                 g.math('ADD', g.math('MULTIPLY', I["Width"], 1e-3, X - 300, 500), 1e-7, X - 250, 500),
                                 X - 200, 550), X - 150, 580)
    fold_stat = g.node("GeometryNodeAttributeStatistic", X - 100, 600, data_type='FLOAT', domain='POINT')
    g.link(geo, fold_stat.inputs["Geometry"])
    g.link(as_float(g.boolean('AND', touches, within, X - 150, 650), X - 120, 650), fold_stat.inputs["Attribute"])
    fine = g.math('MINIMUM', g.math('CEIL', g.math('DIVIDE', I["Width"], g.math('MAXIMUM', g.math(
        'MULTIPLY', I["Offset"], 8.0, X - 200, 450), 1e-6, X - 150, 450), X - 100, 450), None, X - 50, 450), 32.0,
        X, 450)
    min_steps = g.switch('FLOAT', g.compare('GREATER_THAN', fold_stat.outputs["Max"], 0.5, X, 600), 1.0, fine,
                         X + 50, 550)
    steps = g.math('MAXIMUM', g.math('ADD', g.math('MAXIMUM', I["Extra Edge Loops"], 0.0, X, 400), 1.0, X + 50, 400),
                   min_steps, X + 100, 400)
    step_len = g.math('DIVIDE', I["Width"], steps, X + 200, 400)
    rin = g.node("GeometryNodeRepeatInput", X + 200, 200)
    rout = g.node("GeometryNodeRepeatOutput", X + 1600, 200)
    rin.pair_with_output(rout)
    g.link(steps, rin.inputs["Iterations"])
    g.link(wall0, rin.inputs["Geometry"])
    x, y = X + 300, 200
    ext = g.node("GeometryNodeExtrudeMesh", x, y, mode='EDGES')
    g.link(rin.outputs["Geometry"], ext.inputs["Mesh"])
    g.link(A("ft_front", 'BOOLEAN', x - 100, y - 100), ext.inputs["Selection"])
    ext.inputs["Offset Scale"].default_value = 0.0
    top, side = ext.outputs["Top"], ext.outputs["Side"]
    # (a new point carries its old point's attributes: where it was on the surface, its direction, ...)
    p_old = A("ft_p", 'FLOAT_VECTOR', x + 100, y - 200)
    d_old = A("ft_dir", 'FLOAT_VECTOR', x + 100, y - 250)
    goal = g.vmath('ADD', p_old, g.scale(d_old, g.math('MULTIPLY', step_len, A("ft_m", 'FLOAT', x + 100, y - 300),
                                                       x + 200, y - 300), x + 300, y - 250), x + 400, y - 200)
    onto = g.node("GeometryNodeProximity", x + 500, y - 200, target_element='FACES')
    g.link(surface, onto.inputs["Geometry"])
    g.link(goal, onto.inputs["Sample Position"])
    p_new = onto.outputs["Position"]
    moved = g.vmath('SUBTRACT', p_new, p_old, x + 600, y - 300)
    d_new = g.switch('VECTOR', g.compare('GREATER_THAN', g.vmath('LENGTH', moved, None, x + 700, y - 350), 1e-9,
                                         x + 800, y - 350), d_old, g.vmath('NORMALIZE', moved, None, x + 800, y - 300),
                     x + 900, y - 300)
    lift_at = g.node("GeometryNodeSampleNearestSurface", x + 600, y - 450, data_type='FLOAT_VECTOR')
    g.link(surface, lift_at.inputs["Mesh"])
    g.link(A("ft_lift", 'FLOAT_VECTOR', x + 500, y - 500), lift_at.inputs["Value"])
    g.link(p_new, lift_at.inputs["Sample Position"])
    d_across = g.math('ADD', A("ft_d", 'FLOAT', x + 600, y - 550), g.math('DIVIDE', 1.0, steps, x + 700, y - 600),
                      x + 800, y - 550)  # the fraction of the way across
    wall_z, (c_p, c_d, c_x, c_l) = g.capture(ext.outputs["Mesh"], [
        ("p", 'FLOAT_VECTOR', p_new), ("d", 'FLOAT_VECTOR', d_new), ("across", 'FLOAT', d_across),
        ("lift", 'FLOAT_VECTOR', lift_at.outputs["Value"])], 'POINT', x + 1000, y)
    wall_z = store(wall_z, "ft_p", 'FLOAT_VECTOR', c_p, 'POINT', x + 1100, y, selection=top)
    wall_z = store(wall_z, "ft_dir", 'FLOAT_VECTOR', c_d, 'POINT', x + 1150, y, selection=top)
    wall_z = store(wall_z, "ft_d", 'FLOAT', c_x, 'POINT', x + 1200, y, selection=top)
    wall_z = store(wall_z, "ft_front", 'BOOLEAN', top, 'EDGE', x + 1250, y)
    wall_z = store(wall_z, "ft_wall", 'BOOLEAN', True, 'FACE', x + 1300, y, selection=side)
    setp = g.node("GeometryNodeSetPosition", x + 1400, y)
    g.link(wall_z, setp.inputs["Geometry"])
    g.link(top, setp.inputs["Selection"])
    g.link(g.vmath('ADD', c_p, c_l, x + 1300, y - 100), setp.inputs["Position"])
    g.link(setp.outputs[0], rout.inputs["Geometry"])
    # the copy and the wall in one: welded where they meet (and where a corner's columns are the same)
    X = 5000
    join = g.node("GeometryNodeJoinGeometry", X, 400)
    g.link(copy, join.inputs[0])
    g.link(rout.outputs["Geometry"], join.inputs[0])
    weld = g.node("GeometryNodeMergeByDistance", X + 100, 400)
    g.link(join.outputs[0], weld.inputs["Geometry"])
    g.link(g.math('ADD', g.math('MULTIPLY', I["Offset"], 1e-3, X, 300), 1e-7, X + 50, 300), weld.inputs["Distance"])
    # wall faces face away from the surface (the way the lift goes)
    wrong = g.boolean('AND', A("ft_wall", 'BOOLEAN', X + 100, 200),
                      g.compare('LESS_THAN', g.vmath('DOT_PRODUCT', g.node("GeometryNodeInputNormal", X + 100, 150)
                                                     .outputs[0], on('POINT', A("ft_lift", 'FLOAT_VECTOR', X, 100),
                                                                     'FLOAT_VECTOR', X + 100, 100), X + 200, 150),
                                0.0, X + 300, 150), X + 400, 200)
    flip = g.node("GeometryNodeFlipFaces", X + 500, 400)
    g.link(weld.outputs[0], flip.inputs["Mesh"])
    g.link(wrong, flip.inputs["Selection"])
    trim = flip.outputs[0]

    # 4. UVs: the row, then metres to UV
    X = 3400
    count = g.math('MAXIMUM', I["Trim Count"], 1.0, X, -600)
    row_h = g.math('DIVIDE', 1.0, count, X + 100, -600)
    idx = g.math('MINIMUM', g.math('MAXIMUM', I["Trim Index"], 0.0, X, -700),
                 g.math('SUBTRACT', count, 1.0, X + 100, -700), X + 200, -700)
    used_h = g.math('MULTIPLY', row_h, I["UV Width"], X + 200, -600)
    v0 = g.math('ADD', g.math('MULTIPLY', idx, row_h, X + 300, -700),
                g.math('MULTIPLY', g.math('SUBTRACT', row_h, used_h, X + 300, -650), 0.5, X + 400, -650), X + 500, -700)
    k_wall = g.math('DIVIDE', used_h, g.math('MAXIMUM', I["Width"], 1e-6, X + 200, -800), X + 300, -800)  # UV per m
    # the copy: flat projection on the copied faces' mean plane, the shorter side across the row
    nstat = g.node("GeometryNodeAttributeStatistic", X, -1000, data_type='FLOAT_VECTOR', domain='FACE')
    g.link(copy_only, nstat.inputs["Geometry"])
    g.link(face_n, nstat.inputs["Attribute"])
    N = g.vmath('NORMALIZE', nstat.outputs["Mean"], None, X + 150, -1000)
    upright = g.compare('GREATER_THAN', g.math('ABSOLUTE', g.sep(N, X + 200, -1100)[2], None, X + 300, -1100), 0.99,
                        X + 400, -1100)
    ref = g.switch('VECTOR', upright, (0.0, 0.0, 1.0), (1.0, 0.0, 0.0), X + 500, -1100)
    ax_a = g.vmath('NORMALIZE', g.vmath('CROSS_PRODUCT', N, ref, X + 600, -1000), None, X + 700, -1000)
    ax_b = g.vmath('CROSS_PRODUCT', N, ax_a, X + 800, -1050)
    P0 = A("ft_p", 'FLOAT_VECTOR', X + 700, -1200)
    pa = g.vmath('DOT_PRODUCT', P0, ax_a, X + 900, -1000)
    pb = g.vmath('DOT_PRODUCT', P0, ax_b, X + 900, -1100)
    stats = []
    for i, val in enumerate((pa, pb)):
        st = g.node("GeometryNodeAttributeStatistic", X + 1000, -1000 - 150 * i, data_type='FLOAT', domain='POINT')
        g.link(copy_only, st.inputs["Geometry"])
        g.link(val, st.inputs["Attribute"])
        stats.append(st)
    ea, eb = stats[0].outputs["Range"], stats[1].outputs["Range"]
    swap = g.compare('LESS_THAN', ea, eb, X + 1150, -1300)
    along = g.switch('FLOAT', swap, g.math('SUBTRACT', pa, stats[0].outputs["Min"], X + 1150, -1000),
                     g.math('SUBTRACT', pb, stats[1].outputs["Min"], X + 1150, -1150), X + 1300, -1000)
    across = g.switch('FLOAT', swap, g.math('SUBTRACT', pb, stats[1].outputs["Min"], X + 1200, -1200),
                      g.math('SUBTRACT', pa, stats[0].outputs["Min"], X + 1200, -1250), X + 1300, -1150)
    e_across = g.math('MAXIMUM', g.math('MINIMUM', ea, eb, X + 1250, -1350), 1e-6, X + 1350, -1350)
    e_along = g.math('MAXIMUM', ea, eb, X + 1250, -1400)
    k_mid = g.math('DIVIDE', used_h, e_across, X + 1450, -1350)
    u_wall_end = g.math('MULTIPLY', wall_len, k_wall, X + 400, -900)
    total_u = g.math('ADD', u_wall_end, g.math('MULTIPLY', e_along, k_mid, X + 1550, -1400), X + 1650, -1400)
    # Length: Keep Aspect (no stretching), Fit to Sheet (the whole strip spans U 0-1), Tile per Metre
    ms = g.node("GeometryNodeMenuSwitch", X + 1800, -1500, data_type='FLOAT')
    ms.enum_items[0].name = "Keep Aspect"
    ms.enum_items[1].name = "Fit to Sheet"
    ms.enum_items.new("Tile per Metre")
    g.link(I["Length"], ms.inputs["Menu"])
    ms.inputs["Keep Aspect"].default_value = 1.0
    g.link(g.math('DIVIDE', 1.0, g.math('MAXIMUM', total_u, 1e-6, X + 1700, -1550), X + 1750, -1550),
           ms.inputs["Fit to Sheet"])
    g.link(g.math('DIVIDE', I["UV per Metre"], g.math('MAXIMUM', k_wall, 1e-6, X + 1700, -1600), X + 1750, -1600),
           ms.inputs["Tile per Metre"])
    length.default_value = "Keep Aspect"
    u_fac = ms.outputs[0]
    # wall: U along the border (the face that closes a loop gets the loop's length on its start corners), V across
    L = A("ft_l", 'FLOAT', X + 2000, -600)
    Ltot = A("ft_len", 'FLOAT', X + 2000, -650)
    face_avg = on('FACE', L, 'FLOAT', X + 2100, -700)
    wraps = g.compare('LESS_THAN', g.math('ADD', L, g.math('MULTIPLY', Ltot, 0.5, X + 2100, -650), X + 2200, -650),
                      face_avg, X + 2300, -650)
    L2 = g.switch('FLOAT', wraps, L, g.math('ADD', L, Ltot, X + 2300, -700), X + 2400, -650)
    v_wall = g.math('ADD', v0, g.math('MULTIPLY', A("ft_d", 'FLOAT', X + 2400, -850), used_h, X + 2600, -850),
                    X + 2700, -850)
    u_wall = g.math('MULTIPLY', L2, k_wall, X + 2500, -650)
    # copy: after the wall along the row
    u_copy = g.math('ADD', u_wall_end, g.math('MULTIPLY', along, k_mid, X + 1500, -1000), X + 1600, -1000)
    v_copy = g.math('ADD', v0, g.math('MULTIPLY', across, k_mid, X + 1500, -1150), X + 1600, -1150)
    is_wall = A("ft_wall", 'BOOLEAN', X + 2600, -500)
    u = g.math('ADD', g.math('MULTIPLY', g.switch('FLOAT', is_wall, u_copy, u_wall, X + 2700, -600), u_fac, X + 2800,
                             -600), I["Offset X"], X + 2900, -600)
    v = g.math('ADD', g.switch('FLOAT', is_wall, v_copy, v_wall, X + 2700, -700), I["Offset Y"], X + 2900, -700)
    ru = g.switch('FLOAT', I["Rotate 90°"], u, g.math('SUBTRACT', 1.0, v, X + 2950, -800), X + 3000, -600)
    rv = g.switch('FLOAT', I["Rotate 90°"], v, u, X + 3000, -700)
    uv = g.node("GeometryNodeStoreNamedAttribute", X + 3100, 600, data_type='FLOAT2', domain='CORNER')
    uv.inputs["Name"].default_value = "UVMap"
    g.link(trim, uv.inputs["Geometry"])
    g.link(g.comb(ru, rv, 0.0, X + 3050, -650), uv.inputs["Value"])

    X = 6700
    setmat = g.node("GeometryNodeSetMaterial", X, 0)
    g.link(uv.outputs[0], setmat.inputs["Geometry"])
    g.link(I["Material"], setmat.inputs["Material"])
    out = setmat.outputs[0]
    for name in ("ft_lift", "ft_border", "ft_db", "ft_dir", "ft_m", "ft_p", "ft_d", "ft_wall", "ft_l", "ft_len",
                 "ft_front", "ft_dp", "ft_dn", "ft_spl", "ft_pi", "ft_nb", "ft_np", "ft_nn", "ft_h"):
        r = g.node("GeometryNodeRemoveAttribute", X + 150, 0)
        g.link(out, r.inputs[0])
        r.inputs["Name"].default_value = name
        out = r.outputs[0]
    go.location = (X + 400, 0)
    g.link(out, go.inputs[0])
    return t


# Files per Blender version: resources/node_groups.blend is built in 4.2 and holds every group; a newer file
# holds only the groups that use features of that version (utils/node_groups.py loads the newest file the
# running Blender can read that has the group, so every version 4.2-5.x gets the best build it can open).
VERSIONED = (((4, 3), "node_groups_4_3.blend", (build_edge_trim,)),)  # 4.3: geometry nodes gizmos


if __name__ == "__main__":
    import os
    bpy.context.preferences.filepaths.save_version = 0  # no .blend1 backup next to it
    resources = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resources")
    with open(os.path.join(resources, "edge_trim_build.txt"), "w", encoding="utf-8") as f:
        f.write(EDGE_TRIM_BUILD + "\n")
    newer = [v for v in VERSIONED if bpy.app.version >= v[0]]
    if not newer:
        # (groups this file no longer ships: the Edge Trim group under its old name)
        for ng in [ng for ng in bpy.data.node_groups if ng.name.startswith("Edge Trim Live")]:
            bpy.data.node_groups.remove(ng)
        build_triplanar()
        build_edge_trim()
        build_face_trim()
        bpy.ops.wm.save_mainfile(compress=True)
        print("BUILT", TRIPLANAR, EDGE_TRIM, FACE_TRIM)
    else:
        version, name, builders = newer[-1]
        if bpy.app.version[:2] != version:
            raise SystemExit(f"Build {name} in Blender {version[0]}.{version[1]} (the oldest that should read it)")
        for ng in list(bpy.data.node_groups):
            bpy.data.node_groups.remove(ng)
        for build in builders:
            build(gizmos=True) if build is build_edge_trim else build()
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(resources, name), compress=True)
        print("BUILT", name, [ng.name for ng in bpy.data.node_groups])
