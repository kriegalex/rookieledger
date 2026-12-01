-- Figures.lua: what all players recorded of each kind of monster, for its tooltip.
--
-- The RookieLedger Sync app takes them from the site and writes them into a small addon of their own beside this
-- one, RookieLedger_Data, which this one loads at login: an addon cannot ask a site for anything, and the game reads
-- files only when the interface loads. Without the app there is no such addon, and the tooltip shows this account's
-- own figures as before. The app writes new figures whenever the site has some; the game reads them at the next login
-- or /reload.
--
-- RookieLedger_Data sets RookieLedgerData = { format, updated, creatures }: updated is the time of the last upload
-- the figures hold, creatures[id] a string per kind of monster (see Of). They are kept here, never in RookieLedgerDB:
-- what that holds is uploaded, and the site would count every player's corpses a second time as this account's.
local _, ns = ...

local Figures = {}
ns.Figures = Figures

local DATA = "RookieLedger_Data"
local FORMAT = 1

local creatures, updated, count   -- nil until a file of the right format was loaded
local parsed = setmetatable({}, { __mode = "v" })   -- what Of made of a string, kept while something holds it

-- Loads RookieLedger_Data, when the app wrote it, and takes its figures out of the global table.
function Figures.Load()
    local load = (C_AddOns and C_AddOns.LoadAddOn) or LoadAddOn
    if type(load) == "function" then
        pcall(load, DATA)   -- missing, or switched off in the AddOns list: no figures, nothing else
    end
    local data = rawget(_G, "RookieLedgerData")
    _G.RookieLedgerData = nil
    if type(data) ~= "table" or data.format ~= FORMAT or type(data.creatures) ~= "table" then
        return   -- none, or written by an app newer than this addon: its own figures until the addon is updated
    end
    creatures, updated, count = data.creatures, tonumber(data.updated), 0
    for _ in pairs(creatures) do
        count = count + 1
    end
end

-- How many kinds of monster the figures hold, and the time of the last upload in them; nil when there are none.
function Figures.Held()
    if not creatures then
        return nil
    end
    return count, updated
end

-- What all players recorded of a kind of monster, or nil:
--   { n = corpses, coin = average copper of a corpse (0 when never seen),
--     items = { { item, times, each }, ... }   the corpses that held the item, and how many it held on average
--     quests = { { item, chances, drops }, ... } }   for a quest item, counted while a quest wanted it
-- The app writes one string per kind, "corpses,coin|item:times[:each in tenths],...|item:chances:drops,...", read
-- only when a tooltip asks: a string costs about its size in memory, the tables made of it ten times that.
function Figures.Of(creature)
    local text = creatures and creatures[creature]
    if type(text) ~= "string" then
        return nil
    end
    local entry = parsed[creature]
    if entry then
        return entry
    end
    local n, coin, drops, quests = text:match("^(%d+),(%d+)|([%d:,]*)|([%d:,]*)$")
    if not n then
        return nil
    end
    entry = { n = tonumber(n), coin = tonumber(coin), items = {}, quests = {} }
    for row in drops:gmatch("[^,]+") do
        local item, times, each = row:match("^(%d+):(%d+):?(%d*)$")
        if item and tonumber(times) > 0 then
            entry.items[#entry.items + 1] = { tonumber(item), tonumber(times), (tonumber(each) or 10) / 10 }
        end
    end
    for row in quests:gmatch("[^,]+") do
        local item, chances, got = row:match("^(%d+):(%d+):(%d+)$")
        if item then
            entry.quests[#entry.quests + 1] = { tonumber(item), tonumber(chances), tonumber(got) }
        end
    end
    parsed[creature] = entry
    return entry
end

-- One line on the figures, for /ledger and the options page.
function Figures.Describe()
    local L = ns.L
    if not creatures then
        return L.figuresNone
    end
    local when = updated and updated > 0 and date and date(L.dateFormat, updated) or "?"
    return L.figuresHeld:format(count, when)
end
