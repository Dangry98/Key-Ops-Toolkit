"""Generates ops.object.decal_tool.dat, the Decal tool toolbar icon.

Blender toolbar icons are triangle meshes in a 256x256 space (uint8 coords, y up) with
per-vertex RGBA colors: b"VCO" + version + width, height, x, y, then all coords, then all colors.

Design: a sticker. A solid mint square with its top-right corner peeled back, the folded
flap drawn in white on top, readable at toolbar size.

Pure Python, no Blender needed:

    python make_decal_icon.py

Then run make_tool_pngs.py to update icons/tool_decal_tool.png.
"""
import os
import struct

WHITE = (229, 229, 229, 255)  # same as Blender's tool icons
MINT = (117, 255, 175, 255)

LO, HI = 36, 220   # sticker square
FOLD = 72          # how far the corner is peeled back


def build():
    c = HI - FOLD
    # sticker body: the square without its top-right corner (a pentagon, fanned from the bottom-left)
    body = [(LO, LO), (HI, LO), (HI, c), (c, HI), (LO, HI)]
    tris = [((body[0], body[i], body[i + 1]), MINT) for i in range(1, len(body) - 1)]
    # the peeled flap, folded over onto the sticker
    tris.append((((c, HI), (HI, c), (c, c)), WHITE))
    return tris


def write_dat(path, tris):
    clamp = lambda v: max(0, min(255, int(round(v))))
    coords = bytearray()
    colors = bytearray()
    for tri, color in tris:
        for x, y in tri:
            coords += bytes((clamp(x), clamp(y)))
            colors += bytes(color)
    with open(path, "wb") as f:
        f.write(b"VCO\x00" + struct.pack("4B", 255, 255, 0, 0) + coords + colors)


if __name__ == "__main__":
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ops.object.decal_tool.dat")
    write_dat(out, build())
    print("wrote", out)
