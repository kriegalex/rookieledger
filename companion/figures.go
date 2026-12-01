package main

// Other players' figures for the addon's monster tooltip. The site's read API gives every kind of monster's loot in
// one document, /v1/loot, beside the upload address's /v1/ledger. This program writes it where the game loads it: a
// small addon of its own, RookieLedger_Data, beside RookieLedger in every install that has it. An addon cannot ask a
// site for anything; RookieLedger loads that one when the game starts or the interface is reloaded, so new figures
// show from the next login or /reload.
//
// What the site sends is read as numbers and written as numbers this program formats itself. No text of the site's
// goes into the file, which the game runs as code: a site that is not what it should be can send wrong figures, never
// a program.

import (
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
)

const (
	dataAddon    = "RookieLedger_Data"
	dataFile     = "Data.lua"
	dataMark     = "## X-Written-By: RookieLedgerSync" // in the toc: the folder is this program's to replace or remove
	lootFormat   = 1                                   // of the data file, which the addon checks
	lootEvery    = 6 * time.Hour                       // how often the site is asked for new figures
	lootSoon     = 30 * time.Second                    // after an upload: the next pass asks, once the site counts it
	lootRetry    = 30 * time.Minute                    // after no answer, or the site down
	lootNone     = 24 * time.Hour                      // after an answer that the site gives none
	maxLootBytes = 64 << 20
	maxLootRows  = 5_000_000 // numbers in the drops of every monster together
	maxGameID    = 9_999_999 // the site's own bound for an id of the game
	maxLootCount = 1 << 40
)

// lootState is what this installation remembers of the figures last written, with the data file itself kept beside
// the state (figures.lua): a folder an addon manager took away is written again without asking the site.
type lootState struct {
	Site     string    `json:"site,omitempty"`     // the upload address they came with
	ETag     string    `json:"etag,omitempty"`     // the site's name for that version of them
	Monsters int       `json:"monsters,omitempty"` // kinds of monster in them
	Updated  time.Time `json:"updated,omitzero"`   // the site's last upload they hold
}

// figures is the data file made from the site's document, and what the window says of it.
type figures struct {
	lua      []byte
	monsters int
	updated  time.Time
}

// lootURL is where the read API of the site that uploads go to gives the loot: "" for an address of another shape,
// which is then not asked.
func lootURL(upload string) string {
	if !strings.HasSuffix(upload, "/ledger") {
		return ""
	}
	return strings.TrimSuffix(upload, "/ledger") + "/loot"
}

type lootDocument struct {
	UpdatedAt string `json:"updated_at"`
	Creatures []struct {
		ID          int64   `json:"id"`
		Corpses     int64   `json:"corpses"`
		CoinCorpses int64   `json:"coin_corpses"`
		CoinTotal   int64   `json:"coin_total"`
		Drops       []int64 `json:"drops"`
		QuestDrops  []int64 `json:"quest_drops"`
	} `json:"creatures"`
}

var errLoot = errors.New("not the loot document")

// lootLua turns the site's document into the data file. Per kind of monster, one string:
//
//	"corpses,coin|item:times[:each],...|item:chances:drops,..."
//
// coin is the average copper of a corpse whose coin is known (0: never seen), times the corpses that held the item,
// each the quantity of it on average when it was there, in tenths, written only from 1.1 up; a quest item's chances
// are the corpses looted while a quest wanted it. The items come the most frequent first. The addon reads a monster's
// string when its tooltip shows: strings cost about their size in memory, tables of the same figures ten times that.
func lootLua(body []byte, from string) (figures, error) {
	var doc lootDocument
	if err := json.Unmarshal(body, &doc); err != nil {
		return figures{}, fmt.Errorf("%w: %v", errLoot, err)
	}
	id := func(n int64) bool { return n >= 1 && n <= maxGameID }
	count := func(n int64) bool { return n >= 0 && n <= maxLootCount }
	rows := 0
	for _, c := range doc.Creatures {
		rows += len(c.Drops) + len(c.QuestDrops)
		if !id(c.ID) || !count(c.Corpses) || !count(c.CoinCorpses) || !count(c.CoinTotal) || len(c.Drops)%3 != 0 ||
			len(c.QuestDrops)%4 != 0 || rows > maxLootRows {
			return figures{}, fmt.Errorf("%w: creature %d", errLoot, c.ID)
		}
		for i, n := range append(append([]int64{}, c.Drops...), c.QuestDrops...) {
			first := i%3 == 0 && i < len(c.Drops) || i >= len(c.Drops) && (i-len(c.Drops))%4 == 0
			if first && !id(n) || !first && !count(n) {
				return figures{}, fmt.Errorf("%w: creature %d", errLoot, c.ID)
			}
		}
	}
	updated, _ := time.Parse(time.RFC3339, doc.UpdatedAt)

	var b bytes.Buffer
	fmt.Fprintf(&b, "-- %s: other players' figures for RookieLedger's monster tooltip, written by RookieLedger Sync\n",
		dataAddon)
	fmt.Fprintf(&b, "-- from what %s gives. It is replaced whenever the site has new ones: an edit does not last.\n",
		plainName(from))
	fmt.Fprintf(&b, "RookieLedgerData = { format = %d, updated = %d, creatures = {\n", lootFormat, max(updated.Unix(), 0))
	seen, monsters := map[int64]bool{}, 0
	for _, c := range doc.Creatures {
		if seen[c.ID] || c.Corpses == 0 && len(c.QuestDrops) == 0 {
			continue
		}
		seen[c.ID], monsters = true, monsters+1
		type drop struct{ item, times, quantity int64 }
		var drops []drop
		for i := 0; i < len(c.Drops); i += 3 {
			if c.Drops[i+1] > 0 {
				drops = append(drops, drop{c.Drops[i], c.Drops[i+1], c.Drops[i+2]})
			}
		}
		sort.Slice(drops, func(i, j int) bool {
			if drops[i].times != drops[j].times {
				return drops[i].times > drops[j].times
			}
			return drops[i].item < drops[j].item
		})
		coin := int64(0)
		if c.CoinCorpses > 0 {
			coin = (c.CoinTotal + c.CoinCorpses/2) / c.CoinCorpses
		}
		fmt.Fprintf(&b, "[%d]=\"%d,%d|", c.ID, c.Corpses, coin)
		for i, d := range drops {
			if i > 0 {
				b.WriteByte(',')
			}
			b.WriteString(strconv.FormatInt(d.item, 10) + ":" + strconv.FormatInt(d.times, 10))
			if each := (d.quantity*10 + d.times/2) / d.times; each >= 11 {
				b.WriteString(":" + strconv.FormatInt(each, 10))
			}
		}
		b.WriteByte('|')
		for i := 0; i < len(c.QuestDrops); i += 4 {
			if i > 0 {
				b.WriteByte(',')
			}
			fmt.Fprintf(&b, "%d:%d:%d", c.QuestDrops[i], c.QuestDrops[i+1], c.QuestDrops[i+2])
		}
		b.WriteString("\",\n")
	}
	b.WriteString("} }\n")
	if updated.Unix() <= 0 {
		updated = time.Time{}
	}
	return figures{lua: b.Bytes(), monsters: monsters, updated: updated}, nil
}

// plainName is the site's name as a comment of the data file may hold it: letters, digits, dots, hyphens, a port.
func plainName(address string) string {
	u, err := url.Parse(address)
	if err != nil {
		return "the site"
	}
	host := strings.Map(func(r rune) rune {
		if r < 128 && (r >= 'a' && r <= 'z' || r >= 'A' && r <= 'Z' || r >= '0' && r <= '9' ||
			strings.ContainsRune(".-:", r)) {
			return r
		}
		return -1
	}, u.Host)
	if host == "" {
		return "the site"
	}
	return host
}

var interfaceRE = regexp.MustCompile(`(?m)^## Interface:[ \t]*([0-9][0-9, ]*?)[ \t]*\r?$`)

// addonInterface is the game version the RookieLedger addon of an AddOns folder is written for, as its toc says
// ("16001", or a list): the data addon says the same, or the game would hold it for out of date. "" when RookieLedger
// is not in that folder.
func addonInterface(addons string) string {
	toc, err := os.ReadFile(filepath.Join(addons, "RookieLedger", "RookieLedger.toc"))
	if err != nil {
		return ""
	}
	if m := interfaceRE.FindSubmatch(toc); m != nil {
		return string(m[1])
	}
	return ""
}

// dataToc is the toc of the data addon. RookieLedger loads it itself (LoadOnDemand): a game whose RookieLedger is
// older than the figures never runs it.
func dataToc(version string) []byte {
	return []byte("## Interface: " + version + "\n" +
		"## Title: RookieLedger Data\n" +
		"## Notes: Other players' figures for RookieLedger's monster tooltip, written by the RookieLedger Sync app. It replaces them when the site has new ones.\n" +
		"## Notes-frFR: Les chiffres des autres joueurs pour l'infobulle des monstres de RookieLedger, écrits par l'application RookieLedger Sync. Elle les remplace quand le site en a de nouveaux.\n" +
		"## Author: RookieLedger Sync\n" +
		"## Category-enUS: Professions\n" +
		"## Category-frFR: Métiers\n" +
		"## IconTexture: Interface\\AddOns\\RookieLedger\\Media\\Icon\n" +
		"## Dependencies: RookieLedger\n" +
		"## LoadOnDemand: 1\n" +
		dataMark + "\n\n" + dataFile + "\n")
}

var errNotOurs = errors.New(dataAddon + " is there, but was not written by this program")

// written is what this program last wrote to a file, or found there the same: while the file's size and time have
// not changed since, it is not read again to be compared.
type written struct {
	size int64
	mod  time.Time
	sum  [32]byte // of the content
}

// same tells whether a file holds content, comparing what is on the disk only when it may have changed.
func (s *syncer) same(path string, content []byte) bool {
	info, err := os.Stat(path)
	if err != nil || info.Size() != int64(len(content)) {
		return false
	}
	sum := sha256.Sum256(content)
	if w, ok := s.written[path]; ok && w.size == info.Size() && w.mod.Equal(info.ModTime()) {
		return w.sum == sum
	}
	data, err := os.ReadFile(path)
	if err != nil || !bytes.Equal(data, content) {
		return false
	}
	s.written[path] = written{info.Size(), info.ModTime(), sum}
	return true
}

// put writes a file whole: to another name first, then in its place, so that a game that starts meanwhile reads the
// old file or the new one, never half of one.
func (s *syncer) put(path string, content []byte) error {
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, content, 0o644); err != nil {
		return err
	}
	if err := os.Rename(tmp, path); err != nil {
		_ = os.Remove(tmp)
		return err
	}
	if info, err := os.Stat(path); err == nil {
		s.written[path] = written{info.Size(), info.ModTime(), sha256.Sum256(content)}
	}
	return nil
}

// writeData puts the data addon in an AddOns folder, unless it is there as it should be: an addon manager that took
// the folder away, or a new install, has it again at the next pass. It tells whether anything was written.
func (s *syncer) writeData(addons, version string) (bool, error) {
	dir := filepath.Join(addons, dataAddon)
	tocPath, luaPath := filepath.Join(dir, dataAddon+".toc"), filepath.Join(dir, dataFile)
	if toc, err := os.ReadFile(tocPath); err == nil && !bytes.Contains(toc, []byte(dataMark)) {
		return false, errNotOurs
	}
	toc, wrote := dataToc(version), false
	for _, f := range []struct {
		path    string
		content []byte
	}{{luaPath, s.loot.lua}, {tocPath, toc}} { // the data first: the toc is what makes the game list the addon
		if s.same(f.path, f.content) {
			continue
		}
		if err := os.MkdirAll(dir, 0o755); err != nil {
			return wrote, err
		}
		if err := s.put(f.path, f.content); err != nil {
			return wrote, err
		}
		wrote = true
	}
	return wrote, nil
}

// removeData takes the data addon out of an AddOns folder, when this program wrote it: a folder of that name without
// the mark is another's, and stays. It tells whether one was taken out.
func removeData(addons string) bool {
	dir := filepath.Join(addons, dataAddon)
	toc, err := os.ReadFile(filepath.Join(dir, dataAddon+".toc"))
	if err != nil || !bytes.Contains(toc, []byte(dataMark)) {
		return false
	}
	if err := os.RemoveAll(dir); err != nil {
		log.Printf("could not remove %s: %v", dir, err)
		return false
	}
	log.Printf("removed %s", dir)
	return true
}

// addonsFolder is the folder of an install's addons.
func addonsFolder(root string) string { return filepath.Join(root, flavor, "Interface", "AddOns") }

// removeFigures takes the data addon out of every install: the figures were switched off, or the program is
// uninstalled.
func removeFigures(roots []string) {
	for _, root := range roots {
		removeData(addonsFolder(root))
	}
}

// keepFigures keeps other players' figures in every install that has the addon: it asks the site when it is time and
// writes what the site gave where it is missing. Switched off, or in an install without RookieLedger, the data addon
// is taken out.
func (s *syncer) keepFigures(roots []string) {
	if s.written == nil {
		s.written, s.failed = map[string]written{}, map[string]string{}
	}
	on := s.st.figuresOn()
	targets := map[string]string{} // AddOns folder: the game version its RookieLedger is for
	for _, root := range roots {
		addons := addonsFolder(root)
		if version := addonInterface(addons); on && version != "" {
			targets[addons] = version
		} else {
			removeData(addons)
		}
	}
	if !on {
		s.show(func(v *view) { v.Figures, v.FiguresNote = 0, "off" })
		return
	}
	if len(targets) == 0 { // nowhere to write them: the site is not asked
		s.show(func(v *view) { v.FiguresNote = "" })
		return
	}
	s.restoreLoot()
	if !s.now().Before(s.lootNext) {
		s.askLoot()
	}
	if s.loot.lua == nil {
		if s.view().FiguresNote == "figuresnone" { // figures of another site, written before, would pass for this one's
			for addons := range targets {
				removeData(addons)
			}
		} else {
			s.show(func(v *view) { v.FiguresNote = "" }) // switched on again, and none yet
		}
		return
	}
	s.show(func(v *view) { v.Figures, v.FiguresAt, v.FiguresNote = s.loot.monsters, s.loot.updated, "" })
	folders := make([]string, 0, len(targets))
	for addons := range targets {
		folders = append(folders, addons)
	}
	sort.Strings(folders)
	for _, addons := range folders {
		wrote, err := s.writeData(addons, targets[addons])
		switch {
		case err != nil && s.failed[addons] != err.Error():
			s.failed[addons] = err.Error() // said once, not at every pass
			log.Printf("could not write the figures to %s: %v", addons, err)
		case err == nil && wrote:
			delete(s.failed, addons)
			log.Printf("figures of %d monster(s) written to %s", s.loot.monsters, filepath.Join(addons, dataAddon))
		}
	}
}

// restoreLoot takes the figures the program last wrote, as it kept them when it last ran, if they came from the site
// it uploads to now.
func (s *syncer) restoreLoot() {
	if s.restored {
		return
	}
	s.restored = true
	s.st.mu.Lock()
	kept := s.st.Loot
	s.st.mu.Unlock()
	if s.figuresPath == "" || kept.Site != s.url {
		return
	}
	if data, err := os.ReadFile(s.figuresPath); err == nil {
		s.loot = figures{lua: data, monsters: kept.Monsters, updated: kept.Updated}
		s.show(func(v *view) { v.Figures, v.FiguresAt, v.FiguresNote = kept.Monsters, kept.Updated, "" })
	}
}

// askLoot asks the site for its figures, with the version this program has: most of the time the answer is that
// nothing changed (304), in a few bytes.
func (s *syncer) askLoot() {
	address := lootURL(s.url)
	if address == "" {
		s.lootNext = s.now().Add(lootNone)
		s.show(func(v *view) { v.FiguresNote = "figuresnone" })
		return
	}
	req, err := http.NewRequest("GET", address, nil)
	if err != nil {
		s.lootNext = s.now().Add(lootNone)
		return
	}
	req.Header.Set("User-Agent", "RookieLedgerSync/"+version)
	s.st.mu.Lock()
	tag := s.st.Loot.ETag
	s.st.mu.Unlock()
	if s.loot.lua != nil && tag != "" {
		req.Header.Set("If-None-Match", tag)
	}
	resp, err := s.client.Do(req)
	if err != nil {
		s.lootNext = s.now().Add(lootRetry)
		log.Printf("figures not asked: %v", err)
		return
	}
	defer resp.Body.Close()
	switch code := resp.StatusCode; {
	case code == http.StatusNotModified:
		s.lootNext = s.now().Add(lootEvery)
	case code == http.StatusOK:
		body, err := io.ReadAll(io.LimitReader(resp.Body, maxLootBytes+1))
		if err != nil {
			s.lootNext = s.now().Add(lootRetry)
			return
		}
		f, err := figures{}, error(nil)
		if len(body) > maxLootBytes {
			err = fmt.Errorf("%w: over %d MiB", errLoot, maxLootBytes>>20)
		} else {
			f, err = lootLua(body, s.url)
		}
		s.lootNext = s.now().Add(lootEvery)
		if err != nil {
			log.Printf("the site's figures were not taken: %v", err)
			return
		}
		s.takeLoot(f, resp.Header.Get("ETag"))
	case code == http.StatusNotFound || code == http.StatusGone || code == http.StatusUnauthorized ||
		code == http.StatusForbidden:
		// A server older than the figures, or a site whose read API asks for a key: it gives none.
		s.lootNext = s.now().Add(lootNone)
		if s.loot.lua != nil || s.view().FiguresNote != "figuresnone" {
			log.Printf("the site gives no figures (%d)", code)
		}
		s.dropLoot()
		s.show(func(v *view) { v.FiguresNote = "figuresnone" })
	default:
		s.lootNext = s.now().Add(lootRetry)
	}
}

// takeLoot makes the figures the site gave the ones to write, and keeps them for the next run.
func (s *syncer) takeLoot(f figures, tag string) {
	if !bytes.Equal(f.lua, s.loot.lua) {
		log.Printf("new figures from the site: %d monster(s)", f.monsters)
	}
	s.loot = f
	if s.figuresPath != "" {
		tmp := s.figuresPath + ".tmp"
		if os.WriteFile(tmp, f.lua, 0o600) == nil {
			_ = os.Rename(tmp, s.figuresPath)
		}
	}
	s.st.change(func() { s.st.Loot = lootState{Site: s.url, ETag: tag, Monsters: f.monsters, Updated: f.updated} })
	s.save()
	s.show(func(v *view) { v.Figures, v.FiguresAt, v.FiguresNote = f.monsters, f.updated, "" })
}

// dropLoot forgets the figures; keepFigures then takes them out of the game.
func (s *syncer) dropLoot() {
	s.loot = figures{}
	if s.figuresPath != "" {
		_ = os.Remove(s.figuresPath)
	}
	s.st.change(func() { s.st.Loot = lootState{} })
	s.save()
	s.show(func(v *view) { v.Figures, v.FiguresAt = 0, time.Time{} })
}

// figuresLine is what the window's row says of the figures.
func figuresLine(v view) string {
	switch {
	case v.FiguresNote != "":
		return text(v.FiguresNote)
	case v.Figures > 0:
		return fmt.Sprintf(text("monsters"), v.Figures)
	}
	return "…"
}

// figuresDetails is what the details say of the figures: how many, how recent, or why there are none.
func figuresDetails(v view) string {
	switch {
	case v.FiguresNote == "figuresnone":
		return text("dfiguresnone")
	case v.Figures > 0 && !v.FiguresAt.IsZero():
		return fmt.Sprintf(text("dfigures"), v.Figures, v.FiguresAt.Local().Format(text("date")))
	}
	return ""
}
