"""The parts of the map build that need neither the game nor the network: python3 -I -m unittest discover -s tests"""
import struct, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).absolute().parent.parent / "tools" / "maps"))
import build_names
import build_world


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


if __name__ == "__main__":
    unittest.main()
