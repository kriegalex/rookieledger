"""The parts of the map build that need neither the game nor the network: python3 -I -m unittest discover -s tests"""
import struct, sys, tempfile, time, unittest
from unittest import mock
from pathlib import Path
sys.path.insert(0, str(Path(__file__).absolute().parent.parent / "tools" / "maps"))
import numpy as np
from scipy import ndimage
from PIL import Image, ImageDraw
import build_names
import gamedata
import build_world
import ground
import territory


def cache_file(creatures):
    """A creature cache as the client writes it, holding {id: name as bytes}."""
    data = b"BOMW" + bytes(20)
    for creature, name in creatures.items():
        record = bytes(build_names.NAME_AT) + name + b"\0" + bytes(40)
        data += struct.pack("<II", creature, len(record)) + record
    return data + bytes(8)


class Names(unittest.TestCase):
    def test_names_are_read_from_the_cache_of_the_install(self):
        with tempfile.TemporaryDirectory() as install:
            folder = Path(install) / "_forever_" / "Cache" / "WDB" / "frFR"
            folder.mkdir(parents=True)
            (folder / "creaturecache.wdb").write_bytes(cache_file({
                1017: "Faucheur des hautes-terres".encode(), 1525: "Squelette pourrissant".encode(),
                255534: "Bennic «\u00a0Mauvais vent\u00a0»".encode(),   # French spaces that do not break
                7: b"\xff\xfe not text", 8: b"x", 9: b" padded ", 10: b"a\ttab"}))
            self.assertEqual(build_names.creatures(install, "frFR"),
                             {1017: "Faucheur des hautes-terres", 1525: "Squelette pourrissant",
                              255534: "Bennic «\u00a0Mauvais vent\u00a0»"})

    def test_the_asker_is_written_with_its_list_and_taken_out_when_the_list_is_empty(self):
        with tempfile.TemporaryDirectory() as install:
            addons = Path(install) / "_forever_" / "Interface" / "AddOns"
            (addons / "RookieLedger").mkdir(parents=True)
            folder = build_names.set_asker(install, [1017, 271334])
            self.assertEqual(folder, addons / "RookieLedgerNames")
            self.assertEqual(sorted(p.name for p in folder.iterdir()), ["Ids.lua", "Names.lua", "RookieLedgerNames.toc"])
            self.assertIn("RookieLedgerNamesIds = { 1017, 271334 }", (folder / "Ids.lua").read_text())
            build_names.set_asker(install, [1017])
            self.assertIn("RookieLedgerNamesIds = { 1017 }", (folder / "Ids.lua").read_text())
            build_names.set_asker(install, [])
            self.assertEqual([p.name for p in addons.iterdir()], ["RookieLedger"])

    def test_nothing_is_removed_where_the_asker_never_was(self):
        with tempfile.TemporaryDirectory() as install:
            folder = Path(install) / "_forever_" / "Interface" / "AddOns" / "RookieLedgerNames"
            folder.mkdir(parents=True)
            (folder / "kept.txt").write_text("someone else's")
            build_names.set_asker(install, [])
            self.assertTrue((folder / "kept.txt").exists())


class Tables:
    """The few rows of the game's tables that build_world.World reads, for one continent and its zones: Winterspring,
    Mount Hyjal (whose rectangle lies inside Winterspring's), a city with no explored pieces inside Winterspring's and
    one that reaches out of it."""

    def __init__(self):
        world, continent = build_world.AZEROTH, 1414
        maps = {world: None, continent: world, 1452: continent, 2482: continent, 1454: continent, 1457: continent}
        art = {m: 100 + i for i, m in enumerate(maps)}
        whole = {"UiMin_0": "0", "UiMin_1": "0", "UiMax_0": "1", "UiMax_1": "1"}
        region = lambda x0, y0, x1, y1: {"Region_0": str(x0), "Region_1": str(y0), "Region_3": str(x1), "Region_4": str(y1)}
        self.rows = {
            "UiMap": [{"ID": str(m), "Type": build_world.ZONE, "ParentUiMapID": str(parent or 0), "Name_lang": str(m)}
                      for m, parent in maps.items()],
            "UiMapAssignment": [
                {"UiMapID": str(world), "MapID": "1", "UiMin_0": "0", "UiMin_1": "0", "UiMax_0": "0.5", "UiMax_1": "1",
                 **region(-10000, -5000, 10000, 5000)},
                {"UiMapID": "1452", "MapID": "1", **whole, **region(4000, -2000, 8000, 2000)},
                {"UiMapID": "2482", "MapID": "1", **whole, **region(5000, -1000, 6000, 0)},
                {"UiMapID": "1457", "MapID": "1", **whole, **region(7000, 1000, 7500, 1500)},
                {"UiMapID": "1454", "MapID": "1", **whole, **region(3000, -500, 4500, 500)}],
            "UiMapXMapArt": [{"UiMapID": str(m), "UiMapArtID": str(a), "PhaseID": "0"} for m, a in art.items()],
            "UiMapArtStyleLayer": [{"UiMapArtStyleID": "1", "LayerIndex": "0", "LayerWidth": "1002", "LayerHeight": "668"}],
            "UiMapArt": [{"ID": str(a), "UiMapArtStyleID": "1"} for a in art.values()],
            "UiMapArtTile": [],
            # Winterspring and Mount Hyjal have explored pieces, the city has none.
            "WorldMapOverlay": [{"ID": "1", "UiMapArtID": str(art[1452])}, {"ID": "2", "UiMapArtID": str(art[2482])}],
            "WorldMapOverlayTile": [{"WorldMapOverlayID": "1"}, {"WorldMapOverlayID": "2"}],
        }

    def table(self, name):
        return self.rows[name]


class Zones(unittest.TestCase):
    def test_only_a_city_inside_another_zone_is_left_out(self):
        world = build_world.World(Tables())
        rects = {zone: world.rect(zone, 1) for zone in world.zones(1414)}
        self.assertEqual(sorted(rects), [1452, 1454, 1457, 2482])
        left_out = [zone for zone in rects if world.city(zone) and world.inside(zone, rects)]
        self.assertEqual(left_out, [1457])         # not Mount Hyjal (a zone), not the city reaching out of Winterspring


SEA, LAND, INK = (120, 128, 118), (214, 163, 70), (70, 45, 20)


def drawn(size, blobs):
    """A map of `size` with a grey-blue sea and, for each (left, top, right, bottom) of `blobs`, a saturated island
    with a dark coast."""
    picture = Image.new("RGB", size, SEA)
    pen = ImageDraw.Draw(picture)
    for box in blobs:
        pen.ellipse(box, fill=LAND, outline=INK, width=3)
    return picture


class Ground(unittest.TestCase):
    def test_land_is_what_touches_a_zone_or_is_largest(self):
        # The continent, an island a zone sits on, and a drawing out at sea no zone has.
        picture = drawn((400, 300), [(120, 60, 280, 240), (40, 100, 80, 140), (320, 120, 360, 160)])
        ImageDraw.Draw(picture).rectangle((170, 140, 230, 152), fill=SEA)        # lettering across the continent
        owned = np.zeros((300, 400), bool)
        owned[115:125, 55:65] = True
        land = ground.land_of(picture, owned)
        self.assertGreater(land[150, 200], 0.9)       # the continent, its lettering filled
        self.assertGreater(land[120, 60], 0.9)        # the zone's island
        self.assertLess(land[140, 340], 0.1)          # not the drawing
        self.assertLess(land[20, 200], 0.1)           # nor the sea

    def test_an_island_grows_from_its_point_to_its_coast(self):
        picture = drawn((300, 200), [(100, 60, 160, 140), (220, 60, 270, 110)])
        land = ground.islands(picture, [(130, 100)])
        self.assertGreater(land[100, 130], 0.9)
        self.assertGreater(land[100, 101], 0.5)       # out to its coast's ink
        self.assertLess(land[100, 80], 0.1)
        self.assertLess(land[85, 245], 0.1)           # an island with no point is not land

    def test_the_sea_keeps_its_colour_and_not_the_lands(self):
        picture = drawn((300, 200), [(100, 50, 200, 150)])
        land = np.zeros((200, 300), np.float32)
        land[50:150, 100:200] = 1
        field = ground.sea_field(picture, land)
        self.assertEqual(field.shape, (200, 300, 3))
        np.testing.assert_allclose(field[100, 150], SEA, atol=6)       # under the land too: filled from the sea
        np.testing.assert_allclose(field[10, 10], SEA, atol=6)

    def test_parchment_where_land_is_and_sea_elsewhere(self):
        rng = np.random.default_rng(2)
        paper = (np.array([200.0, 150.0, 60.0]), rng.normal(0, 6, (9, 11, 3)).astype(np.float32))
        sea = (np.array([0.0, 0.0, 0.0]), rng.normal(0, 6, (7, 13, 3)).astype(np.float32))
        ramp = np.round(np.linspace(60, 180, 40))[:, None, None] * np.ones((40, 64, 3))   # a sea changing downwards
        field = Image.fromarray(ramp.astype(np.uint8), "RGB")
        land = Image.new("L", (64, 40), 0)
        land.paste(255, (0, 0, 32, 23))
        out = ground.compose(field, land, paper, sea, 1.5, band=7)
        # In bands as in one: each band takes its own rows of the sea, the land and the grains.
        np.testing.assert_array_equal(np.asarray(out), np.asarray(ground.compose(field, land, paper, sea, 1.5)))
        size, offset, share = ground.SECOND
        grain = lambda tile, k: sum(t.rows(0, 40, 64) * w * k for t, w in (
            (ground.Tiling(tile, 1.5), 1 - share), (ground.Tiling(tile, 1.5 * size, offset), share)))
        on_land = np.clip(paper[0] + grain(paper[1], 1) + 0.5, 0, 255).astype(np.uint8)
        on_sea = np.clip(ramp + grain(sea[1], ground.SEA_STRENGTH) + 0.5, 0, 255).astype(np.uint8)
        out = np.asarray(out)
        np.testing.assert_allclose(out[:23, :32], on_land[:23, :32], atol=1)    # (float32 against float64)
        np.testing.assert_allclose(out[:, 32:], on_sea[:, 32:], atol=1)
        np.testing.assert_allclose(out[23:], on_sea[23:], atol=1)

    def test_a_point_set_by_hand_off_its_land_is_told(self):
        picture = drawn((300, 200), [(100, 60, 160, 140)])
        self.assertEqual(ground.off_land(picture, [(130, 100), (250, 100), (130, 260)]), [(250, 100), (130, 260)])

    def test_an_island_point_that_finds_the_sea_is_told(self):
        picture = drawn((300, 200), [(110, 70, 150, 130)])                    # an island under ISLAND_MOST
        self.assertEqual(ground.lost_islands(picture, [(130, 100), (250, 100)]), [(250, 100)])
        # A sea as saturated as land, its waves' strokes closing round more than any island holds.
        sea = Image.new("RGB", (300, 200), LAND)
        ImageDraw.Draw(sea).ellipse((105, 60, 195, 140), outline=INK, width=3)
        self.assertEqual(ground.lost_islands(sea, [(150, 100)]), [(150, 100)])

    def test_a_stretch_of_parchment_off_its_land_is_told(self):
        picture = drawn((300, 200), [(40, 20, 260, 180)])
        self.assertFalse(ground.off_parchment(picture, (80, 110, 120, 190)))     # (top, left, bottom, right)
        self.assertTrue(ground.off_parchment(picture, (0, 0, 15, 300)))          # the sea
        self.assertTrue(ground.off_parchment(picture, (150, 110, 250, 190)))    # past the picture

    def test_a_tiling_repeats_and_its_grain_wraps(self):
        # (smooth, as a parchment's grain is: across a crop's plain edge it jumps, and only the fade hides that)
        noise = np.random.default_rng(1).normal(0, 1, (30, 40, 3))
        tile = np.dstack([ndimage.gaussian_filter(noise[..., c], 3) for c in range(3)]).astype(np.float32)
        tiling = ground.Tiling(tile)
        rows = tiling.rows(25, 10, 90)
        np.testing.assert_array_equal(rows[5], tile[0][np.arange(90) % 40])        # row 30 is the tile's first again
        moved = ground.Tiling(tile, offset=0.5).rows(0, 1, 90)                      # half a tile down and across
        np.testing.assert_array_equal(moved[0], tile[15][(np.arange(90) + 20) % 40])
        grain = ground.seamless(tile, 8, 8, detail=True)
        self.assertEqual(grain.shape, (22, 32, 3))
        # Across the wrap the grain changes no more than between any two of its neighbouring columns.
        seam = np.abs(grain[:, 0] - grain[:, -1]).mean()
        inside = np.abs(np.diff(grain, axis=1)).mean()
        self.assertLess(seam, inside * 1.5)

    def test_a_parchments_colour_and_grain_are_its_patchs(self):
        rng = np.random.default_rng(3)
        picture = np.full((120, 200, 3), 30, np.float32)
        picture[20:60, 50:150] = (200, 150, 60) + rng.normal(0, 4, (40, 100, 3))
        colour, grain = ground.parchment(Image.fromarray(picture.round().astype(np.uint8), "RGB"), (20, 50, 60, 150), 10)
        np.testing.assert_allclose(colour, (200, 150, 60), atol=1)
        self.assertEqual(grain.shape, (40 - 24, 100 - 24, 3))
        self.assertAlmostEqual(float(grain.mean()), 0, delta=0.1)               # around zero, and the patch's noise
        self.assertGreater(float(grain.std()), 1)

    def test_its_coast_is_made_sharp(self):
        ramp = Image.fromarray(np.repeat(np.linspace(0, 255, 41)[None].round().astype(np.uint8), 5, 0), "L")
        sharp = np.asarray(ground.crisp(ramp))[2]
        self.assertEqual(sharp[10], 0)                                         # a quarter of the way up: sea
        self.assertEqual(sharp[30], 255)                                       # three quarters: land
        self.assertTrue(100 < sharp[20] < 155)
        self.assertLess(sharp[18], 60)                                         # within a few pixels of its middle
        self.assertGreater(sharp[22], 190)


def framed_zone(box, own, unit=4.0):
    """A territory.Zone over `box` of a grid as fine as the canvas, its picture as big, its own land the columns
    `own` (start, stop), its frame two pixels wide."""
    w, h = box[2] - box[0], box[3] - box[1]
    land = np.zeros((h, w), bool)
    land[:, own[0] - box[0]:own[1] - box[0]] = True
    frame = np.zeros((h, w), np.float32)
    frame[2:-2, 2:-2] = 1
    return territory.Zone((w, h), box, land, frame, unit)


class Territory(unittest.TestCase):
    def test_its_frame_is_measured_on_each_side_and_its_corners_rounded(self):
        picture = Image.new("RGB", (1002, 668), (200, 170, 110))
        pen = ImageDraw.Draw(picture)
        pen.rectangle((0, 0, 29, 667), fill=(60, 40, 20))                  # a wide burnt edge on the left
        for box in ((0, 0, 1001, 17), (0, 650, 1001, 667), (984, 0, 1001, 667)):
            pen.rectangle(box, fill=(60, 40, 20))
        frame = territory.edge(picture)
        self.assertEqual(float(frame[334, 25]), 0.0)
        self.assertEqual(float(frame[334, 990]), 0.0)
        self.assertEqual(float(frame[334, 501]), 1.0)
        self.assertGreater(float(frame[334, 60]), 0.9)                     # in from its edge by its own measure
        self.assertLess(float(frame[334, 36]), 0.5)
        self.assertGreater(float(frame[38, 501]), 0.99)
        self.assertLess(float(frame[38, 50]), 0.5)                         # a rounded corner

    def test_a_zones_sea_shows_only_near_a_coast(self):
        land = np.zeros((40, 100), np.float32)
        land[:, :50] = 1
        reach = territory.coastal(land, 2.0)
        self.assertEqual(reach[20, 20], 1.0)                               # land
        self.assertEqual(reach[20, 55], 1.0)                               # just off the coast
        self.assertTrue(0.3 < reach[20, 80] < 0.95)                        # 15.5 world units off it: fading
        self.assertEqual(reach[20, 95], 0.0)                               # open sea

    def test_where_one_zones_frame_ends_the_next_takes_over(self):
        land = np.ones((100, 200), np.float32)
        a, b = framed_zone((0, 0, 120, 100), (60, 100)), framed_zone((80, 0, 200, 100), (170, 190))
        (cover_a, weight_a), (cover_b, weight_b) = territory.territories(
            [a, b], np.zeros((100, 200), np.float32), land, 4.0, 1)
        self.assertAlmostEqual(float(cover_a[50, 80]), 1.0, places=3)      # its own land
        self.assertGreater(cover_a[50, 30], 0.9)                           # the land round it no other reaches
        self.assertLessEqual(cover_a[50, 110] + cover_b[50, 30], 1.0001)   # shared, never more than whole
        # At A's frame its painting is gone: B has the place whole, though A's own land is nearer.
        self.assertGreater(cover_b[50, 117 - 80], 0.95)
        self.assertLess(cover_a[50, 117], 0.05)
        # Off its own land, B's painting counts for ROUND of its cover (against a city, say), not for a weight too
        # small to count; on its own land in full.
        self.assertAlmostEqual(float(weight_b[50, 117 - 80] / cover_b[50, 117 - 80]), territory.ROUND, places=4)
        self.assertGreaterEqual(float(weight_b[50, 180 - 80]), float(cover_b[50, 180 - 80]))

    def test_the_zone_whose_own_land_is_nearer_has_the_land_between(self):
        land = np.ones((100, 200), np.float32)
        a, b = framed_zone((0, 0, 200, 100), (10, 50)), framed_zone((0, 0, 200, 100), (150, 190))
        (cover_a, _), (cover_b, _) = territory.territories([a, b], np.zeros((100, 200), np.float32), land, 4.0, 1)
        self.assertGreater(cover_a[50, 75], 0.9)
        self.assertLess(cover_b[50, 75], 0.1)
        self.assertGreater(cover_b[50, 125], 0.9)

    def test_the_hand_over_between_two_zones_is_as_wide_as_its_world_units(self):
        def band(unit):
            land = np.ones((100, 200), np.float32)
            zones = [framed_zone((0, 0, 200, 100), (10, 50), unit), framed_zone((0, 0, 200, 100), (150, 190), unit)]
            (cover, _), _ = territory.territories(zones, np.zeros(land.shape, np.float32), land, unit, 1)
            row = cover[50, 60:140]                                          # between their own lands
            return int(((row > 0.1) & (row < 0.9)).sum())
        # Shared by how much nearer, over TERR_BLEND (3 world units): from 90 % to 10 % of the place while that goes
        # from -3 ln 9 to 3 ln 9 world units, which is 3 ln 9 of them across, as each step brings one nearer by two.
        self.assertAlmostEqual(band(2.0), 3 * np.log(9) * 2, delta=2)
        self.assertAlmostEqual(band(4.0), 3 * np.log(9) * 4, delta=2)

    def test_on_its_own_land_a_zone_counts_more_the_deeper_inside_in_world_units(self):
        land = np.ones((100, 120), np.float32)
        for unit in (2.0, 4.0):
            (cover, weight), = territory.territories([framed_zone((0, 0, 120, 100), (10, 50), unit)],
                                                     np.zeros(land.shape, np.float32), land, 4.0, 1)
            # 20 pixels from the edge of its own land, OWN_BLEND being one world unit.
            self.assertAlmostEqual(float(weight[50, 30] / cover[50, 30]), np.exp(20 / unit), delta=np.exp(20 / unit) * 0.01)

    def test_a_coarser_grid_shares_the_same_way(self):
        def covers(factor):
            land = np.ones((100 // factor, 200 // factor), np.float32)
            zones = [framed_zone((0, 0, 120, 100), (60, 100)), framed_zone((80, 0, 200, 100), (170, 190))]
            return territory.territories(zones, np.zeros(land.shape, np.float32), land, 4.0 / factor, factor)
        for (fine, _), (coarse, _) in zip(covers(1), covers(2)):
            self.assertLess(float(np.abs(fine - coarse)[10:-10, 10:-10].mean()), 0.03)

    def test_a_zone_fading_out_at_its_frame_leaves_the_place_to_the_next_not_to_the_ground(self):
        land = np.ones((100, 200), np.float32)
        a, b = framed_zone((0, 0, 120, 100), (60, 100)), framed_zone((80, 0, 200, 100), (170, 190))
        (cover_a, _), (cover_b, _) = territory.territories([a, b], np.zeros((100, 200), np.float32), land, 4.0, 1)
        # Near A's frame, A's own land the nearer: A shows only as much as its fading painting can, B the rest.
        self.assertLess(cover_a[50, 112], 0.5)
        self.assertGreater(cover_a[50, 112] + cover_b[50, 112 - 80], 0.97)

    def test_two_zones_each_showing_part_of_a_place_are_not_drawn_one_over_the_other(self):
        laid = [(None, (np.s_[0:1, 0:2], np.s_[0:1, 0:2]))] * 2
        avail = [np.full((1, 2), 0.5, np.float32)] * 2
        claims = [np.array([[0.5, 0.25]], np.float32), np.array([[0.02, 0.25]], np.float32)]
        a, b = territory.share(laid, avail, claims, (1, 2))
        self.assertTrue(np.allclose(a + b, 0.5, atol=1e-5))                # as much as the most available, no more
        self.assertGreater(a[0, 0], 0.45)                                   # nearly all the nearer one's
        self.assertTrue(np.allclose([a[0, 1], b[0, 1]], 0.25, atol=1e-5))   # equal claims, equal shares

    def test_a_city_outweighs_the_painting_round_a_zone_not_its_own_land(self):
        land = np.ones((100, 120), np.float32)
        (cover, weight), = territory.territories([framed_zone((0, 0, 120, 100), (10, 50))], np.zeros((100, 120), np.float32),
                                                 land, 4.0, 1)
        city = build_world.CITY                     # a city's weight where it covers whole
        self.assertLess(float(weight[50, 80]), city * cover[50, 80])        # its painting round it: the city's
        self.assertGreater(float(weight[50, 30]), city * 10)                # its own land: its own

    def test_the_land_round_a_zone_gives_way_to_a_city(self):
        land = np.ones((100, 120), np.float32)
        others = np.zeros((100, 120), np.float32)
        others[:, 80:] = 1
        (cover, _), = territory.territories([framed_zone((0, 0, 120, 100), (10, 50))], others, land, 4.0, 1)
        self.assertGreater(cover[50, 70], 0.9)
        self.assertLess(cover[50, 100], 0.01)

    def test_where_two_zones_own_land_overlap_the_deeper_has_it(self):
        land = np.ones((100, 220), np.float32)
        a, b = framed_zone((0, 0, 120, 100), (10, 110)), framed_zone((100, 0, 220, 100), (100, 210))
        (_, weight_a), (_, weight_b) = territory.territories([a, b], np.zeros((100, 220), np.float32), land, 4.0, 1)
        self.assertGreater(weight_a[50, 101], weight_b[50, 1] * 3)         # A's own land runs deep there
        self.assertGreater(weight_b[50, 9], weight_a[50, 109] * 3)         # and B's there

    def test_the_reach_to_sea_given_is_the_one_used(self):
        zone, land = coast_zone((10, 50))
        others = np.zeros(land.shape, np.float32)
        (alone, _), = territory.territories([zone], others, land, 4.0, 1)
        (given, _), = territory.territories([zone], others, land, 4.0, 1, territory.coastal(land, 4.0))
        np.testing.assert_array_equal(given, alone)
        (none, _), = territory.territories([zone], others, land, 4.0, 1, np.zeros(land.shape, np.float32))
        self.assertGreater(alone[120, 229], 0.9)                           # 7.5 world units off the coast
        self.assertLess(none[120, 229], 0.01)                              # with no reach to sea, none of it

    def test_a_zone_running_off_the_grid_shares_as_if_it_were_whole(self):
        land = np.ones((100, 200), np.float32)
        a, b = framed_zone((-40, 0, 120, 100), (60, 100)), framed_zone((80, 0, 200, 100), (170, 190))
        (cover_a, _), (cover_b, _) = territory.territories([a, b], np.zeros((100, 200), np.float32), land, 4.0, 1)
        self.assertGreater(cover_a[50, 40 + 30], 0.9)                         # the land round it, on the grid
        self.assertGreater(cover_b[50, 117 - 80], 0.95)                        # at its frame B takes over
        self.assertLess(cover_a[50, 40 + 117], 0.05)

    def test_a_layer_counts_its_weight_and_a_city_gives_way(self):
        picture = Image.new("RGB", (300, 200), LAND)
        cover = np.ones((200, 300), np.float32)
        zone = build_world.Layer(picture, (0, 0, 300, 200), 0, 1, through=cover, weight=cover * 5)
        self.assertAlmostEqual(float(zone.weight[100, 150]), 5.0, places=3)
        reach = Image.new("L", (300, 200), 255)
        reach.paste(0, (220, 0, 300, 200))
        city = build_world.Layer(picture, (0, 0, 300, 200), 0.16, 3, land=Image.new("L", (300, 200), 0), reach=reach)
        self.assertGreater(city.cover[100, 150], 0.9)
        self.assertEqual(city.cover[100, 250], 0.0)                         # not out to sea
        self.assertLess(city.weight[100, 150], zone.weight[100, 150] * 0.05)   # on a zone's own land, the zone's

    def test_open_sea_reaches_the_frame_and_a_lake_does_not(self):
        base = Image.new("RGB", (400, 300), LAND)
        pen = ImageDraw.Draw(base)
        pen.rectangle((330, 0, 399, 299), fill=SEA)                        # the sea, out to the frame
        pen.ellipse((135, 135, 165, 165), fill=SEA)                        # a lake
        drawn = base.copy()
        ImageDraw.Draw(drawn).rectangle((300, 0, 329, 299), fill=SEA)       # its shallows, pale once explored
        ImageDraw.Draw(drawn).rectangle((0, 0, 60, 299), fill=SEA)          # pale, but joined to no open sea
        own = np.zeros((300, 400), bool)
        own[100:200, 200:280] = True
        frame = np.zeros((300, 400), np.float32)
        frame[8:-8, 8:-8] = 1
        sea = ground.zone_sea(base, drawn, own, frame)
        self.assertTrue(sea[150, 380])
        self.assertTrue(sea[150, 310])                                      # grown to its coast
        self.assertFalse(sea[150, 290])
        self.assertFalse(sea[150, 150])
        self.assertFalse(sea[150, 30])


class Version(unittest.TestCase):
    def test_it_changes_with_a_tile_and_only_then(self):
        with tempfile.TemporaryDirectory() as folder:
            tiles = Path(folder)
            (tiles / "0" / "0").mkdir(parents=True)
            (tiles / "0" / "0" / "0.webp").write_bytes(b"one")
            (tiles / "1" / "0").mkdir(parents=True)
            (tiles / "1" / "0" / "1.webp").write_bytes(b"two")
            first = build_world.version(tiles)
            self.assertEqual(build_world.version(tiles), first)
            (tiles / "1" / "0" / "1.webp").write_bytes(b"three")
            self.assertNotEqual(build_world.version(tiles), first)
            (tiles / "1" / "0" / "1.webp").write_bytes(b"two")
            self.assertEqual(build_world.version(tiles), first)
            (tiles / "1" / "0" / "1.webp").rename(tiles / "1" / "0" / "2.webp")      # a tile moved is another
            self.assertNotEqual(build_world.version(tiles), first)


class Unzoned(unittest.TestCase):
    def test_its_land_grows_from_its_points_to_its_coast(self):
        picture = drawn((400, 300), [(60, 60, 200, 240), (260, 80, 360, 200)])
        land = ground.seeded_land(picture, [(130, 150)])
        self.assertTrue(land[150, 130])
        self.assertTrue(land[150, 66])                                      # out to its coast
        self.assertFalse(land[150, 40])
        self.assertFalse(land[140, 310])                                    # an island with no point is not its land

    def test_it_fades_in_from_its_frame_and_leaves_out_its_corners(self):
        frame = build_world.framed(1002, 668)
        self.assertEqual(frame[334, 10], 0.0)
        self.assertEqual(frame[334, 501], 1.0)
        self.assertGreater(frame[334, 100], 0.0)
        self.assertLess(frame[334, 100], 1.0)
        self.assertEqual(frame[100, 100], 0.0)                              # a knot of the frame
        self.assertGreater(frame[100, 200], 0.0)

    def test_it_shows_its_land_and_shallows_never_a_zones_own_land(self):
        art = drawn((200, 120), [(40, 20, 160, 100)])
        land = np.zeros((120, 200), np.float32)
        land[20:100, 40:160] = 1
        frame = np.ones((120, 200), np.float32)
        own = np.zeros((40, 60), np.float32)                                # a canvas QUARTER times smaller
        own[:, 45:] = 1                                                     # a zone's own land, to the east
        layer, drawn_ = build_world.unzoned_layer(art, (0, 0, 200, 120), land, frame, own)
        self.assertAlmostEqual(float(layer.cover[60, 60]), 1.0, places=3)   # its land
        self.assertAlmostEqual(float(layer.cover[60, 20]), 1.0, places=3)   # its shallows
        self.assertEqual(float(layer.cover[60, 195]), 0.0)                  # the zone's
        self.assertEqual(drawn_.shape, (40, 60))
        self.assertGreater(drawn_[15, 15], 0.99)
        self.assertEqual(drawn_[35, 55], 0.0)                               # past its box
        self.assertAlmostEqual(float(layer.weight[60, 60]), float(layer.cover[60, 60]) * territory.ROUND, places=5)

    def test_a_piece_is_laid_over_as_far_as_its_alpha_goes(self):
        into = np.full((10, 10), 0.5, np.float32)
        piece, alpha = np.ones((8, 8), np.float32), np.zeros((8, 8), np.float32)
        alpha[:, 4:] = 1
        build_world.place(into, piece, (0, 0, 8, 8), alpha=alpha, factor=1)
        self.assertAlmostEqual(float(into[3, 1]), 0.5)
        self.assertAlmostEqual(float(into[3, 6]), 1.0)
        self.assertAlmostEqual(float(into[9, 9]), 0.5)                      # past it

class Apart(unittest.TestCase):
    """Zéphras, drawn apart from the canvas, and the airships that reach it."""

    def tables(self):
        tables = Tables()
        rows = tables.rows
        rows["UiMap"].append({"ID": "2521", "Type": build_world.ZONE, "ParentUiMapID": str(build_world.AZEROTH), "Name_lang": "Isle"})
        rows["UiMapXMapArt"].append({"UiMapID": "2521", "UiMapArtID": "200", "PhaseID": "0"})
        rows["UiMapArt"].append({"ID": "200", "UiMapArtStyleID": "1"})
        # 4000 yards north to south (x), 6000 west to east (y), as its picture's 1002 by 668.
        rows["UiMapAssignment"].append({"UiMapID": "2521", "MapID": "2991", "UiMin_0": "0", "UiMin_1": "0", "UiMax_0": "1",
                                        "UiMax_1": "1", "Region_0": "1000", "Region_1": "-1000", "Region_3": "5000", "Region_4": "5000"})
        node = lambda path, world, x, y, delay: {"PathID": str(path), "ContinentID": str(world), "Loc_0": str(x),
                                                 "Loc_1": str(y), "Loc_2": "600", "Delay": str(delay)}
        rows["TaxiPathNode"] = [node(11398, 1, 6000, 1000, 30), node(11398, 1, 6100, 1100, 0), node(11398, 2991, 2000, 4000, 0),
                                node(11398, 2991, 1500, 3000, 25), node(11457, 1, -2000, 0, 40), node(11457, 2991, 1600, 3500, 25),
                                node(9999, 1, 0, 0, 10)]
        return tables

    def world(self):
        world = build_world.World(self.tables())
        world.tiles[200] = []                     # its picture blank: what is tested is where it goes
        # Squares of its minimap, on row 26 (x from 3200 down to 2667 yards): column 22 (y from 5333 to 4800), which
        # lies partly west of the isle's picture, column 23 (y from 4800 to 4267), each showing the void, black, on
        # its west half and ground, dark, on its east half, and column 24, which the game's files do not have.
        square = Image.new("RGB", (64, 64), (130, 40, 40))
        square.paste((0, 0, 0), (0, 0, 32, 64))
        self.folder = tempfile.TemporaryDirectory()
        path = Path(self.folder.name) / "square.png"
        square.save(path)
        world.minimap = lambda game_world: {(22, 26): 7, (23, 26): 8, (24, 26): 9} if game_world == 2991 else {}
        world.data.texture = lambda file_id: self.refuse(file_id) or path
        return world

    def refuse(self, file_id):
        if file_id == 9:                          # a square the game's files do not have
            raise LookupError(file_id)

    def tearDown(self):
        if hasattr(self, "folder"):
            self.folder.cleanup()

    def test_its_land_is_where_its_minimap_shows_ground(self):
        world = self.world()
        _, land, _, pixel = build_world.apart(world, 2521, 2991)
        across = lambda y: round(pixel(3000, y)[0])
        down = round(pixel(2933, 0)[1])                                     # the middle of row 26
        self.assertGreater(land.getpixel((across(4900), down)), 250)        # column 22's ground, its void off the picture
        self.assertLess(land.getpixel((across(4650), down)), 5)             # column 23's void
        self.assertGreater(land.getpixel((across(4400), down)), 250)        # its ground
        self.assertEqual(land.getpixel((across(4000), down)), 0)            # column 24: refused, left out
        self.assertEqual(land.getpixel((across(4900), round(pixel(4500, 0)[1]))), 0)   # no row 25 there

    def test_without_an_install_its_minimap_is_not_read(self):
        world = self.world()
        world.minimap = None                      # (would fail if called)
        self.assertIsNone(build_world.apart(world, 2521, 2991, with_ground=False)[1])

    def test_its_closest_zoom_lays_its_minimap_where_its_squares_are(self):
        world = self.world()
        picture, land, yards, pixel = build_world.apart(world, 2521, 2991)
        with tempfile.TemporaryDirectory() as folder:
            written = build_world.cut_deep(world, picture, land, Path(folder), 4, {2991: yards})
            x, y = round(pixel(2933, 4400)[0]), round(pixel(2933, 4400)[1])   # column 23's ground
            half = build_world.TILE // 2
            self.assertIn(f"{x // half}/{y // half}", written)
            tile = Image.open(Path(folder) / "4" / str(x // half) / f"{y // half}.webp").convert("RGB")
            red, green, _ = tile.getpixel(((x % half) * 2, (y % half) * 2))
            self.assertGreater(red - green, 60)                             # the minimap's colour, over the blank picture

    def test_its_closest_zoom_comes_out_the_same_from_several_processes(self):
        world = self.world()
        picture, _, yards, _ = build_world.apart(world, 2521, 2991)
        land = Image.new("L", picture.size, 255)                            # (land everywhere: tiles in every run)
        with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two, \
                mock.patch.object(build_world.os, "cpu_count", lambda: 8), \
                mock.patch.object(build_world, "_deep_columns", wraps=build_world._deep_columns) as runs:
            alone = build_world.cut_deep(world, picture, land, Path(one), 4, {2991: yards}, workers=1)
            shared = build_world.cut_deep(world, picture, land, Path(two), 4, {2991: yards}, workers=3)
            self.assertEqual(runs.call_count, 1)                            # (the forked processes' calls not counted)
            self.assertEqual(len(alone), 11 * 7)
            self.assertEqual(shared, alone)
            for tile in alone:
                self.assertEqual((Path(one) / "4" / f"{tile}.webp").read_bytes(), (Path(two) / "4" / f"{tile}.webp").read_bytes())

    def test_an_empty_picture_has_no_closest_zoom(self):
        world = self.world()
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(build_world.cut_deep(world, Image.new("RGB", (0, 10)), Image.new("L", (0, 10)), Path(folder),
                                                  4, {2991: lambda px, py: (px, py)}, workers=3), [])

    def test_a_run_that_fails_fails_the_closest_zoom(self):
        world = self.world()
        picture, _, yards, _ = build_world.apart(world, 2521, 2991)
        land = Image.new("L", picture.size, 255)
        real = build_world._deep_columns
        def failing(job, columns):
            if 0 in columns:
                time.sleep(4)                                               # the first run, slow
            if build_world.TILE // 2 * 10 in columns:
                raise OSError("a full disk")                                # the last, failing at once
            return real(job, columns)
        started = time.monotonic()
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(build_world.os, "cpu_count", lambda: 8), \
                mock.patch.object(build_world, "_deep_columns", failing), self.assertRaises(OSError):
            build_world.cut_deep(world, picture, land, Path(folder), 4, {2991: yards}, workers=3)
        self.assertLess(time.monotonic() - started, 2)                      # not after the slow run
        self.assertIsNone(build_world._DEEP)

    def test_its_picture_is_drawn_at_the_canvass_scale_north_up(self):
        world = self.world()
        picture, land, yards, pixel = build_world.apart(world, 2521, 2991)
        self.assertEqual(picture.size, (round(6000 * build_world.SCALE), round(4000 * build_world.SCALE)))
        self.assertEqual(land.size, picture.size)
        self.assertEqual(yards(0, 0), (5000, 5000))                         # north-west: x and y at their most
        self.assertEqual(yards(*picture.size), (1000, -1000))
        for x, y in ((3000, 2000), (1200, 4800)):
            self.assertTrue(np.allclose(yards(*pixel(x, y)), (x, y)))

    def test_an_airship_path_the_tables_no_longer_have_is_told(self):
        world = self.world()
        self.assertEqual(build_world.stops(world, 11398), (1, (6000.0, 1000.0), 2521, (1500.0, 3000.0)))
        with self.assertRaises(LookupError):
            build_world.stops(world, 9999)                                  # a stop on a continent only
        with self.assertRaises(LookupError):
            build_world.stops(world, 12345)

    def test_an_airships_ends_are_its_stops_on_a_continent_and_on_the_map_apart(self):
        world = self.world()
        _, _, _, pixel = build_world.apart(world, 2521, 2991)
        ends = build_world.docks(world, {2991: pixel})
        self.assertEqual(len(ends), 2)
        self.assertEqual(ends[0]["world"], world.box(1, (6000, 1000, 6000, 1000))[:2])
        self.assertEqual(ends[0]["at"], pixel(1500, 3000))                  # where it waits, not where it passes
        self.assertEqual(ends[1]["world"], world.box(1, (-2000, 0, -2000, 0))[:2])
        self.assertEqual({end["apart"] for end in ends}, {2521})
        self.assertEqual([end["zone"] for end in ends], [1416, 1412])


class Placing(unittest.TestCase):
    def test_a_place_in_yards_has_its_pixel_north_west_at_the_top_left(self):
        world = build_world.World(Tables())     # 20000 yards north to south, 10000 west to east, on the left half
        self.assertEqual((world.width, world.height), (4400, 2933))
        left, top, right, bottom = world.box(1, (9000, 4000, 10000, 5000))     # its northmost, westmost 1000 yards
        self.assertAlmostEqual(left, 0)
        self.assertAlmostEqual(top, 0)
        self.assertAlmostEqual(right, 220)
        self.assertAlmostEqual(bottom, 2933 / 20)
        x, y = world.yards(1, right, bottom)
        self.assertAlmostEqual(x, 9000)
        self.assertAlmostEqual(y, 4000)

    def test_the_minimaps_squares_are_read_by_column_and_row(self):
        tables = Tables()
        tables.rows["Map"] = [{"ID": "1", "WdtFileDataID": "5"}]
        main, maid, n = bytearray(64 * 64 * 8), bytearray(64 * 64 * 32), 26 * 64 + 22
        struct.pack_into("<I", main, n * 8, 1)
        struct.pack_into("<I", maid, n * 32 + 28, 777)
        struct.pack_into("<I", maid, 5 * 32 + 28, 778)                          # named, but with no terrain
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "wdt"
            path.write_bytes(b"NIAM" + struct.pack("<I", len(main)) + main + b"DIAM" + struct.pack("<I", len(maid)) + maid)
            tables.texture = lambda file_id: path
            self.assertEqual(build_world.World(tables).minimap(1), {(22, 26): 777})

    def test_a_maps_tiles_lie_by_column_across_and_row_down(self):
        tables = Tables()
        with tempfile.TemporaryDirectory() as folder:
            for file_id, colour in (("1", (200, 0, 0)), ("2", (0, 0, 200))):
                Image.new("RGB", (build_world.GRID, build_world.GRID), colour).save(Path(folder) / f"{file_id}.png")
            tables.texture = lambda file_id: Path(folder) / f"{file_id}.png"
            into = Image.new("RGBA", (2 * build_world.GRID, 2 * build_world.GRID))
            build_world.World(tables)._paste(into, [{"FileDataID": "1", "ColIndex": "1", "RowIndex": "0"},
                                                    {"FileDataID": "2", "ColIndex": "0", "RowIndex": "1"}],
                                             *into.size)
            g = build_world.GRID
            self.assertEqual(into.getpixel((g + 5, 5)), (200, 0, 0, 255))     # second column, first row
            self.assertEqual(into.getpixel((5, g + 5)), (0, 0, 200, 255))
            self.assertEqual(into.getpixel((5, 5))[3], 0)

    def test_a_mask_is_laid_at_its_box_on_the_coarser_canvas(self):
        into = np.zeros((50, 50), np.float32)
        into[30:40, 30:40] = 0.5
        build_world.place(into, np.ones((20, 40), np.float32), (40, 20, 80, 40), factor=2)
        self.assertAlmostEqual(float(into[15, 30]), 1.0)                       # (it covers 20 to 40 across, 10 to 20 down)
        for row, column in ((9, 30), (20, 30), (15, 19), (15, 40)):            # just above it, below, west and east
            self.assertEqual(into[row, column], 0.0)
        for row, column in ((10, 30), (19, 30), (15, 20), (15, 39)):           # its own edges
            self.assertAlmostEqual(float(into[row, column]), 1.0)
        build_world.place(into, np.zeros((40, 40), np.float32), (120, 120, 160, 160), np.full((40, 40), 0.5), factor=4)
        self.assertAlmostEqual(float(into[35, 35]), 0.25)                      # over it as far as its alpha goes


class Mixing(unittest.TestCase):
    def test_layers_show_by_their_weight_over_the_base_in_every_band(self):
        self.assertEqual(build_world.BAND, 512)                               # (the rows below are around its first edge)
        base = Image.new("RGB", (40, 1100), (10, 10, 10))
        ones = np.ones((20, 20), np.float32)
        a = build_world.Layer(Image.new("RGB", (20, 20), (200, 0, 0)), (10, 600, 30, 620), 0, 1, through=ones,
                              weight=ones * 3, land=Image.new("L", (20, 20), 255))
        b = build_world.Layer(Image.new("RGB", (20, 20), (0, 0, 200)), (20, 600, 40, 620), 0, 1, through=ones * 0.5,
                              weight=ones)
        c = build_world.Layer(Image.new("RGB", (20, 20), (0, 200, 0)), (10, 502, 30, 522), 0, 1, through=ones, weight=ones)
        d = build_world.Layer(Image.new("RGB", (20, 20), (0, 201, 0)), (10, 700, 30, 720), 0, 1, through=ones * 0.5,
                              weight=ones)
        out, land = build_world.shared(base, [a, b, c, d])
        self.assertEqual(out.getpixel((15, 710)), (5, 106, 5))                # 105.5, rounded
        self.assertEqual(out.getpixel((5, 610)), (10, 10, 10))
        self.assertEqual(out.getpixel((15, 610)), (200, 0, 0))
        self.assertEqual(out.getpixel((25, 610)), (150, 0, 50))                # three parts to one
        self.assertEqual(out.getpixel((35, 610)), (5, 5, 105))                 # half covered: half the base
        self.assertEqual(out.getpixel((15, 98)), (10, 10, 10))                 # (610 less a band: a layer put in the
                                                                               # band's rows, not the canvas's, shows here)
        self.assertEqual(out.getpixel((15, 505)), (0, 200, 0))                 # a layer across two bands, in both
        self.assertEqual(out.getpixel((15, 518)), (0, 200, 0))
        self.assertEqual(out.getpixel((15, 524)), (10, 10, 10))
        self.assertGreater(land.getpixel((15, 610)), 200)
        self.assertEqual(land.getpixel((35, 610)), 0)


    def test_a_layer_running_off_the_canvas_is_laid_on_the_smaller_one_where_it_falls(self):
        colour, cover = np.zeros((10, 10, 3), np.float32), np.zeros((10, 10), np.float32)
        ones = np.ones((20, 20), np.float32)
        layer = build_world.Layer(Image.new("RGB", (20, 20), (200, 100, 0)), (-8, -8, 12, 12), 0, 1, through=ones)
        layer.small(colour, cover, 4)                                       # (-2 to 3 on the smaller canvas)
        np.testing.assert_allclose(cover[:3, :3], 1, atol=1e-5)
        np.testing.assert_allclose(colour[1, 1], (200, 100, 0), atol=0.01)
        self.assertEqual(float(cover[:, 3:].max()), 0.0)
        self.assertEqual(float(cover[3:].max()), 0.0)


class Cutting(unittest.TestCase):
    def test_far_out_the_far_picture_close_in_the_near_one(self):
        far, near = Image.new("RGB", (5000, 300), (200, 0, 0)), Image.new("RGB", (5000, 300), (0, 0, 200))
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(build_world.cut(far, near, Path(folder)), 5)
            count = lambda zoom: len(list((Path(folder) / str(zoom)).rglob("*.webp")))
            self.assertEqual([count(z) for z in range(6)], [1, 2, 3, 5, 10, 40])
            colour = lambda zoom: Image.open(Path(folder) / str(zoom) / "0" / "0.webp").convert("RGB").getpixel((5, 5))
            # Zoom 5 is 5000 pixels wide, at least NEAR: the near picture; zoom 1, 313: the far one; zoom 4, 2500,
            # between FAR and NEAR: both.
            self.assertLessEqual(build_world.NEAR, 5000)
            self.assertTrue(build_world.FAR < 2500 < build_world.NEAR)
            self.assertGreater(colour(5)[2], 180)
            self.assertLess(colour(5)[0], 20)
            self.assertGreater(colour(1)[0], 180)
            self.assertLess(colour(1)[2], 20)
            self.assertTrue(60 < colour(4)[0] < 140 and 60 < colour(4)[2] < 140)


def coast_zone(own, unit=4.0):
    """(a territory.Zone over a grid as fine as the canvas, 400 by 240, its own land the columns `own` (start, stop),
    its frame two pixels wide; that grid's land, its west half, the sea from column 200 on). Row 120 is 118 pixels
    from its frame, further than its sea fades in over (SEA_FEATHER, SHORE_FRAME)."""
    land = np.zeros((240, 400), np.float32)
    land[:, :200] = 1
    return framed_zone((0, 0, 400, 240), own, unit), land


class Coast(unittest.TestCase):
    def test_a_zones_painting_reaches_out_to_sea_only_near_the_coast(self):
        zone, land = coast_zone((10, 50))
        (cover, _), = territory.territories([zone], np.zeros(land.shape, np.float32), land, 4.0, 1)
        self.assertGreater(cover[120, 150], 0.9)                               # the land round it
        self.assertGreater(cover[120, 229], 0.9)                               # 7.5 world units off the coast
        self.assertLess(cover[120, 299], 0.01)                                 # 25 of them: open sea

    def test_its_own_sea_shows_off_its_own_coast_where_its_painting_gives_way(self):
        zone, land = coast_zone((150, 200))
        others = np.zeros(land.shape, np.float32)
        others[:, 200:] = 1                                                    # a city's map out over the water
        (cover, _), = territory.territories([zone], others, land, 4.0, 1)
        self.assertGreater(cover[120, 229], 0.9)                               # 7.5 world units off its own land
        self.assertLess(cover[120, 269], 0.01)                                 # 17.5 of them: no longer its own

    def test_its_painted_sea_fades_in_from_its_frame_and_its_land_does_not(self):
        zone, land = coast_zone((10, 50), unit=8.0)
        land[:, 200:300] = 1                                                   # the coast 99 pixels inside its frame
        (cover, _), = territory.territories([zone], np.zeros(land.shape, np.float32), land, 8.0, 1)
        # At sea, all of it near enough the coast (at most 11.5 world units off it), the cover rises with how far
        # inside the frame: at 38 pixels, as much as SEA_FEATHER (90 pixels) lets through, smooth(38 / 90).
        self.assertAlmostEqual(float(cover[120, 360]), 0.384, delta=0.03)
        self.assertLess(cover[120, 390], cover[120, 375])
        self.assertLess(cover[120, 375], cover[120, 360])
        self.assertLess(cover[120, 360], cover[120, 330])
        self.assertGreater(cover[120, 39], 0.99)                               # as far inside it, on land
        # Its own land does not fade in so, even where the grid has sea.
        zone, _ = coast_zone((340, 390), unit=8.0)
        (cover, _), = territory.territories([zone], np.zeros(land.shape, np.float32), land, 8.0, 1)
        self.assertGreater(cover[120, 360], 0.99)


class Shores(unittest.TestCase):
    def test_the_seas_hatching_is_not_land_though_it_touches_the_coast(self):
        picture = drawn((400, 300), [(80, 60, 240, 240)])
        pen = ImageDraw.Draw(picture)
        for y in range(100, 200, 4):                                           # brown strokes across the sea
            pen.rectangle((236, y, 320, y + 2), fill=LAND)
        owned = np.zeros((300, 400), bool)
        owned[140:160, 150:170] = True
        land = ground.land_of(picture, owned)
        self.assertGreater(land[150, 160], 0.9)
        self.assertLess(land[150, 290], 0.1)

    def test_near_the_zones_the_sea_takes_the_colour_they_paint_it(self):
        picture = drawn((300, 200), [(100, 50, 200, 150)])
        land = np.zeros((200, 300), np.float32)
        land[50:150, 100:200] = 1
        theirs = np.broadcast_to(np.array([40.0, 60.0, 140.0], np.float32), (200, 300, 3)).copy()
        cover = np.zeros((200, 300), np.float32)
        cover[30:170, 80:240] = 1
        field = ground.sea_field(picture, land, (theirs, cover))
        np.testing.assert_allclose(field[100, 225], theirs[0, 0], atol=6)
        np.testing.assert_allclose(ground.sea_field(picture, land)[100, 225], SEA, atol=6)

    def test_a_zones_open_sea_stops_at_its_own_land(self):
        base = Image.new("RGB", (400, 300), LAND)
        ImageDraw.Draw(base).rectangle((300, 0, 399, 299), fill=SEA)
        own = np.zeros((300, 400), bool)
        own[100:200, 250:320] = True                                           # its own land out into the sea
        frame = np.zeros((300, 400), np.float32)
        frame[8:-8, 8:-8] = 1
        sea = ground.zone_sea(base, base, own, frame)
        self.assertTrue(sea[50, 350])
        self.assertFalse(sea[150, 310])


class Owners(unittest.TestCase):
    def test_a_place_is_the_zone_counting_most_there_of_those_covering_it(self):
        ones = np.ones((40, 60), np.float32)
        west = build_world.Layer(Image.new("RGB", (60, 40)), (0, 0, 60, 40), 0, 1, through=ones, weight=ones * 2)
        fading = np.tile(np.linspace(1, 0, 40, dtype=np.float32), (40, 1))           # covers its west half
        east = build_world.Layer(Image.new("RGB", (40, 40)), (20, 0, 60, 40), 0, 1, through=fading, weight=fading * 9)
        same = build_world.Layer(Image.new("RGB", (60, 40)), (0, 0, 60, 40), 0, 1, through=ones, weight=ones * 2)
        away = build_world.Layer(Image.new("RGB", (20, 20)), (-40, 0, -20, 20), 0, 1, through=ones[:20, :20])
        edge = build_world.Layer(Image.new("RGB", (20, 20)), (70, -8, 90, 12), 0, 1, through=ones[:20, :20])
        who = build_world.owners([(1415, west), (1414, east), (1416, same), (1, away), (1417, edge)], (10, 20), {})
        self.assertEqual(int(who[5, 2]), 1415)                                   # west's: the first of two as much
        self.assertEqual(int(who[5, 6]), 1414)                                   # east's, counting more
        self.assertEqual(int(who[5, 9]), 1414)                                   # east covers just over COVERED
        self.assertEqual(int(who[5, 10]), 1415)                                  # ... and just under it
        self.assertEqual(int(who[5, 11]), 1415)                                  # east covers less than COVERED
        self.assertEqual(int(who[5, 15]), 0)                                     # no one's
        self.assertEqual(int(who[0, 18]), 1417)                                  # a picture partly off the canvas
        self.assertEqual(int(who[3, 18]), 0)                                     # (its part off it laid nowhere)
        self.assertNotIn(1, who)                                                 # one wholly off it, nowhere

    def test_a_city_has_its_box_less_its_edge_whoever_counts_more_there(self):
        ones = np.ones((40, 80), np.float32)
        zone = build_world.Layer(Image.new("RGB", (80, 40)), (0, 0, 80, 40), 0, 1, through=ones, weight=ones * 9)
        box = (21, 5, 71, 30)                                                    # a margin of 0.16 * 25 = 4 pixels
        who = build_world.owners([(1426, zone)], (10, 20), {1455: box})
        self.assertEqual(build_world.CITY_EDGE, 0.16)
        city = np.zeros((10, 20), bool)
        city[3:6, 7:16] = True                                                   # from pixel 25 and row 9 in, to
        np.testing.assert_array_equal(who == 1455, city)                         # pixel 67 and row 26: a cell only
        self.assertTrue((who[~city] == 1426).all())                              # partly inside is the zone's
        off = build_world.owners([], (10, 20), {1456: (-30, -30, 30, 30)})      # (one running off the canvas)
        self.assertEqual(int(off[0, 0]), 1456)
        self.assertEqual(int(off[9, 19]), 0)
        for gone in ((-100, -100, -10, -10), (-100, 0, 5, 50), (0, -100, 50, 5)):   # its inside off it: nowhere
            self.assertFalse(build_world.owners([], (10, 20), {1457: gone}).any())

    def test_world_json_gives_each_row_as_its_runs_taken_near_the_cells_middle(self):
        who = np.zeros((12, 12), np.int32)
        for offset in range(4):                                                  # each pixel of a cell its own zone
            who[offset::4, :] += 10 * (offset + 1)
            who[:, offset::4] += offset + 1
        rows = build_world.owner_rows(who, 16, 4)
        self.assertEqual(rows, [[33, 3]] * 3)                                    # the third pixel down and across
        who[:, 9:] = 7                                                           # (the last cell's middle is 10)
        self.assertEqual(build_world.owner_rows(who, 16, 4)[0], [33, 2, 7, 1])

    def test_a_cell_the_canvas_ends_inside_is_given_where_the_canvas_ends(self):
        who = np.arange(9 * 9, dtype=np.int32).reshape(9, 9)                    # (cells of 4 in 9: two and a piece)
        rows = build_world.owner_rows(who, 16, 4)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[2], [int(who[8, 2]), 1, int(who[8, 6]), 1, int(who[8, 8]), 1])
        self.assertTrue(all(sum(row[1::2]) == 3 for row in rows))

    def test_a_cell_must_be_a_whole_number_of_the_grids_pixels(self):
        with self.assertRaises(ValueError):
            build_world.owner_rows(np.zeros((4, 4), np.int32), 10, 4)


class Build(unittest.TestCase):
    def test_an_installs_build_is_its_products_active_version(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / ".build.info").write_text(
                "Branch!STRING:0|Active!DEC:1|Build Key!HEX:16|Version!STRING:0|Product!STRING:0\n"
                "eu|0|aa|1.60.1.70000|wowf\n"
                "eu|1|bb|1.15.8.60000|wow_classic_era\n"
                "eu|1|cc|1.60.1.71542|wowf\n", encoding="utf-8")
            self.assertEqual(gamedata.install_build(folder, "wowf"), "1.60.1.71542")
            self.assertEqual(gamedata.install_build(folder, "wow_classic_beta"), "1.60.1.71542")    # (its old name)
            with self.assertRaises(LookupError):
                gamedata.install_build(folder, "wow")

    def test_without_an_install_textures_are_kept_under_the_tables_build(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(gamedata.GameData(folder, build="1.2.3.4").textures, Path(folder) / "blp-1.2.3.4")

    def test_a_texture_written_halfway_leaves_no_piece(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "1.blp"
            with mock.patch.object(Path, "replace", side_effect=OSError("stopped")), self.assertRaises(OSError):
                gamedata._write(path, b"data")
            self.assertEqual(list(Path(folder).iterdir()), [])


class Unmatched(unittest.TestCase):
    """What the build places by hand, against stand-ins for the game's files that agree with it."""

    def world(self, nodes=None):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        tile = Path(folder.name) / "tile.png"
        Image.new("RGB", (build_world.GRID, build_world.GRID), LAND).save(tile)    # Gilneas's map, land all over
        islands = drawn((1002, 668), [(x - 8, y - 8, x + 8, y + 8) for x, y in ground.WORLD_ISLANDS])
        westfall = Image.new("RGB", (1002, 668), LAND)
        node = lambda path, world, delay: {"PathID": str(path), "ContinentID": str(world), "Loc_0": "0", "Loc_1": "0",
                                           "Delay": str(delay)}
        rows = nodes if nodes is not None else [node(path, w, 10) for path in build_world.AIRSHIPS for w in (1, 2991)]
        world = mock.Mock()
        world.picture = lambda ui_map, explored=True: islands if ui_map == build_world.AZEROTH else westfall
        docks = sorted(build_world.AIRSHIPS.values())
        world.zones = lambda continent: docks if continent == 1414 else []
        world.data.texture = lambda file_id: tile
        world.data.table = lambda name: rows
        return world

    def test_files_that_agree_raise_nothing(self):
        self.assertEqual(build_world.unmatched(self.world()), [])

    def test_each_thing_that_no_longer_agrees_is_named(self):
        world = self.world()
        with mock.patch.object(ground, "WORLD_ISLANDS", ground.WORLD_ISLANDS + ((40, 300),)), \
                mock.patch.object(build_world, "AIRSHIPS", {**build_world.AIRSHIPS, 1: 1416, 11457: 99999}), \
                mock.patch.object(ground, "SEA_PATCH", (600, 30, 700, 140)):
            wrong = build_world.unmatched(world)
        self.assertEqual(len(wrong), 4, wrong)
        for name in ("ground.WORLD_ISLANDS: (40, 300)", "ground.SEA_PATCH", "AIRSHIPS: airship path 1",
                     "zone 99999"):
            self.assertTrue(any(name in line for line in wrong), name)

    def test_a_table_whose_columns_changed_is_not_taken_for_a_path_gone(self):
        with self.assertRaises(KeyError):
            build_world.unmatched(self.world(nodes=[{"PathID": "11398"}]))


if __name__ == "__main__":
    unittest.main()
