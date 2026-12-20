"""The ground of the near map: what shows under the zones' pictures and between them. Nothing is out of focus: land no
zone's picture paints is the blank parchment of the zones' own maps, cut along the coast, and the sea is the same
parchment as the zones' maps paint their sea, in the colour they paint it near them and the world's further out.
This follows how OpenMap draws the gaps between its zones, and several functions here are adapted from its
tools/map-preview (render.py, gapfill.py, sea.py; MIT, LICENSE-openmap), each saying which; the art is Blizzard's, at
its own resolution.

Needs numpy, Pillow and scipy.
"""
import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage

WESTFALL = 1436                     # the zone whose map, unexplored, gives the parchment
# Clean stretches of that map, top, left, bottom, right in its picture's pixels: of its land (OpenMap's) and of its
# open sea.
PAPER_PATCH, SEA_PATCH = (170, 320, 470, 620), (330, 30, 500, 140)
# Pixels: the broadest shades kept in each one's grain. The sea's patch is smaller, and its broad shades would show
# it repeat.
PAPER_GRAIN, SEA_GRAIN = 40, 10
SEA_STRENGTH = 0.6                  # of the sea's grain: lighter than its map's, for the same reason
SECOND = (2.618, 0.41, 0.5)         # a second, larger layer of the same parchment: its size, its offset (of a tile),
                                    # its share. The two never line up, so the parchment does not show its tiles repeat
SEA_VARIATION = 0.35                # how much of the world's sea's own changes of colour is kept: a third, so it reads
                                    # as one sea
PAINTED_OVER = 0.1                  # how much the world's sea counts against the sea the zones paint, as the colour
                                    # between them is filled in
SATURATED = 0.42                    # land on a continent's map is more saturated than its sea
HATCH_STRIPE = 0.012                # how much more a pixel changes down than across where the sea is hatched
FRAME_BAND = 0.035                  # of a continent's map at each side: its frame, never land (OpenMap takes 0.05,
                                    # which here cuts into the south coasts)
WORLD_FRAME = 0.06                  # of the world's map at each side: its frame, never sea to take a colour from
SEA_GROWS = 0.47                    # a zone's open sea grows to its coast through pixels less saturated than this
OPEN_SEA = 4000                     # pixels of a zone's map 1002 across: a stretch of sea smaller than this is no open sea
LAND_PIECE = 300                    # pixels of a continent's map: land smaller than this is a speck
# The islands only the world's map draws, none of them a zone: points on each one, in its picture's pixels. Their
# coasts are found from there, as the colours alone do not part them from the sea's washes around them.
# The Eastern Kingdoms' northern tip and the island off it are among them: their continent's map cuts them off at its
# frame.
WORLD_ISLANDS = ((384, 440), (531, 459), (596, 79), (566, 101), (584, 120), (620, 102), (880, 72), (875, 112))
ISLAND_REACH = 50                   # pixels of the world's map: how far from its point an island can reach
ISLAND_MOST = 2400                  # pixels of the world's map: more than an island's point finds is sea (its largest
                                    # island is 1729; a point out at sea finds 2800 or more)
COAST = 0.12                        # of the land's measure: how sharp the coast is
PALE = 0.40                         # a map's saturation, blurred, under which seeded_land and islands take it for sea
PARCHMENT = 0.65                    # a map's blank parchment is at least this saturated on average (Westfall's 0.79,
                                    # its sea 0.47)


def seamless(a, kx, ky, detail=False):
    """A crop made to tile: its last kx columns and ky rows faded into its first. detail: a texture around zero, whose
    contrast is kept through the fade, so that no faint band shows where it wraps. Adapted from OpenMap's sea.py (wrap).
    """
    a = a.copy()

    def mix(x, y, r):
        m = x * (1 - r) + y * r
        return m / np.sqrt((1 - r) ** 2 + r ** 2) if detail else m

    h, w = a.shape[:2]
    if kx:
        r = np.linspace(0, 1, kx + 2)[1:-1].reshape((1, kx) + (1,) * (a.ndim - 2))
        a[:, :kx] = mix(a[:, w - kx:], a[:, :kx], r)
        a = a[:, :w - kx]
    if ky:
        r = np.linspace(0, 1, ky + 2)[1:-1].reshape((ky, 1) + (1,) * (a.ndim - 2))
        a[:ky] = mix(a[h - ky:], a[:ky], r)
        a = a[:h - ky]
    return a


def parchment(picture, patch, grain):
    """A stretch of a map's parchment as (its colour, its grain: a seamless tile around zero), both RGB, 0 to 255.
    grain: pixels; shades broader than this are left out of the grain. Adapted from OpenMap's gapfill.py (paper_tile).
    """
    top, left, bottom, right = patch
    patch = np.asarray(picture, np.float32)[top:bottom, left:right]
    broad = np.dstack([ndimage.gaussian_filter(patch[..., c], grain, mode="reflect") for c in range(3)])
    detail = patch - broad
    spread = detail.mean(2).std()
    # The odd ink mark or fleck evened out: it would repeat with the tile.
    lum = detail.mean(2, keepdims=True)
    detail = detail - lum + np.clip(ndimage.median_filter(lum[..., 0], 5)[..., None], -1.6 * spread, 1.6 * spread)
    # Each row's and column's own average taken out: a row or column a shade off would show as a line every tile.
    detail = detail - detail.mean(1, keepdims=True)
    detail = detail - detail.mean(0, keepdims=True)
    return patch.reshape(-1, 3).mean(0), seamless(detail, 24, 24, detail=True)


def land_of(picture, owned):
    """Where a continent's map is land, 0 to 1 per pixel: its saturated parts, less the sea's hatching, its frame and
    its corners; and of those only the pieces that touch a zone's own land (`owned`, a mask of the map's size) or the
    largest one, so that its ship and sea serpents are not land. Holes left by the strokes of its mountains or its
    lettering are filled. Adapted from OpenMap's render.py (land_of)."""
    sat = np.asarray(picture.filter(ImageFilter.GaussianBlur(4)).convert("HSV"), np.float32)[..., 1] / 255
    soft = np.clip((sat - SATURATED) / 0.12, 0, 1)
    h, w = soft.shape
    land = soft > 0.5
    f = FRAME_BAND                                                    # its frame is never land
    land[:int(h * f)] = land[int(h * (1 - f)):] = False
    land[:, :int(w * f)] = land[:, int(w * (1 - f)):] = False
    for ys in (slice(0, int(h * .22)), slice(int(h * .78), h)):       # nor are its decorated corners
        for xs in (slice(0, int(w * .16)), slice(int(w * .84), w)):
            land[ys, xs] = False
    # Blizzard's sea hatching, brown strokes as saturated as land, is light and dark down the picture, not across.
    lum = np.asarray(picture, np.float32).mean(2) / 255
    down = np.abs(np.diff(lum, axis=0, prepend=lum[:1]))
    across = np.abs(np.diff(lum, axis=1, prepend=lum[:, :1]))
    stripe = ndimage.gaussian_filter(ndimage.gaussian_filter(down, 4) - ndimage.gaussian_filter(across, 4), 3)
    land &= ~ndimage.binary_dilation(ndimage.binary_opening(stripe > HATCH_STRIPE, iterations=2), iterations=2)
    labels, n = ndimage.label(land)
    if not n:
        return np.zeros((h, w), np.float32)
    index = range(1, n + 1)
    sizes = ndimage.sum(land, labels, index)
    edge = np.zeros((h, w), bool)
    edge[:int(h * .07)] = edge[int(h * .93):] = True
    edge[:, :int(w * .07)] = edge[:, int(w * .93):] = True
    touches = ndimage.sum(edge, labels, index) > 0
    zoned = ndimage.sum(ndimage.binary_dilation(owned, iterations=6), labels, index) > 0
    kept = [i + 1 for i in range(n) if sizes[i] > LAND_PIECE and (not touches[i] or sizes[i] > 0.3 * sizes.max())
            and (zoned[i] or sizes[i] == sizes.max())]
    keep = ndimage.binary_fill_holes(ndimage.binary_closing(np.isin(labels, kept), iterations=4))
    return np.maximum(soft, keep) * ndimage.gaussian_filter(keep.astype(np.float32), 2)


def zone_sea(base, drawn, own, frame):
    """Where a zone's map shows open sea, as a mask of its picture: the large stretches of little colour of its map
    unexplored (`base`; its land is saturated parchment) that reach its frame, as open sea does (not a lake, nor an
    inlet inside its land), grown to its coast through what has little colour once explored (`drawn`), never onto
    its own land (`own`, a mask). frame: inside its frame, 0 to 1 (territory.edge). Adapted from OpenMap's render.py
    (zone_sea_found)."""
    seed = (_saturation(base, 5) < SATURATED) & (frame > 0.5)
    labels, n = ndimage.label(seed)
    if not n:
        return seed
    border = ndimage.binary_dilation(frame < 0.6, iterations=8)
    touching = np.unique(labels[border & (labels > 0)])
    sizes = ndimage.sum(np.ones(labels.shape), labels, index=touching) if touching.size else np.zeros(0)
    least = OPEN_SEA * seed.size / (1002 * 668)
    seed = np.isin(labels, touching[sizes >= least])
    sea = ndimage.binary_propagation(seed, mask=seed | (_saturation(drawn, 2) < SEA_GROWS))
    return ndimage.binary_opening(sea, iterations=2) & ~ndimage.binary_dilation(own, iterations=2)


def _saturation(picture, blur):
    """A picture's saturation, 0 to 1 per pixel, blurred by `blur` pixels."""
    rgb = np.dstack([ndimage.gaussian_filter(np.asarray(picture, np.float32)[..., c], blur) for c in range(3)])
    top, bottom = rgb.max(2), rgb.min(2)
    return (top - bottom) / np.maximum(top, 1e-3)


def seeded_land(picture, seeds):
    """The land of a map no zone's explored pieces outline, as a mask of its size: a watershed between its coast's ink,
    its sea (its pale shallows and the picture's edge) and points on its land (`seeds`, in its pixels). Adapted from
    OpenMap's gapfill.py (source_land)."""
    hsv = np.asarray(picture.filter(ImageFilter.GaussianBlur(1.5)).convert("HSV"), np.float32) / 255
    rise = (np.clip((0.62 - hsv[..., 2]) / 0.35, 0, 1) * 254).astype(np.uint8)        # its ink is the ridge
    markers = np.zeros(rise.shape, np.int16)
    markers[ndimage.binary_erosion(_pale(hsv), iterations=3)] = 1
    markers[:8], markers[-8:], markers[:, :8], markers[:, -8:] = 1, 1, 1, 1
    for x, y in seeds:
        markers[y - 3:y + 3, x - 3:x + 3] = 2
    land = ndimage.watershed_ift(rise, markers) == 2
    land = ndimage.binary_fill_holes(ndimage.binary_closing(land, iterations=5))      # (its city's streets: land)
    return ndimage.binary_opening(land, iterations=2)


def islands(picture, points):
    """Where the islands around `points` are on a map, 0 to 1 per pixel: grown from each point out to its coast (the
    dark ink round it), and no further than ISLAND_REACH."""
    hsv = np.asarray(picture.filter(ImageFilter.GaussianBlur(1.5)).convert("HSV"), np.float32) / 255
    h, w = hsv.shape[:2]
    rise = (np.clip((0.62 - hsv[..., 2]) / 0.35, 0, 1) * 254).astype(np.uint8)    # its ink is the ridge
    seeds = np.zeros((h, w), bool)
    for x, y in points:
        seeds[y - 2:y + 3, x - 2:x + 3] = True
    markers = np.where(ndimage.distance_transform_edt(~seeds) > ISLAND_REACH, 1, 0).astype(np.int16)
    markers[ndimage.binary_erosion(_pale(hsv), iterations=3)] = 1
    markers[seeds] = 2
    land = ndimage.watershed_ift(rise, markers) == 2
    land = ndimage.binary_opening(ndimage.binary_fill_holes(ndimage.binary_closing(land, iterations=3)), iterations=2)
    # The watershed stops where the ink starts: the coast is the ink, so it is taken in.
    return ndimage.gaussian_filter(ndimage.binary_dilation(land, iterations=2).astype(np.float32), 1.5)


def _pale(hsv):
    """Where a map (HSV, 0 to 1, blurred by 1.5 pixels) is as pale as its sea."""
    return ndimage.gaussian_filter(hsv[..., 1], 3) < PALE


def off_land(picture, points):
    """Those of `points` ((x, y) in a map's pixels) that lie off the map or where it is as pale as its sea, by the
    measure of seeded_land and islands: a point placed by hand that the map no longer agrees with."""
    hsv = np.asarray(picture.filter(ImageFilter.GaussianBlur(1.5)).convert("HSV"), np.float32) / 255
    pale = _pale(hsv)
    h, w = pale.shape
    return [(x, y) for x, y in points if not (0 <= x < w and 0 <= y < h) or pale[y, x]]


def lost_islands(picture, points):
    """Those of `points` whose island islands() no longer finds: off the map or its land (off_land), or run out to
    sea (more than ISLAND_MOST)."""
    lost = off_land(picture, points)
    return lost + [p for p in points if p not in lost and (islands(picture, [p]) > 0.5).sum() > ISLAND_MOST]


def off_parchment(picture, patch):
    """Whether a stretch of a map (top, left, bottom, right) lies off it, or off its blank parchment."""
    top, left, bottom, right = patch
    if not (0 <= left < right <= picture.width and 0 <= top < bottom <= picture.height):
        return True
    return float(_saturation(picture, 5)[top:bottom, left:right].mean()) < PARCHMENT


def sea_field(picture, land, painted=None):
    """The sea's colour over a picture (RGB float, its size): its own sea, its changes of colour brought closer to its
    average, and near the zones the sea they paint, `painted` (their colour, RGB float, and how far they cover, 0 to
    1, both of the picture's size), so that where a zone's painting ends the sea goes on in its colour. Ink, lettering
    and coasts are left out and filled from around them, and the whole smoothed. Adapted from OpenMap's sea.py (its
    sea's colour field)."""
    rgb = np.asarray(picture, np.float32)
    sea = ~ndimage.binary_dilation(land > 0.2, iterations=max(3, picture.width // 200))
    frame = max(1, round(min(rgb.shape[:2]) * WORLD_FRAME))
    open_sea = sea.copy()
    open_sea[:frame], open_sea[-frame:], open_sea[:, :frame], open_sea[:, -frame:] = False, False, False, False
    weight = (open_sea & ~_ink(rgb)).astype(np.float32)
    mean = (rgb * weight[..., None]).sum((0, 1), dtype=np.float64) / max(float(weight.sum(dtype=np.float64)), 1.0)
    colour = (mean + (rgb - mean) * SEA_VARIATION) * weight[..., None]
    if painted is not None:
        theirs, cover = painted
        # (their sea right up to the coast: it is near the coast that they paint it)
        mine = (~ndimage.binary_dilation(land > 0.2, iterations=2) & ~_ink(theirs)) * np.clip(cover, 0, 1)
        weight, colour = weight * (1 - mine) * PAINTED_OVER, colour * ((1 - mine) * PAINTED_OVER)[..., None]
        weight, colour = weight + mine, colour + theirs * mine[..., None]
    field = _fill(colour, weight)
    return np.dstack([ndimage.gaussian_filter(field[..., c], picture.width / 125) for c in range(3)])


def _ink(rgb):
    """Where a picture has dark strokes: lettering, compass lines, the waves' hatching. OpenMap's sea.py's rule."""
    lum = rgb.mean(2)
    return ndimage.binary_dilation(lum < ndimage.median_filter(lum, 9) - 9, iterations=2)


def _fill(colour, weight):
    """Fills the holes of a weighted picture from around them, by halving it until nothing is missing and back.
    colour: already multiplied by its weight, 0 to 1 per pixel. Adapted from OpenMap's sea.py (pushpull), which
    multiplies by the weight again at the top: the same where weights are 0 or 1, not where they are in between."""
    h, w = weight.shape
    if min(h, w) < 4:
        mean = colour.sum((0, 1)) / max(float(weight.sum()), 1e-6)
        return np.broadcast_to(mean, colour.shape).astype(np.float32).copy()
    h2, w2 = (h + 1) // 2, (w + 1) // 2
    c = np.zeros((h2 * 2, w2 * 2, 3), np.float32)
    wt = np.zeros((h2 * 2, w2 * 2), np.float32)
    c[:h, :w], wt[:h, :w] = colour, weight
    cs, ws = c.reshape(h2, 2, w2, 2, 3).sum((1, 3)), wt.reshape(h2, 2, w2, 2).sum((1, 3))
    low = _fill(cs / np.maximum(ws, 1e-6)[..., None] * np.minimum(ws, 1)[..., None], np.minimum(ws, 1))
    up = ndimage.zoom(low, (2, 2, 1), order=1)[:h, :w]
    up = np.pad(up, ((0, h - up.shape[0]), (0, w - up.shape[1]), (0, 0)), mode="edge")
    filled = colour / np.maximum(weight, 1e-6)[..., None] * np.minimum(weight, 1)[..., None]
    return filled + up * (1 - np.minimum(weight, 1)[..., None])


class Tiling:
    """A tile repeated over the ground, `scale` times its own size and moved by `offset` of it."""

    def __init__(self, tile, scale=1.0, offset=0.0):
        if scale != 1.0:
            h, w = tile.shape[:2]
            size = (max(1, round(w * scale)), max(1, round(h * scale)))
            channels = tile[..., None] if tile.ndim == 2 else tile
            tile = np.dstack([np.asarray(Image.fromarray(channels[..., c].astype(np.float32), "F").resize(
                size, Image.Resampling.BICUBIC)) for c in range(channels.shape[2])]).reshape(
                (size[1], size[0]) + tile.shape[2:])
        self.tile = tile
        self.dy, self.dx = round(offset * tile.shape[0]), round(offset * tile.shape[1])

    def rows(self, top, count, width):
        """Its rows top to top + count, `width` pixels long."""
        h, w = self.tile.shape[:2]
        ys = (np.arange(top, top + count) + self.dy) % h
        xs = (np.arange(width) + self.dx) % w
        return self.tile[ys][:, xs]


def crisp(land):
    """A soft land mask (PIL "L") with its coast made sharp."""
    return land.filter(ImageFilter.GaussianBlur(1)).point(
        lambda v: max(0, min(255, round(((v / 255 - 0.5) / COAST + 0.5) * 255))))


def compose(field, land, paper, sea, scale, band=512):
    """The ground (PIL RGB): the parchment `paper` (its colour, its grain) where `land` (PIL "L") is, and elsewhere the
    sea's colour `field` (PIL RGB, the size of the ground) with the grain of the parchment `sea` over it. The grains are
    laid at `scale` times their size."""
    width, height = land.size
    out = np.empty((height, width, 3), np.uint8)
    size, offset, share = SECOND
    layers = lambda grain, k: [(Tiling(grain, scale), (1 - share) * k), (Tiling(grain, scale * size, offset), share * k)]
    colour, grains, waves = paper[0], layers(paper[1], 1), layers(sea[1], SEA_STRENGTH)
    for top in range(0, height, band):
        rows = min(band, height - top)
        on_land = colour + sum(t.rows(top, rows, width) * k for t, k in grains)
        on_sea = np.asarray(field.crop((0, top, width, top + rows)), np.float32) + sum(
            t.rows(top, rows, width) * k for t, k in waves)
        a = np.asarray(land.crop((0, top, width, top + rows)), np.float32)[..., None] / 255
        out[top:top + rows] = np.clip(on_sea * (1 - a) + on_land * a + 0.5, 0, 255).astype(np.uint8)
    return Image.fromarray(out, "RGB")
