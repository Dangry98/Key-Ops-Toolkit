"""Set Cylinder Sides: change how many sides a cylinder, tube, pipe, torus or other round shape has, in Edit Mode.

Select one edge loop that goes around the shape (or its faces). From that loop the operator walks across the
quad strips on both sides to find every parallel ring of the shape, until it reaches an end: an open border,
an n-gon cap or a triangle-fan cap. A torus closes back on itself. Every ring is then rebuilt with the new
number of sides. New points are placed on each ring's own outline (radius and height interpolated around its
centre), so a circle stays a circle, ovals stay close to their shape, and bent pipes follow their bend.
Faces copy materials and smoothing, UVs and other corner data are interpolated from the old faces, and
seams, sharp edges and creases are kept where an old edge lines up with a new one.

Where the walk meets geometry it can't follow (a boss joined to a plate, a fillet, an uneven ring) it stops
there: that ring keeps its sides, and a strip of quads and triangles joins it to the rebuilt rings, so the rest
of the shape still changes and the mesh never tears.
"""

import math
from bisect import bisect_right

import bmesh
import bpy
from bpy.props import EnumProperty, IntProperty
from mathutils import Vector

from ..utils.utilities import safe_icon

FULL = 2.0 * math.pi
EPS = 1e-6
MAX_RINGS = 100000


def _mesh_objects(context):
    return [o for o in context.objects_in_mode_unique_data if o.type == 'MESH']


# ---------------------------------------------------------------- selection

def _ordered_cycles(edges):
    """Closed, non-branching cycles in the given edges, each as an ordered vertex list."""
    adj = {}
    for e in edges:
        for v in e.verts:
            adj.setdefault(v, []).append(e)
    seen, cycles = set(), []
    for e0 in edges:
        if e0 in seen:
            continue
        comp, stack = set(), [e0]
        while stack:
            e = stack.pop()
            if e in comp:
                continue
            comp.add(e)
            for v in e.verts:
                stack.extend(x for x in adj[v] if x not in comp)
        seen |= comp
        verts = {v for e in comp for v in e.verts}
        if len(verts) < 3 or any(len(adj[v]) != 2 for v in verts):
            continue
        start = e0.verts[0]
        order, prev, cur = [start], e0, e0.other_vert(start)
        while cur is not start and len(order) <= len(verts):
            order.append(cur)
            a, b = adj[cur]
            prev = b if a is prev else a
            cur = prev.other_vert(cur)
        if cur is start and len(order) == len(verts):
            cycles.append(order)
    return cycles


def selected_loops(bm):
    """Loops the user picked: selected edge loops, or the border loops of the selected faces."""
    sel_faces = [f for f in bm.faces if f.select]
    if sel_faces:
        border = [e for e in bm.edges if sum(1 for f in e.link_faces if f.select) == 1]
        loops = _ordered_cycles(border)
        if not loops:  # a whole closed shape is selected: start from its n-gon caps
            loops = [list(f.verts) for f in sel_faces if len(f.verts) > 4]
        return loops
    return _ordered_cycles([e for e in bm.edges if e.select])


# ---------------------------------------------------------------- topology walk

def _edge_between(a, b):
    for e in a.link_edges:
        if e.other_vert(a) is b:
            return e
    return None


def _loop_edges(verts):
    n = len(verts)
    return [_edge_between(verts[i], verts[(i + 1) % n]) for i in range(n)]


def _step(verts, edges, forward):
    """Look at the faces on one side of a ring.

    The side is picked by face direction: 'forward' faces run verts[i] -> verts[i+1] along the ring edge.
    Returns ('STRIP', (next_ring, faces)), ('OPEN', None), ('NGON', face), ('FAN', (faces, apex)) or ('BAD', None).
    """
    n = len(verts)
    loops = []
    for i in range(n):
        hits = [l for l in edges[i].link_loops if (l.vert is verts[i]) == forward]
        if len(hits) > 1:
            return 'BAD', None
        loops.append(hits[0] if hits else None)
    faces = [l.face if l else None for l in loops]
    if all(f is None for f in faces):
        return 'OPEN', None
    if any(f is None for f in faces):
        return 'BAD', None

    if len(set(faces)) == n and all(len(f.verts) == 4 for f in faces):
        nxt = [None] * n
        for i, l in enumerate(loops):
            if forward:
                here, there = l.link_loop_prev.vert, l.link_loop_next.link_loop_next.vert
            else:
                here, there = l.link_loop_next.link_loop_next.vert, l.link_loop_prev.vert
            for idx, v in ((i, here), ((i + 1) % n, there)):
                if nxt[idx] is None:
                    nxt[idx] = v
                elif nxt[idx] is not v:
                    return 'BAD', None
        if len(set(nxt)) != n or set(nxt) & set(verts):
            return 'BAD', None
        return 'STRIP', (nxt, faces)

    if len(set(faces)) == 1 and len(faces[0].verts) == n:
        return 'NGON', faces[0]
    if len(set(faces)) == n and all(len(f.verts) == 3 for f in faces):
        apex = {v for f in faces for v in f.verts} - set(verts)
        if len(apex) == 1:
            c = apex.pop()
            if len(c.link_faces) == n and len(c.link_edges) == n:
                return 'FAN', (faces, c)
    return 'BAD', None


class Chain:
    """All rings of one round shape, the strips of quads between them and the caps at its ends."""

    def __init__(self):
        self.rings = []    # ordered vertex lists, all aligned (index i lines up along the shape)
        self.strips = []   # (ring_p, ring_q, faces along ring_p's edges, forward)
        self.caps = []     # (ring, kind, data, forward)
        self.fixed = set() # rings that touch other geometry: they keep their vertices


def find_chain(start):
    """Walk out from one ring. Returns (Chain, None) or (None, reason)."""
    if None in _loop_edges(start):
        return None, "The selected loop is not a closed edge loop"
    sides = {}
    visited = set(start)
    closed = False
    stopped = {}  # side -> True when the walk stopped at geometry it can't follow
    for forward in (True, False):
        seq, strips, cap = [], [], None
        cur = start
        while True:
            kind, data = _step(cur, _loop_edges(cur), forward)
            if kind == 'STRIP':
                nxt, faces = data
                strips.append(faces)
                if set(nxt) == set(start):
                    if any(a is not b for a, b in zip(nxt, start)):
                        return None, "Twisted ring shapes are not supported"
                    closed = True
                    break
                if set(nxt) & visited or len(seq) > MAX_RINGS:
                    return None, "The shape runs into itself"
                visited |= set(nxt)
                seq.append(nxt)
                cur = nxt
            elif kind == 'BAD':
                stopped[forward] = True  # this ring touches other geometry: keep it, rebuild up to it
                break
            else:
                cap = (kind, data)
                break
        sides[forward] = (seq, strips, cap)
        if closed:
            break

    chain = Chain()
    seq_a, strips_a, cap_a = sides[True]
    seq_b, strips_b, cap_b = sides.get(False, ([], [], None))
    chain.rings = list(reversed(seq_b)) + [start] + seq_a
    i0 = len(seq_b)
    for j, faces in enumerate(strips_a):
        q = i0 + j + 1 if not (closed and j == len(strips_a) - 1) else i0
        chain.strips.append((i0 + j, q, faces, True))
    for j, faces in enumerate(strips_b):
        chain.strips.append((i0 - j, i0 - j - 1, faces, False))
    if cap_a and cap_a[0] != 'OPEN':
        chain.caps.append((i0 + len(seq_a), cap_a[0], cap_a[1], True))
    if cap_b and cap_b[0] != 'OPEN':
        chain.caps.append((i0 - len(seq_b), cap_b[0], cap_b[1], False))
    if stopped.get(True):
        chain.fixed.add(i0 + len(seq_a))
    if stopped.get(False):
        chain.fixed.add(i0 - len(seq_b))
    if len(chain.fixed) >= len(chain.rings):
        return None, "The shape is joined to other geometry right at the selected loop"

    # Nothing else may hang on the rings that get rebuilt, or rebuilding them would tear the mesh
    allowed = {f for _, _, faces, _ in chain.strips for f in faces}
    for _, kind, data, _ in chain.caps:
        allowed |= {data} if kind == 'NGON' else set(data[0])
    for x, ring in enumerate(chain.rings):
        if x in chain.fixed:
            continue
        for v in ring:
            if any(f not in allowed for f in v.link_faces) or any(not e.link_faces for e in v.link_edges):
                return None, "The shape is joined to other geometry"
    return chain, None


def find_chains(bm):
    """Chains for every selected loop, one per shape. Returns (chains, reasons for skipped loops)."""
    chains, reasons, used = [], [], set()
    for loop in selected_loops(bm):
        if set(loop) & used:
            continue
        chain, why = find_chain(loop)
        if chain and chain.strips:  # line a UV seam up with the start, so it stays on an edge
            p, q, _, _ = chain.strips[0]
            seam = next((i for i in range(len(loop)) if (e := _edge_between(chain.rings[p][i], chain.rings[q][i]))
                         and e.seam), 0)
            if seam:
                chain, why = find_chain(loop[seam:] + loop[:seam])
        if chain is None:
            reasons.append(why)
            continue
        verts = {v for ring in chain.rings for v in ring}
        if verts & used:
            continue
        used |= verts
        chains.append(chain)
    return chains, reasons


# ---------------------------------------------------------------- rebuild

def _ring_shape(coords):
    """Centre, axis, in-plane basis and the polar outline (angle, radius, height) of one ring."""
    n = len(coords)
    c = sum(coords, Vector()) / n
    axis = Vector()
    for i in range(n):
        axis += (coords[i] - c).cross(coords[(i + 1) % n] - c)
    if axis.length < 1e-12:
        return None
    axis.normalize()
    d0 = coords[0] - c
    u = d0 - axis * d0.dot(axis)
    if u.length < 1e-12:
        return None
    u.normalize()
    w = axis.cross(u)
    ang, rad, hgt = [], [], []
    for p in coords:
        d = p - c
        x, y = d.dot(u), d.dot(w)
        ang.append(math.atan2(y, x) % FULL)
        rad.append(math.hypot(x, y))
        hgt.append(d.dot(axis))
    ang[0] = 0.0
    if any(ang[i + 1] <= ang[i] for i in range(n - 1)):
        return None  # points don't go round the centre in order: not a round shape
    return c, axis, u, w, ang, rad, hgt


def _segment(ang, t):
    """Index of the old ring edge that angle t falls on."""
    return max(0, min(len(ang) - 1, bisect_right(ang, t % FULL) - 1))


def _copy_edge(bm, old, new):
    """Copy seam, sharp and edge attributes (crease, bevel weight, ...) from an old edge to a new one."""
    new.seam = old.seam
    new.smooth = old.smooth
    for kind in ("float", "int", "bool", "float_vector", "float_color", "color"):
        layers = getattr(bm.edges.layers, kind, None)
        if layers is None:
            continue
        for layer in layers.values():
            new[layer] = old[layer]


def _interp_loops(face, sources):
    """Copy UVs and other corner data for each corner of a new face from the matching old face."""
    for l in face.loops:
        src = sources.get(l.vert)
        if src is not None and src.is_valid:
            l.copy_from_face_interp(src, False, True)  # (face, vert, multires): positional only


def rebuild(bm, chain, sides):
    """Replace every ring of the chain with one that has the given number of sides. Returns an error or None."""
    shapes = [_ring_shape([v.co.copy() for v in ring]) for ring in chain.rings]
    if None in shapes:
        return "Some rings are not round enough to rebuild"
    n = len(chain.rings[0])
    ts = [FULL * k / sides for k in range(sides)]
    old_ring_edges = [_loop_edges(ring) for ring in chain.rings]

    new_rings = []
    for x, (ring, (c, axis, u, w, ang, rad, hgt)) in enumerate(zip(chain.rings, shapes)):
        if x in chain.fixed:
            new_rings.append(None)  # keeps its own vertices
            continue
        verts = []
        for t in ts:
            i = _segment(ang, t)
            j = (i + 1) % n
            span = (ang[j] if j else FULL) - ang[i]
            f = (t - ang[i]) / span if span > 0 else 0.0
            r = rad[i] + (rad[j] - rad[i]) * f
            h = hgt[i] + (hgt[j] - hgt[i]) * f
            co = c + axis * h + (u * math.cos(t) + w * math.sin(t)) * r
            verts.append(bm.verts.new(co, ring[i] if f < 0.5 else ring[j]))
        new_rings.append(verts)

    def spans(ang, k):
        """Old segments for the start, end and middle of new segment k."""
        a = ts[k]
        b = ts[k + 1] if k + 1 < sides else FULL
        return _segment(ang, a + EPS), _segment(ang, b - EPS), _segment(ang, (a + b) * 0.5)

    # Side faces
    for p, q, faces, forward in chain.strips:
        ang = shapes[p][4]
        P, Q = new_rings[p], new_rings[q]
        if P is None and Q is None:
            continue  # both rings stay: so does the strip between them
        if P is None or Q is None:
            _transition(bm, chain, shapes, new_rings, ts, p, q, faces, forward)
            continue
        for k in range(sides):
            k1 = (k + 1) % sides
            sa, sb, mid = spans(ang, k)
            vs = [P[k], P[k1], Q[k1], Q[k]] if forward else [P[k1], P[k], Q[k], Q[k1]]
            face = bm.faces.new(vs, faces[mid])
            face.select_set(faces[mid].select)
            _interp_loops(face, {P[k]: faces[sa], Q[k]: faces[sa], P[k1]: faces[sb], Q[k1]: faces[sb]})
        # rails that line up with an old one keep its seam / sharp / crease
        old_p, old_q = chain.rings[p], chain.rings[q]
        for k, t in enumerate(ts):
            i = _segment(ang, t + EPS)
            if abs(ang[i] - t) < 1e-5:
                old = _edge_between(old_p[i], old_q[i])
                new = _edge_between(P[k], Q[k])
                if old and new:
                    _copy_edge(bm, old, new)

    # Caps
    for r, kind, data, forward in chain.caps:
        ang = shapes[r][4]
        E = new_rings[r]
        if kind == 'NGON':
            vs = E if forward else list(reversed(E))
            face = bm.faces.new(vs, data)
            face.select_set(data.select)
            _interp_loops(face, {v: data for v in E})
        else:
            tris, apex = data
            for k in range(sides):
                k1 = (k + 1) % sides
                sa, sb, mid = spans(ang, k)
                vs = [E[k], E[k1], apex] if forward else [E[k1], E[k], apex]
                face = bm.faces.new(vs, tris[mid])
                face.select_set(tris[mid].select)
                _interp_loops(face, {E[k]: tris[sa], E[k1]: tris[sb], apex: tris[mid]})

    # Ring edges keep the flags (and selection) of the old ring edge they lie on
    for x, ring in enumerate(new_rings):
        if ring is None:
            continue
        ang = shapes[x][4]
        for k in range(sides):
            new = _edge_between(ring[k], ring[(k + 1) % sides])
            old = old_ring_edges[x][spans(ang, k)[2]]
            if new and old:
                _copy_edge(bm, old, new)
                new.select_set(old.select)

    bmesh.ops.delete(bm, geom=list({v for x, ring in enumerate(chain.rings) if x not in chain.fixed for v in ring}),
                     context='VERTS')
    return None


def _transition(bm, chain, shapes, new_rings, ts, p, q, faces, forward):
    """Join a ring that keeps its vertices to a rebuilt one: walk round both by angle and make a quad where
    their points line up, a triangle where one has a point the other hasn't."""
    keep = p if new_rings[p] is None else q
    built = q if keep == p else p
    c, axis, u, w = shapes[built][:4]
    old_ang = shapes[p][4]
    kept = [(math.atan2((v.co - c).dot(w), (v.co - c).dot(u)) % FULL, v) for v in chain.rings[keep]]
    start = min(range(len(kept)), key=lambda i: kept[i][0])
    kept = kept[start:] + kept[:start]
    new = list(zip(ts, new_rings[built]))
    A, B = (kept, new) if keep == p else (new, kept)  # A runs along ring p, B along ring q
    na, nb = len(A), len(B)

    def angle(lst, i):
        return lst[i % len(lst)][0] + FULL * (i // len(lst))

    def src(t):
        return faces[_segment(old_ang, t)]

    i = j = 0
    while i < na or j < nb:
        a_next = angle(A, i + 1) if i < na else math.inf
        b_next = angle(B, j + 1) if j < nb else math.inf
        a0, b0 = A[i % na][1], B[j % nb][1]
        if abs(a_next - b_next) < 1e-4:
            vs = [a0, A[(i + 1) % na][1], B[(j + 1) % nb][1], b0]
            mid = (a_next + angle(A, i)) * 0.5
            i, j = i + 1, j + 1
        elif a_next < b_next:
            vs = [a0, A[(i + 1) % na][1], b0]
            mid = (a_next + angle(A, i)) * 0.5
            i += 1
        else:
            vs = [a0, B[(j + 1) % nb][1], b0]
            mid = (b_next + angle(B, j)) * 0.5
            j += 1
        if len(set(vs)) < 3:
            continue
        if not forward:
            vs.reverse()
        old = src(mid)
        try:
            face = bm.faces.new(vs, old)
        except ValueError:
            continue  # already exists
        face.select_set(old.select)
        _interp_loops(face, {v: old for v in vs})


# ---------------------------------------------------------------- rings along the shape

def _strip_map(chain):
    """Strip faces keyed by both (p, q) and (q, p)."""
    out = {}
    for p, q, faces, _ in chain.strips:
        out.setdefault((p, q), faces)
        out.setdefault((q, p), faces)
    return out


def ring_span(chain, use_faces):
    """The run of rings whose segment count changes along the shape.

    With faces selected it is the rings the selected faces span (a bevel, a fillet, one part of a tube),
    otherwise the whole shape. Returns (ring indices in order, cyclic) or None when there is nothing to change.
    A cyclic span is a closed shape (a torus) taken all the way round.
    """
    L = len(chain.rings)
    strips = _strip_map(chain)
    closed = (L - 1, 0) in strips and L > 2
    pairs = [(x, x + 1) for x in range(L - 1)] + ([(L - 1, 0)] if closed else [])
    if not pairs:
        return None
    sel = [any(f.select for f in strips[p]) for p in pairs] if use_faces else [True] * len(pairs)
    if not any(sel):
        sel = [True] * len(pairs)
    if closed and all(sel):
        return list(range(L)), True
    if closed:
        # start right after the longest run of unselected strips, so the span never wraps over them
        best, run, best_end = -1, 0, 0
        for k in range(2 * len(pairs)):
            run = 0 if sel[k % len(pairs)] else run + 1
            if run > best:
                best, best_end = run, k
        start = (best_end + 1) % len(pairs)
        order = [(start + k) % len(pairs) for k in range(len(pairs))]
        chosen = [k for k in order if sel[k]]
        first, last = order.index(chosen[0]), order.index(chosen[-1])
        return [(order[first] + k) % L for k in range(last - first + 2)], False
    idx = [k for k, s in enumerate(sel) if s]
    return list(range(idx[0], idx[-1] + 2)), False


def span_segments(span):
    seq, cyclic = span
    return len(seq) if cyclic else len(seq) - 1


def resample_rings(bm, chain, span, segs, profile='SMOOTH'):
    """Rebuild the rings inside the span so it has 'segs' segments along the shape. Its end rings stay
    (a cyclic span keeps its first ring); the new rings are spaced evenly along the old profile, following a
    smooth curve through the old rings ('SMOOTH') or straight lines between them ('LINEAR').
    Returns an error or None."""
    seq, cyclic = span
    L = len(seq)
    m = L if cyclic else L - 1
    rings = [chain.rings[s] for s in seq]
    n = len(rings[0])
    if any(len(r) != n for r in rings):
        return "The rings along this shape don't have the same number of sides"
    strips = _strip_map(chain)
    seg_faces = []
    for s in range(m):
        faces = strips.get((seq[s], seq[(s + 1) % L]))
        if faces is None:
            return "The rings along this shape are not joined by quads"
        seg_faces.append(faces)

    def ring_at(s):
        return rings[s % L] if cyclic else rings[s]

    # parameter along the shape: average distance between rings, 0..1
    d = [sum((ring_at(s + 1)[i].co - ring_at(s)[i].co).length for i in range(n)) / n for s in range(m)]
    total = sum(d)
    if total < 1e-9:
        return "The rings along this shape are on top of each other"
    u = [0.0]
    for x in d:
        u.append(u[-1] + x / total)
    u[-1] = 1.0

    # rings just outside the span give the curve its direction at the ends
    outer = {}
    if not cyclic:
        rl = len(chain.rings)
        closed = (rl - 1, 0) in strips and rl > 2
        for s, nb in ((-1, seq[0] - 1), (L, seq[-1] + 1)):
            if closed:
                nb %= rl
            if 0 <= nb < rl and nb not in seq and len(chain.rings[nb]) == n:
                ref = rings[0] if s < 0 else rings[-1]
                dd = sum((chain.rings[nb][i].co - ref[i].co).length for i in range(n)) / n
                if dd > 1e-9:
                    outer[s] = ([v.co.copy() for v in chain.rings[nb]], u[0] - dd / total if s < 0 else 1.0 + dd / total)

    cos = [[v.co.copy() for v in ring_at(s)] for s in range(m + 1)]

    def point(s, i):
        if cyclic:
            return cos[s % m][i], u[s % m] + (s // m)
        if s in outer:
            return outer[s][0][i], outer[s][1]
        if 0 <= s <= m:
            return cos[s][i], u[s]
        return None

    def tangent(s, i):
        a, b = point(s - 1, i), point(s + 1, i)
        if a and b:
            return (b[0] - a[0]) / (b[1] - a[1])
        if b:
            p = point(s, i)
            return (b[0] - p[0]) / (b[1] - p[1])
        p = point(s, i)
        return (p[0] - a[0]) / (p[1] - a[1])

    def find(t):
        return max(0, min(m - 1, bisect_right(u, t) - 1))

    def position(t, i):
        s = find(t)
        p0, u0 = cos[s][i], u[s]
        p1, u1 = cos[s + 1][i], u[s + 1]
        h = u1 - u0
        f = (t - u0) / h if h > 0 else 0.0
        if profile == 'LINEAR' or h <= 0:
            return p0.lerp(p1, f)
        m0, m1 = tangent(s, i) * h, tangent(s + 1, i) * h
        f2, f3 = f * f, f * f * f
        return (p0 * (2 * f3 - 3 * f2 + 1) + m0 * (f3 - 2 * f2 + f) + p1 * (-2 * f3 + 3 * f2) + m1 * (f3 - f2))

    # selected edge loops inside the span move to the nearest new ring
    picked = [u[s] for s in range(1, m) if all(e.select for e in _loop_edges(rings[s]))]
    # new faces would drop the selection of the end rings they share: put it back afterwards
    kept_sel = [e for r in (rings[0], rings[-1]) for e in _loop_edges(r) if e and e.select]
    old_faces = {f for faces in seg_faces for f in faces}

    ts = [k / segs for k in range(segs + 1)]
    new_rings = [rings[0]]
    for k in range(1, segs):
        t = ts[k]
        s = find(t)
        near = s if t - u[s] < u[s + 1] - t else s + 1
        example = ring_at(near)
        new_rings.append([bm.verts.new(position(t, i), example[i]) for i in range(n)])
    new_rings.append(rings[0] if cyclic else rings[-1])

    for k in range(segs):
        A, B = new_rings[k], new_rings[k + 1]
        s_mid = find((ts[k] + ts[k + 1]) * 0.5)
        s_a, s_b = find(ts[k] + EPS), find(ts[k + 1] - EPS)
        old_a = ring_at(s_mid)
        for i in range(n):
            i1 = (i + 1) % n
            old = seg_faces[s_mid][i]
            # keep the old face's direction
            lp = next((l for l in old.loops if l.vert is old_a[i]), None)
            fwd = lp is not None and lp.link_loop_next.vert is old_a[i1]
            vs = [A[i], A[i1], B[i1], B[i]] if fwd else [B[i], B[i1], A[i1], A[i]]
            try:
                face = bm.faces.new(vs, old)
            except ValueError:
                continue
            if old.select:
                face.select_set(True)
            _interp_loops(face, {A[i]: seg_faces[s_a][i], A[i1]: seg_faces[s_a][i],
                                 B[i]: seg_faces[s_b][i], B[i1]: seg_faces[s_b][i]})
            rail_old = _edge_between(ring_at(s_mid)[i], ring_at(s_mid + 1)[i])
            rail_new = _edge_between(A[i], B[i])
            if rail_old and rail_new:
                _copy_edge(bm, rail_old, rail_new)
        if 0 < k:
            # a new ring that lies on an old one keeps its seams, sharp edges and creases
            s = find(ts[k] + EPS)
            if abs(u[s] - ts[k]) < 1e-5:
                old_edges = _loop_edges(ring_at(s))
                for i in range(n):
                    e = _edge_between(A[i], A[(i + 1) % n])
                    if e and old_edges[i]:
                        _copy_edge(bm, old_edges[i], e)

    for t in picked:
        k = min(range(len(new_rings)), key=lambda j: abs(ts[j] - t))
        for e in _loop_edges(new_rings[k]):
            if e:
                e.select_set(True)
    for e in kept_sel:
        e.select_set(True)

    # old strips go, and with them the old inner rings (the end rings stay: the new faces use them)
    bmesh.ops.delete(bm, geom=list(old_faces), context='FACES')
    old_inner = rings[1:] if cyclic else rings[1:-1]
    left = [v for r in old_inner for v in r if v.is_valid]
    if left:
        bmesh.ops.delete(bm, geom=left, context='VERTS')
    return None


# ---------------------------------------------------------------- operator

_NO_SHAPE = "Select an edge loop that goes around a round shape, or the shape's faces"
_DIGITS = {w: str(i) for i, w in enumerate(
    ("ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE"))}
_DIGITS.update({f"NUMPAD_{i}": str(i) for i in range(10)})


class KEYOPS_OT_set_cylinder_sides(bpy.types.Operator):
    bl_idname = "keyops.set_cylinder_sides"
    bl_label = "Set Cylinder Sides"
    bl_description = ("Change how many sides a cylinder, tube, pipe, torus or other round shape has, keeping its outline, "
                      "or how many rings (bevel, fillet or dome segments) it has along its length.\n"
                      "Select one edge loop that goes around it, or its faces. "
                      "Wheel: count. Ctrl Wheel: double or halve. S: sides / rings. P: profile. Type a number to set it")
    bl_options = {'REGISTER', 'UNDO'}

    direction: EnumProperty(name="Change", items=(
        ("SIDES", "Sides", "Change the number of sides around the shape"),
        ("RINGS", "Rings", "Change the number of rings along the shape: the segments of a bevel, fillet or dome "
                           "when its faces are selected, the whole shape otherwise"))) # type: ignore
    mode: EnumProperty(name="Count", items=(
        ("CHANGE", "Add / Remove", "Add or remove sides and rings on every selected shape"),
        ("EXACT", "Exact Count", "Give every selected shape the same number of sides and rings"))) # type: ignore
    change: IntProperty(name="Sides", default=0, soft_min=-64, soft_max=64,
                        description="Sides to add to every shape (or remove, below 0). A shape keeps at least 3") # type: ignore
    sides: IntProperty(name="Sides", default=16, min=3, soft_max=256, max=4096,
                       description="Number of sides every selected shape gets") # type: ignore
    ring_change: IntProperty(name="Rings", default=0, soft_min=-64, soft_max=64,
                             description="Segments to add along every shape (or remove, below 0). "
                                         "At least 1 is kept, 3 on a closed shape like a torus") # type: ignore
    rings: IntProperty(name="Rings", default=0, min=0, soft_max=256, max=4096,
                       description="Number of segments along every shape. 0 keeps the current count") # type: ignore
    profile: EnumProperty(name="Profile", items=(
        ("SMOOTH", "Smooth", "New rings follow a smooth curve through the old ones, so a round bevel stays round"),
        ("LINEAR", "Linear", "New rings lie on straight lines between the old ones"))) # type: ignore

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.row().prop(self, "direction", expand=True)
        layout.row().prop(self, "mode", expand=True)
        exact = self.mode == "EXACT"
        sides, rings = ("sides", "rings") if exact else ("change", "ring_change")
        if self.direction == "SIDES":
            layout.prop(self, sides)
            other, value = "Rings", (self.rings or "Keep") if exact else f"{self.ring_change:+d}"
        else:
            layout.prop(self, rings)
            layout.prop(self, "profile")
            other, value = "Sides", self.sides if exact else f"{self.change:+d}"
        # the other direction still applies: show what it is set to
        row = layout.row()
        row.enabled = False
        row.label(text=f"{other}: {value}")

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH'

    def _wants_rings(self):
        return self.rings > 0 if self.mode == "EXACT" else self.ring_change != 0

    def apply(self, context):
        done, reasons = 0, []
        for obj in _mesh_objects(context):
            me = obj.data
            bm = bmesh.from_edit_mesh(me)
            use_faces = any(f.select for f in bm.faces)
            chains, why = find_chains(bm)
            reasons += why
            if not chains:
                continue
            for chain in chains:
                old = len(chain.rings[0])
                target = self.sides if self.mode == "EXACT" else old + self.change
                target = max(3, target)
                if target != old:
                    err = rebuild(bm, chain, target)
                    if err:
                        reasons.append(err)
                        continue
                done += 1
            if self._wants_rings():
                bm.select_flush_mode()
                for chain in find_chains(bm)[0]:
                    span = ring_span(chain, use_faces)
                    if span is None:
                        reasons.append("This shape has no rings to change")
                        continue
                    old = span_segments(span)
                    target = self.rings if self.mode == "EXACT" else old + self.ring_change
                    target = max(3 if span[1] else 1, target)
                    if target != old:
                        err = resample_rings(bm, chain, span, target, self.profile)
                        if err:
                            reasons.append(err)
            bm.select_flush_mode()
            bm.normal_update()
            bmesh.update_edit_mesh(me, loop_triangles=True, destructive=True)
        return done, reasons

    def execute(self, context):
        done, reasons = self.apply(context)
        if not done:
            self.report({'WARNING'}, reasons[0] if reasons else _NO_SHAPE)
            return {'CANCELLED'}
        if reasons:
            self.report({'INFO'}, f"Skipped {len(reasons)} shape(s): {reasons[0]}")
        return {'FINISHED'}

    # ---- interactive: wheel changes the count, S switches between sides and rings
    def invoke(self, context, event):
        objs = _mesh_objects(context)
        counts, segs, reasons = [], [], []
        for obj in objs:
            obj.update_from_editmode()
            bm = bmesh.from_edit_mesh(obj.data)
            use_faces = any(f.select for f in bm.faces)
            chains, why = find_chains(bm)
            counts += [len(c.rings[0]) for c in chains]
            for c in chains:
                span = ring_span(c, use_faces)
                if span:
                    segs.append((span_segments(span), span[1]))
            reasons += why
        if not counts:
            self.report({'WARNING'}, reasons[0] if reasons else _NO_SHAPE)
            return {'CANCELLED'}
        self._base = counts[0]
        self._single = len(counts) == 1
        self._min_change = 3 - min(counts)
        self._base_rings = segs[0][0] if segs else None
        self._min_ring_change = min(((3 if cyc else 1) - s for s, cyc in segs), default=0)
        self._backup, self._selection = {}, {}
        for obj in objs:
            bm = bmesh.from_edit_mesh(obj.data)
            tmp = bpy.data.meshes.new(".keyops_cylinder_sides_backup")
            bm.to_mesh(tmp)
            self._backup[obj.name] = tmp
            self._selection[obj.name] = ([v.index for v in bm.verts if v.select],
                                         [e.index for e in bm.edges if e.select],
                                         [f.index for f in bm.faces if f.select])
        self.mode, self.change, self.ring_change, self.direction = "CHANGE", 0, 0, "SIDES"
        self._typed = ""
        self._dirty = False
        # input only sets the counts; the mesh is rebuilt on the next timer tick, so fast scrolling on a
        # heavy mesh rebuilds once instead of once per tick
        self._timer = context.window_manager.event_timer_add(0.03, window=context.window)
        context.window_manager.modal_handler_add(self)
        self._update(context)
        return {'RUNNING_MODAL'}

    def _restore(self, context):
        for obj in _mesh_objects(context):
            tmp = self._backup.get(obj.name)
            if tmp is None:
                continue
            bm = bmesh.from_edit_mesh(obj.data)
            bm.clear()
            bm.from_mesh(tmp)
            # the copy doesn't keep the selection: put it back (same element order as when it was made)
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            verts, edges, faces = self._selection.get(obj.name, ((), (), ()))
            for i in verts:
                bm.verts[i].select = True
            for i in edges:
                bm.edges[i].select = True
            for i in faces:
                bm.faces[i].select = True
            bmesh.update_edit_mesh(obj.data, loop_triangles=True, destructive=True)

    def _cleanup(self, context):
        if getattr(self, "_timer", None) is not None:
            context.window_manager.event_timer_remove(self._timer)
            self._timer = None
        for tmp in self._backup.values():
            bpy.data.meshes.remove(tmp)
        self._backup = {}
        context.area.header_text_set(None)
        context.workspace.status_text_set(None)

    def _header(self, context):
        def count(base, change):
            if base is None:
                return "-"
            return f"{base + change}" if self._single else f"{change:+d}"
        sides = count(self._base, self.change)
        rings = count(self._base_rings, self.ring_change)
        typed = f"{self._typed}|" if self._typed else None
        if self.direction == "SIDES":
            sides = f"[{typed or sides}]"
        else:
            rings = f"[{typed or rings}]"
        profile = "Smooth" if self.profile == "SMOOTH" else "Linear"
        context.area.header_text_set(f"Sides: {sides}    Rings: {rings}    Profile: {profile}")

    def _update(self, context):
        self._restore(context)
        self.apply(context)
        self._header(context)

        def status(header, ctx):
            row = header.layout.row()
            for icon, label in (('MOUSE_MMB_SCROLL', "Count"), ('EVENT_CTRL', "+ Wheel: Double / Halve"),
                                ('EVENT_S', "Sides / Rings"), ('EVENT_P', "Profile"),
                                ('MOUSE_LMB', "Confirm"), ('MOUSE_RMB', "Cancel")):
                row.label(text=label, icon=safe_icon(icon))
        context.workspace.status_text_set(status)

    def _set(self, value):
        """Set the change for the active direction, kept above the minimum."""
        if self.direction == "SIDES":
            self.change = max(self._min_change, value)
        else:
            self.ring_change = max(self._min_ring_change, value)

    def modal(self, context, event):
        rings = self.direction == "RINGS"
        base = self._base_rings if rings else self._base
        change = self.ring_change if rings else self.change
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'NUMPAD_PLUS', 'NUMPAD_MINUS'} and event.value == 'PRESS':
            if base is None:
                return {'RUNNING_MODAL'}
            self._typed = ""
            up = event.type in {'WHEELUPMOUSE', 'NUMPAD_PLUS'}
            if event.ctrl:
                current = base + change
                self._set((current * 2 if up else current // 2) - base)
            else:
                self._set(change + (1 if up else -1))
            self._dirty = True
            self._header(context)
        elif event.type in _DIGITS and event.value == 'PRESS' and base is not None:
            self._typed = (self._typed + _DIGITS[event.type])[-4:]
            self._set(int(self._typed) - base)
            self._dirty = True
            self._header(context)
        elif event.type == 'BACK_SPACE' and event.value == 'PRESS' and self._typed:
            self._typed = self._typed[:-1]
            self._set((int(self._typed) if self._typed else base) - base)
            self._dirty = True
            self._header(context)
        elif event.type == 'S' and event.value == 'PRESS':
            self.direction = "SIDES" if rings else "RINGS"
            self._typed = ""
            self._header(context)
        elif event.type == 'P' and event.value == 'PRESS':
            self.profile = "LINEAR" if self.profile == "SMOOTH" else "SMOOTH"
            self._dirty = self._dirty or self._wants_rings()
            self._header(context)
        elif event.type == 'TIMER' and self._dirty:
            self._dirty = False
            self._update(context)
        elif event.type in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER', 'SPACE'} and event.value == 'PRESS':
            if self._dirty:
                self._update(context)
            self._cleanup(context)
            return {'FINISHED'}
        elif event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._restore(context)
            self._cleanup(context)
            return {'CANCELLED'}
        elif event.type in {'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'}:
            return {'PASS_THROUGH'}  # let the view be moved while adjusting
        return {'RUNNING_MODAL'}


def register():
    bpy.utils.register_class(KEYOPS_OT_set_cylinder_sides)


def unregister():
    bpy.utils.unregister_class(KEYOPS_OT_set_cylinder_sides)
