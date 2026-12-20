-- Fish.lua: writes every Fishing cast, once it has ended, into the log for study that Group.lua keeps
-- (RookieLedgerGroup), alone or in a group. Nothing of it goes into the record: what fishing should count, and how
-- (the realm's hour, the camp's buffs, schools of fish), is to be decided from these lines (docs/client-behaviour.md,
-- section 12). It shows nothing and says nothing in game.
--
-- One line per cast:
--   F <end> at=<map>:<x>:<y> face=<radians> skill=<rank>+<bonus>/<max> pole=<item> lure=<enchant> hour=<hh:mm>
--     buffs=<spell>,... aim=<0|1> up=<points> [late=1] took=<seconds> [<slots>]
--   end    catch (a fishing loot window came), escaped (the fish got away), unhooked (the bobber was clicked before
--          the bite) or none (the cast ended without a window: stopped, moved, or the bobber was left alone).
--   at     the map and the player's place on it in thousandths, as the record writes a place; "-" where the client
--          gives none.
--   face   which way the player faced: the bobber lies some yards that way.
--   skill  Fishing as the client gives it: the rank, the bonus (a lure's included) and the most the rank can reach.
--   pole   the item in the main hand. lure: the enchantment on it, 0 for none.
--   hour   the realm's time.
--   buffs  the spell ids of the player's buffs (the camp's Fishing Rack and Fishing Hut among them), or none.
--   aim    1 when the cast was sent at something, whose name other addons read as a school's; 0 when not.
--   up     for a catch, the points of rank the skill shows at the window above what it showed at the cast; "-" for
--          the other ends, or when the rank at the cast is not known.
--   late   the window came more than WAIT seconds after the channel stopped, so the cast was already written as
--          none: that line and this one are the same cast, and this one is how it ended.
--   took   seconds from the cast to its window, or to the end of its channel.
--   slots  for a catch, every slot of the window as a W line writes it, with what it names as its source.
-- All but up, took and slots are read as the cast begins: a skill point comes as the channel stops, before the
-- catch's window, and belongs to the catch before. A cast begun before a reload has only its window's state, and
-- aim=- up=- took=-.
-- Released clients keep writing their lines for months: a new field goes before took, and a field never changes
-- what it means. Everything after took is the slots.
local _, ns = ...

local Fish = {}
ns.Fish = Fish

local FISHING = { [7620] = true, [7731] = true, [7732] = true, [18248] = true }   -- its ranks in the Classic clients
local WAIT = 5    -- seconds after the channel stops in which its window or its message may still come
local LATE = 30   -- seconds past WAIT in which a window still belongs to a cast written as none
local FIRST = 0.5 -- seconds: a channel's stop this soon after a cast began is the stop of the cast before
local MAIN_HAND = 16

local issecret = issecretvalue or function() return false end
local GetName = (C_Spell and C_Spell.GetSpellName) or GetSpellInfo

local fishingName   -- the spell's name in this client, once read
local aimed         -- of the last Fishing cast sent: "1" when it was aimed at something, "0" when not
local cast          -- the last one begun: { t, fields, rank, aim, stopped, escaped, unhooked, ended, how }
local open          -- a fishing window is open and written

-- True for a Fishing cast: one of its known ranks, or a spell of the same name (the client may number it anew).
local function IsFishing(spell)
    spell = ns.Plain(spell)
    if type(spell) ~= "number" then
        return false
    end
    if FISHING[spell] then
        return true
    end
    fishingName = fishingName or ns.Plain((ns.Try(GetName, 7620)))
    return type(fishingName) == "string" and ns.Plain((ns.Try(GetName, spell))) == fishingName
end

-- Fishing as "<rank>+<bonus>/<max>", and the rank as a number when the client gives one.
local function Skill()
    local Safe = ns.Group.Safe
    local fishing = ns.Plain((select(4, ns.Try(GetProfessions))))
    if type(fishing) ~= "number" then
        return "-"
    end
    local _, _, rank, max, _, _, _, bonus = ns.Try(GetProfessionInfo, fishing)
    local plain = ns.Plain(rank)
    return ("%s+%s/%s"):format(Safe(rank), Safe(bonus), Safe(max)), type(plain) == "number" and plain or nil
end

local function Lure()
    local has, _, _, enchant = ns.Try(GetWeaponEnchantInfo)
    if issecret(has) then
        return "?"
    elseif has == nil then
        return "-"
    end
    return has and ns.Group.Safe(enchant) or "0"
end

local function Buffs()
    local spells = {}
    for i = 1, 40 do
        local name, spell
        if type(UnitBuff) == "function" then
            local found
            found, name, _, _, _, _, _, _, _, _, spell = pcall(UnitBuff, "player", i)
            if not found then
                break
            end
        elseif C_UnitAuras and type(C_UnitAuras.GetAuraDataByIndex) == "function" then
            local aura = ns.Plain(ns.Try(C_UnitAuras.GetAuraDataByIndex, "player", i, "HELPFUL"))
            name, spell = type(aura) == "table" and aura.name, type(aura) == "table" and aura.spellId
        else
            return "-"
        end
        if not issecret(name) and not name then
            break
        end
        spells[#spells + 1] = ns.Group.Safe(spell)
    end
    return #spells > 0 and table.concat(spells, ",") or "none"
end

-- The fields read as a cast begins, and the rank among them.
local function Fields()
    local Safe = ns.Group.Safe
    local map, x, y = ns.Scan.Place()
    local face = ns.Plain((ns.Try(GetPlayerFacing)))
    local hour, minute = ns.Try(GetGameTime)
    hour, minute = ns.Plain(hour), ns.Plain(minute)
    local skill, rank = Skill()
    return ("at=%s face=%s skill=%s pole=%s lure=%s hour=%s buffs=%s"):format(
        map and ("%d:%d:%d"):format(map, x, y) or "-", type(face) == "number" and ("%.2f"):format(face) or "-",
        skill, Safe((ns.Try(GetInventoryItemID, "player", MAIN_HAND))), Lure(),
        type(hour) == "number" and type(minute) == "number" and ("%02d:%02d"):format(hour, minute) or "-", Buffs()),
        rank
end

-- Writes the cast's line, once; late: a catch whose cast was written as none before its window came.
local function End(c, how, slots, late)
    if c.ended and not late then
        return
    end
    c.ended, c.how = true, how
    local took = c.t and ((how == "catch" and GetTime() or c.stopped or GetTime()) - c.t)
    local up = "-"
    if how == "catch" and c.rank then
        local now = select(2, Skill())
        up = now and tostring(now - c.rank) or "-"
    end
    ns.Group.Write(("F %s %s aim=%s up=%s%s took=%s%s"):format(how, c.fields, c.aim, up, late and " late=1" or "",
        took and ("%.1f"):format(took) or "-", slots and (" " .. slots) or ""))
end

-- How a cast without a window ended.
local function Outcome(c)
    return c.escaped and "escaped" or c.unhooked and "unhooked" or "none"
end

-- Events -----------------------------------------------------------------------

local function Sent(unit, target, _, spell)
    if unit == "player" and IsFishing(spell) then
        aimed = issecret(target) and "?" or (type(target) == "string" and target ~= "" and "1" or "0")
    end
end

local function Started(unit, _, spell)
    if unit ~= "player" or not IsFishing(spell) then
        return
    end
    if cast and not cast.ended then
        End(cast, Outcome(cast))   -- cast again before WAIT was over
    end
    local fields, rank = Fields()
    cast = { t = GetTime(), fields = fields, rank = rank, aim = aimed or "-" }
    aimed = nil
end

local function Stopped(unit, _, spell)
    local c = cast
    if unit ~= "player" or not IsFishing(spell) or not c or c.ended or c.stopped or GetTime() - c.t < FIRST then
        return   -- (a recast can begin before the cast before it stops)
    end
    c.stopped = GetTime()
    C_Timer.After(WAIT, function()
        End(c, Outcome(c))
    end)
end

-- What the game says of a cast: a fish that got away, or the bobber clicked before the bite.
local function Said(_, text)
    text = ns.Plain(text)
    local c = cast
    if not c or c.ended or type(text) ~= "string" then
        return
    end
    if text == ERR_FISH_ESCAPED then
        c.escaped = true
    elseif text == ERR_FISH_NOT_HOOKED then
        c.unhooked = true
    end
end

local function Window()
    if open or ns.Plain(ns.Try(IsFishingLoot)) ~= true then
        return
    end
    local slots = ns.Group.Slots()
    if not slots then
        return   -- announced before its content is there
    end
    open = true
    if cast and not cast.ended then
        End(cast, "catch", slots)
    elseif cast and cast.how == "none" and cast.stopped and GetTime() - cast.stopped <= WAIT + LATE then
        End(cast, "catch", slots, true)   -- its window came after WAIT, when the cast was written as none
    else
        End({ fields = (Fields()), aim = "-" }, "catch", slots)   -- a cast begun before a reload
    end
end

local handlers = {
    UNIT_SPELLCAST_SENT = Sent,
    UNIT_SPELLCAST_CHANNEL_START = Started,
    UNIT_SPELLCAST_CHANNEL_STOP = Stopped,
    UI_INFO_MESSAGE = Said,
    UI_ERROR_MESSAGE = Said,
    LOOT_READY = Window,
    LOOT_CLOSED = function() open = nil end,
}

function Fish.Init()
    if type(IsFishingLoot) ~= "function" then
        return   -- without it a catch cannot be told from another window, and every cast would read as none
    end
    local frame = CreateFrame("Frame")
    for event in pairs(handlers) do
        -- A client without one of them refuses it, and loses only that. Our own casts only: unfiltered, the game
        -- sends those of every unit in sight.
        if event:sub(1, 14) == "UNIT_SPELLCAST" and frame.RegisterUnitEvent then
            pcall(frame.RegisterUnitEvent, frame, event, "player")
        else
            pcall(frame.RegisterEvent, frame, event)
        end
    end
    frame:SetScript("OnEvent", function(_, event, ...)
        pcall(handlers[event], ...)   -- a line that cannot be written costs that line
    end)
end
