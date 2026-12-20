"""How far each zone's picture shows on the near map: its territory. Adapted from OpenMap's tools/map-preview/render.py
(edge, terr_own_raw, terr_shared; MIT, LICENSE-openmap).

A zone's picture paints its own land and, inside its frame, the land and sea round it, the neighbours' land blank with
their names on it. It shows over its own territory (its land, a little past it, and its own sea off its coasts) and,
past that, over what it paints round it, where no other zone's own land, city or map of that land is, its sea only
near a coast. Several zones paint the same land round them: each claims it by how near its own land is, against the
zones that reach there, and the claims are shared out, none taking more than it can show, so that where one zone's
painting fades out at its frame the next takes over and where none reaches the ground shows. Where two zones' own
land overlap, the one deeper inside its own has it.

Where this is not OpenMap's: the claims are shared out with a cap (share()); a zone's sea is never found on its own
land, and its frame is measured on its picture at full size, not through a smaller mask; the names a zone prints
on the land round it, the sea's lettering and its compass roses are not masked out, nor is the land a zone yields to
another (OpenMap's yielded land and island coasts); and the weights (ROUND, OWN_BLEND, and build_world's CITY) are
this project's own.

A world unit is a pixel of the world's map, which is 1002 of them across. The territories are worked out on a grid
of the canvas (ground.py's land is on it), then each is brought back to its picture.

Needs numpy, Pillow and scipy.
"""
import numpy as np
from PIL import Image
from scipy import ndimage

EDGE_RANGE = (12, 80)               # pixels of a zone's picture: the frame widths looked for
EDGE_CLAMP = (16, 36)               # ... and the widths its frame actually comes in
EDGE_SOFT = 14                      # pixels: a picture fades in over this inside its frame
EDGE_CORNER = 60                    # pixels: the radius its frame's corners are rounded off to
EDGE_INNER = 0.88                   # its frame is as far in as its edge stays this much darker than its middle
TERR_MARGIN = 8                     # pixels of a zone's picture past its own land over which its painting of it fades
SHORE = (13, 17)                    # world units off its own land where its own painted sea is whole and where it is
                                    # gone (its islets, its hatching)
SHORE_FRAME = 70                    # pixels of a zone's picture inside its frame over which that sea fades in
SEA_FEATHER = 90                    # pixels of a zone's picture inside its frame over which all its sea fades in: a
                                    # painted sea stopping at the frame would be a straight line
TERR_FRAME = 5                      # world units inside its frame over which its painting past its own land fades in
TERR_OTHER = 1                      # world units over which that painting gives way to another's own land
SHARE_ROUNDS = 3                    # times what the zones at a place cannot take is offered again to the others
TERR_BLEND = 3                      # world units: how fast a zone's claim falls off past the nearest one's
TERR_SEA = (12, 20)                 # world units off the coast where a zone's painted sea is whole and where it is gone
ROUND = 0.01                        # how much a zone's painting of the land round it counts against a city's map or a
                                    # map of land no zone covers at the same place: on its own land it counts whole
OWN_BLEND = 1                       # world units: where two zones' own land overlap, how fast the deeper one takes over
UNREACHED = 1e6


def smooth(t):
    """0 to 1, eased at both ends."""
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def resized(a, size):
    """A float array resized to `size` (width, height)."""
    return np.asarray(Image.fromarray(np.asarray(a, np.float32), "F").resize(size, Image.Resampling.BILINEAR))


def edge(picture):
    """Inside a zone's frame, 0 to 1 over its picture: the frame (burnt paper, dark ink) is measured on each side, as
    far in as the picture stays darker than its middle there, so that whatever a zone paints right up to its frame is
    not cut by a fixed inset; its corners are rounded off."""
    lum = np.asarray(picture.convert("RGB"), np.float32).mean(2)
    h, w = lum.shape
    inner = np.median(lum[h * 3 // 20:h * 17 // 20, w * 3 // 20:w * 17 // 20])
    reach = EDGE_RANGE[1] + 10

    def depth(profile):
        profile = ndimage.uniform_filter1d(profile, 5)
        found = np.nonzero(profile[EDGE_RANGE[0]:EDGE_RANGE[1]] > inner * EDGE_INNER)[0]
        return int(np.clip(EDGE_RANGE[0] + found[0] if found.size else EDGE_RANGE[1], *EDGE_CLAMP))

    rows, cols = slice(h // 4, h * 3 // 4), slice(w // 4, w * 3 // 4)  # (its middle half: its corners have knots)
    left, right = depth(np.median(lum[rows, :reach], 0)), depth(np.median(lum[rows, ::-1][:, :reach], 0))
    top, bottom = depth(np.median(lum[:reach, cols], 1)), depth(np.median(lum[::-1][:reach, cols], 1))
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    ramp = lambda d, at: np.clip((d - at) / EDGE_SOFT, 0, 1)
    inside = ramp(xs, left) * ramp(w - 1 - xs, right) * ramp(ys, top) * ramp(h - 1 - ys, bottom)
    cx, cy = np.minimum(xs - left, w - 1 - right - xs), np.minimum(ys - top, h - 1 - bottom - ys)
    corner = np.clip((EDGE_CORNER - np.hypot(np.clip(EDGE_CORNER - cx, 0, None), np.clip(EDGE_CORNER - cy, 0, None)))
                     / EDGE_SOFT, 0, 1)
    return smooth(inside * corner).astype(np.float32)


def own(land, frame):
    """A zone's own land, closed and filled, as a mask of its picture: what its explored pieces cover inside its frame.
    land: their cover (PIL "L"); frame: from edge."""
    covered = np.asarray(land, np.float32) / 255 * frame > 0.5
    return ndimage.binary_fill_holes(ndimage.binary_closing(covered, np.ones((3, 3)), iterations=6))


class Zone:
    """A zone's picture as the territories need it. box: its place on the canvas; land: its own land (own()); frame:
    from edge(); unit: canvas pixels per world unit."""

    def __init__(self, size, box, land, frame, unit):
        self.size, self.box, self.land, self.frame = size, box, land, frame
        self.unit = size[0] / ((box[2] - box[0]) / unit)            # its picture's pixels per world unit


def grid_box(box, factor):
    """A box of the canvas on a grid `factor` times coarser: (left, top, width, height)."""
    left, top = round(box[0] / factor), round(box[1] / factor)
    return left, top, max(1, round((box[2] - box[0]) / factor)), max(1, round((box[3] - box[1]) / factor))


def on_grid(shape, at):
    """(the part of a grid of `shape` a piece at `at` (left, top, width, height, as grid_box gives them) falls on,
    the part of the piece on it), or None off the grid."""
    left, top, w, h = at
    x0, y0, x1, y1 = max(0, left), max(0, top), min(shape[1], left + w), min(shape[0], top + h)
    if x1 <= x0 or y1 <= y0:
        return None
    return (slice(y0, y1), slice(x0, x1)), (slice(y0 - top, y1 - top), slice(x0 - left, x1 - left))


def coastal(land, unit):
    """How far a zone's painted sea may show, 0 to 1 over a grid: whole up to TERR_SEA[0] world units off the coast,
    gone by TERR_SEA[1]. land: the ground's land, 0 to 1, on that grid, `unit` of its pixels a world unit."""
    off = ndimage.distance_transform_edt(land < 0.5) / unit
    return smooth(1 - (off - TERR_SEA[0]) / (TERR_SEA[1] - TERR_SEA[0])).astype(np.float32)


def share(laid, avail, claims, shape):
    """Each zone's share of the land round it, on its window of the grid: by its claim, never more than it can show
    there (its `avail`), what one cannot take going to the others, and all of them together as much as the most
    available can show. So a zone whose painting only begins at its frame, the nearest though it is, leaves the
    place to one that can show it whole, not to the bare ground; and two zones that can each show only part of it
    are not both drawn, one over the other. (OpenMap shares the claims out as they are: there the ground shows.)"""
    windows = [entry[1] for entry in laid]
    most = np.zeros(shape, np.float32)
    for window, a in zip(windows, avail):
        if window is not None:
            most[window[0]] = np.maximum(most[window[0]], a)
    given = [None if window is None else np.zeros(a.shape, np.float32) for window, a in zip(windows, avail)]
    for _ in range(SHARE_ROUNDS):
        held, wanted = np.zeros(shape, np.float32), np.zeros(shape, np.float32)
        for window, a, claim, mine in zip(windows, avail, claims, given):
            if window is not None:
                held[window[0]] += mine
                wanted[window[0]] += np.where(mine < a - 1e-6, claim, 0)
        left = np.clip(most - held, 0, None) / np.maximum(wanted, 1e-12)
        for window, a, claim, mine in zip(windows, avail, claims, given):
            if window is not None:
                mine += np.where(mine < a - 1e-6, np.minimum(a - mine, claim * left[window[0]]), 0)
    return given


def territories(zones, others, land, unit, factor, reach=None):
    """[(cover, weight)] of each zone, over its picture: how far it shows, and how much it counts where it and another
    show at the same place. zones: [Zone]; others: what the land round a zone gives way to besides the zones' own land
    (cities, a map of land no zone covers), 0 to 1 on the grid; land: the ground's land on the grid, `unit` of its
    pixels a world unit, the grid `factor` times coarser than the canvas. reach: coastal(land, unit), when the caller
    has it already."""
    shape = land.shape
    reach = coastal(land, unit) if reach is None else reach
    laid = []
    first, second, holder = np.zeros(shape, np.float32), np.zeros(shape, np.float32), np.full(shape, -1, np.int32)
    for i, zone in enumerate(zones):
        at = grid_box(zone.box, factor)
        window = on_grid(shape, at)
        mine = resized(zone.land, at[2:]) > 0.5
        frame = resized(zone.frame, at[2:])
        dist = ndimage.distance_transform_edt(~mine) / unit if mine.any() else np.full(mine.shape, UNREACHED, np.float32)
        laid.append((at, window, mine, frame, dist))
        if window is None:
            continue
        theirs = ndimage.gaussian_filter(mine.astype(np.float32), TERR_OTHER * unit / 2) * frame
        part, piece = window
        # The largest two at each place, and whose the largest is, so that each zone knows the others' largest.
        bigger = theirs[piece] > first[part]
        second[part] = np.where(bigger, first[part], np.maximum(second[part], theirs[piece]))
        holder[part] = np.where(bigger, i, holder[part])
        first[part] = np.where(bigger, theirs[piece], first[part])
    # Each zone's painting of the land round it, where it can show it, and the nearest own land among those that can.
    avail, nearest = [], np.full(shape, UNREACHED, np.float32)
    for i, (at, window, mine, frame, dist) in enumerate(laid):
        if window is None:
            avail.append(None)
            continue
        part, piece = window
        others_own = np.where(holder[part] == i, second[part], first[part])
        inside = smooth(ndimage.distance_transform_edt(frame > 0.5)[piece] / unit / TERR_FRAME)
        a = inside * np.clip(1 - np.maximum(others_own, others[part]), 0, 1)
        avail.append(a)
        nearest[part] = np.minimum(nearest[part], np.where(a > 0.01, dist[piece], UNREACHED))
    claims = []
    for (at, window, mine, frame, dist), a in zip(laid, avail):
        if window is None:
            claims.append(None)
            continue
        part, piece = window
        claim = a * np.exp(-np.clip(dist[piece] - nearest[part], 0, 60) / TERR_BLEND)
        claims.append(claim)
    given = share(laid, avail, claims, shape)
    out = []
    for zone, (at, window, mine, frame, dist), claim in zip(zones, laid, given):
        beyond = np.zeros(mine.shape, np.float32)
        shore = np.zeros(mine.shape, np.float32)
        sea = np.zeros(mine.shape, np.float32)
        if window is not None:
            part, piece = window
            beyond[piece] = claim * reach[part]
            sea[piece] = 1 - np.clip(land[part], 0, 1)
            shore[piece] = smooth(1 - (dist[piece] - SHORE[0]) / (SHORE[1] - SHORE[0])) * sea[piece]
        # Back on its picture: its own land crisp there, the rest at the grid's measure.
        off = ndimage.distance_transform_edt(~zone.land)
        deep = ndimage.distance_transform_edt(zone.land) / zone.unit
        inside = ndimage.distance_transform_edt(zone.frame > 0.5)
        framed = smooth(inside / SHORE_FRAME)                                             # (and its own sea)
        whole = np.maximum(smooth(1 - off / TERR_MARGIN), resized(shore, zone.size) * framed)
        at_sea = np.clip(resized(sea, zone.size), 0, 1) * (1 - zone.land)
        feather = 1 - at_sea * (1 - smooth(inside / SEA_FEATHER))
        cover = (np.maximum(whole, resized(beyond, zone.size)) * zone.frame * feather).astype(np.float32)
        ownness = ROUND + (1 - ROUND) * smooth(1 - off / TERR_MARGIN)
        weight = (cover * ownness * np.exp(np.minimum(deep / OWN_BLEND, 30))).astype(np.float32)
        out.append((cover, weight))
    return out
