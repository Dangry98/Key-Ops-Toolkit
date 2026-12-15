"""Marking menus for Key Ops pie menus (Pie Style: Marking).

Press the key and flick: the direction picks the item, not the button under the mouse, and releasing
the key runs it, even before the menu has appeared. Hold still and the menu shows. Items that open
another pie menu open it right where the mouse is once you move well past them (or pause on them), so you
can keep flicking. Like Maya, moving back to the previous dot goes back to that menu (Backspace does too).
Items listed under the menu that open a submenu show it as a list beside them (a cascade), like Maya's.
Items show their icons beside their labels, like Maya's (picked up from the editor's header, see _request_icons).
A quick tap leaves the menu open to click; releasing in the middle cancels.
Drawn in dark charcoal items with Blender's selection blue as the highlight; every colour and size can be changed.
"""

import math
import time

import blf
import bpy
import gpu
from bpy.props import BoolProperty, StringProperty
from gpu_extras.batch import batch_for_shader

SHOW_DELAY = 0.2  # menu drawn after the key is held this long, like Maya; the mark line shows at once (a flick picks without waiting)
TAP_TIME = 0.25    # a press shorter than this, without moving, leaves the menu open to click
SUB_PAUSE = 0.15   # resting this long on an item that opens a submenu opens it, like Maya
REST_MOVE = 4      # the mouse counts as resting while it stays within this many pixels
TURN_COS = math.cos(math.radians(40))   # a mark bending more than this has turned a corner
BACK_COS = math.cos(math.radians(150))  # one bending more than this heads back instead
BACK_PAUSE = 0.2   # resting this long on the previous dot goes back to that menu (Backspace: at once)
SUB_SPACING = 1.6  # flicking opens a submenu this many item distances out, past the items, so the dots spread out
ICON_SIZE = 16     # Blender's icon size at UI scale 1
ICON_GAP = 5       # between an item's icon and its label
# compass direction of each 45 degree sector, counter-clockwise from the right
SECTORS = ("E", "NE", "N", "NW", "W", "SW", "S", "SE")
DIR_VECTORS = {d: (math.cos(i * math.pi / 4), math.sin(i * math.pi / 4)) for i, d in enumerate(SECTORS)}


# Key Ops look: compact charcoal items, rounded a little, highlighted in Blender's selection blue
MARK_ITEM = (0.17, 0.17, 0.18, 0.96)
MARK_BORDER = (0.09, 0.09, 0.10, 1.0)
MARK_TEXT = (0.90, 0.90, 0.91, 1.0)
MARK_HIGHLIGHT = (0.278, 0.447, 0.702, 1.0)   # Blender's default selection blue (#4772B3)
MARK_TEXT_HIGHLIGHT = (1.0, 1.0, 1.0, 1.0)
MARK_LINE = (0.278, 0.447, 0.702, 0.85)       # the mark line, in the highlight colour
MARK_RING = (0.90, 0.90, 0.91, 0.9)
MARK_LINE_WIDTH = 2.0
MARK_BOX_H = 22      # box height
MARK_PAD = 14        # space each side of the label
MARK_FONT = 11       # label size
MARK_CORNER = 4      # corner rounding
MARK_SIDE = 64       # left/right boxes: inner edge this far beside the centre
MARK_DIAG_X = 46     # corner boxes: inner edge this far beside the centre ...
MARK_DIAG_Y = 36     # ... and their middle this far above or below it
MARK_TOP = 66        # top/bottom boxes: middle this far above or below the centre
MARK_LAYOUT = {      # direction: (horizontal side, inner edge offset, vertical offset of the box middle)
    "E": (1, MARK_SIDE, 0), "W": (-1, MARK_SIDE, 0),
    "NE": (1, MARK_DIAG_X, MARK_DIAG_Y), "NW": (-1, MARK_DIAG_X, MARK_DIAG_Y),
    "SE": (1, MARK_DIAG_X, -MARK_DIAG_Y), "SW": (-1, MARK_DIAG_X, -MARK_DIAG_Y),
    "N": (0, 0, MARK_TOP), "S": (0, 0, -MARK_TOP)}


def _look():
    """The marking menu look from the preferences (Key Ops defaults if they can't be read)."""
    from .utils.pref_utils import get_keyops_prefs
    p = get_keyops_prefs()
    if not hasattr(p, "marking_item_color"):
        class Defaults:
            marking_item_color, marking_border_color, marking_text_color = MARK_ITEM, MARK_BORDER, MARK_TEXT
            marking_highlight_color, marking_highlight_text_color = MARK_HIGHLIGHT, MARK_TEXT_HIGHLIGHT
            marking_line_color, marking_center_color, marking_center, marking_text_align = MARK_LINE, MARK_RING, "RING", "LEFT"
            marking_line_width, marking_box_height, marking_padding, marking_font_size = MARK_LINE_WIDTH, MARK_BOX_H, MARK_PAD, MARK_FONT
            marking_corner, marking_side, marking_diag_x, marking_diag_y, marking_top = MARK_CORNER, MARK_SIDE, MARK_DIAG_X, MARK_DIAG_Y, MARK_TOP
            marking_delay = SHOW_DELAY
            marking_show_icons = True
            marking_use_theme, marking_antialias, marking_shadow = True, True, True
        return Defaults
    return p


def _pm():
    from . import pie_menus
    return pie_menus


def _shader():
    return gpu.shader.from_builtin('UNIFORM_COLOR')


_smooth = True  # anti-aliased edges and lines for the menu being drawn (set per draw from the look)

_viewport = None  # (width, height) lines are drawn for when not into the region itself (an offscreen image)

_batch = None  # while set, _fill and _poly gather shapes into it instead of drawing them (see _collect)


class _collect:
    """Within `with _collect():`, shapes are gathered by colour and each colour is drawn as one GPU batch at the
    end, in the order the colours first came up (fills first, then lines). Building a batch costs far more than
    drawing it, so a menu draws in a handful of batches instead of a dozen per box."""

    def __enter__(self):
        global _batch
        self.outer, self.tris, self.lines = _batch, {}, {}
        _batch = self
        return self

    def __exit__(self, *exc):
        global _batch
        _batch = self.outer
        for color, (verts, indices) in self.tris.items():
            _fill(verts, indices, color)
        for (color, width), pts in self.lines.items():
            _draw_lines(pts, color, width, 'LINES')
        return False


def _poly(points, color, width=1.0, closed=False):
    """A line through the points: smooth (anti-aliased) or crisp."""
    pts = list(points) + ([points[0]] if closed else [])
    if len(pts) < 2:
        return
    if _batch is not None:  # gathered as separate segments, so many lines share one batch
        seg = _batch.lines.setdefault((tuple(color), width), [])
        seg += [p for pair in zip(pts, pts[1:]) for p in pair]
        return
    _draw_lines(pts, color, width, 'LINE_STRIP')


def _draw_lines(pts, color, width, kind):
    sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR') if _smooth else _shader()
    _draw_line_batch(batch_for_shader(sh, kind, {"pos": pts}), color, width)


def _draw_line_batch(batch, color, width):
    """Draw lines already made into a batch (for the shader _smooth picks): smooth (anti-aliased) or crisp."""
    gpu.state.blend_set('ALPHA')
    if _smooth:
        region = bpy.context.region
        sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
        sh.bind()
        sh.uniform_float("viewportSize", _viewport or (region.width, region.height))
        sh.uniform_float("lineWidth", width)
        sh.uniform_float("color", color)
        try:
            sh.uniform_bool("lineSmooth", True)
        except (ValueError, AttributeError):
            pass  # smooth is the default where the setting doesn't exist
        batch.draw(sh)
        return
    sh = _shader()
    gpu.state.line_width_set(width)
    sh.bind()
    sh.uniform_float("color", color)
    batch.draw(sh)
    gpu.state.line_width_set(1.0)


def _fill(verts, indices, color):
    if _batch is not None:
        got = _batch.tris.setdefault(tuple(color), ([], []))
        o = len(got[0])
        got[0].extend(verts)
        got[1].extend([(a + o, b + o, c + o) for a, b, c in indices])
        return
    gpu.state.blend_set('ALPHA')  # blf.draw turns blending off when it's done
    sh = _shader()
    batch = batch_for_shader(sh, 'TRIS', {"pos": verts}, indices=indices)
    sh.bind()
    sh.uniform_float("color", color)
    batch.draw(sh)


def _tri(points, color):
    _fill(points, [(0, 1, 2)], color)
    if _smooth:
        _poly(points, color, 1.0, closed=True)


_corner_trig = {}  # segments: the corners' (cos, sin) per corner, worked out once


def _corners(segments):
    got = _corner_trig.get(segments)
    if got is None:
        got = _corner_trig[segments] = [
            [(math.cos(math.radians(a0 + 90 * k / segments)), math.sin(math.radians(a0 + 90 * k / segments)))
             for k in range(segments + 1)] for a0 in (-90, 0, 90, 180)]
    return got


_fan = {}  # point count: the triangles of a fan around a centre vertex 0, worked out once


def _rounded_outline(x, y, w, h, r, segments=10):
    r = max(0.0, min(r, w / 2, h / 2))
    if r <= 0:
        return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    pts = []
    for (cx, cy), trig in zip(((x + w - r, y + r), (x + w - r, y + h - r), (x + r, y + h - r), (x + r, y + r)),
                              _corners(segments)):
        pts += [(cx + r * c, cy + r * s) for c, s in trig]
    return pts


def _rounded(x, y, w, h, r, color, edge=None):
    """A filled box with rounded corners; smooth edges in the edge colour (or its own) when anti-aliasing."""
    pts = _rounded_outline(x, y, w, h, r)
    verts = [(x + w / 2, y + h / 2)] + pts
    n = len(pts)
    if n not in _fan:
        _fan[n] = [(0, i, i % n + 1) for i in range(1, n + 1)]
    _fill(verts, _fan[n], color)
    if _smooth:
        _poly(pts, edge or color, 1.0, closed=True)


def _shadow(x, y, w, h, r, strength=0.22, size=5.0):
    """A soft drop shadow under a box, like Blender's menus."""
    _shadows([(x, y, w, h)], r, strength, size)


class _record(_collect):
    """Like _collect, but keeps what was gathered instead of drawing it (see _shadows)."""

    def __exit__(self, *exc):
        global _batch
        _batch = self.outer
        return False


_shadow_cache = {}  # what the shadows were made from -> their GPU batches, so a menu builds them once, not every frame


def _shadows(rects, r, strength=0.22, size=5.0):
    """Soft drop shadows under boxes (x, y, w, h), one batch per shadow step for all of them.
    Black over black blends the same in any order, so stepping across boxes looks the same as box by box.

    They're the costliest part of a menu (five rounded boxes per box) and don't change while the mouse moves,
    so the batches are made once for these boxes and drawn again from the cache on every later frame."""
    key = (tuple((round(x, 1), round(y, 1), round(w, 1), round(h, 1)) for x, y, w, h in rects),
           round(r, 2), strength, round(size, 2), _smooth)
    got = _shadow_cache.get(key)
    if got is None:
        if len(_shadow_cache) > 64:  # menus at other places: the old ones won't come back
            _shadow_cache.clear()
        got = _shadow_cache[key] = []
        line_sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR') if _smooth else _shader()
        steps = 5
        for i in range(steps, 0, -1):
            grow = size * i / steps
            a = strength * (1 - (i - 1) / steps) / steps * 2
            with _record() as rec:
                for x, y, w, h in rects:
                    _rounded(x - grow, y - grow - 1.5, w + 2 * grow, h + 2 * grow, r + grow, (0, 0, 0, a))
            for color, (verts, indices) in rec.tris.items():
                got.append(("TRIS", batch_for_shader(_shader(), 'TRIS', {"pos": verts}, indices=indices), color, 0))
            for (color, width), pts in rec.lines.items():
                got.append(("LINES", batch_for_shader(line_sh, 'LINES', {"pos": pts}), color, width))
    sh = _shader()
    for kind, batch, color, width in got:
        if kind == "TRIS":
            gpu.state.blend_set('ALPHA')
            sh.bind()
            sh.uniform_float("color", color)
            batch.draw(sh)
        else:
            _draw_line_batch(batch, color, width)


def _circle_points(cx, cy, r, segments=32):
    return [(cx + r * math.cos(a), cy + r * math.sin(a)) for a in (i * 2 * math.pi / segments for i in range(segments))]


def _disc(cx, cy, r, fill, outline, segments=32):
    pts = _circle_points(cx, cy, r, segments)
    _fill([(cx, cy)] + pts, [(0, i, i % segments + 1) for i in range(1, segments + 1)], fill)
    _poly(pts, outline, 1.0, closed=True)


def _circle(cx, cy, r, color, width=1.5, segments=32):
    _poly(_circle_points(cx, cy, r, segments), color, width, closed=True)


class Cascade:
    """A submenu shown as a list beside a listed item, like Maya's cascading menus (window coordinates)."""

    def __init__(self, pie, anchor, x, top):
        self.uid = pie.uid
        self.anchor = anchor   # the item (in the list or cascade before it) that opened it
        self.x, self.top = x, top


class Level:
    """One open marking menu: which pie and where its centre is (window coordinates)."""

    def __init__(self, pie, x, y):
        self.uid = pie.uid
        self.x, self.y = x, y


class MenuState:
    """Everything an open marking menu needs, kept in plain Python, not on the operator.

    The draw callback only ever sees this object, never the operator or a stored Blender region: when Blender
    ends the operator from outside (loading a file, closing the window, disabling the add-on) those are freed,
    and touching them from a draw callback can crash Blender. The region is remembered by its address only."""

    def __init__(self, pie, event, key, region):
        self.mx, self.my = event.mouse_x, event.mouse_y
        self.levels = [Level(pie, self.mx, self.my)]
        self.start = time.time()
        self.moved = False
        self.click_mode = False
        self.key = key
        self.region_ptr = region.as_pointer()
        self.handle = None
        self.space = None
        self.timer = None
        self.hover = None    # (level count, item index) of the submenu item the mouse rests on
        self.hover_t = 0.0
        self.cascades = []   # cascading lists open beside the listed items, outermost first
        self.where = None    # where the active item is: "radial", "list" or ("cascade", depth)
        self.tablet = False  # the last event came from a pen tablet
        self.back_t = None   # when the mouse got onto the previous dot (going back waits for BACK_PAUSE)
        self.far = (self.mx, self.my)   # where the mark's current stroke got to before it turned (see _stroke)
        self.rest = (self.mx, self.my)  # where the mouse came to rest (a pause on a submenu item opens it)
        self.cache = {}      # layouts worked out since the last event (kept over timer ticks, see modal)
        self.icons_seen = 0  # how many icons the cache had when the layouts were worked out
        self.was_shown = False  # whether the menu was drawn at the last event (a timer tick redraws when it changes)

    def _shown(self):
        """True once the menu is drawn: at once after a tap, else after the key is held a moment."""
        return self.click_mode or time.time() - self.start >= getattr(_look(), "marking_delay", SHOW_DELAY)

    def _aim(self):
        """The point an item's direction is read from: while the mark turns a corner, the corner (so the lit
        item doesn't drift as the mouse heads off for the submenu), else the mouse. Clicking reads the mouse."""
        return (self.mx, self.my) if self.click_mode else self.far

    def _direction_item(self, context, pie, dx, dy):
        """The item of a pie in the direction dx, dy, or None."""
        sector = SECTORS[int(round(math.atan2(dy, dx) / (math.pi / 4))) % 8]
        index = self._slots(context, pie).get(sector)
        if index is not None and (index >= len(pie.items) or _pm()._is_empty(pie.items[index])
                                  or _pm().inline_target(pie.items[index]) is not None):
            index = None  # a group's items are picked by pointing at them, not by its direction
        return index

    # ---- geometry
    def _scale(self):
        return bpy.context.preferences.system.ui_scale

    def _radius(self, pie):
        """How far out the items are (for opening submenus); Pie Size scales the layout."""
        return (pie.radius or max(_look().marking_top, 1)) * self._scale()

    def _layout_scale(self, pie):
        return self._scale() * ((pie.radius / max(_look().marking_top, 1)) if pie.radius else 1.0)

    def _open_distance(self, pie):
        """How far out a flick opens a submenu: past the items, so the next menu doesn't sit on this one."""
        return max(self._radius(pie) * SUB_SPACING, self._gap(pie))

    def _gap(self, sub):
        """The least room between a menu's dot and its submenu's dot, so no box of the submenu covers the
        previous dot or the start of the mark (Maya leaves the same bit of space)."""
        look, s = _look(), self._scale()
        k = self._layout_scale(sub)
        half = look.marking_box_height / 2
        reach = max(look.marking_top + half, look.marking_side, math.hypot(look.marking_diag_x, max(0, look.marking_diag_y - half)))
        return reach * k + 14 * s

    def _near_parent(self):
        """True when the mouse is back on the previous menu's dot (that menu opens again, like Maya)."""
        if len(self.levels) < 2:
            return False
        parent = self.levels[-2]
        pie = _pm().find_pie(parent.uid)
        reach = (self._threshold(pie) if pie is not None else 10 * self._scale()) * 1.5
        return math.hypot(self.mx - parent.x, self.my - parent.y) <= reach

    def _threshold(self, pie):
        view = bpy.context.preferences.view
        return max(4.0, (pie.threshold or view.pie_menu_threshold) * self._scale())

    def _slots(self, context, pie):
        key = ("slots", pie.uid)
        if key not in self.cache:
            self.cache[key] = dict(_pm().pie_slots(context, list(pie.items)))
        return self.cache[key]

    def _icons(self, pie):
        """(icons, cache) for drawing a pie's items with their icons, (None, None) when icons are off."""
        if not getattr(_look(), "marking_show_icons", True):
            return None, None
        return item_icons(pie), icon_cache()

    def _layout(self, context, pie, cx, cy, active=None, list_active=None):
        """(direction boxes, groups, extra items' boxes) of a pie centred at cx, cy. active: the lit direction
        item; list_active: the lit listed item. Worked out once per event: picking and drawing share it."""
        key = ("layout", pie.uid, cx, cy, active, list_active)
        if key not in self.cache:
            self.cache[key] = self._build_layout(context, pie, cx, cy, active, list_active)
        return self.cache[key]

    def _build_layout(self, context, pie, cx, cy, active, list_active):
        look, s, k = _look(), self._scale(), self._layout_scale(pie)
        icons, cache = self._icons(pie)
        groups = []
        boxes = marking_boxes(pie, self._slots(context, pie).items(), cx, cy, look, s, k, active,
                              icons=icons, cache=cache, groups=groups, context=context)
        extras = _pm().pie_extras(context, list(pie.items))
        floor = min((g["y"] for g in groups if g["y"] < cy), default=None)
        listed = marking_list_boxes(pie, extras, cx, cy, look, s, k, list_active, icons=icons, cache=cache,
                                    floor=floor) if extras else []
        return boxes, groups, listed

    def _list(self, context, pie, cx, cy, active=None):
        return self._layout(context, pie, cx, cy, list_active=active)[2]
    def _cascade(self, context, depth, active=None):
        """(pie, boxes) of an open cascade; boxes in the marking_boxes format."""
        c = self.cascades[depth]
        pie = _pm().find_pie(c.uid)
        if pie is None:
            return None, []
        key = ("cascade", c.uid, c.x, c.top, active)
        if key not in self.cache:
            icons, cache = self._icons(pie)
            self.cache[key] = marking_cascade_boxes(pie, cascade_items(context, pie), c.x, c.top, _look(),
                                                    self._scale(), active, icons=icons, cache=cache)
        return pie, self.cache[key]

    def icon_names(self):
        """The icons the open menu (this level and its cascades) shows."""
        names = []
        for uid in [self.levels[-1].uid] + [c.uid for c in self.cascades]:
            pie = _pm().find_pie(uid)
            if pie is not None:
                names += [n for n in item_icons(pie).values() if n not in names]
        return names

    def _hit(self, boxes):
        """The index of the box under the mouse, and whether the mouse is anywhere over the column of boxes."""
        bh = marking_box_height(_look(), self._scale())
        for bx, by, bw, *_r in boxes:
            index = _r[5]
            if bx <= self.mx <= bx + bw and by <= self.my <= by + bh:
                return index, True
        if boxes:
            x0, x1 = boxes[0][0], boxes[0][0] + boxes[0][2]
            y0, y1 = boxes[-1][1], boxes[0][1] + bh
            return None, x0 <= self.mx <= x1 and y0 <= self.my <= y1
        return None, False

    def _active(self, context):
        """(pie, item, distance) under the mouse in the top level, item None at the centre.
        Cascades come first, then the list under the menu, then the groups, then the direction. Sets self.where.
        The item is an index in the pie, or (index, item index in its group's menu) for an item of a group.
        Before the menu is drawn only the directions count: boxes nobody can see never catch a flick."""
        level = self.levels[-1]
        pie = _pm().find_pie(level.uid)
        dist = math.hypot(self.mx - level.x, self.my - level.y)
        ax, ay = self._aim()
        dx, dy = ax - level.x, ay - level.y
        if not self._shown():
            self.where = "radial"
            if pie is None or dist < self._threshold(pie):
                return pie, None, dist
            return pie, self._direction_item(context, pie, dx, dy), dist
        for depth in range(len(self.cascades) - 1, -1, -1):
            cpie, boxes = self._cascade(context, depth)
            index, over = self._hit(boxes)
            if over and cpie is not None:  # between its boxes counts as on it: no item, the cascade stays
                self.where = ("cascade", depth)
                return cpie, index, dist
        if pie is not None:
            _boxes, groups, listed = self._layout(context, pie, level.x, level.y)
            index, _over = self._hit(listed)  # over one of the extra items listed under the menu
            if index is not None:
                self.where = "list"
                return pie, index, dist
            for g in groups:  # over an item of a group
                key = marking_group_hit(g, self.mx, self.my)
                if key is not None:
                    self.where = "group"
                    return pie, key, dist
        self.where = "radial"
        if pie is None or dist < self._threshold(pie):
            return pie, None, dist
        return pie, self._direction_item(context, pie, dx, dy), dist

    def _update_cascades(self, context):
        """Like Maya: being on a listed item that opens a submenu shows that submenu beside it; moving to
        another item, or back to the directions, closes it."""
        pie, index, _dist = self._active(context)
        where = self.where
        if where in ("radial", "group"):  # a group lists its items itself: no cascades
            self.cascades.clear()
            return
        if index is None:  # between a cascade's boxes: keep what's open
            return
        depth = where[1] + 1 if isinstance(where, tuple) else 0  # where a cascade from this item goes
        keep = depth + 1 if (len(self.cascades) > depth and self.cascades[depth].anchor == index) else depth
        del self.cascades[keep:]
        if len(self.cascades) > depth:
            return  # already showing this item's cascade
        target = cascade_target(pie, index)
        if target is None:
            return
        if depth:
            boxes = self._cascade(context, depth - 1)[1]
        else:
            boxes = self._list(context, pie, self.levels[-1].x, self.levels[-1].y)
        box = next((b for b in boxes if b[8] == index), None)
        if box is not None:
            bx, by, bw = box[0], box[1], box[2]
            self.cascades.append(Cascade(target, index, bx + bw, by + marking_box_height(_look(), self._scale())))

    def _on_empty(self, context):
        """True when the mouse points at a direction of the top level that has an Empty slot."""
        level = self.levels[-1]
        pie = _pm().find_pie(level.uid)
        dx, dy = self.mx - level.x, self.my - level.y
        if pie is None or math.hypot(dx, dy) < self._threshold(pie):
            return False
        sector = SECTORS[int(round(math.atan2(dy, dx) / (math.pi / 4))) % 8]
        index = self._slots(context, pie).get(sector)
        return index is not None and (index >= len(pie.items) or _pm()._is_empty(pie.items[index]))

    # ---- drawing (called by Blender's draw callback, with only this object)
    def _draw(self):
        global _smooth
        context = bpy.context
        region = context.region
        if region is None or region.as_pointer() != self.region_ptr:
            return
        look = _look()
        # like Maya: the mark line shows at once, the menu only after the key has been held a moment
        # (flicks pick before that, with only the line seen)
        shown = self._shown()
        _smooth = look.marking_antialias
        colours = marking_colours(look)
        _item_c, _high_c, _text_c, _high_text_c, border, line_c, centre_c = colours
        rx, ry = region.x, region.y
        s = self._scale()
        gpu.state.blend_set('ALPHA')

        # the mark: a line from the first press through every opened submenu to the mouse
        if look.marking_line_width > 0:
            trail = [(lv.x - rx, lv.y - ry) for lv in self.levels] + [(self.mx - rx, self.my - ry)]
            _poly(trail, line_c, look.marking_line_width * s)
        if not shown:
            gpu.state.blend_set('NONE')
            return
        level = self.levels[-1]
        _active_pie, active, _dist = self._active(context)  # (in a cascade: the cascade's menu)
        where = self.where
        pie = _pm().find_pie(level.uid)  # the directions and the list are always this level's menu
        for lv in self.levels:  # a ring or a dot at every centre
            draw_marking_centre(lv.x - rx, lv.y - ry, look, s, colours)
        if pie is None:
            gpu.state.blend_set('NONE')
            return
        def anchor(d):  # the item whose cascade is open stays lit
            return self.cascades[d].anchor if len(self.cascades) > d else None
        icons, cache = self._icons(pie)
        boxes, groups, listed = self._layout(context, pie, level.x - rx, level.y - ry,
                                             active if where == "radial" else None,
                                             active if where == "list" else anchor(0))
        draw_marking_boxes(boxes + listed, look, s, colours, icons=icons, cache=cache)
        draw_marking_groups(groups, look, s, colours, active if where == "group" else None)
        for d, c in enumerate(self.cascades):
            cpie = _pm().find_pie(c.uid)
            if cpie is None:
                break
            lit = active if where == ("cascade", d) else anchor(d + 1)
            c_icons, c_cache = self._icons(cpie)
            draw_marking_boxes(marking_cascade_boxes(cpie, cascade_items(context, cpie), c.x - rx, c.top - ry,
                                                     look, s, lit, icons=c_icons, cache=c_cache),
                               look, s, colours, icons=c_icons, cache=c_cache)
        gpu.state.blend_set('NONE')


def marking_colours(look):
    """(item, highlight, text, highlight text, border, line, centre): the theme's pie menu colours, or the look's own."""
    if look.marking_use_theme:
        w = bpy.context.preferences.themes[0].user_interface.wcol_pie_menu
        rgba = lambda c: tuple(c) if len(c) == 4 else tuple(c) + (1.0,)
        sel = rgba(w.inner_sel)
        return (rgba(w.inner), sel, rgba(w.text), rgba(w.text_sel), rgba(w.outline), sel[:3] + (0.9,), rgba(w.text))
    return tuple(tuple(getattr(look, f"marking_{n}_color")) for n in
                 ("item", "highlight", "text", "highlight_text", "border", "line", "center"))


def marking_box_height(look, s):
    return look.marking_box_height * s


def item_icons(pie):
    """{item index: icon name} for the items of a pie that have an icon."""
    PM = _pm()
    out = {}
    for i, it in enumerate(pie.items):
        name = PM.item_icon(it)
        if name and name != 'NONE':
            out[i] = name
    return out


def _got_icon(icons, cache, index):
    """The picked-up icon (texture, size, uv, mono) of an item, or None (no icon, or not picked up)."""
    name = icons.get(index) if icons else None
    return cache.get(name) if cache is not None and name else None


def _lead(look, s, got):
    """Where an item's label starts in its box: after the padding, or after its icon when it has one."""
    pad = look.marking_padding * s
    return max(4 * s, pad / 2) + (ICON_SIZE + ICON_GAP) * s if got else pad


def _directions(look):
    """Each direction's (side: -1 left / 0 centred / 1 right, distance out, height), before the layout scale."""
    return {"E": (1, look.marking_side, 0), "W": (-1, look.marking_side, 0),
            "NE": (1, look.marking_diag_x, look.marking_diag_y), "NW": (-1, look.marking_diag_x, look.marking_diag_y),
            "SE": (1, look.marking_diag_x, -look.marking_diag_y), "SW": (-1, look.marking_diag_x, -look.marking_diag_y),
            "N": (0, 0, look.marking_top), "S": (0, 0, -look.marking_top)}


def marking_group(pie, index, direction, target, cx, cy, look, s, k, context=None):
    """A group in one direction (a Key Ops Menu drawn as Group), drawn the Maya way: one panel listing its items,
    separators as lines. Returns {"x", "y", "w", "h", "arrow", "index", "rows"}; each row is
    (y offset from the panel's bottom, height, kind "ITEM" / "LABEL" / "SEP", label, opens a submenu, key),
    key being (direction's item index, item index in the group's menu). context: hide items whose Show If is
    false there (None, in the preview: show them all)."""
    PM = _pm()
    blf.size(0, look.marking_font_size * s)
    bh = look.marking_box_height * s
    pad = look.marking_padding * s
    rows = []
    for i, it in enumerate(target.items):
        if it.kind in PM.LAYOUT_KINDS or (context is not None and not PM.item_visible(context, it)):
            continue
        if PM._is_empty(it):
            if it.kind == PM.N and rows and rows[-1][0] != "SEP":  # never two in a row, never first
                rows.append(("SEP", "", False, i))
            continue
        if it.kind == PM.LABEL:
            rows.append(("LABEL", it.label, False, i))
        else:
            rows.append(("ITEM", it.label or PM.action_name(it), it.kind == PM.SUB, i))
    while rows and rows[-1][0] == "SEP":
        rows.pop()
    if not rows:
        rows = [("LABEL", "Empty", False, -1)]
    arrow = 12 * s if any(r[2] for r in rows) else 0
    bw = max(blf.dimensions(0, r[1])[0] for r in rows if r[0] != "SEP") + 2 * pad + arrow
    edge = 3 * s  # space above the first row and under the last
    heights = [7 * s if r[0] == "SEP" else bh for r in rows]
    total = sum(heights) + 2 * edge
    side, inner, mid = _directions(look)[direction]
    x = cx + inner * k if side > 0 else (cx - inner * k - bw if side < 0 else cx - bw / 2)
    anchor = cy + mid * k
    # the first row sits where a single item's box would; the list grows away from the centre
    y = anchor - bh / 2 - edge if mid > 0 else anchor + bh / 2 + edge - total
    out, top = [], total - edge
    for (kind, label, sub, i), h in zip(rows, heights):
        top -= h
        out.append((top, h, kind, label, sub, (index, i)))
    return {"x": x, "y": y, "w": bw, "h": total, "arrow": arrow, "index": index, "rows": out}


def marking_group_hit(group, mx, my):
    """The key of the group's item under the mouse, or None."""
    if not group["x"] <= mx <= group["x"] + group["w"]:
        return None
    for ry, h, kind, _label, _sub, key in group["rows"]:
        if kind == "ITEM" and group["y"] + ry <= my <= group["y"] + ry + h:
            return key
    return None


CHECK_ROOM = 16  # room at the right end of a box for a checkbox
LIST_EDGE = 3    # a list panel's space above its first row and under its last
LIST_SEP = 7     # the height of a divider between two groups of a list


def item_check(item):
    """Whether an item shows a checkbox, as Maya's marking menus do for options: True or False for a setting
    that's on or off (or a One Option button whose option is set), None for everything else."""
    PM = _pm()
    if item.kind != PM.P or not item.idname.strip():
        return None
    try:
        data, prop = PM._resolve(bpy.context, item.idname)
        value = getattr(data, prop)
    except Exception:  # noqa: BLE001  a setting that isn't there in this mode
        return None
    option = item.source.strip()
    if getattr(item, "setting_style", "AUTO") == "VALUE" and option:
        return option in value if isinstance(value, set) else value == option
    return value if isinstance(value, bool) else None


def _check_flags(check):
    """The optional last field of a box: its checkbox (none: nothing added, the box stays as before)."""
    return () if check is None else ({"check": bool(check)},)


def _side_room(rows, s):
    """Room at the right of a list's boxes: a checkbox's, or a submenu arrow's (rows: label, sub, index, w, check)."""
    if any(r[4] is not None for r in rows):
        return CHECK_ROOM * s
    return 12 * s if any(r[1] for r in rows) else 0


def marking_boxes(pie, slots, cx, cy, look, s, k, active=None, show_empty=False, icons=None, cache=None,
                  groups=None, context=None):
    """Where each item's box goes: (x, y, width, text width, arrow width, label, opens a submenu, highlighted, index).
    slots: (direction, item index) pairs. Also used by the preview in the preferences (show_empty: empty slots too).
    icons, cache: {index: icon name} and the IconCache they're drawn from (room is made for the icons it has).
    groups: a list that gets the groups in the slots (see marking_group); without it they're boxes too."""
    PM = _pm()
    size = look.marking_font_size * s
    bh = look.marking_box_height * s
    pad = look.marking_padding * s
    layout = _directions(look)
    boxes = []
    for direction, index in slots:
        item = pie.items[index]
        target = PM.inline_target(item) if groups is not None else None
        if target is not None:
            groups.append(marking_group(pie, index, direction, target, cx, cy, look, s, k, context))
            continue
        blf.size(0, size)
        empty = PM._is_empty(item)
        if empty and not show_empty:
            continue
        label = "Empty" if empty else (item.label or PM.action_name(item))
        sub = item.kind == PM.SUB and not empty
        check = None if empty else item_check(item)
        w, _h = blf.dimensions(0, label)
        arrow = 12 * s if sub else (CHECK_ROOM * s if check is not None else 0)
        bw = _lead(look, s, _got_icon(icons, cache, index)) + w + pad + arrow
        side, inner, mid = layout[direction]
        bx = cx + inner * k if side > 0 else (cx - inner * k - bw if side < 0 else cx - bw / 2)
        by = cy + mid * k - bh / 2
        boxes.append((bx, by, bw, w, arrow, label, sub, index == active, index) + _check_flags(check))
    return boxes


def marking_list_boxes(pie, indices, cx, cy, look, s, k, active=None, show_empty=False, icons=None, cache=None,
                       floor=None):
    """A pie's extra items (after its 8 directions): a list under the menu, like Maya's marking menus.
    Same box format as marking_boxes, every box as wide as the widest. floor: the lowest y something above
    it reaches (a group at the bottom), so the list starts under it."""
    PM = _pm()
    blf.size(0, look.marking_font_size * s)
    bh = look.marking_box_height * s
    pad = look.marking_padding * s
    rows = []
    for index in indices:
        item = pie.items[index]
        empty = PM._is_empty(item)
        if empty and not show_empty:
            continue
        label = ("Separator" if item.kind == PM.N else "Empty") if empty else (item.label or PM.action_name(item))
        sub = item.kind == PM.SUB and not empty
        rows.append((label, sub, index, blf.dimensions(0, label)[0], None if empty else item_check(item)))
    if not rows:
        return []
    side = _side_room(rows, s)
    bw = max(_lead(look, s, _got_icon(icons, cache, r[2])) + r[3] for r in rows) + pad + side
    top = cy - look.marking_top * k - bh / 2 - bh * 0.9  # under the bottom item
    if floor is not None:
        top = min(top, floor - bh * 0.9 + 2 * s)
    return _list_rows(pie, rows, cx - bw / 2, top - LIST_EDGE * s, bw, bh, s, side, active)


def _list_rows(pie, rows, x, top, bw, bh, s, side, active):
    """Boxes for a list's rows, Maya's way: one under the other with no gap, in one panel (flags "list"),
    and a divider ("sep") wherever the menu has an empty item between two shown ones. top: the first row's top."""
    PM = _pm()
    boxes, y, prev = [], top, None
    for label, sub, index, w, check in rows:
        sep = prev is not None and any(PM._is_empty(pie.items[i]) and pie.items[i].kind == PM.N
                                       for i in range(prev + 1, index))
        if sep:
            y -= LIST_SEP * s
        y -= bh
        flags = {"list": True, "sep": sep}
        if check is not None:
            flags["check"] = bool(check)
        boxes.append((x, y, bw, w, side if (sub or check is not None) else 0, label, sub, index == active, index,
                      flags))
        prev = index
    return boxes


def cascade_items(context, pie):
    """The items a cascade lists: every button the menu shows here, in order."""
    PM = _pm()
    return [i for i, it in enumerate(pie.items)
            if it.kind not in (PM.LABEL, PM.DRAW) + PM.LAYOUT_KINDS and not PM._is_empty(it)
            and PM.item_visible(context, it)]


def cascade_target(pie, index):
    """The Key Ops menu a listed item opens as a cascade, or None."""
    PM = _pm()
    item = pie.items[index]
    if item.kind != PM.SUB or PM._is_empty(item):
        return None
    target = PM.find_pie(item.idname)
    return target if target is not None and target.menu_type in {"PIE", "MENU"} and len(target.items) else None


def marking_cascade_boxes(pie, indices, x, top, look, s, active=None, icons=None, cache=None):
    """A cascade: the items one under the other, starting at x with the first box's top at top.
    Same box format as marking_boxes, every box as wide as the widest."""
    PM = _pm()
    blf.size(0, look.marking_font_size * s)
    bh = look.marking_box_height * s
    pad = look.marking_padding * s
    rows = []
    for index in indices:
        item = pie.items[index]
        label = item.label or PM.action_name(item)
        rows.append((label, cascade_target(pie, index) is not None, index, blf.dimensions(0, label)[0],
                     item_check(item)))
    if not rows:
        return []
    side = _side_room(rows, s)
    bw = max(_lead(look, s, _got_icon(icons, cache, r[2])) + r[3] for r in rows) + pad + side
    return _list_rows(pie, rows, x, top - LIST_EDGE * s, bw, bh, s, side, active)


def marking_corner(look, bh, s):
    return (bpy.context.preferences.themes[0].user_interface.wcol_pie_menu.roundness * bh / 2
            if look.marking_use_theme else look.marking_corner * s)


def draw_marking_centre(x, y, look, s, colours):
    border, centre_c = colours[4], colours[6]
    if look.marking_center == "DOT":
        _disc(x, y, 6 * s, centre_c, border)
    else:
        _circle(x, y, 5 * s, centre_c, 1.5 * s)


def _is_row(rest):
    """rest: a box's fields after x, y, w. True for a row of a list panel."""
    return len(rest) > 6 and bool(rest[6].get("list"))


def _list_panels(boxes, bh, s):
    """The panels list rows sit in: (x, y, w, h), one per run of rows with the same x and width."""
    panels, cur = [], None
    for bx, by, bw, *rest in boxes:
        if not _is_row(rest):
            cur = None
            continue
        if cur is not None and cur[0] == bx and cur[2] == bw:
            cur[1] = min(cur[1], by)
        else:
            cur = [bx, by, bw, by + bh]
            panels.append(cur)
    edge = LIST_EDGE * s
    return [(x, y - edge, w, top - y + 2 * edge) for x, y, w, top in panels]


def draw_marking_boxes(boxes, look, s, colours, dim=(), icons=None, cache=None):
    """Draw boxes from marking_boxes. dim: item indices drawn faded (empty slots in the preview).
    icons, cache: as given to marking_boxes, so each icon goes where its box made room for it."""
    global _smooth
    _smooth = look.marking_antialias
    item_c, high_c, text_c, high_text_c, border, _line_c, _centre_c = colours
    size = look.marking_font_size * s
    blf.size(0, size)
    bh = look.marking_box_height * s
    pad = look.marking_padding * s
    r = marking_corner(look, bh, s)
    queued = []  # icons, drawn after the text (a text draw between them can leave the wrong texture bound)
    lists = _list_panels(boxes, bh, s)  # rows of a list share one panel, like Maya's
    lr = min(r, 4 * s)
    divider = text_c[:3] + (text_c[3] * 0.16,)  # Maya's dividers: a faint light line, not a dark one
    if look.marking_shadow:  # shadows first, so no box's shadow falls on another box
        _shadows([(bx, by, bw, bh) for bx, by, bw, *_rest in boxes if _rest[5] not in dim and not _is_row(_rest)],
                 r, size=5 * s)
        if lists:
            _shadows(lists, lr, size=5 * s)
    # A batch draws its colours in the order they first came up, so the boxes and the lists each get their own:
    # a list panel in the boxes' batch would put the boxes' fill colour first, under their crisp borders
    if lists:
        with _collect():  # the panels first, then each row's divider and highlight on them
            for px, py, pw, ph in lists:  # like Maya's: a thin border round the panel, no lines between rows
                if _smooth:
                    _rounded(px, py, pw, ph, lr, item_c, edge=border)
                else:  # crisp: the border box first, its colour first in the batch, then the panel on it
                    _rounded(px - 1, py - 1, pw + 2, ph + 2, lr + 1 if lr else 0, border)
                    _rounded(px, py, pw, ph, lr, item_c)
            for bx, by, bw, w, arrow, label, sub, selected, index, *flags in boxes:
                if not (flags and flags[0].get("list")):
                    continue
                if flags[0].get("sep"):
                    y = round(by + bh + LIST_SEP * s / 2) + 0.5
                    _poly([(bx + pad * 0.5, y), (bx + bw - pad * 0.5, y)], divider, 1.0)
                if selected:
                    fade = 0.35 if index in dim else 1.0
                    _rounded(bx + 2 * s, by, bw - 4 * s, bh, min(lr, 3 * s), high_c[:3] + (high_c[3] * fade,))
    with _collect():  # every box in a few batches; the text goes on top after
        for bx, by, bw, w, arrow, label, sub, selected, index, *flags in boxes:
            if flags and flags[0].get("list"):
                continue
            fade = 0.35 if index in dim else 1.0
            fill = high_c if selected else item_c
            fill = fill[:3] + (fill[3] * fade,)
            edge = border[:3] + (border[3] * fade,)
            if _smooth:  # fill, then the border as one smooth line along the same edge
                _rounded(bx, by, bw, bh, r, fill, edge=edge)
            else:  # crisp: a border box behind the item, pixel exact
                _rounded(bx - 1, by - 1, bw + 2, bh + 2, r + 1 if r else 0, edge)
                _rounded(bx, by, bw, bh, r, fill)
    arrows, ticks = [], []
    for bx, by, bw, w, arrow, label, sub, selected, index, *flags in boxes:
        check = flags[0].get("check") if flags else None
        fade = 0.35 if index in dim else 1.0
        colour = high_text_c if selected else text_c
        colour = colour[:3] + (colour[3] * fade,)
        blf.color(0, *colour)
        got = _got_icon(icons, cache, index)
        room = (ICON_SIZE + ICON_GAP) * s if got else 0
        if look.marking_text_align == "CENTER" and not (flags and flags[0].get("list")):
            ix = bx + (bw - arrow - room - w) / 2
            tx = ix + room
        else:
            ix = bx + max(4 * s, pad / 2)
            tx = bx + _lead(look, s, got)
        if got:
            queued.append((got, ix + ICON_SIZE * s / 2, by + bh / 2, colour))
        blf.position(0, tx, by + (bh - size * 0.72) / 2, 0)
        blf.draw(0, label)
        if sub:  # a small triangle for items that open another marking menu
            ax, ay, t = bx + bw - 10 * s, by + bh / 2, 3.5 * s
            arrows.append((((ax - t * 0.7, ay - t), (ax - t * 0.7, ay + t), (ax + t * 0.7, ay)), colour))
        elif check is not None:  # Maya's checkbox at the right end, ticked while the option is on
            ticks.append((bx + bw - pad * 0.5 - 4.5 * s * 2.4, by + bh / 2, check, colour))
    with _collect():
        for points, colour in arrows:
            _tri(points, colour)
        for ax, ay, on, colour in ticks:
            c = 4.5 * s
            _poly(((ax - c, ay - c), (ax + c, ay - c), (ax + c, ay + c), (ax - c, ay + c)), colour, 1.0 * s, closed=True)
            if on:
                _poly(((ax - c * 0.6, ay), (ax - c * 0.1, ay - c * 0.55), (ax + c * 0.65, ay + c * 0.6)), colour, 1.6 * s)
    _draw_icons(queued)


def _draw_icons(queued):
    """Draw picked-up icons centred on their points, pixel aligned. Mono icons take the text colour, like Blender's."""
    if not queued:
        return
    gpu.state.blend_set('ALPHA')
    sh = gpu.shader.from_builtin('IMAGE_COLOR')
    for (tex, size, (u0, v0, u1, v1), mono), cx, cy, colour in queued:
        x, y = round(cx - size / 2), round(cy - size / 2)
        batch = batch_for_shader(sh, 'TRI_FAN', {"pos": ((x, y), (x + size, y), (x + size, y + size), (x, y + size)),
                                                 "texCoord": ((u0, v0), (u1, v0), (u1, v1), (u0, v1))})
        sh.bind()
        sh.uniform_sampler("image", tex)
        sh.uniform_float("color", colour if mono else (1.0, 1.0, 1.0, colour[3]))
        batch.draw(sh)


# ---------------------------------------------------------------- icons
# Python can't draw Blender's icons. So, like the menu editor's preview, they're picked up from the screen: the
# editor's header draws them once as labels between two colour markers, the header's draw callback reads the
# pixels into a texture and paints over that spot in the same redraw, so they're never seen there.

_icon_cache = None
_icon_tries = {}  # icon name: (pick-ups tried again after one missed it, time of the last one)
ICON_RETRIES = 5
ICON_RETRY_WAIT = 2.0  # seconds before a missed icon is tried again


def _ui_icons_per_row():
    from .ui import menu_canvas as MC
    return MC.ICONS_PER_ROW


_capture = None  # the icon pick-up running now: names, area, header class, space type, draw handle, start time


def icon_cache():
    """The marking menus' own icon cache (the preview's is picked up on another background)."""
    global _icon_cache
    from .ui import menu_canvas as MC
    if _icon_cache is None:
        _icon_cache = MC.IconCache()
    key = (bpy.context.preferences.system.ui_scale, bpy.context.preferences.system.pixel_size)
    if _icon_cache.key != key:  # another UI scale: picked up again at the new size
        _icon_cache.tex.clear()
        _icon_cache.atlases.clear()
        _icon_cache.key = key
        _icon_tries.clear()
    return _icon_cache


def _request_icons(context, names):
    """Start picking up the icons the cache doesn't have yet, in this area's header (some at a time)."""
    global _capture
    cache = icon_cache()
    now = time.time()
    # an icon a pick-up missed (None) is tried again a few times: one failed pick-up (a header busy redrawing,
    # a slow frame) used to leave every icon blank until Blender restarted
    want = [n for n in names if n not in cache.tex
            or (cache.tex[n] is None and _icon_tries.get(n, (0, 0.0))[0] < ICON_RETRIES
                and now - _icon_tries.get(n, (0, 0.0))[1] > ICON_RETRY_WAIT)]
    area = context.area
    if not want or _capture is not None or area is None:
        return
    for n in want[:_ui_icons_per_row()]:
        if cache.tex.get(n, 0) is None:
            count, _t = _icon_tries.get(n, (0, 0.0))
            _icon_tries[n] = (count + 1, now)
    from .ui import menu_canvas as MC
    header = next((r for r in area.regions if r.type == 'HEADER' and r.width > 1 and r.height > 1), None)
    headers = [c for c in bpy.types.Header.__subclasses__() if getattr(c, "bl_space_type", "") == area.type
               and getattr(c, "bl_region_type", "HEADER") == 'HEADER']
    # the editor's own main header (VIEW3D_HT_header...) first: another header class of the same editor may
    # never be drawn, and then the pick-up never happens
    cls = next((c for c in headers if c.__name__.endswith("_HT_header")), headers[0] if headers else None)
    if header is None or cls is None:  # a hidden header: nowhere to pick them up, drawn without icons
        for n in want:
            cache.tex[n] = None
        return
    space = type(context.space_data)
    _capture = {"names": want[:MC.ICONS_PER_ROW], "area": area.as_pointer(), "header": cls, "space": space,
                "start": time.time(), "done": False, "handle": None}
    cls.append(_capture_layout)
    _capture["handle"] = space.draw_handler_add(_capture_pixels, (), 'HEADER', 'POST_PIXEL')
    header.tag_redraw()


def _capture_layout(self, context):
    """Appended to the header while picking up: the icons as labels between the two markers."""
    c = _capture
    if c is None or c["done"] or context.area is None or context.area.as_pointer() != c["area"]:
        return
    wm = context.window_manager
    row = self.layout.row(align=True)
    row.prop(wm.keyops, "keyops_canvas_mark_top", text="")
    for name in c["names"]:
        row.label(text="", **_pm().icon_kw(name))
    row.prop(wm.keyops, "keyops_canvas_mark_bottom", text="")


def _capture_pixels():
    """The header's draw callback: find the markers, read the icons between them, paint over the spot."""
    c = _capture
    context = bpy.context
    region = context.region
    if c is None or c["done"] or context.area is None or context.area.as_pointer() != c["area"] \
            or region is None or region.type != 'HEADER':
        return
    import numpy as np  # bundled with Blender
    from .ui import menu_canvas as MC
    fb, vp = gpu.state.active_framebuffer_get(), gpu.state.viewport_get()
    w, h = region.width, region.height
    buf = fb.read_color(vp[0], vp[1], w, h, 4, 0, 'FLOAT')
    buf.dimensions = w * h * 4
    px = np.array(buf.to_list(), dtype=np.float32).reshape(h, w, 4)

    def find(ref):
        return np.nonzero((np.abs(px[..., :3] - np.array(ref, dtype=np.float32)) < 0.06).all(axis=2))
    ty, tx = find(MC.MARK_TOP)
    by, bx = find(MC.MARK_BOTTOM)
    if not len(tx) or not len(bx):
        return  # not drawn (yet, or out of sight in a narrow header): given up after a while
    u = MC.unit()
    n = len(c["names"])
    t_end, b_start = int(tx.max()), int(bx.min())
    x0 = int(round((t_end + b_start + 1) / 2 - n * u / 2))  # the icon cells sit centred between the markers
    ytop = int(round((int(ty.min()) + int(ty.max())) / 2 + u / 2))
    if b_start <= t_end or x0 < 0 or x0 + n * u > w or ytop > h or ytop - u < 0:
        return
    bg = tuple(float(v) for v in px[ytop - 1, x0 + 1])  # a corner of the first cell: plain header
    MC._capture_icons(fb, vp, c["names"], x0, ytop, u, bg, cache=icon_cache())
    c["done"] = True
    gpu.state.blend_set('ALPHA')
    x_a, x_b = int(tx.min()) - 2, int(bx.max()) + 3
    MC._rect(x_a, 0, x_b - x_a, h, (bg[0], bg[1], bg[2], 1.0))
    MC._flush()
    gpu.state.blend_set('NONE')
    bpy.app.timers.register(_end_capture, first_interval=0.0)  # not from inside its own draw callback


def _end_capture(give_up=False):
    """Take the pick-up out of the header again. give_up: the icons it didn't get are drawn without."""
    global _capture
    c, _capture = _capture, None
    if c is None:
        return None
    try:
        c["header"].remove(_capture_layout)
    except (ValueError, AttributeError):
        pass
    if c["handle"] is not None:
        try:
            c["space"].draw_handler_remove(c["handle"], 'HEADER')
        except (ValueError, ReferenceError):
            pass
    if give_up and not c["done"]:
        cache = icon_cache()
        for n in c["names"]:
            cache.tex.setdefault(n, None)
    for window in getattr(bpy.context.window_manager, "windows", ()):
        for area in window.screen.areas:
            if area.as_pointer() == c["area"]:
                area.tag_redraw()
    return None


def _want_icons(context, st):
    """Keep the icons of what's open coming in; give up on a pick-up that doesn't finish."""
    if _capture is not None and not _capture["done"] and time.time() - _capture["start"] > 1.0:
        _end_capture(give_up=True)
    if getattr(_look(), "marking_show_icons", True):
        _request_icons(context, st.icon_names())


def draw_marking_groups(groups, look, s, colours, active=None, dim=()):
    """Draw groups from marking_group: a panel, its items left aligned, the one under the mouse highlighted.
    active: the key of that item; dim: direction indices drawn faded."""
    global _smooth
    _smooth = look.marking_antialias
    item_c, high_c, text_c, high_text_c, border, _line_c, _centre_c = colours
    size = look.marking_font_size * s
    blf.size(0, size)
    pad = look.marking_padding * s
    r = min(marking_corner(look, look.marking_box_height * s, s), 4 * s)
    if look.marking_shadow:
        _shadows([(g["x"], g["y"], g["w"], g["h"]) for g in groups if g["index"] not in dim], r, size=5 * s)
    with _collect():  # every panel, highlight and separator in a few batches; the text goes on top after
        for g in groups:
            x, y, w, h = g["x"], g["y"], g["w"], g["h"]
            fade = 0.35 if g["index"] in dim else 1.0
            fill = item_c[:3] + (item_c[3] * fade,)
            edge = border[:3] + (border[3] * fade,)
            if _smooth:
                _rounded(x, y, w, h, r, fill, edge=edge)
            else:
                _rounded(x - 1, y - 1, w + 2, h + 2, r + 1 if r else 0, edge)
                _rounded(x, y, w, h, r, fill)
            for ry, rh, kind, label, sub, key in g["rows"]:
                by = y + ry
                if kind == "SEP":
                    line = border[:3] + (border[3] * 0.8 * fade,)
                    _poly([(x + pad * 0.5, by + rh / 2), (x + w - pad * 0.5, by + rh / 2)], line, 1.0 * s)
                elif kind == "ITEM" and key == active:
                    _rounded(x + 2 * s, by, w - 4 * s, rh, min(r, 3 * s), high_c[:3] + (high_c[3] * fade,))
    arrows = []
    for g in groups:
        x, y, w = g["x"], g["y"], g["w"]
        fade = 0.35 if g["index"] in dim else 1.0
        for ry, rh, kind, label, sub, key in g["rows"]:
            if kind == "SEP":
                continue
            by = y + ry
            hot = kind == "ITEM" and key == active
            colour = high_text_c if hot else text_c
            colour = colour[:3] + (colour[3] * fade * (0.55 if kind == "LABEL" else 1.0),)
            blf.color(0, *colour)
            blf.position(0, x + pad, by + (rh - size * 0.72) / 2, 0)
            blf.draw(0, label)
            if sub:
                ax, ay, t = x + w - 10 * s, by + rh / 2, 3.5 * s
                arrows.append((((ax - t * 0.7, ay - t), (ax - t * 0.7, ay + t), (ax + t * 0.7, ay)), colour))
    with _collect():
        for points, colour in arrows:
            _tri(points, colour)


_open = []  # the open marking menu's state (at most one), so it can be cleaned up from anywhere


def close_all():
    """Remove what an open marking menu added (draw callback, timer). Safe to call any time."""
    while _open:
        st = _open.pop()
        if st.handle is not None:
            try:
                st.space.draw_handler_remove(st.handle, 'WINDOW')
            except (ValueError, ReferenceError):
                pass
            st.handle = None
        if st.timer is not None:
            try:
                bpy.context.window_manager.event_timer_remove(st.timer)
            except (ValueError, ReferenceError, AttributeError):
                pass
            st.timer = None
    for window in getattr(bpy.context.window_manager, "windows", ()):
        for area in window.screen.areas:
            area.tag_redraw()


def _draw_callback(st):
    if st not in _open:  # ended without cleaning up: never draw a stale menu
        return
    try:
        st._draw()
    except ReferenceError:  # the pie or its data went away while the menu was open
        pass


@bpy.app.handlers.persistent
def _on_load(_dummy=None):
    close_all()  # loading a file ends a running menu without telling it
    _end_flash()


FLASH_TIME = 0.1  # seconds the picked item stays on screen after the menu closes
_flash = None     # the item flashing now: its box, the region it's drawn in, the draw handle


def _picked_box(context, st, pie, index):
    """The box of the item just picked, lit and centred on the mouse, in window coordinates (None for an item of
    a group)."""
    where = st.where
    if isinstance(where, tuple):  # in a cascade
        boxes = st._cascade(context, where[1])[1]
    elif where in ("radial", "list"):
        level = st.levels[-1]
        if pie is None or pie.uid != level.uid:
            return None
        boxes, _groups, listed = st._layout(context, pie, level.x, level.y)
        boxes = boxes + listed
    else:
        return None
    box = next((b for b in boxes if b[8] == index), None)
    if box is None:
        return None
    # like Maya: the picked item shows under the mouse, lit, as a box of its own (not a row of a list)
    bw, bh = box[2], marking_box_height(_look(), st._scale())
    flags = tuple(dict(f, list=False, sep=False) for f in box[9:])
    return (st.mx - bw / 2, st.my - bh / 2) + tuple(box[2:7]) + (True, box[8]) + flags


def _start_flash(context, st, pie, index):
    """Like Maya: the item picked stays on screen, lit, for a moment after the menu closes, so even a flick
    too fast for the menu to show tells you what it picked."""
    global _flash
    _end_flash()
    box = _picked_box(context, st, pie, index)
    if box is None or st.space is None:
        return
    icons, cache = st._icons(pie)
    handle = st.space.draw_handler_add(_draw_flash, (), 'WINDOW', 'POST_PIXEL')
    _flash = dict(box=box, region=st.region_ptr, space=st.space, handle=handle, s=st._scale(), icons=icons,
                  cache=cache)
    bpy.app.timers.register(_end_flash, first_interval=FLASH_TIME)
    if context.area:
        _redraw_menu(context, st)


def _draw_flash():
    f = _flash
    region = bpy.context.region
    if f is None or region is None or region.as_pointer() != f["region"]:
        return
    look = _look()
    box = (f["box"][0] - region.x, f["box"][1] - region.y) + tuple(f["box"][2:])
    gpu.state.blend_set('ALPHA')
    draw_marking_boxes([box], look, f["s"], marking_colours(look), icons=f["icons"], cache=f["cache"])
    gpu.state.blend_set('NONE')


def _end_flash():
    """Stop the flash (also from a timer: returns None, so it doesn't run again)."""
    global _flash
    f, _flash = _flash, None
    if f is None:
        return None
    try:
        f["space"].draw_handler_remove(f["handle"], 'WINDOW')
    except (ValueError, ReferenceError):
        pass
    for window in getattr(bpy.context.window_manager, "windows", ()):
        for area in window.screen.areas:
            if area.type == 'VIEW_3D' or area.type == 'IMAGE_EDITOR':
                area.tag_redraw()
    return None


def _redraw_menu(context, st):
    """Redraw the editor region the menu is drawn in. Only that region: redrawing the whole editor would also
    redraw its header, toolbar and sidebar (all drawn in Python) on every mouse move, which makes the mark lag."""
    for region in context.area.regions:
        if region.as_pointer() == st.region_ptr:
            region.tag_redraw()
            return
    context.area.tag_redraw()


class WM_OT_keyops_marking_menu(bpy.types.Operator):
    bl_idname = "wm.keyops_marking_menu"
    bl_label = "Key Ops Marking Menu"
    bl_description = "Open a Key Ops pie as a marking menu"
    bl_options = {'INTERNAL'}

    pie: StringProperty() # type: ignore
    key: StringProperty() # type: ignore  # releasing this key picks
    # a Hold key: a quick tap without moving does what the key normally does in Blender
    tap_key: BoolProperty(options={'SKIP_SAVE', 'HIDDEN'}) # type: ignore

    # ---- running
    def invoke(self, context, event):
        pie = _pm().find_pie(self.pie)
        if pie is None or context.area is None:
            return {'CANCELLED'}
        close_all()  # only one at a time
        region = next((r for r in context.area.regions if r.type == 'WINDOW'), context.region)
        st = MenuState(pie, event, self.key or event.type, region)
        st.space = type(context.space_data)
        st.handle = st.space.draw_handler_add(_draw_callback, (st,), 'WINDOW', 'POST_PIXEL')
        st.timer = context.window_manager.event_timer_add(0.03, window=context.window)
        _open.append(st)
        self.st = st
        context.window_manager.modal_handler_add(self)
        _want_icons(context, st)
        context.area.tag_redraw()  # on screen right away, not at the next mouse move
        return {'RUNNING_MODAL'}

    def cancel(self, context):
        close_all()  # Blender ended the menu (another file, window closed)

    def _finish(self, context):
        close_all()

    def _open_sub(self, context, target, at=None):
        """Open a submenu centred on `at` (default: the mouse); the mark line gets a dot there.

        Like Maya, the mouse is never moved: a turn in the mark opens the submenu at the corner, a pause or
        a click right where the mouse is."""
        st = self.st
        if len(st.levels) < 8:
            x, y = at if at is not None else (st.mx, st.my)
            st.levels.append(Level(target, x, y))
            st.cascades.clear()
        st.hover = None
        st.far = (st.mx, st.my)

    def _stroke(self, context):
        """Follow the mark like Maya does: each straight stroke points at an item, and where the mark turns a
        corner after pointing at an item that opens a submenu, that submenu opens at the corner. The next
        stroke then picks in it. A stroke has to be twice the dead zone long before a turn counts, so
        small wobbles near the dot don't open anything."""
        st = self.st
        if st.click_mode:
            st.far = (st.mx, st.my)
            return
        level = st.levels[-1]
        pie = _pm().find_pie(level.uid)
        if pie is None:
            return
        t = st._threshold(pie)
        fx, fy = st.far
        ax, ay = fx - level.x, fy - level.y   # the stroke so far
        bx, by = st.mx - fx, st.my - fy       # from where it got to, on
        la, lb = math.hypot(ax, ay), math.hypot(bx, by)
        if la < t:
            st.far = (st.mx, st.my)  # still in the dead zone: no direction yet
            return
        if lb < 3 * st._scale():
            return  # too small a move to tell which way it goes
        cos = (ax * bx + ay * by) / (la * lb)
        if cos > TURN_COS:
            st.far = (st.mx, st.my)  # still heading the same way
            return
        if cos >= BACK_COS and lb < t:
            return  # turning: wait until it clearly heads off
        index = st._direction_item(context, pie, ax, ay) if cos >= BACK_COS and la >= 2 * t else None
        target = self._sub_pie(pie, index) if index is not None else None
        if target is not None and len(st.levels) < 8:
            self._open_sub(context, target, at=(fx, fy))
        else:
            st.far = (st.mx, st.my)  # turned or headed back without opening anything: aim at the mouse again

    def _back(self):
        """Go back one menu: close the last cascade, or the submenu (its parent shows again at its own dot)."""
        st = self.st
        st.hover = None
        st.far = (st.mx, st.my)
        if st.cascades:
            st.cascades.pop()
            return True
        if len(st.levels) > 1:
            st.levels.pop()
            return True
        return False

    def _sub_pie(self, pie, index):
        """The pie this item opens (a sub-pie), or None when it does something else."""
        item = pie.items[index]
        target = _pm().find_pie(item.idname) if item.kind == _pm().SUB else None
        return target if target is not None and target.menu_type == "PIE" else None

    def _pick(self, context):
        pie, index, _dist = self.st._active(context)
        if pie is not None and isinstance(index, tuple):  # an item of a group: it belongs to the group's menu
            pie, index = _pm().find_pie(pie.items[index[0]].idname), index[1]
            if pie is None or not 0 <= index < len(pie.items):
                pie = index = None
        if pie is not None and index is not None and self.st.where not in ("radial", "group") and cascade_target(pie, index):
            self.st._update_cascades(context)  # a listed submenu shows beside it: pick in there
            self.st.click_mode = True
            return {'RUNNING_MODAL'}
        target = self._sub_pie(pie, index) if pie is not None and index is not None else None
        if target is not None and len(self.st.levels) < 8:
            # a sub-pie opens right here, in this marking menu: the key is up now, so click to pick in it
            self._open_sub(context, target)
            self.st.click_mode = True
            return {'RUNNING_MODAL'}
        flash = pie is not None and index is not None and self.st.where != "group"
        if flash:
            _start_flash(context, self.st, pie, index)  # worked out before the menu closes
        self._finish(context)
        if pie is not None and index is not None:
            try:
                _pm().run_item(context, pie, index)  # with its own undo step, like a click in a menu
            except Exception as e:  # noqa: BLE001  report like a failed menu item would
                self.report({'WARNING'}, f"{pie.items[index].label or pie.items[index].idname}: {e}")
        return {'FINISHED'}

    def modal(self, context, event):
        st = self.st
        if st not in _open:  # cleaned up from elsewhere
            return {'CANCELLED'}
        # lay out afresh after anything but a timer tick, or when icons came in (they make room in the boxes)
        icons = len(_icon_cache.tex) if _icon_cache is not None else 0
        changed = event.type != 'TIMER' or icons != st.icons_seen
        if changed:
            st.cache.clear()
            st.icons_seen = icons
        # redrawing redraws the whole editor (the scene too), so a timer tick only redraws when something shows
        shown = st._shown()
        if context.area and (changed or shown != st.was_shown):
            _redraw_menu(context, st)
        st.was_shown = shown
        if event.type != 'TIMER':
            st.tablet = bool(getattr(event, "is_tablet", False))
        if event.type in {'MOUSEMOVE', 'TIMER'}:
            _want_icons(context, st)  # (a submenu or cascade may have opened)
        if event.type == 'MOUSEMOVE':
            st.mx, st.my = event.mouse_x, event.mouse_y
            if math.hypot(st.mx - st.rest[0], st.my - st.rest[1]) > REST_MOVE * st._scale():
                st.rest, st.hover_t = (st.mx, st.my), time.time()  # still moving: a pause starts over
            levels = len(st.levels)
            self._stroke(context)
            if len(st.levels) != levels:
                st.back_t, st.moved = None, True
                return {'RUNNING_MODAL'}  # a turn in the mark opened a submenu
            # retracing the mark to the previous dot and resting there goes back to that menu (see the timer).
            # Not at once: heading for the submenu's items on that side passes close to the dot
            if st._near_parent():
                if st.back_t is None:
                    st.back_t = time.time()
            else:
                st.back_t = None
            st._update_cascades(context)
            pie, index, dist = st._active(context)
            if pie is None:
                self._finish(context)
                return {'CANCELLED'}
            if dist > 3 * st._scale():
                st.moved = True
            target = self._sub_pie(pie, index) if index is not None and st.where == "radial" else None
            if target is None:
                st.hover = None
            elif dist > st._open_distance(pie):  # well past an item that opens another pie: open it, keep going
                self._open_sub(context, target)
            elif st.hover != (len(st.levels), index):  # resting on it opens it too (see the timer)
                st.hover, st.hover_t = (len(st.levels), index), time.time()
            return {'RUNNING_MODAL'}
        if event.type == 'TIMER' and st.back_t is not None and time.time() - st.back_t >= BACK_PAUSE:
            st.back_t = None
            if st._near_parent():
                st.cascades.clear()
                self._back()
                if context.area:
                    _redraw_menu(context, st)
            return {'RUNNING_MODAL'}
        if event.type == 'TIMER' and st.hover is not None and time.time() - st.hover_t >= SUB_PAUSE:
            pie, index, dist = st._active(context)
            target = self._sub_pie(pie, index) if pie is not None and isinstance(index, int) else None
            if target is not None and st.hover == (len(st.levels), index) and dist >= 2 * st._threshold(pie):
                self._open_sub(context, target)
                if context.area:
                    _redraw_menu(context, st)
            else:
                st.hover = None
            return {'RUNNING_MODAL'}
        if event.type == 'BACK_SPACE' and event.value == 'PRESS':
            self._back()  # one menu back (nothing happens in the first menu)
            return {'RUNNING_MODAL'}
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._finish(context)
            return {'CANCELLED'}
        if event.type == st.key and event.value == 'RELEASE' and not st.click_mode:
            # a fast flick can release before any mouse move reached the menu: read the mouse from the release
            st.mx, st.my = event.mouse_x, event.mouse_y
            self._stroke(context)  # the last stroke may have turned a corner since the last mouse move
            _pie, index, dist = st._active(context)
            if index is not None:
                return self._pick(context)
            if dist > 3 * st._scale():
                st.moved = True
            if not st.moved and time.time() - st.start < TAP_TIME and self.tap_key:
                pie = _pm().find_pie(st.levels[0].uid)
                self._finish(context)
                if pie is not None:
                    _pm().run_tapped_key(context, st.key, pie.ctrl, pie.shift, pie.alt, pie.oskey)
                return {'FINISHED'}
            if not st.moved and time.time() - st.start < TAP_TIME:
                st.click_mode = True  # a quick tap: stay open, click to pick
                return {'RUNNING_MODAL'}
            self._finish(context)
            return {'CANCELLED'}
        if st.click_mode and event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            pie, index, dist = st._active(context)
            if index is None:
                if st._on_empty(context):  # an Empty slot: nothing to pick, the menu stays open
                    return {'RUNNING_MODAL'}
                if len(st.levels) > 1 and pie is not None and dist < st._threshold(pie):
                    # on a submenu's dot: moving past its item opened it right under the mouse, so the click
                    # meant to open it lands here. Stay open: pick in it next
                    return {'RUNNING_MODAL'}
                self._finish(context)
                return {'CANCELLED'}
            return self._pick(context)
        return {'RUNNING_MODAL'}  # a marking menu takes every key while it's open, like a pie


class KEYOPS_OT_marking_look_reset(bpy.types.Operator):
    bl_idname = "keyops.marking_look_reset"
    bl_label = "Reset Look"
    bl_description = "Put every marking menu colour and size back to the Key Ops defaults"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        from .utils.pref_utils import get_keyops_prefs
        p = get_keyops_prefs()
        for name in p.bl_rna.properties.keys():
            if name.startswith("marking_"):
                p.property_unset(name)
        return {'FINISHED'}


LOOKS = {
    # modern: the Blender theme's pie colours and rounding, smooth edges, soft shadows
    "BLENDER": dict(marking_use_theme=True, marking_antialias=True, marking_shadow=True, marking_center="RING",
                    marking_text_align="LEFT", marking_line_width=MARK_LINE_WIDTH, marking_box_height=MARK_BOX_H,
                    marking_padding=MARK_PAD, marking_font_size=MARK_FONT, marking_side=MARK_SIDE,
                    marking_diag_x=MARK_DIAG_X, marking_diag_y=MARK_DIAG_Y, marking_top=MARK_TOP),
    # classic: flat, square, crisp boxes in mid grey, packed close to the centre
    "CLASSIC": dict(marking_use_theme=False, marking_antialias=False, marking_shadow=False, marking_center="DOT",
                    marking_text_align="CENTER", marking_item_color=(0.322, 0.322, 0.322, 1.0),
                    marking_border_color=(0.0, 0.0, 0.0, 1.0), marking_text_color=(0.933, 0.933, 0.933, 1.0),
                    marking_highlight_color=(0.322, 0.522, 0.651, 1.0), marking_highlight_text_color=(0.933, 0.933, 0.933, 1.0),
                    marking_line_color=(0.502, 0.502, 0.502, 1.0), marking_center_color=(0.502, 0.502, 0.502, 1.0),
                    marking_line_width=3.0, marking_box_height=18, marking_padding=26, marking_font_size=10.5,
                    marking_corner=0, marking_side=56, marking_diag_x=40, marking_diag_y=29, marking_top=55),
}


class KEYOPS_OT_marking_look(bpy.types.Operator):
    bl_idname = "keyops.marking_look"
    bl_label = "Marking Menu Look"
    bl_description = "Set every marking menu colour and size to one of the looks"
    bl_options = {'INTERNAL'}
    look: bpy.props.EnumProperty(items=(
        ("BLENDER", "Blender", "Modern: your Blender theme's pie colours, rounded corners, smooth edges and soft shadows"),
        ("CLASSIC", "Classic", "Flat, square, crisp mid-grey boxes packed close to the centre, a filled centre dot"))) # type: ignore

    @classmethod
    def description(cls, context, props):
        return cls.bl_rna.properties["look"].enum_items[props.look].description

    def execute(self, context):
        from .utils.pref_utils import get_keyops_prefs
        p = get_keyops_prefs()
        for name, value in LOOKS[self.look].items():
            setattr(p, name, value)
        return {'FINISHED'}


def draw_look_settings(prefs, layout):
    """The marking menu look, under the Style option."""
    row = layout.row(align=True)
    row.operator("keyops.marking_look", text="Blender").look = "BLENDER"
    row.operator("keyops.marking_look", text="Classic").look = "CLASSIC"
    flags = layout.column(align=True)
    flags.prop(prefs, "marking_use_theme")
    flags.prop(prefs, "marking_antialias")
    flags.prop(prefs, "marking_shadow")
    flags.prop(prefs, "marking_show_icons")
    layout.prop(prefs, "marking_delay")
    if not prefs.marking_use_theme:  # the theme decides the colours while it's used
        grid = layout.column(align=True).grid_flow(columns=2, even_columns=True, align=True)
        for name in ("item", "highlight", "text", "highlight_text", "border", "line", "center"):
            grid.prop(prefs, f"marking_{name}_color")
    layout.separator(factor=0.5)
    col = layout.column(align=True)
    col.prop(prefs, "marking_font_size")
    col.prop(prefs, "marking_box_height")
    col.prop(prefs, "marking_padding")
    if not prefs.marking_use_theme:
        col.prop(prefs, "marking_corner")
    col.prop(prefs, "marking_line_width")
    layout.separator(factor=0.5)
    col = layout.column(align=True)
    col.prop(prefs, "marking_side")
    col.prop(prefs, "marking_diag_x")
    col.prop(prefs, "marking_diag_y")
    col.prop(prefs, "marking_top")
    layout.separator(factor=0.5)
    for name, text in (("marking_center", "Centre"), ("marking_text_align", "Text")):
        row = layout.split(factor=0.3, align=True)
        row.label(text=text)
        row.row(align=True).prop(prefs, name, expand=True)
    layout.operator("keyops.marking_look_reset", icon='LOOP_BACK')


def register():
    bpy.utils.register_class(WM_OT_keyops_marking_menu)
    if _on_load not in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.append(_on_load)
    bpy.utils.register_class(KEYOPS_OT_marking_look_reset)
    bpy.utils.register_class(KEYOPS_OT_marking_look)


def unregister():
    close_all()  # a menu open while the add-on is turned off
    _end_flash()
    if bpy.app.timers.is_registered(_end_flash):
        bpy.app.timers.unregister(_end_flash)
    _end_capture()
    if _on_load in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_on_load)
    bpy.utils.unregister_class(KEYOPS_OT_marking_look)
    bpy.utils.unregister_class(KEYOPS_OT_marking_look_reset)
    bpy.utils.unregister_class(WM_OT_keyops_marking_menu)
