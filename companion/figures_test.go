package main

import (
	"bytes"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"time"
)

// The site's document and the data file made from it are those of the tests of the read API and of the addon: the
// three parts are held to one example (tests/fixtures). Git may check them out with Windows' line ends; the app
// writes Unix ones, which the game reads as well.
func fixture(t *testing.T, name string) []byte {
	t.Helper()
	data, err := os.ReadFile(filepath.Join("..", "tests", "fixtures", name))
	if err != nil {
		t.Fatal(err)
	}
	return bytes.ReplaceAll(data, []byte("\r\n"), []byte("\n"))
}

// lootSite stands in for a site's read API: it gives the document with an ETag, and counts the questions.
type lootSite struct {
	body          []byte
	code          int // answered instead, when not 0
	asked, sent   int
	lastIfNoneTag string
}

func (l *lootSite) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if r.URL.Path != "/v1/loot" {
		w.WriteHeader(http.StatusUnauthorized) // the upload service's door, without a token
		return
	}
	l.asked++
	l.lastIfNoneTag = r.Header.Get("If-None-Match")
	if l.code != 0 {
		w.WriteHeader(l.code)
		return
	}
	if l.lastIfNoneTag == `W/"one"` {
		w.WriteHeader(http.StatusNotModified)
		return
	}
	l.sent++
	w.Header().Set("ETag", `W/"one"`)
	_, _ = w.Write(l.body)
}

// install makes a "World of Warcraft" folder whose RookieLedger addon is for the game versions given.
func install(t *testing.T, versions string) (root, addons string) {
	t.Helper()
	root = t.TempDir()
	addons = filepath.Join(root, flavor, "Interface", "AddOns")
	if err := os.MkdirAll(filepath.Join(addons, "RookieLedger"), 0o755); err != nil {
		t.Fatal(err)
	}
	toc := "## Interface: " + versions + "\r\n## Title: RookieLedger\r\n"
	if err := os.WriteFile(filepath.Join(addons, "RookieLedger", "RookieLedger.toc"), []byte(toc), 0o644); err != nil {
		t.Fatal(err)
	}
	return root, addons
}

func figuresSyncer(t *testing.T, loot *lootSite) (*syncer, *time.Time) {
	t.Helper()
	server := httptest.NewServer(loot)
	t.Cleanup(server.Close)
	clock := time.Now()
	s := newSyncer(server.URL+"/v1/ledger", &clock)
	s.figuresPath = filepath.Join(t.TempDir(), "figures.lua")
	return s, &clock
}

func TestTheDataFileIsMadeOfNumbersOnly(t *testing.T) {
	got, err := lootLua(fixture(t, "loot.json"), "https://rookieledger-api.21crypto.ch/v1/ledger")
	if err != nil {
		t.Fatal(err)
	}
	if want := fixture(t, "RookieLedger_Data/Data.lua"); string(got.lua) != string(want) {
		t.Fatalf("data file:\n%s\nwant:\n%s", got.lua, want)
	}
	if got.monsters != 2 || !got.updated.Equal(time.Date(2026, 11, 19, 22, 0, 0, 0, time.UTC)) {
		t.Fatalf("%d monsters, updated %v", got.monsters, got.updated)
	}

	// Anything but whole numbers where numbers go is refused: text from the site never reaches a file the game runs.
	for _, body := range []string{
		`{"creatures":[{"id":"1]=1 os.exit() x={","corpses":1,"drops":[]}]}`,
		`{"creatures":[{"id":1674,"corpses":1.5,"drops":[]}]}`,
		`{"creatures":[{"id":1674,"corpses":-1,"drops":[]}]}`,
		`{"creatures":[{"id":1674,"corpses":3,"drops":[2589,1]}]}`,
		`{"creatures":[{"id":1674,"corpses":3,"drops":[0,1,1]}]}`,
		`{"creatures":[{"id":1674,"corpses":3,"drops":[],"quest_drops":[2834,1,1]}]}`,
		`{"creatures":[{"id":99999999,"corpses":3}]}`,
		`<html>`,
	} {
		if _, err := lootLua([]byte(body), ""); err == nil {
			t.Errorf("taken: %s", body)
		}
	}
	// A name in the comment keeps only what a host name is made of.
	odd, err := lootLua([]byte(`{"updated_at":"x","creatures":[]}`), "https://evil.example\n--]]os.exit()/v1/ledger")
	if err != nil {
		t.Fatal(err)
	}
	line := regexp.MustCompile(`^(-- [ -~]*|RookieLedgerData = \{ format = 1, updated = \d+, creatures = \{|` +
		`\[\d+\]="[\d,:|]*",|\} \})$`)
	for _, l := range strings.Split(strings.TrimSuffix(string(odd.lua), "\n"), "\n") {
		if !line.MatchString(l) || strings.Contains(l, "os.exit") {
			t.Errorf("line %q", l)
		}
	}
}

func TestFiguresAreWrittenBesideTheAddonAndAskedForRarely(t *testing.T) {
	loot := &lootSite{body: fixture(t, "loot.json")}
	s, clock := figuresSyncer(t, loot)
	root, addons := install(t, "11507, 16001")
	s.pass([]string{root})
	data, err := os.ReadFile(filepath.Join(addons, dataAddon, dataFile))
	if err != nil {
		t.Fatal(err)
	}
	if want := strings.Replace(string(fixture(t, "RookieLedger_Data/Data.lua")), "rookieledger-api.21crypto.ch",
		plainName(s.url), 1); string(data) != want {
		t.Fatalf("data file:\n%s\nwant:\n%s", data, want)
	}
	toc, _ := os.ReadFile(filepath.Join(addons, dataAddon, dataAddon+".toc"))
	for _, want := range []string{"## Interface: 11507, 16001\n", "## Dependencies: RookieLedger\n",
		"## LoadOnDemand: 1\n", dataMark + "\n", "\n" + dataFile + "\n"} {
		if !strings.Contains(string(toc), want) {
			t.Errorf("toc without %q:\n%s", want, toc)
		}
	}
	if v := s.view(); v.Figures != 2 || v.FiguresNote != "" || figuresLine(v) != "2 monsters" {
		t.Fatalf("view: %+v", v)
	}

	// Within six hours, the site is not asked again; after them, it says nothing changed in a few bytes.
	*clock = clock.Add(time.Hour)
	s.pass([]string{root})
	if loot.asked != 1 {
		t.Fatalf("asked %d times", loot.asked)
	}
	*clock = clock.Add(lootEvery)
	s.pass([]string{root})
	if loot.asked != 2 || loot.sent != 1 || loot.lastIfNoneTag != `W/"one"` {
		t.Fatalf("asked %d, sent %d, with %q", loot.asked, loot.sent, loot.lastIfNoneTag)
	}

	// An addon manager that replaces the addons takes the folder away: it is there again at the next pass, without
	// asking the site.
	if err := os.RemoveAll(filepath.Join(addons, dataAddon)); err != nil {
		t.Fatal(err)
	}
	s.pass([]string{root})
	again, _ := os.ReadFile(filepath.Join(addons, dataAddon, dataFile))
	if string(again) != string(data) || loot.asked != 2 {
		t.Fatalf("asked %d, data file again:\n%s", loot.asked, again)
	}

	// The next run of the program writes what it kept, once the site says it is still the same.
	if err := os.RemoveAll(filepath.Join(addons, dataAddon)); err != nil {
		t.Fatal(err)
	}
	next := newSyncer(s.url, clock)
	next.st, next.figuresPath = s.st, s.figuresPath
	next.pass([]string{root})
	again, _ = os.ReadFile(filepath.Join(addons, dataAddon, dataFile))
	if string(again) != string(data) || loot.sent != 1 {
		t.Fatalf("sent %d, data file again:\n%s", loot.sent, again)
	}
}

func TestNewFiguresOfTheSameSizeReplaceTheOld(t *testing.T) {
	loot := &lootSite{body: fixture(t, "loot.json")}
	s, clock := figuresSyncer(t, loot)
	root, addons := install(t, "16001")
	s.pass([]string{root})
	// One more corpse and one fewer coin: another file, of the same length.
	loot.body = []byte(strings.Replace(strings.Replace(string(loot.body), `"corpses":10`, `"corpses":11`, 1),
		`"coin_total":60`, `"coin_total":52`, 1))
	*clock = clock.Add(lootEvery)
	s.st.change(func() { s.st.Loot.ETag = "" })
	s.pass([]string{root})
	data, _ := os.ReadFile(filepath.Join(addons, dataAddon, dataFile))
	if !strings.Contains(string(data), `[1674]="11,7|`) || len(data) != len(s.loot.lua) {
		t.Fatalf("data file:\n%s", data)
	}
}

func TestAnUploadIsFollowedByNewFigures(t *testing.T) {
	loot, uploads := &lootSite{body: fixture(t, "loot.json")}, &site{registered: true}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasPrefix(r.URL.Path, "/v1/ledger/") {
			uploads.ServeHTTP(w, r)
			return
		}
		loot.ServeHTTP(w, r)
	}))
	defer server.Close()
	clock := time.Now()
	s := newSyncer(server.URL+"/v1/ledger", &clock)
	root, _ := install(t, "16001")
	writeSaved(t, root, "ACCOUNT", saved(""))
	s.pass([]string{root})
	if uploads.uploads != 1 || loot.asked != 1 {
		t.Fatalf("%d upload(s), asked %d", uploads.uploads, loot.asked)
	}
	// A new game session two hours later: the pass that uploads it does not ask yet, the site has not counted it;
	// the next one does, long before the six hours are over.
	clock = clock.Add(2 * time.Hour)
	writeSaved(t, root, "ACCOUNT", saved(`["rev"] = 2,`))
	s.pass([]string{root})
	if uploads.uploads != 2 || loot.asked != 1 {
		t.Fatalf("%d upload(s), asked %d", uploads.uploads, loot.asked)
	}
	clock = clock.Add(time.Minute)
	s.pass([]string{root})
	if loot.asked != 2 {
		t.Fatalf("asked %d", loot.asked)
	}
}

func TestFiguresGoWhenSwitchedOffOrWithTheAddon(t *testing.T) {
	loot := &lootSite{body: fixture(t, "loot.json")}
	s, _ := figuresSyncer(t, loot)
	root, addons := install(t, "16001")
	s.pass([]string{root})
	folder := filepath.Join(addons, dataAddon)
	if _, err := os.Stat(folder); err != nil {
		t.Fatal(err)
	}
	s.st.change(func() { s.st.NoFigures = true })
	s.pass([]string{root})
	if _, err := os.Stat(folder); !os.IsNotExist(err) || s.view().FiguresNote != "off" || figuresLine(s.view()) != "Off" {
		t.Fatalf("still there (%v), view %+v", err, s.view())
	}
	s.st.change(func() { s.st.NoFigures = false })
	s.pass([]string{root})
	if _, err := os.Stat(filepath.Join(folder, dataFile)); err != nil || s.view().Figures != 2 {
		t.Fatalf("not back (%v), view %+v", err, s.view())
	}

	// RookieLedger taken out of the game: its figures follow it.
	if err := os.RemoveAll(filepath.Join(addons, "RookieLedger")); err != nil {
		t.Fatal(err)
	}
	s.pass([]string{root})
	if _, err := os.Stat(folder); !os.IsNotExist(err) {
		t.Fatal("still there without the addon")
	}

	// A folder of that name that this program did not write is another's: left alone, and not written into.
	install(t, "16001")
	if err := os.MkdirAll(folder, 0o755); err != nil {
		t.Fatal(err)
	}
	theirs := []byte("## Interface: 16001\n## Title: Someone's\n")
	_ = os.WriteFile(filepath.Join(folder, dataAddon+".toc"), theirs, 0o644)
	removeFigures([]string{root})
	if got, _ := os.ReadFile(filepath.Join(folder, dataAddon+".toc")); string(got) != string(theirs) {
		t.Fatal("another's folder was touched")
	}
}

func TestNoAddonNoQuestion(t *testing.T) {
	loot := &lootSite{body: fixture(t, "loot.json")}
	s, _ := figuresSyncer(t, loot)
	root := t.TempDir()
	_ = os.MkdirAll(filepath.Join(root, flavor, "Interface", "AddOns"), 0o755)
	s.pass([]string{root})
	if loot.asked != 0 {
		t.Fatalf("asked %d times with nowhere to write", loot.asked)
	}
}

func TestASiteWithoutFiguresTakesTheOldOnesAway(t *testing.T) {
	loot := &lootSite{body: fixture(t, "loot.json")}
	s, clock := figuresSyncer(t, loot)
	root, addons := install(t, "16001")
	s.pass([]string{root})
	loot.code = http.StatusNotFound // a server older than the figures
	*clock = clock.Add(lootEvery)
	s.pass([]string{root})
	if _, err := os.Stat(filepath.Join(addons, dataAddon)); !os.IsNotExist(err) {
		t.Fatal("the figures of before are still in the game")
	}
	if v := s.view(); v.FiguresNote != "figuresnone" || !strings.Contains(s.details(), text("dfiguresnone")) {
		t.Fatalf("view %+v", v)
	}
	*clock = clock.Add(lootEvery)
	s.pass([]string{root})
	if loot.asked != 2 {
		t.Fatalf("asked %d times within a day of a no", loot.asked)
	}

	// A site down is asked again within the hour, and what was written stays meanwhile.
	loot.code = 0
	*clock = clock.Add(lootNone)
	s.pass([]string{root})
	loot.code = http.StatusBadGateway
	*clock = clock.Add(lootEvery)
	s.pass([]string{root})
	*clock = clock.Add(lootRetry)
	s.pass([]string{root})
	if _, err := os.Stat(filepath.Join(addons, dataAddon, dataFile)); err != nil || loot.asked != 5 {
		t.Fatalf("asked %d times; %v", loot.asked, err)
	}
}

func TestAnUploadAddressOfAnotherShapeIsNotAskedForFigures(t *testing.T) {
	for upload, want := range map[string]string{
		"https://rookieledger-api.21crypto.ch/v1/ledger": "https://rookieledger-api.21crypto.ch/v1/loot",
		"https://example.org/ledger":                     "https://example.org/loot",
		"https://example.org/api/ledger/v1":              "",
	} {
		if got := lootURL(upload); got != want {
			t.Errorf("%s: %q, want %q", upload, got, want)
		}
	}
}
