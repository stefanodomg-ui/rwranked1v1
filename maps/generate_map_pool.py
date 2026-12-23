#!/usr/bin/env python3
"""Generate 17 additional original 1v1 ranked maps (+ existing crossing = 18).

Verified against local Rusted Warfare install tilesets (mods/maps):
terrain Long Grass/Dirt/Sand/Stone/Snow/Ice/Mountain/Lava/Water/
Shallow Water/Deep Water, ridges/*-Flat transition sheets (21 tiles,
foreground blob on background), decoration.tsx, misc.tsx resource pool
3x3 ids 0-8 (centre id 4 = res_pool), units.tsx builder/commandCenter.
Material masks are symmetric; transition tile ids are selected per cell
from neighbours (never copied across the mirror, which caused spikes).
"""
from __future__ import annotations
import base64, gzip, hashlib, json, math, os, struct
import xml.etree.ElementTree as ET
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent
TILE = 20

# (source, tile count, bitmap rel path, bitmap columns)
TILESETS = [
    ("terrain/Long Grass.tsx", 50, "terrain/bitmaps/longgrass.png", 5),
    ("terrain/Dirt.tsx", 10, "terrain/bitmaps/dirt.png", 5),
    ("terrain/Sand.tsx", 42, "terrain/bitmaps/sand.png", 7),
    ("terrain/Stone.tsx", 36, "terrain/bitmaps/stone.png", 6),
    ("terrain/Snow.tsx", 80, "terrain/bitmaps/snow.png", 8),
    ("terrain/Ice.tsx", 10, "terrain/bitmaps/ice.png", 5),
    ("terrain/Mountain.tsx", 35, "terrain/bitmaps/mountain.png", 7),
    ("terrain/Lava.tsx", 15, "terrain/bitmaps/lava.png", 3),
    ("terrain/Water.tsx", 1, "terrain/bitmaps/water.png", 1),
    ("terrain/Shallow Water.tsx", 6, "terrain/bitmaps/shallowwater.png", 3),
    ("terrain/Deep Water.tsx", 1, "terrain/bitmaps/deepwater.png", 1),
    ("ridges/LongGrass Dirt - Flat.tsx", 21, "ridges/bitmaps/longgrass2dirt_flat.png", 3),
    ("ridges/Sand LandGrass - Flat.tsx", 21, "ridges/bitmaps/sand2longgrass_flat.png", 3),
    ("ridges/Sand Dirt - Flat.tsx", 21, "ridges/bitmaps/sand2dirt_flat.png", 3),
    ("ridges/Stone Sand - Flat.tsx", 21, "ridges/bitmaps/stone2sand_flat.png", 3),
    ("ridges/Snow Dirt - Flat.tsx", 21, "ridges/bitmaps/snow2dirt_flat.png", 3),
    ("ridges/Mountain LongGrass - Flat.tsx", 21, "ridges/bitmaps/mountain2longgrass_flat.png", 3),
    ("ridges/Mountain Sand - Flat.tsx", 21, "ridges/bitmaps/mountain2sand_flat.png", 3),
    ("ridges/Mountain Snow - Flat.tsx", 21, "ridges/bitmaps/mountain2snow_flat.png", 3),
    ("ridges/Mountain Dirt - Flat.tsx", 21, "ridges/bitmaps/mountain2dirt_flat.png", 3),
    ("ridges/Mountain Stone - Flat.tsx", 21, "ridges/bitmaps/mountain2stone_flat.png", 3),
    ("ridges/LongGrass ShallowWater - Flat.tsx", 21, "ridges/bitmaps/longgrass2shallowwater_flat.png", 3),
    ("ridges/Sand ShallowWater - Flat.tsx", 21, "ridges/bitmaps/sand2shallowwater_flat.png", 3),
    ("ridges/ShallowWater Water - Flat.tsx", 21, "ridges/bitmaps/shallowwater2water_flat.png", 3),
    ("ridges/Water DeepWater - Flat.tsx", 21, "ridges/bitmaps/water2deepwater_flat.png", 3),
    ("ridges/Stone Lava - Ridge.tsx", 15, "ridges/bitmaps/stone2lava.png", 3),
    ("decoration.tsx", 35, "bitmaps/decoration.png", 7),
    ("misc.tsx", 18, "bitmaps/misc.png", 3),
    ("units.tsx", 261, "bitmaps/units.png", 9),
]
FIRST, _gid = {}, 1
for _src, _count, _rel, _cols in TILESETS:
    FIRST[_src] = _gid; _gid += _count

MAT_TS = {  # material -> terrain tileset
    "G": "terrain/Long Grass.tsx", "D": "terrain/Dirt.tsx",
    "A": "terrain/Sand.tsx", "T": "terrain/Stone.tsx",
    "N": "terrain/Snow.tsx", "I": "terrain/Ice.tsx",
    "M": "terrain/Mountain.tsx", "L": "terrain/Lava.tsx",
    "W": "terrain/Water.tsx", "H": "terrain/Shallow Water.tsx",
    "E": "terrain/Deep Water.tsx",
}
INTERIOR = {  # verified opaque plain ids
    "G": [0, 0, 0, 1, 1, 2, 5, 18], "D": [0, 0, 1, 1, 2, 5, 8],
    "A": [0, 0, 0, 9, 13, 7], "T": [3, 4, 9, 10, 15, 16, 21, 22],
    "N": [0, 0, 0, 9, 10, 8], "I": [0, 0, 5, 6, 7],
    "M": [0, 1, 2], "L": [4], "W": [0], "H": [0], "E": [0],
}
# (background, foreground) -> transition sheet; fg cells at edge use it.
TRANSITIONS = {
    ("G", "D"): "ridges/LongGrass Dirt - Flat.tsx",
    ("A", "G"): "ridges/Sand LandGrass - Flat.tsx",
    ("A", "D"): "ridges/Sand Dirt - Flat.tsx",
    ("T", "A"): "ridges/Stone Sand - Flat.tsx",
    ("N", "D"): "ridges/Snow Dirt - Flat.tsx",
    ("M", "G"): "ridges/Mountain LongGrass - Flat.tsx",
    ("M", "A"): "ridges/Mountain Sand - Flat.tsx",
    ("M", "N"): "ridges/Mountain Snow - Flat.tsx",
    ("M", "D"): "ridges/Mountain Dirt - Flat.tsx",
    ("M", "T"): "ridges/Mountain Stone - Flat.tsx",
}
PASSABLE = set("GDATNI")  # land path check (not H/W/E/L/M)
DECO = FIRST["decoration.tsx"]; MISC = FIRST["misc.tsx"]; UNITS = FIRST["units.tsx"]


def hash01(x, y, salt=0):
    h = hashlib.md5(f"{x},{y},{salt}".encode()).digest()
    return int.from_bytes(h[:4], "little") / 2**32


class MapBuilder:
    def __init__(self, name, title, kind, w, h, sym, base, pad="D"):
        self.name, self.title, self.kind = name, title, kind
        self.w, self.h, self.sym, self.pad = w, h, sym, pad
        self.mat = [[base] * w for _ in range(h)]
        self.pools, self.spawns = [], []

    def tf(self, x, y):
        if self.sym == "x": return (self.w - 1 - x, y)
        if self.sym == "y": return (x, self.h - 1 - y)
        return (self.w - 1 - x, self.h - 1 - y)  # rot180

    def set(self, x, y, m):
        for px, py in {(x, y), self.tf(x, y)}:
            if 0 <= px < self.w and 0 <= py < self.h:
                self.mat[py][px] = m

    def rect(self, x0, y0, x1, y1, m):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                self.set(x, y, m)

    def ellipse(self, cx, cy, rx, ry, m, power=3.0):
        for y in range(self.h):
            for x in range(self.w):
                if (abs(x - cx) / rx) ** power + (abs(y - cy) / ry) ** power <= 1:
                    self.set(x, y, m)

    def lane_h(self, y0, y1, m, x0=0, x1=None):
        self.rect(x0, y0, self.w - 1 if x1 is None else x1, y1, m)

    def lane_v(self, x0, x1, m, y0=0, y1=None):
        self.rect(x0, y0, x1, self.h - 1 if y1 is None else y1, m)

    def diag_band(self, width, m, offset=0):
        # band around main anti-diagonal-ish line through centre (rot maps)
        for y in range(self.h):
            for x in range(self.w):
                if abs((x - self.w / 2) + (y - self.h / 2) - offset) <= width:
                    self.set(x, y, m)

    def ring(self,cx,cy,rx,ry,thick,m):
        for y in range(self.h):
            for x in range(self.w):
                v=((x-cx)/rx)**2+((y-cy)/ry)**2
                v2=((x-cx)/max(1,rx-thick))**2+((y-cy)/max(1,ry-thick))**2
                if v<=1 and v2>1: self.set(x,y,m)
    def thick_line(self,x0,y0,x1,y1,width,m):
        import math
        steps=max(abs(x1-x0),abs(y1-y0))*2+1
        for i in range(steps+1):
            cx=x0+(x1-x0)*i/steps; cy=y0+(y1-y0)*i/steps
            for y in range(int(cy-width),int(cy+width)+1):
                for x in range(int(cx-width),int(cx+width)+1):
                    if (x-cx)**2+(y-cy)**2<=width*width: self.set(x,y,m)
    def sine_v(self,cx,amp,period,width,m,phase=0):
        import math
        for y in range(self.h):
            c=cx+amp*math.sin(2*math.pi*y/period+phase)
            for x in range(int(c-width),int(c+width)+1): self.set(x,y,m)
    def sine_h(self,cy,amp,period,width,m,phase=0):
        import math
        for x in range(self.w):
            c=cy+amp*math.sin(2*math.pi*x/period+phase)
            for y in range(int(c-width),int(c+width)+1): self.set(x,y,m)
    def add_pools(self, pts):
        for x, y in pts:
            for p in {(x, y), self.tf(x, y)}:
                if p not in self.pools:
                    self.pools.append(p)

    def add_spawns(self, p0):
        self.spawns = [p0, self.tf(*p0)]

    def finish(self, trees=0, deco=True):
        # pads under pools/spawns (land, clean square)
        for cx, cy in self.pools + self.spawns:
            for y in range(cy - 3, cy + 4):
                for x in range(cx - 3, cx + 4):
                    if 0 <= x < self.w and 0 <= y < self.h and (x-cx)**2+(y-cy)**2<=12:
                        self.mat[y][x] = self.pad
        # morphological cleanup, simultaneous => symmetry preserved
        for _ in range(4):
            nxt = [r[:] for r in self.mat]; changed = False
            for y in range(self.h):
                for x in range(self.w):
                    same = diff = 0
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            if dx == dy == 0: continue
                            nx, ny = x + dx, y + dy
                            if 0 <= nx < self.w and 0 <= ny < self.h:
                                if self.mat[ny][nx] == self.mat[y][x]: same += 1
                                else: diff += 1
                    if same <= 2 and diff >= 5:
                        # flip to majority neighbour material
                        from collections import Counter
                        c = Counter(self.mat[y+dy][x+dx] for dy in (-1,0,1) for dx in (-1,0,1)
                                    if 0 <= x+dx < self.w and 0 <= y+dy < self.h)
                        nxt[y][x] = c.most_common(1)[0][0]; changed = True
            self.mat = nxt
            if not changed: break
        # enforce material symmetry (cleanup tie-breaks can differ by side)
        for y in range(self.h):
            for x in range(self.w):
                if (x, y) < self.tf(x, y):
                    tx, ty = self.tf(x, y)
                    self.mat[ty][tx] = self.mat[y][x]
        # re-pad pools/spawns after cleanup
        for cx, cy in self.pools + self.spawns:
            for y in range(cy - 2, cy + 3):
                for x in range(cx - 2, cx + 3):
                    if 0 <= x < self.w and 0 <= y < self.h and (x-cx)**2+(y-cy)**2<=6:
                        self.mat[y][x] = self.pad
        self.trees_n, self.deco_on = trees, deco
        return self


def transition_id(nb, own):
    miss = {d for d in "NSWE" if nb[d] != own}
    if not miss:
        for diag, lid in [("NW", 12), ("NE", 14), ("SW", 18), ("SE", 20)]:
            if nb[diag] != own:
                return lid
        return None
    table = {frozenset("N"): 1, frozenset("S"): 7, frozenset("W"): 3,
             frozenset("E"): 5, frozenset("NW"): 0, frozenset("NE"): 2,
             frozenset("SW"): 6, frozenset("SE"): 8}
    if frozenset(miss) in table:
        return table[frozenset(miss)]
    for d in "NSWE":
        if d in miss:
            return table[frozenset(d)]
    return None


def ground_layer(b: MapBuilder):
    ground = [[0] * b.w for _ in range(b.h)]
    for y in range(b.h):
        for x in range(b.w):
            mat = b.mat[y][x]
            def m(dx, dy):
                nx, ny = x + dx, y + dy
                return b.mat[ny][nx] if 0 <= nx < b.w and 0 <= ny < b.h else mat
            nb = {"N": m(0,-1), "S": m(0,1), "W": m(-1,0), "E": m(1,0),
                  "NW": m(-1,-1), "NE": m(1,-1), "SW": m(-1,1), "SE": m(1,1)}
            gid = None
            # foreground transition if a neighbour is the sheet background
            for (bg, fg), sheet in TRANSITIONS.items():
                if fg == mat and bg in nb.values():
                    # only count misses toward bg/other non-fg
                    lid = transition_id(nb, mat)
                    if lid is not None:
                        gid = FIRST[sheet] + lid
                    break
            if gid is None:
                ids = INTERIOR[mat]
                # mirrored hash so variants are symmetric too
                cx, cy = min((x, y), b.tf(x, y))
                gid = FIRST[MAT_TS[mat]] + ids[int(hash01(cx, cy, 7) * len(ids)) % len(ids)]
            ground[y][x] = gid
    return ground


def items_units(b: MapBuilder):
    items = [[0] * b.w for _ in range(b.h)]
    units = [[0] * b.w for _ in range(b.h)]
    for cx, cy in b.pools:
        for dy in range(-1, 2):
            for dx in range(-1, 2):
                items[cy+dy][cx+dx] = MISC + (dy+1)*3 + (dx+1)
    (x0, y0), (x1, y1) = b.spawns
    units[y0][x0] = UNITS + 6; units[y1][x1] = UNITS + 51
    # builders offset toward centre
    bx0 = x0 + (4 if x0 < b.w/2 else -4); by0 = y0 + (0 if b.sym != "y" else 4)
    if b.sym == "rot":
        bx0, by0 = x0 + 4, y0 + 4
    bx1, by1 = b.tf(bx0, by0)
    units[by0][bx0] = UNITS + 1; units[by1][bx1] = UNITS + 46
    b.builders = [(bx0, by0), (bx1, by1)]
    # symmetric decoration / trees on grass only, clear of pools/spawns
    def clear(x, y, d=3):
        return all(abs(x-cx) > d or abs(y-cy) > d
                   for cx, cy in b.pools + b.spawns + b.builders)
    tree_pts = []
    for y in range(2, b.h-2):
        for x in range(2, b.w-2):
            if (x, y) > b.tf(x, y):
                continue
            if b.mat[y][x] != "G" or not clear(x, y):
                continue
            r = hash01(x, y, 31)
            if b.deco_on and r < 0.04:
                lid = [3,4,5,6,7,8,13,17,19,20][int(hash01(x,y,32)*10) % 10]
                items[y][x] = DECO + lid
                tx, ty = b.tf(x, y); items[ty][tx] = DECO + lid
            elif r < 0.04 + b.trees_n / max(1, b.w*b.h) * 6 and clear(x, y, 4):
                if all(abs(x-qx)+abs(y-qy) > 2 for qx, qy in tree_pts):
                    tree_pts.append((x, y))
    for x, y in tree_pts:
        lid = 10 + int(hash01(x, y, 33) * 5) % 5
        items[y][x] = MISC + lid
        tx, ty = b.tf(x, y); items[ty][tx] = MISC + lid
    b.tree_count = len(tree_pts) * 2
    return items, units


def encode(layer):
    flat = [g for row in layer for g in row]
    return base64.b64encode(gzip.compress(struct.pack(f"<{len(flat)}I", *flat), mtime=0)).decode()


def build_tmx(b, ground, items, units):
    root = ET.Element("map", {"version": "1.0", "tiledversion": "2017.07.26",
        "orientation": "orthogonal", "renderorder": "right-down",
        "width": str(b.w), "height": str(b.h), "tilewidth": str(TILE),
        "tileheight": str(TILE), "nextobjectid": "2"})
    for src, _c, _r, _cols in TILESETS:
        ET.SubElement(root, "tileset", {"firstgid": str(FIRST[src]), "source": src})
    for name, layer in [("Ground", ground), ("Items", items), ("Units", units)]:
        el = ET.SubElement(root, "layer", {"name": name, "width": str(b.w), "height": str(b.h)})
        data = ET.SubElement(el, "data", {"encoding": "base64", "compression": "gzip"})
        data.text = "\n" + encode(layer) + "\n"
    trig = ET.SubElement(root, "objectgroup", {"name": "Triggers"})
    obj = ET.SubElement(trig, "object", {"id": "1", "name": "map_info",
        "x": str(b.w*10-40), "y": str(b.h*10-20), "width": "80", "height": "40"})
    props = ET.SubElement(obj, "properties")
    ET.SubElement(props, "property", {"name": "type", "value": "skirmish"})
    ET.SubElement(props, "property", {"name": "name", "value": b.name})
    tree = ET.ElementTree(root); ET.indent(tree, space=" ")
    return tree


# ---------------------------------------------------------------- preview
def find_root():
    env = os.environ.get("RW_TILESETS")
    for c in [Path(env)] if env else []:
        if (c / "terrain/bitmaps/longgrass.png").exists(): return c
    for c in [Path.home()/"workspace/rusted-warfare-mod-tester/game-linux/mods/maps",
              Path.home()/"workspace/rusted-warfare-mod-tester/game-linux/assets/tilesets"]:
        if (c / "terrain/bitmaps/longgrass.png").exists(): return c
    return None


_TILES = None
def load_tiles():
    global _TILES
    if _TILES is not None: return _TILES
    root = find_root(); tiles = {}
    if root:
        for src, count, rel, cols in TILESETS:
            im = Image.open(root/rel).convert("RGBA")
            px = im.load()
            for yy in range(im.height):
                for xx in range(im.width):
                    if px[xx, yy][:3] == (0, 138, 118):
                        px[xx, yy] = (0, 0, 0, 0)
            margin = spacing = 1 if src == "units.tsx" else 0
            for lid in range(count):
                x0 = margin + (lid % cols) * (TILE + spacing)
                y0 = margin + (lid // cols) * (TILE + spacing)
                tiles[FIRST[src]+lid] = im.crop((x0, y0, x0+TILE, y0+TILE))
    _TILES = tiles
    return tiles


def preview(b, ground, items, units):
    tiles = load_tiles()
    scale = max(16, math.ceil(1920 / b.w))
    img = Image.new("RGBA", (b.w*scale, b.h*scale), (60, 100, 44, 255))
    for layer in (ground, items):
        for y in range(b.h):
            for x in range(b.w):
                gid = layer[y][x]
                if gid and gid in tiles:
                    size = int(scale*1.7) if MISC+10 <= gid <= MISC+14 else scale
                    tile = tiles[gid].resize((size, size), Image.NEAREST)
                    img.alpha_composite(tile, (x*scale-(size-scale)//2, y*scale-(size-scale)//2))
    d = ImageDraw.Draw(img, "RGBA")
    for (x, y), colour in zip(b.spawns, [(70,140,255), (255,80,70)]):
        gid = units[y][x]
        if gid in tiles:
            img.alpha_composite(tiles[gid].resize((scale*2, scale*2), Image.NEAREST),
                                (int((x-.5)*scale), int((y-.5)*scale)))
        d.ellipse([(x-1.1)*scale, (y-1.1)*scale, (x+2.1)*scale, (y+2.1)*scale],
                  outline=colour+(220,), width=4)
    for x, y in b.builders:
        gid = units[y][x]
        if gid in tiles:
            img.alpha_composite(tiles[gid].resize((scale, scale), Image.NEAREST),
                                (x*scale, y*scale))
    img = img.convert("RGB")
    if img.width != 1920:
        img = img.resize((1920, round(img.height*1920/img.width)), Image.LANCZOS)
    return img, bool(tiles)


def validate(b, tmx_path, preview_size):
    root = ET.parse(tmx_path).getroot()
    assert (int(root.get("width")), int(root.get("height"))) == (b.w, b.h)
    layers = {}
    for el in root.findall("layer"):
        raw = gzip.decompress(base64.b64decode(el.find("data").text))
        vals = struct.unpack(f"<{len(raw)//4}I", raw)
        assert len(vals) == b.w*b.h
        layers[el.get("name")] = [vals[i*b.w:(i+1)*b.w] for i in range(b.h)]
    assert all(g for row in layers["Ground"] for g in row)
    assert all(b.mat[y][x] == b.mat[b.tf(x,y)[1]][b.tf(x,y)[0]]
               for y in range(b.h) for x in range(b.w)), "material symmetry"
    centres = [(x, y) for y in range(b.h) for x in range(b.w)
               if layers["Items"][y][x] == MISC+4]
    assert sorted(centres) == sorted(b.pools), (centres, b.pools)
    for cx, cy in centres:
        assert [layers["Items"][cy+dy][cx+dx] for dy in (-1,0,1) for dx in (-1,0,1)] == \
               [MISC+i for i in range(9)]
    unit_tiles = {(x, y): layers["Units"][y][x] for y in range(b.h) for x in range(b.w)
                  if layers["Units"][y][x]}
    assert len(unit_tiles) == 4 and set(unit_tiles.values()) == \
        {UNITS+6, UNITS+51, UNITS+1, UNITS+46}
    # land connectivity spawn->spawn and spawn->every pool
    from collections import deque
    start = b.spawns[0]; seen = {start}; q = deque([start])
    while q:
        x, y = q.popleft()
        for dx, dy in [(1,0),(-1,0),(0,1),(0,-1)]:
            nx, ny = x+dx, y+dy
            if 0 <= nx < b.w and 0 <= ny < b.h and (nx,ny) not in seen \
               and b.mat[ny][nx] in PASSABLE:
                seen.add((nx, ny)); q.append((nx, ny))
    assert b.spawns[1] in seen, f"{b.name}: no land path between spawns"
    assert all(p in seen for p in b.pools), f"{b.name}: pool unreachable by land"
    trig = root.find("objectgroup[@name='Triggers']/object[@name='map_info']")
    assert trig.find("properties/property[@name='type']").get("value") == "skirmish"
    mats = {}
    for row in b.mat:
        for m in row: mats[m] = mats.get(m, 0) + 1
    return {"map": b.name, "title": b.title, "type": b.kind,
            "size_tiles": [b.w, b.h], "symmetry": b.sym,
            "resource_pools": len(b.pools), "spawns": b.spawns,
            "material_cells": mats, "land_connected": True,
            "preview_px": list(preview_size), "in_game_load_tested": False}


# ------------------------------------------------------------------- specs
def specs():
    out=[]
    def add(b): out.append(b); return b
    #1 crossing: plus roads, quadrant fields, pools on N/S arms + flanks
    b=add(MapBuilder("ranked_1v1_crossing","十字交叉","十字四象限",80,56,"x","G"))
    b.lane_h(24,31,"D"); b.lane_v(36,43,"D")
    for cx,cy in [(18,12),(18,43)]: b.ellipse(cx,cy,7,5,"D")
    b.add_spawns((8,27)); b.add_pools([(32,8),(32,47),(18,12),(24,27)]); b.finish(trees=10)
    #2 prairie ring: ring road, grass centre island, no centre road
    b=add(MapBuilder("ranked_1v1_prairie","草原环路","环形路",80,56,"x","G"))
    b.ring(39.5,27.5,30,20,5,"D"); b.thick_line(4,27,16,27,3,"D")
    b.add_spawns((8,27)); b.add_pools([(32,10),(32,45),(24,27),(14,14)]); b.finish(trees=18)
    #3 desert: diagonal oasis chain, mountain corners
    b=add(MapBuilder("ranked_1v1_desert","沙漠绿洲","绿洲链",80,56,"x","A",pad="G"))
    b.ellipse(12,40,13,10,"G"); b.ellipse(39.5,27.5,11,9,"G"); b.ellipse(24,12,8,6,"G")
    b.rect(0,0,16,7,"M"); b.rect(0,48,16,55,"M")
    b.thick_line(8,40,39,27,2.5,"D")
    b.add_spawns((10,40)); b.add_pools([(16,34),(34,22),(24,12),(30,40)]); b.finish(deco=False)
    #4 snow: crescent ice lake north, south shore road only + narrow north pass
    b=add(MapBuilder("ranked_1v1_snowfield","雪原冰湖","冰湖绕行",80,56,"x","N",pad="D"))
    b.ellipse(39.5,18,24,13,"I"); b.ellipse(39.5,12,24,10,"N")
    b.sine_h(42,4,60,3,"D"); b.lane_h(8,11,"D",18,61)
    b.add_spawns((8,42)); b.add_pools([(14,26),(30,42),(34,32),(32,9)]); b.finish(deco=False)
    #5 volcano: diagonal lava rift, two stone bridges
    b=add(MapBuilder("ranked_1v1_volcano","火山裂谷","熔岩裂谷双桥",76,56,"x","T",pad="T"))
    b.thick_line(37,0,37,55,3,"L"); b.thick_line(20,55,55,0,2,"L")
    b.lane_h(12,16,"T"); b.lane_h(39,43,"T")
    b.ellipse(12,27.5,9,12,"T")
    b.add_spawns((9,27)); b.add_pools([(12,14),(12,41),(26,27),(30,8)]); b.finish(deco=False)
    for y in list(range(0,12))+list(range(17,39))+list(range(44,56)):
        for x in range(35,41): b.mat[y][x]="L"
    #6 islands chain diagonal 5 islands
    b=add(MapBuilder("ranked_1v1_islands","海岛链","岛链海军",84,60,"rot","E",pad="G"))
    for cx,cy,r in [(13,13,13),(30,24,9),(41.5,29.5,10)]:
        b.ellipse(cx,cy,r+4,r+3,"H"); b.ellipse(cx,cy,r,r-1,"G")
    b.thick_line(13,13,41,29,2,"D")
    b.add_spawns((11,11)); b.add_pools([(18,18),(30,24),(36,34),(8,22)]); b.finish(trees=8)
    #7 river bend S + two bridges
    b=add(MapBuilder("ranked_1v1_river","河弯双桥","S河弯",80,56,"x","G"))
    b.sine_v(39.5,9,56,4,"H"); b.sine_v(39.5,9,56,2,"W")
    b.lane_h(12,16,"D"); b.lane_h(39,43,"D")
    b.add_spawns((8,27)); b.add_pools([(12,14),(12,41),(24,27),(30,20)]); b.finish(trees=10)
    #8 canyon S path between mountain walls
    b=add(MapBuilder("ranked_1v1_canyon","峡谷S弯","S弯峡谷",80,56,"x","M",pad="D"))
    b.sine_h(27.5,13,80,6,"D"); b.ellipse(10,27.5,10,11,"D"); b.ellipse(39.5,27.5,8,7,"D")
    b.add_spawns((8,27)); b.add_pools([(14,18),(14,37),(28,20),(34,32)]); b.finish(deco=False)
    #9 forest maze hedge blocks
    b=add(MapBuilder("ranked_1v1_forest","森林迷宫","迷宫走廊",80,56,"x","G"))
    for x0,y0,x1,y1 in [(18,6,21,34),(30,22,33,50),(18,40,33,43),(30,6,43,9)]:
        b.rect(x0,y0,x1,y1,"M")
    b.lane_h(25,30,"D",0,17)
    b.add_spawns((8,27)); b.add_pools([(12,12),(12,43),(25,27),(34,16)]); b.finish(trees=110)
    #10 city grid streets
    b=add(MapBuilder("ranked_1v1_city","城市街区","街区网格",76,56,"x","T",pad="A"))
    for x in [14,26,37]:
        b.lane_v(x,x+3,"A",4,51)
    for y in [10,25,40]:
        b.lane_h(y,y+3,"A",4,71)
    b.add_spawns((8,27)); b.add_pools([(20,16),(20,37),(32,27),(32,8)]); b.finish(deco=False)
    #11 wetland channel net
    b=add(MapBuilder("ranked_1v1_wetland","沼泽水网","浅滩水网",80,56,"x","G"))
    for x in [20,32,39]:
        b.lane_v(x,x+3,"H",4,51)
    for y in [14,27,40]:
        b.lane_h(y,y+3,"H",6,73)
    b.lane_h(25,30,"D",0,19); b.lane_h(19,21,"D",6,73); b.lane_h(34,36,"D",6,73)
    b.add_spawns((8,27)); b.add_pools([(12,12),(12,43),(26,20),(26,34)]); b.finish(trees=16)
    #12 highland terraces concentric + 4 ramps
    b=add(MapBuilder("ranked_1v1_highland","高地台阶","同心台阶",80,56,"x","G"))
    b.ellipse(39.5,27.5,22,17,"M"); b.ellipse(39.5,27.5,16,12,"D"); b.ellipse(39.5,27.5,10,7,"T")
    b.lane_h(25,30,"D",0,29); b.lane_v(37,42,"D",0,16); b.lane_v(37,42,"D",39,55)
    b.add_spawns((8,27)); b.add_pools([(12,12),(12,43),(34,22),(32,8)]); b.finish(trees=8)
    #13 twin lanes central block, no centre
    b=add(MapBuilder("ranked_1v1_twin_lanes","双路攻防","双隘口",84,56,"x","G"))
    b.rect(30,17,53,38,"M"); b.lane_h(9,15,"D"); b.lane_h(40,46,"D"); b.rect(16,9,20,46,"D")
    b.add_spawns((9,27)); b.add_pools([(24,12),(24,43),(36,12),(36,43)]); b.finish(trees=10)
    #14 single lane
    b=add(MapBuilder("ranked_1v1_single_lane","单路决战","单隘口",72,48,"x","G"))
    b.rect(26,0,45,18,"M"); b.rect(26,29,45,47,"M"); b.lane_h(19,28,"D")
    b.ellipse(12,23.5,10,12,"D")
    b.add_spawns((8,23)); b.add_pools([(12,10),(12,37),(30,23)]); b.finish(trees=6)
    #15 rich centre cluster small
    b=add(MapBuilder("ranked_1v1_rich_rush","富矿中心","中心富矿小图",64,44,"x","G"))
    b.ellipse(31.5,21.5,16,13,"D"); b.thick_line(4,21,24,21,3,"D")
    b.add_spawns((7,21)); b.add_pools([(24,14),(24,29),(27,21),(36,14),(20,21),(27,10)]); b.finish(trees=4)
    #16 poor corners large open, no roads
    b=add(MapBuilder("ranked_1v1_poor_macro","贫矿边角","边角矿大图",96,64,"x","G"))
    b.ellipse(47.5,31.5,18,12,"D")
    b.add_spawns((10,31)); b.add_pools([(10,8),(10,55)]); b.finish(trees=30)
    #17 north-south river horizontal three bridges
    b=add(MapBuilder("ranked_1v1_north_south","南北三桥","上下三桥",56,80,"y","G"))
    b.lane_h(36,43,"H"); b.lane_h(38,41,"W")
    for x in [10,25,40]:
        b.lane_v(x,x+4,"D",28,51)
    b.lane_v(25,30,"D",0,35)
    b.add_spawns((27,8)); b.add_pools([(12,14),(43,14),(20,24),(20,34)]); b.finish(trees=12)
    for x in list(range(0,10))+list(range(15,25))+list(range(30,40))+list(range(46,56)):
        for y in range(36,44): b.mat[y][x]="H"
        for y in range(38,42): b.mat[y][x]="W"
    #18 diagonal mountain corners + offset diagonal band + side pockets
    b=add(MapBuilder("ranked_1v1_diagonal","斜向决战","斜向旋转",72,72,"rot","G"))
    b.diag_band(6,"D"); b.rect(0,54,24,71,"M"); b.rect(0,0,14,14,"D")
    b.ellipse(52,20,9,9,"D"); b.ellipse(20,52,9,9,"D")
    b.add_spawns((10,10)); b.add_pools([(20,10),(10,24),(30,30),(52,20)]); b.finish(trees=14)
    return out




def main():
    pool = []
    previews = []
    for b in specs():
        ground = ground_layer(b)
        items, units = items_units(b)
        tmx = OUT / f"{b.name}.tmx"
        build_tmx(b, ground, items, units).write(tmx, encoding="UTF-8", xml_declaration=True)
        img, used = preview(b, ground, items, units)
        img.save(OUT / f"{b.name}_preview.png")
        img.resize((160, round(160*img.height/img.width)), Image.LANCZOS).save(OUT / f"{b.name}_map.png")
        report = validate(b, tmx, img.size)
        report["preview_used_local_game_tiles"] = used
        report["preview_resource_pools_original_misc_tiles"] = used
        (OUT / f"{b.name}_validation.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        pool.append({"name": b.name, "title": b.title, "type": b.kind,
                     "size": [b.w, b.h], "resource_pools": len(b.pools),
                     "file": f"{b.name}.tmx", "preview": f"{b.name}_preview.png"})
        previews.append((f"{b.name.replace(chr(95),chr(32))} {b.w}x{b.h} pools{len(b.pools)}", OUT / f"{b.name}_preview.png"))
        print(b.name, b.w, b.h, "pools", len(b.pools), "OK")
    assert len(pool) == 18
    (OUT / "map_pool.json").write_text(json.dumps(
        {"mode": "1v1", "count": 18, "in_game_load_tested": False, "maps": pool},
        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # overview contact sheet 6x3
    cols, rows, tw, th, label = 6, 3, 480, 340, 28
    sheet = Image.new("RGB", (cols*tw, rows*(th+label)), (16, 20, 24))
    d = ImageDraw.Draw(sheet)
    for i, (title, path) in enumerate(previews[:18]):
        im = Image.open(path).convert("RGB")
        im.thumbnail((tw-8, th-8))
        x, y = (i % cols)*tw, (i // cols)*(th+label)
        sheet.paste(im, (x+4, y+4))
        d.text((x+8, y+th+6), f"{i+1}. {title}", fill=(237, 242, 245))
    sheet.save(OUT / "map_pack_overview.png")
    print("pool 18, overview", sheet.size)


if __name__ == "__main__":
    main()
