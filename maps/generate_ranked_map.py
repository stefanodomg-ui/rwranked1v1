#!/usr/bin/env python3
"""Generate an original, lightweight 1v1 Rusted Warfare skirmish map.

Tileset facts verified 2026-12-23 against a local Rusted Warfare install
(mods/maps + assets/tilesets) and public map guides:
- 20x20 orthogonal TMX; layers Ground / Items / Units + Triggers object layer.
- Long Grass.tsx: 5x10=50 tiles. Plain grass ids 0,1,2; dirt-speckle 5,6,7;
  small rocks 18,23. Many other ids are transparent or multi-tile tree/rock
  fragments, so they are NOT used as single ground tiles.
- Short Grass.tsx: 1 tile (id 0).
- Dirt.tsx: 5x2=10 tiles; usable 0,1,2,5,6,7,8,9 (ids 3,4 are transparent).
- Sand.tsx: 7x6=42 tiles; usable plain/speckle 0,9,13 and craters 7,8.
  Most other ids are transparent or large rock fragments.
- Stone.tsx: 6x6=36 tiles; usable paving 3,4,9,10,15,16,21,22, accents 27,28,29.
- ridges/LongGrass Dirt - Flat.tsx, Sand LandGrass - Flat.tsx,
  Sand Dirt - Flat.tsx, Stone Sand - Flat.tsx: each 3x7=21 transition tiles
  (edges, outer corners and inner corners), used for feathered borders.
- decoration.tsx: 7x5=35 transparent-overlay tiles (grass tufts 3-6, small
  rocks 7,8, plants 13,17,19, bush 20), placed on Items.
- misc.tsx: resource pool is the 3x3 block ids 0-8 (centre id 4 = res_pool);
  trees are ids 10-14 (unit=tree), placed on Items.
- units.tsx: team0 builder id1 / commandCenter id6;
  team1 builder id46 / commandCenter id51.
- Triggers contains map_info with property type=skirmish.

Only format/structure and tile ids are used; layout and preview rendering are
original. The TMX references the game's standard tilesets by relative path,
so install it in Rusted Warfare's mods/maps directory (beside terrain/,
ridges/, decoration.tsx, misc.tsx and units.tsx). No game artwork is copied
into this project; the preview renderer reads tile bitmaps from a local game
install when available and otherwise falls back to procedural textures.
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import math
import os
import random
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent
NAME = "ranked_1v1_crossing"
W, H, TILE = 80, 56, 20

# Tilesets in firstgid order; counts verified from the bitmap dimensions.
TILESETS = [
    ("terrain/Long Grass.tsx", 50),
    ("terrain/Short Grass.tsx", 1),
    ("terrain/Dirt.tsx", 10),
    ("terrain/Sand.tsx", 42),
    ("terrain/Stone.tsx", 36),
    ("ridges/LongGrass Dirt - Flat.tsx", 21),
    ("ridges/Sand LandGrass - Flat.tsx", 21),
    ("ridges/Sand Dirt - Flat.tsx", 21),
    ("ridges/Stone Sand - Flat.tsx", 21),
    ("ridges/LongGrass ShortGrass - Flat.tsx", 21),
    ("decoration.tsx", 35),
    ("misc.tsx", 18),
    ("units.tsx", 261),
]
FIRST = {}
_gid = 1
for _src, _count in TILESETS:
    FIRST[_src] = _gid
    _gid += _count

LG = FIRST["terrain/Long Grass.tsx"]
SG = FIRST["terrain/Short Grass.tsx"]
DIRT = FIRST["terrain/Dirt.tsx"]
SAND = FIRST["terrain/Sand.tsx"]
STONE = FIRST["terrain/Stone.tsx"]
LG_DIRT = FIRST["ridges/LongGrass Dirt - Flat.tsx"]
SAND_LG = FIRST["ridges/Sand LandGrass - Flat.tsx"]
SAND_DIRT = FIRST["ridges/Sand Dirt - Flat.tsx"]
STONE_SAND = FIRST["ridges/Stone Sand - Flat.tsx"]
LG_SHORT = FIRST["ridges/LongGrass ShortGrass - Flat.tsx"]
DECO = FIRST["decoration.tsx"]
MISC = FIRST["misc.tsx"]
UNITS = FIRST["units.tsx"]

# Forbidden (transparent) local ids per tileset, verified from bitmaps.
FORBIDDEN = {
    LG: set(range(50)) - {0, 1, 2, 5, 6, 7, 18, 23},
    DIRT: {3, 4},
    SAND: set(range(42)) - {0, 7, 8, 9, 13},
    STONE: set(range(36)) - {3, 4, 9, 10, 15, 16, 21, 22, 27, 28, 29},
    LG_SHORT: {4, 9, 10, 11, 13, 15, 16, 17, 19},  # transparent in sheet
}


def mirror_x(x: int) -> int:
    return W - 1 - x


def hash01(x: int, y: int, salt: int = 0) -> float:
    """Deterministic mirrored hash in [0,1)."""
    mx = min(x, mirror_x(x))
    h = hashlib.md5(f"{mx},{y},{salt}".encode()).digest()
    return int.from_bytes(h[:4], "little") / 2**32


def wobble(x: int, y: int, scale: float = 0.16) -> float:
    mx = min(x, mirror_x(x))
    return scale * (math.sin(mx * 0.55 + y * 0.21) + math.cos(y * 0.63 - mx * 0.17)) / 2


def superellipse(x, y, cx, cy, rx, ry, power=3.2, wob=0.0):
    return (abs(x - cx) / rx) ** power + (abs(y - cy) / ry) ** power <= 1 + wob


# ---------------------------------------------------------------- materials
# v3 clean two-material design: G long grass, D dirt only.
# No short-grass blocks, pink sand, or stone cross. Shapes are wide,
# axis-aligned / rounded with no wobble, so transition tiles form neat
# edges without spikes, isolated cells, or notches.
def material(x: int, y: int) -> str:
    mx = min(x, mirror_x(x))
    dirt = False
    # Main horizontal lane (6 wide) and flank lanes (3 wide).
    if 25 <= y <= 30:
        dirt = True
    if y in (10, 11, 12, 43, 44, 45) and 16 <= mx <= 39:
        dirt = True
    # Vertical connectors (3 wide).
    if mx in (17, 18, 19) and 10 <= y <= 45:
        dirt = True
    # Central vertical contest strip: 4 wide, continuous, no centre seam.
    if 38 <= x <= 41 and 4 <= y <= 51:
        dirt = True
    # Base / expansion pads: clean rounded shapes, no wobble.
    if superellipse(mx, y, 10, 27.5, 7.5, 6.5, 3.6):
        dirt = True
    if superellipse(mx, y, 27, 27.5, 5.5, 6.5, 3.6):
        dirt = True
    # Central dirt arena.
    if superellipse(x, y, 39.5, 27.5, 11.5, 9.5, 3.2):
        dirt = True
    # Dirt aprons around resource pools.
    for px, py in [(10, 17), (10, 38), (27, 27)]:
        if abs(mx - px) <= 3 and abs(y - py) <= 3:
            dirt = True
    if 36 <= x <= 43 and (11 <= y <= 17 or 38 <= y <= 44):
        dirt = True
    return "D" if dirt else "G"


MAT = [[material(x, y) for x in range(W)] for y in range(H)]
# Morphological clean-up: fill 1-cell notches and remove 1-cell spikes
# until stable, preserving symmetry (mask is symmetric by construction).
for _ in range(6):
    nxt = [row[:] for row in MAT]
    changed = False
    for y in range(H):
        for x in range(W):
            same = diff = 0
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dx == dy == 0:
                        continue
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < W and 0 <= ny < H:
                        if MAT[ny][nx] == MAT[y][x]:
                            same += 1
                        else:
                            diff += 1
            if same <= 2 and diff >= 5:
                nxt[y][x] = "G" if MAT[y][x] == "D" else "D"
                changed = True
    MAT = nxt
    if not changed:
        break
assert all(MAT[y][x] == MAT[y][mirror_x(x)] for y in range(H) for x in range(W))
assert {m for row in MAT for m in row} <= {"G", "D"}


def neighbours(x, y):
    def m(dx, dy):
        nx, ny = x + dx, y + dy
        if 0 <= nx < W and 0 <= ny < H:
            return MAT[ny][nx]
        return MAT[y][x]
    return {
        "N": m(0, -1), "S": m(0, 1), "W": m(-1, 0), "E": m(1, 0),
        "NW": m(-1, -1), "NE": m(1, -1), "SW": m(-1, 1), "SE": m(1, 1),
    }


def transition_id(nb, own, other):
    """21-tile flat transition sheet: foreground `own` shape on `other`.

    Sheet layout (verified visually): 0-8 outer blob (corners/edges/centre),
    12/14/18/20 inner corners. Returns local id or None for interior.
    """
    miss = {d for d in ("N", "S", "W", "E") if nb[d] != own}
    if not miss:
        for diag, lid in [("NW", 12), ("NE", 14), ("SW", 18), ("SE", 20)]:
            if nb[diag] != own:
                return lid
        return None
    table = {
        frozenset("N"): 1, frozenset("S"): 7,
        frozenset("W"): 3, frozenset("E"): 5,
        frozenset(("N", "W")): 0, frozenset(("N", "E")): 2,
        frozenset(("S", "W")): 6, frozenset(("S", "E")): 8,
    }
    if frozenset(miss) in table:
        return table[frozenset(miss)]
    # Narrow strips / triple misses: nearest single edge.
    for d in ("N", "S", "W", "E"):
        if d in miss:
            return table[frozenset(d)]
    return 4


def complement_id(nb, own):
    """Transition id when the sheet foreground is the *other* material.

    E.g. Sand-LandGrass sheet draws a grass blob on sand; a sand cell next
    to grass needs the complementary tile (grass on the missing side).
    """
    miss = {d for d in ("N", "S", "W", "E") if nb[d] != own}
    if not miss:
        return None
    table = {
        frozenset("N"): 7, frozenset("S"): 1,
        frozenset("W"): 5, frozenset("E"): 3,
        frozenset(("N", "W")): 8, frozenset(("N", "E")): 6,
        frozenset(("S", "W")): 2, frozenset(("S", "E")): 0,
    }
    if frozenset(miss) in table:
        return table[frozenset(miss)]
    for d in ("N", "S", "W", "E"):
        if d in miss:
            return table[frozenset(d)]
    return 16


def interior_gid(mat, x, y):
    r = hash01(x, y, 21)
    if mat == "G":
        if r < 0.012:
            return LG + 5 + int(hash01(x, y, 22) * 3)      # dirt speckle
        if r < 0.02:
            return LG + (18 if hash01(x, y, 23) < 0.5 else 23)  # small rocks
        return LG + (0 if r < 0.55 else 1 if r < 0.82 else 2)
    if mat == "S":
        return SG + 0
    if mat == "D":
        if r < 0.03:
            return DIRT + (8 if hash01(x, y, 24) < 0.5 else 9)  # craters
        if r < 0.05:
            return DIRT + 5 + int(hash01(x, y, 25) * 3)
        return DIRT + (0 if r < 0.5 else 1 if r < 0.8 else 2)
    if mat == "A":
        if r < 0.04:
            return SAND + (7 if hash01(x, y, 26) < 0.5 else 8)
        return SAND + (0 if r < 0.78 else 9 if r < 0.9 else 13)
    if mat == "T":
        if r < 0.05:
            return STONE + 27 + int(hash01(x, y, 27) * 3)
        return STONE + [3, 4, 9, 10, 15, 16, 21, 22][int(r * 8) % 8]
    raise ValueError(mat)


def ground_gid(x, y):
    mat = MAT[y][x]
    if mat == "D":
        nb = neighbours(x, y)
        if any(v != "D" for v in nb.values()):
            lid = transition_id(nb, "D", "G")
            if lid is not None:
                return LG_DIRT + lid
    return interior_gid(mat, x, y)


ground = [[ground_gid(x, y) for x in range(W)] for y in range(H)]
# NOTE: do NOT copy left-half gids to the right half. Transition tiles are
# directional: the mirrored cell needs the mirrored tile id (e.g. left edge
# 3 <-> right edge 5), which ground_gid already selects from the symmetric
# material mask. Copying gids was the v2 spike/seam bug.

items = [[0] * W for _ in range(H)]
units = [[0] * W for _ in range(H)]

# Resource pools: centres unchanged from v1.
resource_centres = [
    (10, 17), (10, 38), (69, 17), (69, 38),
    (27, 27), (52, 27), (39, 14), (40, 41),
]
for cx, cy in resource_centres:
    for dy in range(-1, 2):
        for dx in range(-1, 2):
            items[cy + dy][cx + dx] = MISC + (dy + 1) * 3 + (dx + 1)

spawns = [(8, 27), (71, 27)]
units[27][8] = UNITS + 6
units[27][71] = UNITS + 51
units[27][12] = UNITS + 1
units[27][67] = UNITS + 46

# Symmetric decoration + trees on Items, away from roads/resources/spawns.
def clear_of(x, y, dist=3):
    for cx, cy in resource_centres + spawns + [(12, 27), (67, 27)]:
        if abs(x - cx) <= dist and abs(y - cy) <= dist:
            return False
    return True


deco_spots, tree_spots = [], []
for y in range(2, H - 2):
    for x in range(2, W // 2):
        if MAT[y][x] != "G" or not clear_of(x, y):
            continue
        r = hash01(x, y, 31)
        if r < 0.055:
            deco_spots.append((x, y))
        elif r < 0.068 and MAT[y][x] == "G" and clear_of(x, y, 4):
            tree_spots.append((x, y))
# Thin trees so clusters stay light and never wall off a lane.
tree_spots = [p for i, p in enumerate(tree_spots)
              if all(abs(p[0]-q[0]) + abs(p[1]-q[1]) > 2 for q in tree_spots[:i])]
for i, (x, y) in enumerate(deco_spots):
    lid = [3, 4, 5, 6, 7, 8, 13, 17, 19, 20][int(hash01(x, y, 32) * 10) % 10]
    items[y][x] = DECO + lid
    items[y][mirror_x(x)] = DECO + lid
for x, y in tree_spots:
    lid = 10 + int(hash01(x, y, 33) * 5) % 5
    items[y][x] = MISC + lid
    items[y][mirror_x(x)] = MISC + lid


def encode(layer):
    flat = [gid for row in layer for gid in row]
    raw = struct.pack(f"<{len(flat)}I", *flat)
    return base64.b64encode(gzip.compress(raw, mtime=0)).decode()


def build_tmx():
    root = ET.Element("map", {
        "version": "1.0", "tiledversion": "2017.07.26",
        "orientation": "orthogonal", "renderorder": "right-down",
        "width": str(W), "height": str(H),
        "tilewidth": str(TILE), "tileheight": str(TILE),
        "nextobjectid": "2",
    })
    for src, _count in TILESETS:
        ET.SubElement(root, "tileset",
                      {"firstgid": str(FIRST[src]), "source": src})
    for name, layer in [("Ground", ground), ("Items", items), ("Units", units)]:
        el = ET.SubElement(root, "layer",
                           {"name": name, "width": str(W), "height": str(H)})
        data = ET.SubElement(el, "data",
                             {"encoding": "base64", "compression": "gzip"})
        data.text = "\n" + encode(layer) + "\n"
    triggers = ET.SubElement(root, "objectgroup", {"name": "Triggers"})
    obj = ET.SubElement(triggers, "object", {
        "id": "1", "name": "map_info", "x": "760", "y": "520",
        "width": "80", "height": "40"})
    props = ET.SubElement(obj, "properties")
    ET.SubElement(props, "property", {"name": "type", "value": "skirmish"})
    return ET.ElementTree(root)


# ------------------------------------------------------------------ preview
# Bitmap layout per tileset for rendering actual tiles when a local game
# install is available: (relative png, columns, margin, spacing)
BITMAPS = {
    "terrain/Long Grass.tsx": ("terrain/bitmaps/longgrass.png", 5, 0, 0),
    "terrain/Short Grass.tsx": ("terrain/bitmaps/shortgrass.png", 1, 0, 0),
    "terrain/Dirt.tsx": ("terrain/bitmaps/dirt.png", 5, 0, 0),
    "terrain/Sand.tsx": ("terrain/bitmaps/sand.png", 7, 0, 0),
    "terrain/Stone.tsx": ("terrain/bitmaps/stone.png", 6, 0, 0),
    "ridges/LongGrass Dirt - Flat.tsx": ("ridges/bitmaps/longgrass2dirt_flat.png", 3, 0, 0),
    "ridges/Sand LandGrass - Flat.tsx": ("ridges/bitmaps/sand2longgrass_flat.png", 3, 0, 0),
    "ridges/Sand Dirt - Flat.tsx": ("ridges/bitmaps/sand2dirt_flat.png", 3, 0, 0),
    "ridges/Stone Sand - Flat.tsx": ("ridges/bitmaps/stone2sand_flat.png", 3, 0, 0),
    "ridges/LongGrass ShortGrass - Flat.tsx": ("ridges/bitmaps/longgrass2shortgrass_flat.png", 3, 0, 0),
    "decoration.tsx": ("bitmaps/decoration.png", 7, 0, 0),
    "misc.tsx": ("bitmaps/misc.png", 3, 0, 0),
    "units.tsx": ("bitmaps/units.png", 9, 1, 1),
}
TRANS = (0, 138, 118)  # tileset transparent colour key


def find_tileset_root():
    env = os.environ.get("RW_TILESETS")
    candidates = [Path(env)] if env else []
    candidates += [
        Path.home() / "workspace/rusted-warfare-mod-tester/game-linux/mods/maps",
        Path.home() / "workspace/rusted-warfare-mod-tester/game-linux/assets/tilesets",
    ]
    for c in candidates:
        if c and (c / "terrain/bitmaps/longgrass.png").exists():
            return c
    return None


def load_tiles(root):
    tiles = {}
    for src, count in TILESETS:
        rel, cols, margin, spacing = BITMAPS[src]
        im = Image.open(root / rel).convert("RGBA")
        px = im.load()
        for yy in range(im.height):
            for xx in range(im.width):
                if px[xx, yy][:3] == TRANS:
                    px[xx, yy] = (0, 0, 0, 0)
        for lid in range(count):
            col, row = lid % cols, lid // cols
            x0 = margin + col * (TILE + spacing)
            y0 = margin + row * (TILE + spacing)
            tiles[FIRST[src] + lid] = im.crop((x0, y0, x0 + TILE, y0 + TILE))
    return tiles


def procedural_tile(gid, x, y, scale):
    """Textured fallback tile (noise/blades/grains) when no game art exists."""
    rng = random.Random(gid * 100003 + x * 131 + y * 17)
    if LG <= gid < SG:
        base, flecks = (74, 122, 50), [(52, 96, 36), (96, 148, 64), (120, 170, 84)]
    elif gid == SG:
        base, flecks = (92, 142, 62), [(70, 118, 46), (116, 166, 80)]
    elif DIRT <= gid < SAND or LG_DIRT <= gid < SAND_LG:
        base, flecks = (128, 94, 60), [(102, 72, 44), (156, 120, 80), (84, 60, 38)]
    elif SAND <= gid < STONE or SAND_LG <= gid < STONE_SAND:
        base, flecks = (196, 168, 124), [(172, 142, 102), (220, 196, 152)]
    else:
        base, flecks = (112, 114, 118), [(88, 90, 96), (140, 142, 146)]
    im = Image.new("RGB", (scale, scale), base)
    d = ImageDraw.Draw(im)
    for _ in range(scale * 3):
        px, py = rng.randrange(scale), rng.randrange(scale)
        c = flecks[rng.randrange(len(flecks))]
        d.line([px, py, px + rng.randint(-1, 1), py - rng.randint(1, 3)], fill=c)
    return im


def preview(scale=24):
    """1920x1344 textured preview (actual tiles if available)."""
    root = find_tileset_root()
    tiles = load_tiles(root) if root else {}
    img = Image.new("RGB", (W * scale, H * scale), (60, 100, 44))
    for y in range(H):
        for x in range(W):
            gid = ground[y][x]
            if gid in tiles:
                tile = tiles[gid].resize((scale, scale), Image.NEAREST)
                img.paste(tile, (x * scale, y * scale), tile)
            else:
                img.paste(procedural_tile(gid, x, y, scale), (x * scale, y * scale))
    # Soft contact shadows under items, then the items themselves.
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    for y in range(H):
        for x in range(W):
            # No fake shadow under the original resource-pool tiles.
            if items[y][x] and not (MISC <= items[y][x] <= MISC + 8):
                sd.ellipse([(x - 0.2) * scale, (y + 0.55) * scale,
                            (x + 1.2) * scale, (y + 1.15) * scale],
                           fill=(0, 0, 0, 90))
    img = Image.alpha_composite(
        img.convert("RGBA"), shadow.filter(ImageFilter.GaussianBlur(6)))
    for y in range(H):
        for x in range(W):
            gid = items[y][x]
            # Resource pools (misc ids 0-8) render from the original
            # bitmaps/misc.png tiles exactly as placed in the TMX.
            if gid and gid in tiles:
                size = int(scale * 1.7) if MISC + 10 <= gid <= MISC + 14 else scale
                tile = tiles[gid].resize((size, size), Image.NEAREST)
                img.alpha_composite(tile, (x * scale - (size - scale) // 2,
                                           y * scale - (size - scale) // 2))
    d = ImageDraw.Draw(img, "RGBA")
    # No self-drawn resource pools: the original misc.tsx 3x3 tiles
    # (ids 0-8, centre id 4 = res_pool) were composited above.
    for (x, y), colour in zip(spawns, [(70, 140, 255), (255, 80, 70)]):
        gid = units[y][x]
        if gid in tiles:
            tile = tiles[gid].resize((scale * 2, scale * 2), Image.NEAREST)
            img.alpha_composite(tile, (int((x - 0.5) * scale), int((y - 0.5) * scale)))
        d.ellipse([(x - 1.1) * scale, (y - 1.1) * scale,
                   (x + 2.1) * scale, (y + 2.1) * scale],
                  outline=colour + (220,), width=4)
    for x, y in [(12, 27), (67, 27)]:
        gid = units[y][x]
        if gid in tiles:
            tile = tiles[gid].resize((scale, scale), Image.NEAREST)
            img.alpha_composite(tile, (x * scale, y * scale))
    # Gentle vignette for depth; no grid, no flat colour blocks.
    vig = Image.new("L", img.size, 0)
    vd = ImageDraw.Draw(vig)
    vd.ellipse([-img.width * 0.25, -img.height * 0.25,
                img.width * 1.25, img.height * 1.25], fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(180))
    dark = Image.new("RGBA", img.size, (10, 18, 8, 255))
    img = Image.composite(img, Image.blend(img, dark, 0.35), vig)
    return img.convert("RGB"), bool(tiles)


def validate(tmx_path, preview_size):
    root = ET.parse(tmx_path).getroot()
    assert root.tag == "map" and root.get("orientation") == "orthogonal"
    assert (int(root.get("width")), int(root.get("height"))) == (W, H)
    assert (int(root.get("tilewidth")), int(root.get("tileheight"))) == (TILE, TILE)
    declared = [(int(e.get("firstgid")), e.get("source"))
                for e in root.findall("tileset")]
    assert declared == [(FIRST[s], s) for s, _ in TILESETS], declared
    layers = {}
    for el in root.findall("layer"):
        data = el.find("data")
        assert data.get("encoding") == "base64" and data.get("compression") == "gzip"
        raw = gzip.decompress(base64.b64decode(data.text))
        vals = struct.unpack(f"<{len(raw)//4}I", raw)
        assert len(vals) == W * H, el.get("name")
        layers[el.get("name")] = [vals[i * W:(i + 1) * W] for i in range(H)]
    assert list(layers) == ["Ground", "Items", "Units"]
    g = layers["Ground"]
    assert all(gid != 0 for row in g for gid in row)
    assert all(MAT[y][x] == MAT[y][mirror_x(x)] for y in range(H) for x in range(W))
    # Every ground gid belongs to a declared tileset and is not a known
    # transparent tile.
    ranges = [(FIRST[s], FIRST[s] + c, s) for s, c in TILESETS]
    used = {}
    for row in g:
        for gid in row:
            for lo, hi, src in ranges:
                if lo <= gid < hi:
                    assert gid - lo not in FORBIDDEN.get(lo, set()), (src, gid - lo)
                    used[src] = used.get(src, 0) + 1
                    break
            else:
                raise AssertionError(f"gid {gid} outside declared tilesets")
    centres = [(x, y) for y in range(H) for x in range(W)
               if layers["Items"][y][x] == MISC + 4]
    assert sorted(centres) == sorted(resource_centres) and len(centres) == 8
    for cx, cy in centres:
        block = [layers["Items"][cy + dy][cx + dx]
                 for dy in (-1, 0, 1) for dx in (-1, 0, 1)]
        assert block == [MISC + i for i in range(9)]
    trees = [(x, y) for y in range(H) for x in range(W)
             if MISC + 10 <= layers["Items"][y][x] <= MISC + 14]
    deco = [(x, y) for y in range(H) for x in range(W)
            if DECO <= layers["Items"][y][x] < DECO + 35]
    for pts in (trees, deco):
        assert all((mirror_x(x), y) in pts for x, y in pts), "items not symmetric"
    unit_tiles = {(x, y): layers["Units"][y][x] for y in range(H) for x in range(W)
                  if layers["Units"][y][x]}
    assert unit_tiles == {(8, 27): UNITS + 6, (71, 27): UNITS + 51,
                          (12, 27): UNITS + 1, (67, 27): UNITS + 46}
    trig = root.find("objectgroup[@name='Triggers']/object[@name='map_info']")
    assert trig is not None
    assert trig.find("properties/property[@name='type']").get("value") == "skirmish"
    assert preview_size[0] >= 1600
    mat_counts = {}
    for row in MAT:
        for m in row:
            mat_counts[m] = mat_counts.get(m, 0) + 1
    return {
        "map": NAME, "size_tiles": [W, H], "tile_px": TILE,
        "layers": list(layers) + ["Triggers"],
        "tilesets": [s for s, _ in TILESETS],
        "ground_tiles_by_tileset": used,
        "material_cells": mat_counts,
        "ground_fully_filled": True, "material_left_right_symmetric": True,
        "transition_tiles_mirrored_not_copied": True,
        "no_transparent_ground_tiles": True,
        "resource_pools": len(centres), "resource_centres": centres,
        "resource_pool_tileset": "misc.tsx",
        "resource_pool_local_ids": list(range(9)),
        "resource_pool_centre_local_id": 4,
        "resource_pool_centre_property": "res_pool",
        "resource_pool_original_tiles_in_tmx": True,
        "command_centres": spawns, "starting_builders": [(12, 27), (67, 27)],
        "trees": len(trees), "decoration_tiles": len(deco),
        "preview_px": list(preview_size),
        "map_info_type": "skirmish",
        "in_game_load_tested": False,
    }


def main():
    tmx = OUT / f"{NAME}.tmx"
    tree = build_tmx()
    ET.indent(tree, space=" ")
    tree.write(tmx, encoding="UTF-8", xml_declaration=True)
    img, used_game_tiles = preview()
    img.save(OUT / f"{NAME}_preview.png")
    img.resize((160, 112), Image.LANCZOS).save(OUT / f"{NAME}_map.png")
    report = validate(tmx, img.size)
    report["preview_used_local_game_tiles"] = used_game_tiles
    report["preview_resource_pools_original_misc_tiles"] = used_game_tiles
    report["preview_resource_pools_self_drawn"] = False
    (OUT / f"{NAME}_validation.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
