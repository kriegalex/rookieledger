#!/usr/bin/env python3
"""Builds the map page's picture of the world from the game's own maps.

  python3 tools/maps/build_world.py <cache folder> <output folder> [--install <World of Warcraft folder>] [--preview]

The game has no seamless map. It has a picture of the world, one of each continent and one per zone, each a
rectangle of the one above it. This puts them all on one canvas, the world's, where the game's tables say they are:

- far out, the world's own picture, with each continent's picture laid over its land;
- close in, every zone's picture, fully explored, over that. A zone's picture also draws what lies round the zone,
  as bare paper or with a neighbour's name on it. So each picture is drawn, as OpenMap draws it, through its
  territory (territory.py): its zone's own land (what its explored pieces cover) and, past it, what it paints round
  it inside its frame, shared with the other zones that paint the same place by how near their own land is, its
  sea only near a coast, not out to its frame with the sea's names and compass roses. A city's map, one with no
  explored pieces of its own, is not laid over the zone it lies inside: it is another kind of drawing. One that
  reaches out of its zone (Orgrimmar, Stormwind) is laid, as its zone's map leaves its place bare. Gilneas, no zone
  of this client, is drawn from its map of before the Cataclysm, which its files still hold. Under the zones'
  pictures and between them lies the ground (ground.py): land as the zones' blank parchment, cut along the coast,
  and sea as the parchment they paint their sea on, nothing out of focus;
- in between, a mix of the two, so that zooming in dissolves the world's map into the zones';
- closest of all, one zoom further than the zones' pictures hold, the game's minimap over the zones' own land: the
  ground as the game shows it from above, which is where the detail of a close view comes from.

The result is cut into the tiles a web map loads (tiles/<zoom>/<x>/<y>.webp). world.json says where things are: the
canvas's size and, per continent and zone, its name and its box on the canvas, which is what turns a place of the
API (a zone and a position in it) into a point of the world. The boxes of neighbours overlap, so world.json also
gives which zone each place of the canvas is, on a grid of OWNER_CELL pixels (`owners`): the city it is in or the
zone whose picture shows most there, which is what the page names under the pointer. The closest zoom has tiles only
where there is land: world.json lists them (`deep`). Its `version` changes whenever a tile does: the page asks for
the tiles under it, so that a page which loaded world.json after a build was published does not take that build's
tiles from its cache for an earlier one's. (The host ignores the query: a page left open across a publication still
asks for the new tiles under the old version, and a browser can keep them under it for the hour the host lets it.)

A map whose world lies on no continent, Zéphras, is drawn apart, as OpenMap draws it: its own picture, the map as
the game draws it, at the canvas's scale, cut into its own tiles (tiles/<map>/<zoom>/<x>/<y>.webp) with its minimap
closest in, and described in world.json under `apart`. Its airships' docks (`docks`) say where each one leaves the
canvas and where it lands on the map apart, so that the page can take one from the other.

Needs Python 3.14 or later, Pillow, numpy and scipy. The art is Blizzard's; this only arranges it.
"""
import argparse, hashlib, json, math, multiprocessing, os, struct, sys
from concurrent.futures import FIRST_EXCEPTION, ProcessPoolExecutor, wait
from functools import lru_cache
from pathlib import Path
import numpy as np
from PIL import Image, ImageChops, ImageFilter
from scipy import ndimage
sys.path.insert(0, str(Path(__file__).absolute().parent))
from gamedata import GameData
import ground
import territory

AZEROTH = 947                       # the world's map of the interface
CONTINENTS = {1414: 1, 1415: 0}     # a continent's map of the interface -> the game's id of its world
# Maps of the interface whose world is on no continent, drawn apart, each its own picture -> the game's id of its world.
APART = {2521: 2991}                # Zéphras, reached by the airships (as in OpenMap, which opens its map from them)
# The game's paths (TaxiPath) of the airships to Zéphras -> the zone of their dock: the Alterac Mountains (the Dalaran
# skydock) and Mulgore. Named here, as OpenMap names them: the boxes of the zones round a dock overlap.
AIRSHIPS = {11398: 1416, 11457: 1412}
ZONE = "3"                          # UiMap.Type
SCALE = 0.22                        # pixels per game yard at the closest zoom: about what a zone's picture holds
TILE = 256                          # of the tiles this writes
GRID = 256                          # of the tiles the game's pictures are made of
CITY_EDGE = 0.16                    # of a city's picture's shorter side: how deep inside it covers in full
CITY_POWER = 3                      # how fast it loses to a neighbour towards its edge
CONTINENT_EDGE = 0.12               # the same for a continent's picture over the world's
FRAME = 0.05                        # of a continent's picture, at each side: its parchment frame
CITY = 0.02                         # how much a city's map counts against the zone's own land it lies on
EXPLORED_PAST = 9                   # pixels of a zone's picture: how far past its explored pieces its own land goes
# Gilneas is no zone of this client's tables, but its files still hold Gilneas's map from before the Cataclysm (uiMap
# 179 of later clients: its parchment, coast and shallows, no towns). As OpenMap does, it is laid where Mists of
# Pandaria Classic's tables place it, between the zones, its land found from points on it.
GILNEAS = {
    "files": (308492, 308496, 308497, 308498, 308499, 308500, 308501, 308502, 308503, 308493, 308494, 308495),
    "box": (0.652549, 0.349999, 0.722944, 0.420411),       # left, top, right, bottom, as shares of the world's map
    "seeds": ((334, 400), (747, 267), (614, 333), (560, 160), (700, 520), (450, 520), (250, 300), (400, 250)),
}
UNZONED_FRAME = (30, 140)           # pixels of such a map in from its edge where it is gone and where whole: a long fade,
                                    # so that its edge does not read as a line on the blank parchment
UNZONED_KNOT = 110                  # pixels of such a map: its corners, the frame's knots, are left out
UNZONED_SHALLOWS = (22, 38)         # pixels of such a map off its coast where its sea is whole and where it is gone
ADT = 1600 / 3                      # yards: the side of a square of the game's terrain, which is one minimap tile
VOID = 10                           # of 255: a minimap's pixel no lighter than this shows the void, not ground
MINIMAP = 0.9                       # how much the minimap covers the zones' pictures at the closest zoom, on land
FAR, NEAR = 1300, 4000              # canvas widths in pixels: at FAR or less the world's map alone, from NEAR on
                                    # the zones in full
BAND = 512                          # rows composed at once
SQUARES = 256                       # minimap squares each process keeps decoded: a square is read for several tiles,
                                    # and a zoom's tiles near each other, column by column, need fewer than this
WORKERS = 8                         # processes the closest zoom's tiles are written by, at most, each a run of
                                    # columns side by side (more runs than processes would balance their work, but a
                                    # process's runs would then lie apart and need more squares, and more memory)
QUALITY = 82
COVERED = 0.5                       # how far a zone's picture covers a place at least for the place to be the zone's
OWNER_CELL = 16                     # canvas pixels: the side of a cell of world.json's grid of the zone each place is
QUARTER = 4                         # the ground's land and sea colour are worked out on a canvas this many times smaller


def region(row):
    """(min x, min y, max x, max y) in game yards. In the game x grows to the north and y to the west."""
    return tuple(float(row[f"Region_{i}"]) for i in (0, 1, 3, 4))


class World:
    def __init__(self, data):
        self.data = data
        self.maps = {int(r["ID"]): r for r in data.table("UiMap")}
        self.assignments = data.table("UiMapAssignment")
        self.art = {int(r["UiMapID"]): int(r["UiMapArtID"]) for r in data.table("UiMapXMapArt") if r["PhaseID"] == "0"}
        styles = {r["UiMapArtStyleID"]: r for r in data.table("UiMapArtStyleLayer") if r["LayerIndex"] == "0"}
        self.layers = {int(r["ID"]): styles.get(r["UiMapArtStyleID"]) for r in data.table("UiMapArt")}
        self.tiles, self.overlays, self.overlay_tiles = {}, {}, {}
        for r in data.table("UiMapArtTile"):
            if r["LayerIndex"] == "0":
                self.tiles.setdefault(int(r["UiMapArtID"]), []).append(r)
        for r in data.table("WorldMapOverlay"):
            self.overlays.setdefault(int(r["UiMapArtID"]), []).append(r)
        for r in data.table("WorldMapOverlayTile"):
            self.overlay_tiles.setdefault(r["WorldMapOverlayID"], []).append(r)
        # Where each continent lies on the world's map: the part of that map it takes (left, top, right, bottom, as
        # shares of it) and the yards of the continent that part shows.
        self.on_world = {}
        for row in self.assignments:
            if int(row["UiMapID"]) == AZEROTH:
                self.on_world[int(row["MapID"])] = (tuple(float(row[k]) for k in ("UiMin_0", "UiMin_1", "UiMax_0", "UiMax_1")),
                                                    region(row))
        yards = [(r[3] - r[1]) / (ui[2] - ui[0]) for ui, r in self.on_world.values()]
        self.width = round(sum(yards) / len(yards) * SCALE)      # the continents agree on the world's width in yards
        layer = self.layers[self.art[AZEROTH]]
        self.height = round(self.width * int(layer["LayerHeight"]) / int(layer["LayerWidth"]))

    def rect(self, ui_map, game_world):
        """Where the whole of a map of the interface lies in a world of the game, in yards, or None."""
        for row in self.assignments:
            if int(row["UiMapID"]) == ui_map and int(row["MapID"]) == game_world and \
                    (float(row["UiMin_0"]), float(row["UiMin_1"]), float(row["UiMax_0"]), float(row["UiMax_1"])) == (0, 0, 1, 1):
                return region(row)

    def box(self, game_world, rect):
        """(left, top, right, bottom) on the canvas, in pixels, of a rectangle of a world of the game in yards."""
        (u0, v0, u1, v1), (min_x, min_y, max_x, max_y) = self.on_world[game_world]
        x0, y0, x1, y1 = rect
        across = lambda y: (u0 + (max_y - y) / (max_y - min_y) * (u1 - u0)) * self.width
        down = lambda x: (v0 + (max_x - x) / (max_x - min_x) * (v1 - v0)) * self.height
        return across(y1), down(x1), across(y0), down(x0)

    def yards(self, game_world, px, py):
        """The place of a world of the game, (x, y) in yards, that a pixel of the canvas shows: `box` backwards."""
        (u0, v0, u1, v1), (min_x, min_y, max_x, max_y) = self.on_world[game_world]
        return (max_x - (py / self.height - v0) / (v1 - v0) * (max_x - min_x),
                max_y - (px / self.width - u0) / (u1 - u0) * (max_y - min_y))

    def minimap(self, game_world):
        """{(column, row): file id} of the minimap tiles of a world of the game, as its own description (WDT) lists
        them: column c covers y from (32 - c) * ADT yards down, row r covers x from (32 - r) * ADT down."""
        row = next(r for r in self.data.table("Map") if int(r["ID"]) == game_world)
        data, at, chunks = self.data.texture(row["WdtFileDataID"]).read_bytes(), 0, {}
        while at + 8 <= len(data):
            size = struct.unpack_from("<I", data, at + 4)[0]
            chunks[data[at:at + 4][::-1]] = data[at + 8:at + 8 + size]
            at += 8 + size
        tiles = {}
        for n in range(64 * 64):
            # MAIN says which squares have terrain; MAID names each one's files, the minimap's last of eight.
            if struct.unpack_from("<I", chunks[b"MAIN"], n * 8)[0] & 1:
                file_id = struct.unpack_from("<8I", chunks[b"MAID"], n * 32)[7]
                if file_id:
                    tiles[(n % 64, n // 64)] = file_id
        return tiles

    @lru_cache(maxsize=SQUARES)
    def square(self, file_id):
        """A minimap square (PIL RGB), or None when the game's files lack it: decoded once in a process, as long as
        it needs no more than SQUARES at a time. (Processes forked from the build start with what it holds.)"""
        try:
            return Image.open(self.data.texture(file_id)).convert("RGB")
        except LookupError:
            return None

    def zones(self, continent):
        return sorted(ui_map for ui_map, r in self.maps.items()
                      if r["Type"] == ZONE and int(r["ParentUiMapID"]) == continent
                      and self.rect(ui_map, CONTINENTS[continent]) and ui_map in self.art)

    def _paste(self, into, rows, width, height, at=(0, 0)):
        # Tiles lie on a grid of GRID pixels; the last of a row or column is only as large as what is left of the
        # picture, rounded up to a power of two, so its own size says nothing of where it goes.
        piece = Image.new("RGBA", (width, height))
        for r in rows:
            tile = Image.open(self.data.texture(r["FileDataID"])).convert("RGBA")
            piece.paste(tile, (int(r["ColIndex"]) * GRID, int(r["RowIndex"]) * GRID))
        into.alpha_composite(piece, at)
        return piece

    def picture(self, ui_map, with_land=False, explored=True, with_base=False):
        """The map of the interface as the game draws it once every part of it is explored, or, not `explored`, before
        any is. with_land: also, as a second value, the zone's own land in it (0 to 255 per pixel): what its explored
        pieces cover. with_base: also, last, the map before any of it is explored."""
        art = self.art[ui_map]
        layer = self.layers[art]
        width, height = int(layer["LayerWidth"]), int(layer["LayerHeight"])
        image, land = Image.new("RGBA", (width, height)), Image.new("L", (width, height))
        self._paste(image, self.tiles[art], width, height)
        base = image.convert("RGB") if with_base else None
        for overlay in self.overlays.get(art, ()) if explored else ():
            rows = self.overlay_tiles.get(overlay["ID"])
            w, h = int(overlay["TextureWidth"]), int(overlay["TextureHeight"])
            if rows and w and h:
                at = (int(overlay["OffsetX"]), int(overlay["OffsetY"]))
                piece = self._paste(image, rows, w, h, at)
                land.paste(ImageChops.lighter(land.crop((at[0], at[1], at[0] + w, at[1] + h)), piece.getchannel("A")), at)
        out = (image.convert("RGB"),) + ((land,) if with_land else ()) + ((base,) if with_base else ())
        return out if len(out) > 1 else out[0]

    def city(self, zone):
        """Whether a zone's map is a city's: one with no explored pieces of its own."""
        return not any(self.overlay_tiles.get(o["ID"]) for o in self.overlays.get(self.art[zone], ()))

    def inside(self, zone, others):
        """Whether a zone's map lies wholly inside another's. others: {zone: rectangle}."""
        x0, y0, x1, y1 = others[zone]
        return any(other != zone and a0 <= x0 and b0 <= y0 and a1 >= x1 and b1 >= y1
                   for other, (a0, b0, a1, b1) in others.items())


def depth(width, height, edge, power, inside=None):
    """How much each pixel of a picture counts, 0 to 1: nothing at its edge, in full from `edge` of its shorter side
    inwards. `inside`: (left, top, right, bottom) as shares of the picture, when only that part of it is wanted."""
    left, top, right, bottom = inside or (0, 0, 1, 1)
    xs, ys = (np.arange(width) + 0.5) / width, (np.arange(height) + 0.5) / height
    reach = edge * min((right - left) * width, (bottom - top) * height)
    across = np.clip(np.minimum(xs - left, right - xs) * width / reach, 0, 1)
    down = np.clip(np.minimum(ys - top, bottom - ys) * height / reach, 0, 1)
    d = np.minimum.outer(down, across)
    d = d * d * (3 - 2 * d)                 # eased at both ends
    return (d ** power).astype(np.float32)


class Layer:
    """A picture laid on the canvas at a box, with how far each of its pixels covers what is under it (`cover`) and
    how much it counts against other layers at the same place (`weight`)."""

    def __init__(self, picture, box, edge, power, inside=None, land=None, reach=None, through=None, weight=None):
        """Drawn with its edges faded, `edge` and `power` saying how (depth), or else `through` how far it covers, 0 to
        1 over the picture (a float array: a zone's territory), and counting `weight` (the same, or as far as it
        covers). land: a zone's own land (PIL "L", the picture's size), where the minimap shows. reach: how far a
        zone's painted sea may show (PIL "L", the canvas's size), which a city's map keeps to."""
        self.left, self.top = round(box[0]), round(box[1])
        size = (max(1, round(box[2]) - self.left), max(1, round(box[3]) - self.top))
        self.pixels = np.asarray(picture.resize(size, Image.Resampling.LANCZOS), np.float32)
        if land is not None:
            # Its own land a little past its shore, soft at the edge: where the minimap shows at the closest zoom.
            own = land.filter(ImageFilter.MaxFilter(EXPLORED_PAST)).filter(ImageFilter.GaussianBlur(EXPLORED_PAST)).resize(
                size, Image.Resampling.BILINEAR)
            self.own = np.asarray(own, np.float32) / 255
        if through is not None:
            self.cover = np.clip(resized(through, size), 0, 1)
            self.weight = self.cover if weight is None else resized(weight, size)
        else:
            self.cover = depth(size[0], size[1], edge, 1, inside)
            self.weight = self.cover ** power
            if reach is not None:
                # A city: not out to sea either, and it gives way to the zone it lies in where that zone's own land is.
                self.cover = self.cover * np.asarray(
                    reach.crop((self.left, self.top, self.left + size[0], self.top + size[1])), np.float32) / 255
                self.weight = self.weight * CITY

    def small(self, colour, cover, factor):
        """Adds this layer, `factor` times smaller, to a canvas as small: its colour weighted by its cover."""
        height, width = self.pixels.shape[:2]
        at = territory.grid_box((self.left, self.top, self.left + width, self.top + height), factor)
        pixels = np.dstack([resized(self.pixels[..., c], at[2:]) for c in range(3)])
        mine = np.clip(resized(self.cover, at[2:]), 0, 1)
        window = territory.on_grid(cover.shape, at)
        if window:
            part, piece = window
            colour[part] += pixels[piece] * mine[piece][..., None]
            cover[part] += mine[piece]

    own = None

    def onto(self, colour, weight, cover, land, top):
        """Adds the rows of this layer that fall in a band of the canvas starting at row `top`."""
        rows, width = colour.shape[0], colour.shape[1]
        y0, y1 = max(self.top, top), min(self.top + self.pixels.shape[0], top + rows)
        x0, x1 = max(self.left, 0), min(self.left + self.pixels.shape[1], width)
        if y0 >= y1 or x0 >= x1:
            return
        mine = (slice(y0 - self.top, y1 - self.top), slice(x0 - self.left, x1 - self.left))
        theirs = (slice(y0 - top, y1 - top), slice(x0, x1))
        colour[theirs] += self.pixels[mine] * self.weight[mine][..., None]
        weight[theirs] += self.weight[mine]
        cover[theirs] += self.cover[mine]
        if self.own is not None:
            land[theirs] = np.maximum(land[theirs], self.own[mine] * np.minimum(1, self.cover[mine] * 4))


resized = territory.resized


def shared(base, layers):
    """(`base` with the layers over it, the layers' own land on the canvas). Where several layers cover a pixel, each
    is there for its share of their weights together; the base shows through as far as their covers do not add up
    to one."""
    below = np.asarray(base)
    out = np.empty(below.shape, np.uint8)               # (a band at a time in floats: the canvas whole would be 0.8 GB)
    lands = np.zeros(out.shape[:2], np.float32)
    for top in range(0, out.shape[0], BAND):
        band = below[top:top + BAND].astype(np.float32)
        colour, weight, cover = np.zeros_like(band), np.zeros(band.shape[:2], np.float32), np.zeros(band.shape[:2], np.float32)
        for layer in layers:
            layer.onto(colour, weight, cover, lands[top:top + BAND], top)
        cover = np.clip(cover, 0, 1)[..., None]
        band = band * (1 - cover) + colour / np.maximum(weight, 1e-9)[..., None] * cover
        out[top:top + BAND] = np.clip(band + 0.5, 0, 255).astype(np.uint8)
    return Image.fromarray(out, "RGB"), Image.fromarray(np.clip(lands * 255 + 0.5, 0, 255).astype(np.uint8), "L")


def land_of(world, continent_places, owned):
    """Where land is, 0 to 1, on a canvas QUARTER times smaller: what a continent's own map draws as land, the zones'
    own land and the islands only the world's map draws, less what the zones' own maps show as open sea.
    continent_places: {continent: (left, top, width, height) of its picture on the canvas}. owned: [(box, own land, map unexplored, map
    explored, inside its frame)] of the zones."""
    small = (-(-world.width // QUARTER), -(-world.height // QUARTER))
    land = np.asarray(Image.fromarray(ground.islands(world.picture(AZEROTH), ground.WORLD_ISLANDS), "F").resize(
        small, Image.Resampling.BILINEAR))
    land = np.clip(land, 0, 1)
    for continent, (at_left, at_top, width, height) in continent_places.items():
        art = world.picture(continent)
        to_art = lambda x, y: ((x - at_left) / width * art.width, (y - at_top) / height * art.height)
        mine = np.zeros((art.height, art.width), bool)
        for box, own, *_ in owned:
            (x0, y0), (x1, y1) = to_art(box[0], box[1]), to_art(box[2], box[3])
            x0, y0, x1, y1 = round(x0), round(y0), round(x1), round(y1)
            if x1 - x0 < 2 or y1 - y0 < 2 or x1 <= 0 or y1 <= 0 or x0 >= art.width or y0 >= art.height:
                continue
            piece = np.asarray(own.resize((x1 - x0, y1 - y0), Image.Resampling.NEAREST)) > 127
            X0, Y0, X1, Y1 = max(0, x0), max(0, y0), min(art.width, x1), min(art.height, y1)
            mine[Y0:Y1, X0:X1] |= piece[Y0 - y0:Y1 - y0, X0 - x0:X1 - x0]
        # The zones' own land counts too: an island of a zone (Teldrassil) can be too pale for land_of.
        theirs = np.maximum(ground.land_of(art, mine), ndimage.gaussian_filter(mine.astype(np.float32), 1.5))
        at = territory.grid_box((at_left, at_top, at_left + width, at_top + height), QUARTER)
        window = territory.on_grid(land.shape, at)
        if window:
            part, piece = window
            land[part] = np.maximum(land[part], resized(theirs, at[2:])[piece])
    # Where a zone's own map shows open sea it is sea, whatever the continent's coarser map says; its own land is land.
    sea, own_land = np.zeros_like(land), np.zeros_like(land)
    for box, own, base, drawn, frame in owned:
        mine = np.asarray(own) > 127
        place(sea, ground.zone_sea(base, drawn, mine, frame).astype(np.float32), box)
        place(own_land, mine.astype(np.float32), box)
    return land * (1 - np.clip(sea * 1.5, 0, 1)), own_land


def place(into, piece, box, alpha=None, factor=QUARTER):
    """Lays a mask `piece` onto `into`, a canvas `factor` times smaller, at `box` of the canvas: keeping the larger, or,
    given `alpha` (of the piece's size too), over it as far as that goes."""
    at = territory.grid_box(box, factor)
    window = territory.on_grid(into.shape, at)
    if window:
        part, mine = window
        piece = np.clip(resized(piece, at[2:]), 0, 1)
        if alpha is None:
            into[part] = np.maximum(into[part], piece[mine])
        else:
            a = np.clip(resized(alpha, at[2:]), 0, 1)[mine]
            into[part] = into[part] * (1 - a) + piece[mine] * a


def gilneas(world):
    """Gilneas's map, 1002 by 668, from its tiles."""
    art = Image.new("RGB", (4 * GRID, 3 * GRID))
    for i, file_id in enumerate(GILNEAS["files"]):
        art.paste(Image.open(world.data.texture(file_id)).convert("RGB"), ((i % 4) * GRID, (i // 4) * GRID))
    return art.crop((0, 0, 1002, 668))


def unzoned(world):
    """(Gilneas's map, its box on the canvas, its land, how far in from its frame it shows): the last two 0 to 1 over
    its map."""
    art = gilneas(world)
    left, top, right, bottom = GILNEAS["box"]
    box = (left * world.width, top * world.height, right * world.width, bottom * world.height)
    land = ground.seeded_land(art, GILNEAS["seeds"]).astype(np.float32)
    return art, box, land, framed(*art.size)


def framed(width, height):
    """How far a map no zone draws shows, 0 to 1 over it, for its frame: gone at its edge and its corners."""
    across = np.minimum(np.arange(width) + 0.5, width - 0.5 - np.arange(width))
    down = np.minimum(np.arange(height) + 0.5, height - 0.5 - np.arange(height))
    start, full = UNZONED_FRAME
    fade = np.clip((np.minimum.outer(down, across) - start) / (full - start), 0, 1)
    return (fade * ~np.logical_and.outer(down < UNZONED_KNOT, across < UNZONED_KNOT)).astype(np.float32)


def unzoned_layer(art, box, land, frame, own):
    """(the Layer of a map no zone draws, how far it covers the canvas QUARTER times smaller, as `own`). It shows its
    land and its shallows inside its frame, never the zones' own land (`own`: theirs, 0 to 1 on that canvas)."""
    off = ndimage.distance_transform_edt(land < 0.5)
    shallows = np.clip(1 - (off - UNZONED_SHALLOWS[0]) / (UNZONED_SHALLOWS[1] - UNZONED_SHALLOWS[0]), 0, 1)
    small = (round(box[0] / QUARTER), round(box[1] / QUARTER), round(box[2] / QUARTER), round(box[3] / QUARTER))
    crop = Image.fromarray(own.astype(np.float32), "F").crop(small).resize(art.size, Image.Resampling.BILINEAR)
    theirs = ndimage.gaussian_filter(ndimage.grey_dilation(np.asarray(crop), size=2 * territory.TERR_MARGIN + 1), 2)
    through = shallows * frame * np.clip(1 - theirs * 1.4, 0, 1)
    covered = np.zeros_like(own, dtype=np.float32)
    place(covered, through, box)
    # (counting as the zones' painting of the land round them does, which it meets)
    return Layer(art, box, 0, 1, through=through, weight=through * territory.ROUND), covered


def underground(world, far, land, layers, zones):
    """The ground under the zones' pictures (ground.py): land as the zones' blank parchment, the rest sea, in the
    colour the zones paint it near them and the world's further out. land: from land_of. layers: the zones'."""
    size = (world.width, world.height)
    small = land.shape[::-1]
    colour, cover = np.zeros(land.shape + (3,), np.float32), np.zeros(land.shape, np.float32)
    for layer in layers:
        layer.small(colour, cover, QUARTER)
    painted = (colour / np.maximum(cover, 1e-6)[..., None], np.clip(cover, 0, 1))
    field = ground.sea_field(far.resize(small, Image.Resampling.LANCZOS), land, painted)
    field = Image.fromarray(np.clip(field + 0.5, 0, 255).astype(np.uint8), "RGB").resize(size, Image.Resampling.BICUBIC)
    coast = ground.crisp(Image.fromarray(np.clip(land * 255 + 0.5, 0, 255).astype(np.uint8), "L").resize(
        size, Image.Resampling.BICUBIC))
    westfall = world.picture(ground.WESTFALL, explored=False)
    box = zones[ground.WESTFALL][1]
    paper = ground.parchment(westfall, ground.PAPER_PATCH, ground.PAPER_GRAIN)
    sea = ground.parchment(westfall, ground.SEA_PATCH, ground.SEA_GRAIN)
    return ground.compose(field, coast, paper, sea, (box[2] - box[0]) / westfall.width)


def pictures(world):
    """(the world from far, the world from near, the zones' own land on it, {continent: box}, {zone: (continent, box)},
    whose each place is: owners)."""
    size = (world.width, world.height)
    far_layers, laid, owned, continents, zones, cities_at = {}, [], [], {}, {}, {}
    for continent, game_world in CONTINENTS.items():
        extent = world.rect(continent, game_world)
        box = world.box(game_world, extent)
        continents[continent] = land = world.box(game_world, world.on_world[game_world][1])
        # Of the continent's picture, only the part the world's map gives it (the rest is sea drawn twice), and
        # never its frame, which the world's map has around itself already.
        inside = (max(FRAME, (land[0] - box[0]) / (box[2] - box[0])), max(FRAME, (land[1] - box[1]) / (box[3] - box[1])),
                  min(1 - FRAME, (land[2] - box[0]) / (box[2] - box[0])), min(1 - FRAME, (land[3] - box[1]) / (box[3] - box[1])))
        picture = world.picture(continent)
        far_layers[continent] = Layer(picture, box, CONTINENT_EDGE, 1, inside)
        rects = {zone: world.rect(zone, game_world) for zone in world.zones(continent)}
        for zone, rect in rects.items():
            zone_box = world.box(game_world, rect)
            zones[zone] = (continent, zone_box)
            city = world.city(zone)
            if city:
                cities_at[zone] = zone_box
            if city and world.inside(zone, rects):
                continue
            picture, own, base = world.picture(zone, with_land=True, with_base=True)
            frame = None if city else territory.edge(base)
            if not city:
                owned.append((zone_box, own, base, picture, frame))
            laid.append((zone, picture, own, zone_box, frame))
    whole = world.picture(AZEROTH)
    far = shared(whole.resize(size, Image.Resampling.LANCZOS), list(far_layers.values()))[0]
    placed = {c: (layer.left, layer.top, layer.pixels.shape[1], layer.pixels.shape[0]) for c, layer in far_layers.items()}
    del far_layers                                          # (1.6 GB, and nothing after this reads them)
    unit = world.width / whole.width                       # canvas pixels per world unit: a pixel of the world's map
    land, own_land = land_of(world, placed, owned)
    art, box, outline, frame = unzoned(world)
    place(land, outline, box, alpha=frame)                 # Gilneas's own outline, where its map is drawn
    land = np.maximum(land, own_land)
    reach = territory.coastal(land, unit / QUARTER)
    sea_reach = Image.fromarray((reach * 255 + 0.5).astype(np.uint8), "L").resize(size, Image.Resampling.BILINEAR)
    unzoned_map, others = unzoned_layer(art, box, outline, frame, own_land)
    cities, zone_maps = [], []
    for zone, picture, own, box, frame in laid:
        if frame is None:
            city = Layer(picture, box, CITY_EDGE, CITY_POWER, land=own, reach=sea_reach)
            cities.append((zone, city))
            place(others, city.cover, box)               # the land round a zone gives way to a city's map there
        else:
            zone_maps.append((zone, picture, own, box, territory.Zone(picture.size, box, territory.own(own, frame),
                                                                      frame, unit)))
    shares = territory.territories([z for *_, z in zone_maps], others, land, unit / QUARTER, QUARTER, reach)
    drawn = [(zone, Layer(picture, box, 0, 1, land=own, through=cover, weight=weight))
             for (zone, picture, own, box, _), (cover, weight) in zip(zone_maps, shares)] + cities
    near_layers = [layer for _, layer in drawn] + [unzoned_map]
    owner = owners(drawn, land.shape, cities_at)
    near, land = shared(underground(world, far, land, near_layers, zones), near_layers)
    return far, near, land, continents, zones, owner


def owners(drawn, shape, cities, factor=QUARTER):
    """Whose each place of the canvas is, on a grid `factor` times coarser (`shape`): a city's inside its box, less
    CITY_EDGE of its shorter side at each side, since the game puts a city's places in the city, drawn or not, where
    the map of the zone round it, which draws the city too, counts more; elsewhere the zone whose picture counts most
    there of those that cover it at least COVERED; 0 where none does. drawn: [(zone, Layer)]; cities: {zone: box}."""
    best, who = np.zeros(shape, np.float32), np.zeros(shape, np.int32)
    for zone, layer in drawn:
        height, width = layer.weight.shape
        at = territory.grid_box((layer.left, layer.top, layer.left + width, layer.top + height), factor)
        window = territory.on_grid(shape, at)
        if window is None:
            continue
        part, piece = window
        counts = resized(np.where(layer.cover >= COVERED, layer.weight, 0).astype(np.float32), at[2:])[piece]
        more = counts > best[part]
        best[part] = np.where(more, counts, best[part])
        who[part] = np.where(more, zone, who[part])
    for zone, (left, top, right, bottom) in cities.items():
        margin = CITY_EDGE * min(right - left, bottom - top)
        x0, y0 = max(0, math.ceil((left + margin) / factor)), max(0, math.ceil((top + margin) / factor))
        x1, y1 = max(0, math.floor((right - margin) / factor)), max(0, math.floor((bottom - margin) / factor))
        who[y0:y1, x0:x1] = zone                     # (an end left of or above the canvas: nothing, not from its end)
    return who


def owner_rows(who, cell, factor=QUARTER):
    """owners' grid as world.json gives it, `cell` canvas pixels a cell (a multiple of `factor`), each taken near its
    middle, or as near as the canvas reaches for a cell it ends inside: per row, the zones along it and how many
    cells each holds, [zone, cells, zone, cells, ...]."""
    if cell % factor:
        raise ValueError(f"a cell of {cell} pixels is not a multiple of the grid's cell of {factor} pixels")
    step = cell // factor
    taken = lambda n: np.minimum(np.arange(-(-n // step)) * step + step // 2, n - 1)
    rows = []
    for row in who[np.ix_(taken(who.shape[0]), taken(who.shape[1]))]:
        starts = np.r_[0, np.flatnonzero(np.diff(row)) + 1]
        ends = np.r_[starts[1:], len(row)]
        rows.append([int(v) for start, end in zip(starts, ends) for v in (row[start], end - start)])
    return rows


def cut_deep(world, near, land, folder, zoom, places=None, workers=None):
    """Writes the tiles of one zoom past the canvas, where there is land: the zones' pictures enlarged, with the
    game's minimap over the zones' own land. places: {game's world: the place of it, (x, y) in yards, that a pixel of
    `near` shows}, by default the continents on the canvas. workers: processes writing them, by columns of tiles (by
    default as many as there are cores, up to WORKERS; one where processes cannot be forked). Returns the tiles
    written, as "x/y"."""
    places = places or {game_world: lambda px, py, w=game_world: world.yards(w, px, py) for game_world in CONTINENTS.values()}
    minimaps = {game_world: world.minimap(game_world) for game_world in places}
    columns = list(range(0, near.width, TILE // 2))
    forks = "fork" in multiprocessing.get_all_start_methods()
    workers = max(1, min(workers or WORKERS, os.cpu_count() or 1, len(columns))) if forks else 1
    job = (world, near, land, folder, zoom, places, minimaps)
    if workers == 1:
        return _deep_columns(job, columns)
    # Each process a run of columns side by side, which need the same squares; forked, they share the canvas unread.
    # (A process the system kills fails the build: a pool of multiprocessing's would wait for it.)
    runs = [columns[i * len(columns) // workers:(i + 1) * len(columns) // workers] for i in range(workers)]
    global _DEEP
    _DEEP = job
    try:
        with ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("fork")) as pool:
            # The first run to fail, whichever it is, stops the others: they would otherwise go on to the end.
            try:
                written = [pool.submit(_deep_run, run) for run in runs]
                wait(written, return_when=FIRST_EXCEPTION)
                failed = next((run for run in written if run.done() and run.exception()), None)
                if failed:
                    raise failed.exception()
            except BaseException:
                pool.terminate_workers()
                raise
            return [tile for run in written for tile in run.result()]
    finally:
        _DEEP = None


_DEEP = None                                # cut_deep's work, for the processes it forks


def _deep_run(columns):
    return _deep_columns(_DEEP, columns)


def _deep_columns(job, columns):
    """cut_deep's tiles of the columns starting at the canvas's pixels `columns`, in that order and top to bottom."""
    world, near, land, folder, zoom, places, minimaps = job
    half = TILE // 2                          # pixels of the canvas one of these tiles shows
    written = []
    for left in columns:
        for top in range(0, near.height, half):
            box = (left, top, min(left + half, near.width), min(top + half, near.height))
            own = land.crop(box)
            if own.getextrema()[1] < 8:
                continue
            width, height = (box[2] - left) * 2, (box[3] - top) * 2
            mini, there = Image.new("RGB", (width, height)), Image.new("L", (width, height))
            for game_world, squares in minimaps.items():
                north, west = places[game_world](left, top)
                south, east = places[game_world](box[2], box[3])
                across, down = width / (west - east), height / (north - south)       # pixels per yard
                for column in range(int(32 - west / ADT), int(32 - east / ADT) + 1):
                    for row in range(int(32 - north / ADT), int(32 - south / ADT) + 1):
                        picture = world.square(squares[(column, row)]) if (column, row) in squares else None
                        if picture is None:
                            continue
                        # Edges rounded one by one, so that two squares side by side share theirs.
                        x0, x1 = round((west - (32 - column) * ADT) * across), round((west - (31 - column) * ADT) * across)
                        y0, y1 = round((north - (32 - row) * ADT) * down), round((north - (31 - row) * ADT) * down)
                        if x1 > x0 and y1 > y0:
                            mini.paste(picture.resize((x1 - x0, y1 - y0), Image.Resampling.LANCZOS), (x0, y0))
                            there.paste(255, (x0, y0, x1, y1))
            base = near.crop(box).resize((width, height), Image.Resampling.BICUBIC)
            mask = ImageChops.multiply(own.resize((width, height), Image.Resampling.BICUBIC), there).point(lambda v: v * MINIMAP)
            tile = Image.new("RGB", (TILE, TILE), (29, 24, 18))
            tile.paste(Image.composite(mini, base, mask))
            path = folder / str(zoom) / str(left // half) / f"{top // half}.webp"
            path.parent.mkdir(parents=True, exist_ok=True)
            tile.save(path, "WEBP", quality=QUALITY, method=4)
            written.append(f"{left // half}/{top // half}")
    return written


def apart(world, ui_map, game_world, with_ground=True):
    """A map drawn apart from the canvas: (its picture as big as SCALE makes it, its land on it, the place of its
    world, (x, y) in yards, that a pixel of it shows, and backwards, the pixel of a place). Its land is where its
    minimap shows ground (Zéphras's explored pieces are round patches of fog, which reach far past its coast), or
    None, not `with_ground`: its minimap is then not read."""
    min_x, min_y, max_x, max_y = world.rect(ui_map, game_world)
    size = (round((max_y - min_y) * SCALE), round((max_x - min_x) * SCALE))
    picture = world.picture(ui_map).resize(size, Image.Resampling.LANCZOS)
    yards = lambda px, py: (max_x - py / size[1] * (max_x - min_x), max_y - px / size[0] * (max_y - min_y))
    pixel = lambda x, y: ((max_y - y) / (max_y - min_y) * size[0], (max_x - x) / (max_x - min_x) * size[1])
    return picture, ground_of(world, game_world, size, pixel) if with_ground else None, yards, pixel


def ground_of(world, game_world, size, pixel):
    """Where a world's minimap shows ground (PIL "L" of `size`, 0 to 255), its squares laid by `pixel`, the pixel of
    a place in yards. Past its edge the minimap is black: the void, with nothing under it."""
    shown = np.zeros((size[1], size[0]), bool)
    for (column, row), file_id in world.minimap(game_world).items():
        x0, y0 = (round(v) for v in pixel((32 - row) * ADT, (32 - column) * ADT))
        x1, y1 = (round(v) for v in pixel((31 - row) * ADT, (31 - column) * ADT))
        if x1 <= max(x0, 0) or y1 <= max(y0, 0) or x0 >= size[0] or y0 >= size[1]:
            continue
        square = world.square(file_id)
        if square is None:                    # (a square the game's files do not have, as cut_deep skips it)
            continue
        square = square.convert("L").resize((x1 - x0, y1 - y0), Image.Resampling.BOX)
        a, b = max(x0, 0), max(y0, 0)
        piece = np.asarray(square)[b - y0:min(y1, size[1]) - y0, a - x0:min(x1, size[0]) - x0] > VOID
        shown[b:b + piece.shape[0], a:a + piece.shape[1]] |= piece
    shown = ndimage.binary_fill_holes(ndimage.binary_opening(shown, iterations=1))
    return Image.fromarray((ndimage.gaussian_filter(shown.astype(np.float32), 1.5) * 255).round().astype(np.uint8))


def stops(world, path):
    """(the game's world of an airship path's end on a continent, its end there in yards, the map apart of its other
    end, its other end in yards). A path's ends are its nodes where the airship waits (a Delay). LookupError when the
    game's tables no longer have them."""
    ends = {int(r["ContinentID"]): (float(r["Loc_0"]), float(r["Loc_1"]))
            for r in world.data.table("TaxiPathNode") if int(r["PathID"]) == path and int(r["Delay"])}
    here = [w for w in ends if w in CONTINENTS.values()]
    there = [m for m, w in APART.items() if w in ends]
    if not here or not there:
        raise LookupError(f"airship path {path}: no stop on a continent and on a map apart")
    return here[0], ends[here[0]], there[0], ends[APART[there[0]]]


def docks(world, pixels):
    """The airships' two ends: [{"world": (x, y) on the canvas, "zone": the zone of that dock, "apart": the map of the
    interface it goes to, "at": (x, y) on that map's picture}]. pixels: {game's world: the pixel of a place of it, on
    its picture}."""
    ends = []
    for path, zone in AIRSHIPS.items():
        here, (x, y), ui_map, there = stops(world, path)
        ends.append({"world": world.box(here, (x, y, x, y))[:2], "zone": zone, "apart": ui_map,
                     "at": pixels[APART[ui_map]](*there)})
    return ends


def unmatched(world):
    """What the game's files no longer agree with of what the build places by hand, as lines to tell: the islands'
    and Gilneas's points off their land, Westfall's stretches off its map or its paper off its land, an airship's
    path or the zone of its dock gone. Quick, and run before the minutes of the build. A sanity check: a point moved
    onto other land, or a short way, goes unseen."""
    wrong = [f"ground.WORLD_ISLANDS: {point} finds no island"
             for point in ground.lost_islands(world.picture(AZEROTH), ground.WORLD_ISLANDS)]
    wrong += [f"GILNEAS seeds: {point} is not on land" for point in ground.off_land(gilneas(world), GILNEAS["seeds"])]
    westfall = world.picture(ground.WESTFALL, explored=False)
    if ground.off_parchment(westfall, ground.PAPER_PATCH):
        wrong.append(f"ground.PAPER_PATCH: {ground.PAPER_PATCH} is not on Westfall's land")
    top, left, bottom, right = ground.SEA_PATCH
    if not (0 <= left < right <= westfall.width and 0 <= top < bottom <= westfall.height):
        wrong.append(f"ground.SEA_PATCH: {ground.SEA_PATCH} is not on Westfall's map")
    zones = {zone for continent in CONTINENTS for zone in world.zones(continent)}
    for path, zone in AIRSHIPS.items():
        try:
            stops(world, path)
        except KeyError:                       # (a column of the table renamed: not a path gone)
            raise
        except LookupError as error:
            wrong.append(f"AIRSHIPS: {error}")
        if zone not in zones:
            wrong.append(f"AIRSHIPS: the dock of path {path}, zone {zone}, is no zone of a continent")
    return wrong


def cut(far, near, folder):
    """Writes the pyramid of TILE-pixel tiles: the highest zoom is the canvas itself, each one below halves it, down
    to one tile. A zoom shows `far`, `near` or a mix of them by how wide the canvas is at it. Returns the highest."""
    top = 0
    while TILE * 2 ** top < max(near.size):
        top += 1
    for zoom in range(top, -1, -1):
        factor = 2 ** (top - zoom)
        size = (max(1, -(-near.width // factor)), max(1, -(-near.height // factor)))
        mix = min(1.0, max(0.0, (np.log2(size[0]) - np.log2(FAR)) / (np.log2(NEAR) - np.log2(FAR))))
        level = near if mix == 1 else far if mix == 0 else Image.blend(far, near, mix)
        if factor > 1:
            level = level.resize(size, Image.Resampling.LANCZOS)
        for x in range(0, level.width, TILE):
            for y in range(0, level.height, TILE):
                tile = Image.new("RGB", (TILE, TILE), (29, 24, 18))
                tile.paste(level.crop((x, y, min(x + TILE, level.width), min(y + TILE, level.height))))
                path = folder / str(zoom) / str(x // TILE) / f"{y // TILE}.webp"
                path.parent.mkdir(parents=True, exist_ok=True)
                tile.save(path, "WEBP", quality=QUALITY, method=6)
    return top


def version(folder):
    """A short name for what the tiles under a folder hold: another whenever one of them changes."""
    digest = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        digest.update(path.relative_to(folder).as_posix().encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()[:12]


def main():
    ap = argparse.ArgumentParser(description="Build the map page's picture of the world")
    ap.add_argument("cache", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--preview", action="store_true", help="also write the world from far and from near as two pictures")
    ap.add_argument("--install", type=Path, help="the World of Warcraft folder of a French client: textures are read "
                                                 "from it, not downloaded")
    args = ap.parse_args()
    world = World(GameData(args.cache, args.install))
    wrong = unmatched(world)
    if wrong:
        sys.exit("The game's files no longer agree with what tools/maps places by hand:\n  " + "\n  ".join(wrong))
    far, near, land, continents, zones, owner = pictures(world)
    owner_runs = owner_rows(owner, OWNER_CELL)             # (before the tiles, which take most of the time)
    args.out.mkdir(parents=True, exist_ok=True)
    top = cut(far, near, args.out / "tiles")
    # The minimap is read from an install only: from the mirror its thousands of squares would be refused.
    deep = cut_deep(world, near, land, args.out / "tiles", top + 1) if args.install else []
    rounded = lambda box: [round(v, 1) for v in box]
    maps_apart, pixels = {}, {}
    for ui_map, game_world in APART.items():
        # (its minimap, as the canvas's, read from an install only)
        picture, own, yards, pixels[game_world] = apart(world, ui_map, game_world, with_ground=bool(args.install))
        folder = args.out / "tiles" / str(ui_map)
        highest = cut(picture, picture, folder)
        maps_apart[ui_map] = {"name": world.maps[ui_map]["Name_lang"], "size": picture.size, "max_zoom": highest,
                              "deep": cut_deep(world, picture, own, folder, highest + 1, {game_world: yards})
                              if args.install else []}
    described = {
        "build": world.data.build, "version": version(args.out / "tiles"), "tile": TILE, "size": near.size,
        "max_zoom": top, "deep": deep,
        "continents": {c: {"name": world.maps[c]["Name_lang"], "box": rounded(box)} for c, box in continents.items()},
        "zones": {z: {"name": world.maps[z]["Name_lang"], "continent": c, "box": rounded(box)} for z, (c, box) in zones.items()},
        "owners": {"cell": OWNER_CELL, "rows": owner_runs},
        "apart": maps_apart,
        "docks": [{**end, "world": rounded(end["world"]), "at": rounded(end["at"])} for end in docks(world, pixels)]}
    (args.out / "world.json").write_text(json.dumps(described, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if args.preview:
        for name, picture in (("far", far), ("near", near)):
            small = picture.copy()
            small.thumbnail((2000, 2000), Image.Resampling.LANCZOS)
            small.save(args.out / f"preview-{name}.jpg", quality=85)
    print(f"{near.width}x{near.height} px, {len(zones)} zones on {len(continents)} continents, zoom 0 to {top}, "
          f"and {len(deep)} tiles of zoom {top + 1}; apart: " + ", ".join(
              f"{m['name']} {m['size'][0]}x{m['size'][1]} px, zoom 0 to {m['max_zoom']} and {len(m['deep'])} tiles of "
              f"zoom {m['max_zoom'] + 1}" for m in maps_apart.values()), file=sys.stderr)


if __name__ == "__main__":
    main()
