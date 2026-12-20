"""The game's own tables and textures, as the map build needs them, kept in a cache folder once read. Tables come
from wago.tools, which mirrors what the game client holds. Textures come from a game install when one is given (its
own language's art, and no load on the mirror, which refuses more than a hundred or so downloads in a row), else
from the mirror, in English. Nothing here is from uploads."""
import csv, os, sys, time, urllib.request
from pathlib import Path

BUILD = "1.60.1.70959"          # the Forever client the tables and textures are read from
LOCALE = "frFR"
SOURCE = "https://wago.tools"
AGENT = "rookieledger-map-build/1.0"
PAUSE = 0.05                    # seconds between two downloads: a mirror run by volunteers


class GameData:
    def __init__(self, cache, install=None, build=BUILD, locale=LOCALE, product="wowf"):
        """install: the `World of Warcraft` folder of a client in `locale`, to read textures from. Textures are kept
        per client build, the install's or else `build`: a map the game repaints keeps its file's id."""
        self.cache, self.build, self.locale, self.install = Path(cache), build, locale, None
        textures = f"blp-{build}"
        if install:
            os.environ["OPENMAP_LOCALE"] = locale   # the reader takes its language from there, when it is loaded
            import casc
            self.install = casc.Casc(str(install), product)
            installed = install_build(install, product)
            textures = f"blp-{installed}-{locale}"
            if installed != build:
                print(f"The install is build {installed}, the tables are read for {build} (gamedata.BUILD): a zone or "
                      "map changed between the two would be misplaced or missing.", file=sys.stderr)
        self.textures = self.cache / textures
        (self.cache / "db2").mkdir(parents=True, exist_ok=True)
        self.textures.mkdir(parents=True, exist_ok=True)

    def _get(self, url, path, least):
        if not path.exists() or path.stat().st_size < least:
            request = urllib.request.Request(url, headers={"User-Agent": AGENT})
            with urllib.request.urlopen(request, timeout=120) as response:
                data = response.read()
            # The mirror answers 200 with an empty or tiny body for a file it does not have.
            if len(data) < least:
                raise LookupError(f"{url}: {len(data)} bytes, not a file")
            _write(path, data)
            time.sleep(PAUSE)
        return path

    def table(self, name):
        """The rows of a client table, as dicts of strings. Kept per build: another build reads its own."""
        path = self._get(f"{SOURCE}/db2/{name}/csv?build={self.build}&locale={self.locale}",
                         self.cache / "db2" / f"{name}.{self.build}.{self.locale}.csv", 40)
        with open(path, encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))

    def texture(self, file_id):
        """The path of a texture (BLP), by the client's id of the file. LookupError when there is none."""
        path = self.textures / f"{int(file_id)}.blp"
        if self.install is None:
            return self._get(f"{SOURCE}/api/casc/{int(file_id)}?download&version={self.build}", path, 100)
        if not path.exists():
            try:
                _write(path, self.install.read(int(file_id)))
            except KeyError:
                raise LookupError(f"texture {file_id} is not in the install") from None
        return path


def install_build(install, product):
    """The client build of an install, as 1.60.1.71542: its .build.info's row of the product (casc.py's choice)."""
    import casc
    lines = (Path(install) / ".build.info").read_text(encoding="utf-8").splitlines()
    names = [h.split("!")[0] for h in lines[0].split("|")]
    rows = [dict(zip(names, line.split("|"))) for line in lines[1:]]
    for name in (product,) + casc.RENAMED.get(product, ()):
        for row in rows:
            if row.get("Product") == name and row.get("Active", "1") == "1" and row.get("Version"):
                return row["Version"]
    raise LookupError(f"no build of {product} in {install}/.build.info")


def _write(path, data):
    """Writes a file of the cache whole or not at all: a build stopped halfway leaves no piece of a file that would
    be taken for the file at the next one. (Each process its own piece: two of the map build's may write a file at
    once.)"""
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    try:
        part.write_bytes(data)
        part.replace(path)
    except BaseException:                   # (stopped halfway: its piece would never be written over again)
        part.unlink(missing_ok=True)
        raise
