-- FishProbe.lua: asks the running game what it tells an addon about fishing, and writes the answers down. Like
-- Probe.lua, it is a tool behind docs/client-behaviour.md, not part of the addon and in no release.
--
-- It finds out:
--   which events a Fishing cast gives, under which spell ids, and in which order with its loot window,
--   what a fishing loot window says of itself: IsFishingLoot, the source each slot names (the bobber, a pool), the
--     quest flag, and whether one pool keeps its name from one catch to the next,
--   which messages the game shows when a fish gets away, is not hooked or the cast misses the water,
--   the Fishing skill and its bonus as the client gives them, with and without a lure, and when a skill point comes
--     in against the catch that gave it,
--   where the player stands and faces, the buffs on the player, and the realm's time, at each cast,
--   what the cast is aimed at as it is sent, the soft-interact target and the tooltip of a world object, to see
--     whether a pool can be named before it is fished.
-- It records nothing in the ledger and sends nothing. It never registers for the combat log.
--
-- To use it, in the installed copy of the addon (World of Warcraft/_forever_/Interface/AddOns/RookieLedger):
--   1. copy this file there;
--   2. in RookieLedger.toc, add RookieLedgerFishProbe to the SavedVariablesPerCharacter line
--      ("## SavedVariablesPerCharacter: RookieLedgerLocal, RookieLedgerFishProbe") and FishProbe.lua as the last line;
--   3. restart the game, fish, then /reload: the lines are in RookieLedgerFishProbe, in
--      WTF/Account/<account>/<realm>/<character>/SavedVariables/RookieLedger.lua.
-- To remove it, undo steps 1 and 2. The game drops RookieLedgerFishProbe from the saved file by itself.
--
-- What to do while it runs, so that the log answers every question:
--   - 20 catches or more in open water, where the skill is enough for the zone;
--   - every catch of one pool until it is gone, and of a second pool if one is near;
--   - a few casts where the skill is below the zone's, until a fish gets away;
--   - one click on the bobber before a bite, one cast left alone until the bobber goes, one cast on dry land;
--   - a few catches with a lure on the pole, with auto loot on and with it off;
--   - a few catches under the buff of a Fishing Rack or a Fishing Hut, if the camp offers one;
--   - the mouse over a pool and over the bobber, for their tooltips.
--
--   /fishprobe          chat lines on or off (the log is kept either way)
--   /fishprobe clear    empties the log
local ADDON = ...

local MAX_LINES = 5000
local FISHING = { 7620, 7731, 7732, 18248 }   -- the ranks of Fishing in the Classic clients, all under one name
local SKILL_AGAIN = 1.5   -- seconds after a fishing window closes at which the skill is read again
-- The game's messages that may follow a cast, as far as this client defines them.
local MESSAGES = { "ERR_FISH_ESCAPED", "ERR_FISH_NOT_HOOKED", "SPELL_FAILED_NOT_FISHABLE", "SPELL_FAILED_TOO_SHALLOW",
    "SPELL_FAILED_FISHING_TOO_LOW", "SPELL_FAILED_NO_FISH", "SPELL_FAILED_ONLY_ABOVEWATER" }

local issecret = issecretvalue or function() return false end
local log, chat = nil, true
local started = GetTime and GetTime() or 0

local function S(value)
    if issecret(value) then
        return "<secret>"
    end
    return tostring(value)
end

local function Plain(value)
    if issecret(value) then
        return nil
    end
    return value
end

local function Log(text)
    local line = ("%s +%.2f %s"):format(date and date("%H:%M:%S") or "?", (GetTime and GetTime() or 0) - started, text)
    if log then
        log[#log + 1] = line
        local count = #log
        if count > MAX_LINES then   -- the oldest 500 lines go, in one pass over the table
            for i = 1, count - 500 do
                log[i] = log[i + 500]
            end
            for i = count, count - 499, -1 do
                log[i] = nil
            end
        end
    end
    if chat then
        print("|cff88ccfffishprobe|r " .. text)
    end
end

local function Results(ok, ...)
    if not ok then
        return "ERROR " .. S((...))
    end
    local n = select("#", ...)
    if n == 0 then
        return "nothing"
    end
    local out = {}
    for i = 1, n do
        out[i] = S((select(i, ...)))
    end
    return table.concat(out, ",")
end

local function Call(f, ...)
    if type(f) ~= "function" then
        return "absent"
    end
    return Results(pcall(f, ...))
end

-- The first value f returns, or nil when it is absent, fails or returns a hidden value.
local function First(f, ...)
    if type(f) ~= "function" then
        return nil
    end
    local ok, value = pcall(f, ...)
    return ok and Plain(value) or nil
end

local GetName = (C_Spell and C_Spell.GetSpellName) or GetSpellInfo

local function SpellName(spell)
    local name = First(GetName, spell)
    return type(name) == "string" and name or nil
end

-- Fishing ---------------------------------------------------------------------

local fishingIndex, professionName   -- from GetProfessions, once known

-- The profession index of Fishing and its name, as this client gives them.
local function Profession()
    if fishingIndex then
        return fishingIndex, professionName
    end
    if type(GetProfessions) ~= "function" then
        return nil
    end
    local ok, _, _, _, fishing = pcall(GetProfessions)
    fishing = ok and Plain(fishing) or nil
    if type(fishing) == "number" then
        fishingIndex = fishing
        professionName = First(GetProfessionInfo, fishing)
    end
    return fishingIndex, professionName
end

-- True when spell is one of the Fishing ranks, or another spell under the same name.
local function IsFishing(spell, name)
    for _, id in ipairs(FISHING) do
        if spell == id or (name and name == SpellName(id)) then
            return true
        end
    end
    local _, profession = Profession()
    return name ~= nil and name == profession
end

-- What the client says of the Fishing skill, through the profession functions and the older skill list.
local function Skill()
    local index = Profession()
    local out = "profession " .. S(index) .. ": " .. (index and Call(GetProfessionInfo, index) or "none")
    if type(GetNumSkillLines) == "function" and type(GetSkillLineInfo) == "function" then
        local _, profession = Profession()
        for i = 1, First(GetNumSkillLines) or 0 do
            local name = First(GetSkillLineInfo, i)
            if name and (name == profession or name == SpellName(FISHING[1])) then
                out = out .. " | skill line " .. i .. ": " .. Call(GetSkillLineInfo, i)
            end
        end
    end
    return out
end

local lastSkill

-- Logs the skill when it changed since it was last logged, or always when told so.
local function SkillCheck(label, always)
    local now = Skill()
    if always or now ~= lastSkill then
        Log(label .. " skill: " .. now)
    end
    lastSkill = now
end

-- The pole and its lure.
local function Gear()
    return "main hand item " .. Call(GetInventoryItemID, "player", 16) .. ", weapon enchant " .. Call(GetWeaponEnchantInfo)
end

-- Where the player stands and faces, and when.
local function Where()
    local Map = C_Map or {}
    local map = First(Map.GetBestMapForUnit, "player")
    local out = "map " .. S(map)
    if type(map) == "number" then
        local ok, position = pcall(Map.GetPlayerMapPosition, map, "player")
        if ok and type(position) == "table" and type(position.GetXY) == "function" then
            local x, y = position:GetXY()
            x, y = Plain(x), Plain(y)
            out = out .. (type(x) == "number" and type(y) == "number" and (" at %.4f %.4f"):format(x, y)
                or (" at " .. S(x) .. " " .. S(y)))
        else
            out = out .. " position " .. S(position)
        end
    end
    return out .. ", facing " .. Call(GetPlayerFacing) .. ", world " .. Call(UnitPosition, "player")
        .. ", zone " .. Call(GetRealZoneText) .. " / " .. Call(GetSubZoneText) .. ", instance " .. Call(IsInInstance)
        .. ", realm time " .. Call(GetGameTime) .. ", in group " .. Call(IsInGroup)
end

-- The unit the game would interact with, which may be the bobber or a pool.
local function SoftTarget()
    return Call(UnitGUID, "softinteract") .. " " .. Call(UnitName, "softinteract")
end

-- The player's buffs, as "name spell, ...": the camp's Fishing Rack and Fishing Hut, food and the like may change
-- what is caught. A buff whose name is hidden is written as such and does not end the list.
local function Buffs()
    local out = {}
    for i = 1, 40 do
        local found, name, spell = false, nil, nil
        if type(UnitBuff) == "function" then
            local ok, n, _, _, _, _, _, _, _, _, id = pcall(UnitBuff, "player", i)
            if not ok then
                out[#out + 1] = "ERROR " .. S(n)
                break
            end
            found, name, spell = issecret(n) or n ~= nil, n, id
        elseif C_UnitAuras and type(C_UnitAuras.GetAuraDataByIndex) == "function" then
            local ok, aura = pcall(C_UnitAuras.GetAuraDataByIndex, "player", i, "HELPFUL")
            if not ok then
                out[#out + 1] = "ERROR " .. S(aura)
                break
            end
            if type(aura) == "table" then
                found, name, spell = true, aura.name, aura.spellId
            end
        else
            return "absent"
        end
        if not found then
            break
        end
        out[#out + 1] = S(name) .. " " .. S(spell)
    end
    return #out > 0 and table.concat(out, ", ") or "none"
end

-- Casts -------------------------------------------------------------------------

local DETAILS_AGAIN = 2   -- seconds: the events of one cast that come together write the state down once
-- [spell id] = true once a cast of it is logged: other spells are named once only. [event] = true once that event
-- came with a hidden spell id.
local seenSpells = {}
local fishedAt = -100   -- GetTime() of the last event of a fishing cast
local detailedAt = -100 -- GetTime() at which the state was last written down for a cast

-- True when the spell id of event is hidden, which is written down once per event: such a cast cannot be told from
-- a Fishing cast.
local function HiddenSpell(event, spell)
    if not issecret(spell) then
        return false
    end
    if not seenSpells[event] then
        seenSpells[event] = true
        Log(("first %s with a hidden spell id"):format(event))
    end
    return true
end

local function Cast(event, unit, cast, spell)
    if unit ~= "player" or HiddenSpell(event, spell) then
        return
    end
    spell = Plain(spell)
    local name = type(spell) == "number" and SpellName(spell) or nil
    if not IsFishing(spell, name) then
        if spell and not seenSpells[spell] then
            seenSpells[spell] = true
            Log(("first %s of spell %s (%s)"):format(event, S(spell), S(name)))
        end
        return
    end
    Log(("%s Fishing %s (%s) cast %s"):format(event, S(spell), S(name), S(cast)))
    local now = GetTime()
    fishedAt = now
    if (event == "UNIT_SPELLCAST_CHANNEL_START" or event == "UNIT_SPELLCAST_START"
            or event == "UNIT_SPELLCAST_SUCCEEDED") and now - detailedAt > DETAILS_AGAIN then
        detailedAt = now
        SkillCheck("  at cast", true)
        Log("  " .. Gear())
        Log("  buffs " .. Buffs())
        Log("  " .. Where())
        Log("  soft target " .. SoftTarget())
    end
end

-- The cast as sent, before the game takes it up: its second value names what the cast is aimed at, which other
-- addons read as the pool's name.
local function Sent(unit, target, cast, spell)
    if unit ~= "player" or HiddenSpell("UNIT_SPELLCAST_SENT", spell) then
        return
    end
    spell = Plain(spell)
    local name = type(spell) == "number" and SpellName(spell) or nil
    if IsFishing(spell, name) then
        fishedAt = GetTime()
        Log(("UNIT_SPELLCAST_SENT Fishing %s target %q cast %s"):format(S(spell), S(target), S(cast)))
    end
end

-- Loot windows -------------------------------------------------------------------

local FISHING_WINDOW = 30   -- seconds after a fishing cast's last event in which a window is taken for its catch
local lastWindow   -- what the open window held when last logged: a second announcement of it is not logged again
local fishingWindow = false

-- What a call returned, with n their number: a nil among them does not end the list.
local function Pack(...)
    return { n = select("#", ...), ... }
end

-- Every source the slot names, in full, with its share of the slot.
local function Sources(slot)
    local sources = Pack(pcall(GetLootSourceInfo, slot))
    if not sources[1] then
        return "ERROR " .. S(sources[2])
    end
    local out = {}
    for j = 2, sources.n, 2 do
        out[#out + 1] = S(sources[j]) .. " x" .. S(sources[j + 1])
    end
    return #out > 0 and table.concat(out, " / ") or "none"
end

local function Window(event, ...)
    local n = First(GetNumLootItems) or 0
    local fishing = Call(IsFishingLoot)
    local lines = {}
    for slot = 1, n do
        local link = First(GetLootSlotLink, slot)
        local item = type(link) == "string" and link:match("item:(%d+)") or "-"
        lines[#lines + 1] = ("  slot %d item %s: info %s, type %s, sources %s"):format(slot, item,
            Call(GetLootSlotInfo, slot), Call(GetLootSlotType, slot), Sources(slot))
    end
    local content = fishing .. "|" .. table.concat(lines, "|")
    Log(("%s (%s): %d slots, IsFishingLoot %s, auto loot %s"):format(event, Results(true, ...), n, fishing,
        Call(GetCVar, "autoLootDefault")))
    if content == lastWindow then
        Log("  same content as before")
        return
    end
    lastWindow = content
    for _, line in ipairs(lines) do
        Log(line)
    end
    if fishing:match("^true") or GetTime() - fishedAt <= FISHING_WINDOW then
        fishingWindow = true
        SkillCheck("  at window", true)
        Log("  soft target " .. SoftTarget())
    end
end

local function Closed()
    Log("LOOT_CLOSED")
    lastWindow = nil
    if fishingWindow then
        fishingWindow = false
        C_Timer.After(SKILL_AGAIN, function()
            SkillCheck(("%.1fs after the window"):format(SKILL_AGAIN), true)
        end)
    end
end

-- Messages ------------------------------------------------------------------------

-- " (ERR_FISH_ESCAPED)" when text is one of the game's messages of MESSAGES, read as a pattern when it holds a number
-- or a name, numbered ("%1$s") or not.
local function Which(text)
    text = Plain(text)
    if type(text) ~= "string" then
        return ""
    end
    for _, key in ipairs(MESSAGES) do
        local message = _G[key]
        if type(message) == "string" then
            -- Every magic character escaped, then the escaped "%d" and "%s" of a format opened up again, a numbered
            -- one ("%1$s") having lost its number first.
            local pattern = "^" .. message:gsub("([%%%^%$%(%)%.%[%]%*%+%-%?])", "%%%1")
                :gsub("%%%%%d+%%%$([ds])", "%%%%%1"):gsub("%%%%d", "%%d+"):gsub("%%%%s", ".+") .. "$"
            if text == message or text:find(pattern) then
                return " (" .. key .. ")"
            end
        end
    end
    return ""
end

local function Message(event, kind, text)
    Log(("%s %s %q%s"):format(event, S(kind), S(text), Which(text)))
end

-- The player's own loot lines: the twelfth value of the event is the GUID of whom the line is about. The player's
-- GUID is asked for at each line, as it may not be known yet when the addon loads.
local function LootLine(text, ...)
    local guid = Plain((select(11, ...)))
    if guid ~= nil and guid == First(UnitGUID, "player") then
        Log("CHAT_MSG_LOOT " .. S(text))
    end
end

-- The tooltip of a world object: one with no unit, item or spell, anchored to the screen.
local lastTooltip

local function Tooltip(tip)
    if tip:GetOwner() ~= UIParent or (tip.GetUnit and tip:GetUnit()) or (tip.GetItem and tip:GetItem())
        or (tip.GetSpell and tip:GetSpell()) then
        return
    end
    local lines = {}
    for i = 1, math.min(tip:NumLines() or 0, 4) do
        local left = _G[tip:GetName() .. "TextLeft" .. i]
        local text = left and Plain(left:GetText())
        if type(text) == "string" and text ~= "" then
            lines[#lines + 1] = text
        end
    end
    local text = table.concat(lines, " | ")
    if text ~= "" and text ~= lastTooltip then
        lastTooltip = text
        Log("tooltip " .. text .. ", soft target " .. SoftTarget())
    end
end

-- Events --------------------------------------------------------------------------

local handlers = {
    UNIT_SPELLCAST_SENT = Sent, UNIT_SPELLCAST_START = Cast, UNIT_SPELLCAST_STOP = Cast, UNIT_SPELLCAST_SUCCEEDED = Cast,
    UNIT_SPELLCAST_FAILED = Cast, UNIT_SPELLCAST_FAILED_QUIET = Cast, UNIT_SPELLCAST_INTERRUPTED = Cast,
    UNIT_SPELLCAST_CHANNEL_START = Cast, UNIT_SPELLCAST_CHANNEL_STOP = Cast, UNIT_SPELLCAST_CHANNEL_UPDATE = Cast,
    LOOT_READY = function(...) Window("LOOT_READY", ...) end,
    LOOT_OPENED = function(...) Window("LOOT_OPENED", ...) end,
    LOOT_SLOT_CLEARED = function(slot) Log("LOOT_SLOT_CLEARED " .. S(slot)) end,
    LOOT_CLOSED = Closed,
    UI_ERROR_MESSAGE = function(kind, text) Message("UI_ERROR_MESSAGE", kind, text) end,
    UI_INFO_MESSAGE = function(kind, text) Message("UI_INFO_MESSAGE", kind, text) end,
    CHAT_MSG_SKILL = function(text) Log("CHAT_MSG_SKILL " .. S(text)); SkillCheck("  at skill message", true) end,
    SKILL_LINES_CHANGED = function() SkillCheck("SKILL_LINES_CHANGED") end,
    CHAT_MSG_LOOT = LootLine,
    PLAYER_SOFT_INTERACT_CHANGED = function(old, new) Log("PLAYER_SOFT_INTERACT_CHANGED " .. S(old) .. " -> " .. S(new)) end,
    -- The professions are known by now; a timer started before it could run out during the loading screen.
    PLAYER_LOGIN = function()
        C_Timer.After(3, function()
            Log("GetProfessions " .. Call(GetProfessions))
            SkillCheck("at login", true)
            Log("  " .. Gear())
        end)
    end,
}

local SPELLCAST = "UNIT_SPELLCAST"
local errors = {}
local frame = CreateFrame("Frame")
frame:RegisterEvent("ADDON_LOADED")
frame:SetScript("OnEvent", function(_, event, ...)
    if event == "ADDON_LOADED" then
        if ... ~= ADDON then
            return
        end
        if type(RookieLedgerFishProbe) ~= "table" then
            RookieLedgerFishProbe = {}
        end
        log = RookieLedgerFishProbe
        local _, build, _, toc = GetBuildInfo()
        Log(("--- session: build %s interface %s locale %s"):format(S(build), S(toc), Call(GetLocale)))
        Log(("functions: IsFishingLoot %s, GetLootSourceInfo %s, GetProfessions %s, GetSkillLineInfo %s, "
            .. "GetPlayerFacing %s, UnitPosition %s, GetGameTime %s, GetWeaponEnchantInfo %s"):format(
            type(IsFishingLoot), type(GetLootSourceInfo), type(GetProfessions), type(GetSkillLineInfo),
            type(GetPlayerFacing), type(UnitPosition), type(GetGameTime), type(GetWeaponEnchantInfo)))
        for _, id in ipairs(FISHING) do
            Log(("spell %d: %s"):format(id, S(SpellName(id))))
        end
        for _, key in ipairs(MESSAGES) do
            Log(("%s = %s"):format(key, type(_G[key]) == "string" and ("%q"):format(_G[key]) or "absent"))
        end
        for name in pairs(handlers) do
            local ok, result
            if name:sub(1, #SPELLCAST) == SPELLCAST and frame.RegisterUnitEvent then
                ok, result = pcall(frame.RegisterUnitEvent, frame, name, "player")
            else
                ok, result = pcall(frame.RegisterEvent, frame, name)
            end
            if not ok or result == false then   -- refused with an error, or with false and no error
                Log(("register %s: REFUSED (%s)"):format(name, S(result)))
            end
        end
        if GameTooltip and GameTooltip.HookScript then
            GameTooltip:HookScript("OnShow", function(tip)
                local ok, problem = pcall(Tooltip, tip)
                if not ok and not errors[S(problem)] then
                    errors[S(problem)] = true
                    Log("ERROR in the tooltip: " .. S(problem))
                end
            end)
        end
        return
    end
    local ok, problem
    if event == "UNIT_SPELLCAST_SENT" then
        ok, problem = pcall(Sent, ...)
    elseif event:sub(1, #SPELLCAST) == SPELLCAST then
        ok, problem = pcall(Cast, event, ...)
    else
        ok, problem = pcall(handlers[event], ...)
    end
    if not ok and not errors[S(problem)] then
        errors[S(problem)] = true
        Log("ERROR in " .. event .. ": " .. S(problem))
    end
end)

SLASH_ROOKIELEDGERFISHPROBE1 = "/fishprobe"
SlashCmdList.ROOKIELEDGERFISHPROBE = function(text)
    if (text or ""):lower():match("clear") then
        if log then
            for i = #log, 1, -1 do
                log[i] = nil
            end
        end
        -- What was written once only is written again in the emptied log.
        lastSkill, lastWindow, lastTooltip = nil, nil, nil
        seenSpells, errors = {}, {}
        print("|cff88ccfffishprobe|r log cleared")
    else
        chat = not chat
        print("|cff88ccfffishprobe|r chat lines " .. (chat and "on" or "off") .. ", " .. (log and #log or 0) .. " lines in the log")
    end
end
