"""The parts of the map build that need neither the game nor the network: python3 -I -m unittest discover -s tests"""
import struct, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).absolute().parent.parent / "tools" / "maps"))
import numpy as np
from scipy import ndimage
from PIL import Image, ImageDraw
import build_names
import build_world
import ground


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


class Territory(unittest.TestCase):
    def test_a_zone_is_whole_on_its_land_and_fades_past_it(self):
        land = Image.new("L", (300, 200), 0)
        ImageDraw.Draw(land).rectangle((100, 60, 200, 140), fill=255)
        whole, beyond, near = build_world.territory(land, 2.0)
        self.assertAlmostEqual(float(whole[100, 150]), 1.0, places=3)       # its own land
        self.assertGreater(float(whole[100, 202]), 0.5)                     # fading out past it
        self.assertEqual(float(whole[100, 210]), 0.0)
        self.assertAlmostEqual(float(beyond[100, 250]), 1.0, places=3)      # its painting of the rest, in from the frame
        self.assertEqual(float(beyond[100, 5]), 0.0)                        # never its burnt frame
        self.assertGreater(near[100, 210], near[100, 250])                  # nearer its own land, the stronger its claim
        self.assertAlmostEqual(float(near[100, 150]), 1.0, places=3)

    def test_a_zones_sea_shows_only_near_a_coast(self):
        land = np.zeros((40, 100), np.float32)
        land[:, :50] = 1
        reach = np.asarray(build_world.coastal(land, 1.0, (100, 40)))
        self.assertEqual(reach[20, 20], 255)                                # land
        self.assertEqual(reach[20, 55], 255)                                # just off the coast
        self.assertEqual(reach[20, 90], 0)                                  # open sea

    def test_a_zone_keeps_off_the_open_sea_and_a_city_gives_way(self):
        picture = Image.new("RGB", (300, 200), LAND)
        land = Image.new("L", (300, 200), 0)
        ImageDraw.Draw(land).rectangle((60, 40, 160, 160), fill=255)
        reach = Image.new("L", (300, 200), 255)
        reach.paste(0, (220, 0, 300, 200))                                  # the open sea, far from any coast
        zone = build_world.Layer(picture, (0, 0, 300, 200), 0.16, 3, land=land, unit=2.0, reach=reach)
        self.assertGreater(zone.cover[100, 200], 0.9)                       # its painting of the land round it
        self.assertEqual(zone.cover[100, 250], 0.0)                         # not the open sea
        city = build_world.Layer(picture, (0, 0, 300, 200), 0.16, 3, land=Image.new("L", (300, 200), 0), unit=2.0,
                                 reach=reach)
        self.assertLess(city.weight[100, 110], zone.weight[100, 110] * 0.05)   # on the zone's own land, the zone's
        self.assertGreater(city.cover[100, 110], 0.9)

    def test_open_sea_reaches_the_frame_and_a_lake_does_not(self):
        picture = Image.new("RGB", (400, 300), LAND)
        pen = ImageDraw.Draw(picture)
        pen.rectangle((330, 0, 399, 299), fill=SEA)                        # the sea, out to the frame
        pen.ellipse((135, 135, 165, 165), fill=SEA)                        # a lake
        own = np.zeros((300, 400), bool)
        own[100:200, 200:280] = True
        sea = ground.zone_sea(picture, own)
        self.assertTrue(sea[150, 380])
        self.assertTrue(sea[150, 310])                                      # grown back over the hatching to the coast
        self.assertFalse(sea[150, 150])
        self.assertFalse(sea[150, 270])                                     # never its own land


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
        layer, drawn_ = build_world.unzoned_layer(art, (0, 0, 200, 120), land, frame, own, (240, 160))
        self.assertAlmostEqual(float(layer.cover[60, 60]), 1.0, places=3)   # its land
        self.assertAlmostEqual(float(layer.cover[60, 20]), 1.0, places=3)   # its shallows
        self.assertEqual(float(layer.cover[60, 195]), 0.0)                  # the zone's
        self.assertEqual(drawn_.size, (240, 160))
        self.assertEqual(drawn_.getpixel((60, 60)), 255)
        self.assertEqual(drawn_.getpixel((230, 150)), 0)                    # past its box
        self.assertAlmostEqual(float(layer.weight[60, 60]), build_world.OTHERS, places=5)

    def test_a_piece_is_laid_over_as_far_as_its_alpha_goes(self):
        into = np.full((10, 10), 0.5, np.float32)
        piece, alpha = np.ones((8, 8), np.float32), np.zeros((8, 8), np.float32)
        alpha[:, 4:] = 1
        build_world.place(into, piece, (0, 0, 8, 8), alpha=alpha, factor=1)
        self.assertAlmostEqual(float(into[3, 1]), 0.5)
        self.assertAlmostEqual(float(into[3, 6]), 1.0)
        self.assertAlmostEqual(float(into[9, 9]), 0.5)                      # past it


if __name__ == "__main__":
    unittest.main()
