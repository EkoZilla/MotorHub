-- MotorHub's mod for Motor Town (MotorHub: Mods > In the game). Its code is sealed in main.dat: it opens only inside
-- the running game, which holds the key. This file opens it on the game's first map load and runs it.
local SRC = debug.getinfo(1, "S").source             -- "@.../Mods/<mod>/Scripts/main.lua"
local DIR = (SRC:sub(2):gsub("[/\\][^/\\]*$", ""))   -- .../Scripts
local NAME = SRC:sub(2):match("([^/\\]+)[/\\][^/\\]+[/\\][^/\\]+$") or "MotorHub"
local function say(s) print("[" .. NAME .. "] " .. s .. "\n") end
local f = io.open(DIR .. "/main.dat", "rb")
local SEALED = f and f:read("*a") or ""
if f then f:close() end
local check, hex = SEALED:match("^(%d+)%s+(%x+)")
check = tonumber(check)
if not check then
    say("main.dat is missing or damaged, so this mod doesn't run: press Update or Install in MotorHub")
    return
end

local M31 = 2147483647
local function hash(s, h) for i = 1, #s do h = (h * 131 + s:byte(i)) % M31 end; return h end
local function valid(o)
    if type(o) ~= "userdata" and type(o) ~= "table" then return false end
    local ok, v = pcall(function() return o:IsValid() end)
    return ok and v == true
end
local function code_for(obj)                         -- the code, when one of obj's class names is the key
    local cls
    pcall(function() cls = obj:GetClass() end)
    for _ = 1, 12 do
        if not valid(cls) then return nil end
        local ok, key = pcall(function() return cls:GetFName():ToString() end)
        if ok and type(key) == "string" and hash(key, 7) == check then
            local s, out = hash(key, 1), {}
            if s == 0 then s = 1 end
            for i = 1, #hex, 2 do
                s = s * 16807 % M31
                out[#out + 1] = string.char((tonumber(hex:sub(i, i + 1), 16) - s % 256) % 256)
            end
            return table.concat(out)
        end
        local okp, sup = pcall(function() return cls:GetSuperStruct() end)
        cls = okp and sup or nil
    end
    return nil
end

local started, pending, hooked, hooks = false, nil, false, {}
local function run(code)                             -- the mod's own map hook rides on this file's, registered at start
    started, pending = true, nil
    local real = RegisterLoadMapPreHook
    if hooked then RegisterLoadMapPreHook = function(fn) hooks[#hooks + 1] = fn end end
    local ok, e = pcall(function() assert((loadstring or load)(code, SRC))() end)
    RegisterLoadMapPreHook = real
    if not ok then say("can't start: " .. tostring(e)) end
end

-- the key: the game's GameInstance, there before the first world; on a map load it comes with the engine, no search
hooked = pcall(RegisterLoadMapPreHook, function(engine, ...)
    if not started then
        if pending then
            run(pending)
        else
            local okg, gi = pcall(function()
                local e = engine.get and engine:get() or engine:Get()
                return e.GameInstance
            end)
            local code = okg and valid(gi) and code_for(gi)
            if code then run(code) end
        end
    end
    for _, fn in ipairs(hooks) do
        local ok, e = pcall(fn, engine, ...)
        if not ok then say("map hook: " .. tostring(e)) end
    end
end)

-- no map hook, or no key from it: the GameInstance by search, once UE4SS v4 has set up its object search
local t0 = os.time()
LoopInGameThreadWithDelay(2000, function()
    if started or pending then return true end
    if os.time() - t0 < 15 then return end
    local ok, gi = pcall(FindFirstOf, "GameInstance")
    pending = ok and valid(gi) and code_for(gi) or nil
    if pending then return true end
end)
LoopAsync(500, function()                            -- runs the code outside the game thread's loops, like a mod at start
    if started then return true end
    if pending then run(pending); return true end
end)
