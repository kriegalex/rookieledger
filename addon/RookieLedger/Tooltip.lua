-- Tooltip.lua: what a kind of monster gives, under its tooltip.
--
--   RookieLedger           1240x · you 12x
--     Linen Cloth                    58% x1.4
--     Darkhound Blood (quest)           3/7
--     Coin                          15 copper
--
-- The figures are all players', when the RookieLedger Sync app brought them (see Figures.lua): the heading gives the
-- corpses they are made of, then this account's own part. A kind of monster they do not hold yet shows this
-- account's own record, headed "you 12x"; without them, or with the setting "mine", every tooltip does, headed
-- "looted 12x". Under MIN_CORPSES corpses a rate is told as "3 of 7", not as a percentage that so few corpses cannot
-- carry; under 1 % it has a decimal, so that a rare drop does not read 0 %.
-- ns.here.tooltip (per character) holds the settings: off, from (the lowest item quality shown) and mine (this
-- account's own figures only).
local _, ns = ...

local Tooltip = {}
ns.Tooltip = Tooltip

local L = ns.L
local MAX_LINES = 8
local MIN_CORPSES = 10
local QUALITIES = 4   -- the filter offers "all" (0) up to this quality (epic)
local GREY, GOLD = "|cff8a8a8a", "|cffe6b422"

local ItemInfo = (C_Item and C_Item.GetItemInfo) or GetItemInfo

-- k of n as a percentage, or as "k/n" while n is too small for one.
local function Rate(k, n)
    if n < MIN_CORPSES then
        return k .. "/" .. n
    end
    local tenths = math.floor(1000 * k / n + 0.5)
    if tenths >= 10 or k == 0 then
        return L.percent:format(math.floor(100 * k / n + 0.5))
    end
    return tenths > 0 and L.percentTenths:format(tenths) or L.percentUnder
end

-- The item's name in the colour of its quality, and that quality; "item 2589" and nil while the client has neither.
local function ItemLabel(item)
    local name, _, quality = ns.Try(ItemInfo, item)
    name, quality = ns.Plain(name), ns.Plain(quality)
    if type(name) ~= "string" or name == "" then
        return GREY .. L.item:format(item) .. "|r", nil
    end
    local colour = type(quality) == "number" and ITEM_QUALITY_COLORS and ITEM_QUALITY_COLORS[quality]
    return (colour and colour.hex or "|cffffffff") .. name .. "|r", type(quality) == "number" and quality or nil
end

local function CoinText(copper)
    return ns.Plain(ns.Try(GetCoinTextureString, copper)) or L.copper:format(copper)
end

-- The name the game gives a quality ("Uncommon"), in its colour; "All" for 0.
function Tooltip.QualityName(quality)
    if quality == 0 then
        return L.tipAll
    end
    local name = _G["ITEM_QUALITY" .. quality .. "_DESC"] or L["quality" .. quality]
    local colour = ITEM_QUALITY_COLORS and ITEM_QUALITY_COLORS[quality]
    return (colour and colour.hex or "") .. name .. (colour and "|r" or "")
end

-- This account's own figures of a kind of monster, in the shape of Figures.Of; nil when the record holds nothing of it.
local function Own(creature)
    local own = ns.db.own
    local entry = ns.Record.Looted(own, creature)
    local quests, prefix = {}, creature .. ":"
    for key, q in pairs(own.q) do
        if type(key) == "string" and key:sub(1, #prefix) == prefix and type(q) == "table" then
            quests[#quests + 1] = { tonumber(key:sub(#prefix + 1)) or 0, tonumber(q.n) or 0, tonumber(q.k) or 0 }
        end
    end
    if not entry and #quests == 0 then
        return nil
    end
    local items = {}
    for item, pair in pairs(entry and entry.i or {}) do
        items[#items + 1] = { item, pair[2], pair[1] / pair[2] }
    end
    local coin = 0   -- a kind of monster that never held coin gets no such line
    if entry and entry.cn > 0 and entry.c > 0 then
        coin = math.floor(entry.c / entry.cn + 0.5)
    end
    return { n = entry and entry.n or 0, coin = coin, items = items, quests = quests }
end

-- What the tooltip of that kind of creature says: { { left, right }, ... }, the heading first. Nil when neither all
-- players' figures nor the record hold anything of it, or the tooltip is switched off.
function Tooltip.Lines(creature)
    local settings = ns.here.tooltip
    if settings.off then
        return nil
    end
    local mine = Own(creature)
    local held = not settings.mine and ns.Figures and ns.Figures.Held()
    local all = held and ns.Figures.Of(creature)
    -- All players' figures of a kind hold its corpses, or only quest items: older versions of the addon counted the
    -- chances of a quest item on corpses in a group that they did not count. Without corpses they stand in for no
    -- one's: the account's own figures are shown, with all players' quest items, which are the better count.
    local corpses = all and all.n > 0
    local shown, heading
    if corpses then
        shown = all
        heading = (mine and mine.n > 0) and L.tipBoth:format(all.n, mine.n) or L.tipAllOf:format(all.n)
    elseif mine then
        shown = mine
        if all then
            local quests, have = {}, {}
            for _, q in ipairs(all.quests) do
                quests[#quests + 1], have[q[1]] = q, true
            end
            for _, q in ipairs(mine.quests) do
                if not have[q[1]] then
                    quests[#quests + 1] = q
                end
            end
            mine.quests = quests
        end
        -- With all players' figures there, but no corpses of this kind among them: the account's own, said so.
        heading = (held and L.tipYou or L.tipLooted):format(mine.n)
    elseif all and #all.quests > 0 then
        shown = all
    else
        return nil
    end
    if shown.n == 0 then   -- quest items alone: a count of no corpses says nothing
        heading = ""
    end
    local n = shown.n
    local lines = { { GOLD .. "RookieLedger|r", heading ~= "" and GREY .. heading .. "|r" or "" } }

    -- The items, the most frequent first; those under the quality asked for are left out.
    local from = type(settings.from) == "number" and settings.from or 0
    local rows = {}
    for _, row in ipairs(shown.items) do
        local item = row[1]
        local label, quality = ItemLabel(item)
        if not quality or quality >= from then
            rows[#rows + 1] = { item = item, label = label, times = row[2], each = row[3] }
        end
    end
    table.sort(rows, function(a, b)
        if a.times ~= b.times then
            return a.times > b.times
        end
        return a.item < b.item
    end)
    for i = 1, math.min(#rows, MAX_LINES) do
        local row = rows[i]
        local right = Rate(row.times, n)
        if row.each >= 1.05 then
            right = right .. GREY .. (" x%.1f"):format(row.each) .. "|r"
        end
        lines[#lines + 1] = { "  " .. row.label, right }
    end
    if #rows > MAX_LINES then
        lines[#lines + 1] = { GREY .. "  " .. L.tipMore:format(#rows - MAX_LINES) .. "|r", "" }
    end

    -- Quest items have their own count: the corpses looted while the quest wanted them.
    local quests = {}
    for i, q in ipairs(shown.quests) do
        quests[i] = q
    end
    table.sort(quests, function(a, b) return a[1] < b[1] end)
    for _, q in ipairs(quests) do
        local chances, drops = q[2], q[3]
        lines[#lines + 1] = { "  " .. ItemLabel(q[1]) .. GREY .. " (" .. L.tipQuest .. ")|r",
            chances > 0 and Rate(drops, chances) or GREY .. "?|r" }
    end

    if shown.coin > 0 then
        lines[#lines + 1] = { "  " .. L.tipCoin, CoinText(shown.coin) }
    end
    return lines
end

-- The hook ----------------------------------------------------------------------

local failed   -- an error in a tooltip would come back at every mouse move: it is said once, by a repository copy

local function OnUnit(tip)
    if tip ~= GameTooltip or tip.rookieLedgerDone then
        return
    end
    tip.rookieLedgerDone = true
    local ok, problem = pcall(function()
        local _, unit = tip:GetUnit()
        unit = ns.Plain(unit) or "mouseover"
        if ns.Plain(ns.Try(UnitIsPlayer, unit)) ~= false then
            return
        end
        local guid = ns.Plain(ns.Try(UnitGUID, unit))
        local kind, id = "", nil
        if type(guid) == "string" then
            kind, id = guid:match("^(%a+)%-%d+%-%d+%-%d+%-%d+%-(%d+)%-")
        end
        if kind ~= "Creature" and kind ~= "Vehicle" then
            return
        end
        local lines = Tooltip.Lines(tonumber(id))
        if not lines then
            return
        end
        tip:AddLine(" ")
        for _, line in ipairs(lines) do
            tip:AddDoubleLine(line[1], line[2], 1, 1, 1, 1, 0.82, 0)
        end
        tip:Show()
    end)
    if not ok and not failed then
        failed = true
        if ns.version == "dev" then
            ns.Print(tostring(problem))
        end
    end
end

function Tooltip.Init()
    if type(GameTooltip) ~= "table" then
        return
    end
    GameTooltip:HookScript("OnTooltipCleared", function(tip)
        tip.rookieLedgerDone = nil
    end)
    if TooltipDataProcessor and TooltipDataProcessor.AddTooltipPostCall and Enum and Enum.TooltipDataType then
        TooltipDataProcessor.AddTooltipPostCall(Enum.TooltipDataType.Unit, OnUnit)
    elseif GameTooltip:HasScript("OnTooltipSetUnit") then
        GameTooltip:HookScript("OnTooltipSetUnit", OnUnit)
    end
end

-- Settings ------------------------------------------------------------------------

function Tooltip.Toggle()
    local settings = ns.here.tooltip
    settings.off = not settings.off or nil
    ns.Print(settings.off and L.tooltipOff or L.tooltipOn)
    return not settings.off
end

-- Switches between all players' figures and this account's own; true when all players' are used.
function Tooltip.ToggleMine()
    local settings = ns.here.tooltip
    settings.mine = not settings.mine or nil
    return not settings.mine
end

-- Shows items from that quality up: 0 for all of them.
function Tooltip.SetFrom(quality)
    ns.here.tooltip.from = math.max(0, math.min(QUALITIES, quality))
end

function Tooltip.From()
    local from = ns.here.tooltip.from
    return type(from) == "number" and from or 0
end

Tooltip.QUALITIES = QUALITIES
