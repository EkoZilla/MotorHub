-- The in-game mod (app/src/ingame/MotorHubHUD/Scripts/main.lua) against stand-ins for UE4SS and the game's widgets:
-- it hides the game's parts, draws the band, shows live.txt's numbers, touches no widget when nothing changes, closes
-- the gap of a switched-off piece, hides the band on old data, and still draws when UE4SS refuses rounded brushes.
-- Then a car: game.dat (in the folder, sealed by test_connector.py) is unsealed, its
-- numbers win over MotorHub's, the game's damage icons are copied and lit, and a deleted car is never called again.
-- The car and icons come from a fixture: the stand-in one below for game_stub.lua, or the private one for the real part.
-- Run by test_connector.py: luajit (or lua) test_mod.lua <main.lua> <folder with game.dat> [nobrush|-] [fixture.lua]
local main, dir, nobrush, fixture = arg[1], arg[2], arg[3] == "nobrush", arg[4]
local now = 1000000
os.time = function() return now end
os.getenv = function() return nil end              -- not under Proton: live.txt is read from the mod's folder
local delay, frames = {}, {}
function LoopInGameThreadWithDelay(ms, f) delay[#delay + 1] = f; return 1 end
function LoopInGameThreadAfterFrames(n, f) frames[#frames + 1] = f; return 2 end
function FName(s) return s end
function FText(s) return s end
local log = {}
print = function(s) log[#log + 1] = s end

local objects, calls = {}, 0
local function widget(path, class)
    local w = { path = path, class = class, children = {}, opacity = 1, text = "" }
    local function m(name, f) w[name] = function(self, ...) calls = calls + 1; if f then return f(self, ...) end end end
    w.IsValid = function() return true end
    w.GetFullName = function() return (class or "Widget") .. " " .. path end
    w.GetFName = function() return { ToString = function() return path:match("[^.]+$") end } end
    w.GetClass = function() return class end
    w.GetVisibility = function(self) return self.vis end
    m("SetRenderOpacity", function(self, o) self.opacity = o end)
    m("SetVisibility", function(self, v) self.vis = v end)
    m("SetText", function(self, t) self.text = t end)
    m("SetRenderScale"); m("SetRenderTransformPivot"); m("SetOpacity"); m("SetShadowOffset"); m("SetShadowColorAndOpacity")
    m("SetRenderTransformAngle", function(self, a) self.angle = a end)
    m("SetColorAndOpacity", function(self, c) self.color = c.SpecifiedColor or c end)
    m("RemoveFromParent", function(self)
        for i, c in ipairs(self.parent.children) do if c == self then table.remove(self.parent.children, i); break end end
    end)
    if not nobrush then m("SetBrush", function(self, b) self.Brush = { DrawAs = b.DrawAs } end) end
    m("AddChildToCanvas", function(self, c)
        self.children[#self.children + 1] = c
        c.parent = self
        local s = {}
        for _, k in ipairs({ "SetPosition", "SetAutoSize", "SetSize", "SetAnchors", "SetAlignment" }) do
            s[k] = function(_, v) calls = calls + 1; s[k:sub(4)] = v end
        end
        c.slot = s
        return s
    end)
    objects[path] = w
    return w
end
local hud = widget("/Game/Map.Map:PersistentLevel.HUD_1.WidgetTree_1.W_DrivingHUD_C_1", "W_DrivingHUD_C")
local tree = widget(hud.path .. ".WidgetTree_2", "WidgetTree")
local host = widget(tree.path .. ".CanvasPanel_0", "CanvasPanel")
local tacho = widget(tree.path .. ".TachoMeter")
widget(tree.path .. ".DigitalSpeedometer.WidgetTree_3.SpeedTextBlock", "TextBlock")
widget(tree.path .. ".DigitalSpeedometer.WidgetTree_3.UnitTextBlock", "TextBlock")
local function chain(names)                        -- a class and its parents, as UE4SS hands them out
    local c
    for i = #names, 1, -1 do
        local up, n = c, names[i]
        c = { IsValid = function() return true end, GetFName = function() return { ToString = function() return n end } end,
              GetSuperStruct = function() return up end }
    end
    return c
end
local F = fixture and dofile(fixture) or {         -- the stand-in car for game_stub.lua: it hands its numbers over as they are
    icons = { "Icon1", "Icon2", "Icon3", "Icon4", "Icon5" },
    car = function(widget, chain, carp)
        local veh, v = widget(carp, "Car_C"), { speed = "90", gear = "2", rpm = "3850", litres = "25", fuel = "0.5", rev = "0.5" }
        veh.GetClass = function() return chain({ "Car_C", "TestVehicle", "Pawn" }) end
        veh.Read = function() return v end
        return { pawn = veh, paths = { carp },
            reverse = function() v.gear = "R" end,
            fail = function(on) veh.Read = on and function() error("gone") end or function() return v end end,
            spy = function() local c = {}; veh.Read = function() c.called = true; return v end; return c end }
    end }
local icon = {}                                    -- the game's damage icons: collapsed (1) while the part is fine
for i, n in ipairs(F.icons) do
    icon[i] = widget(tree.path .. "." .. n, "Image")
    icon[i].vis, icon[i].ColorAndOpacity = 1, { R = 1, G = 1, B = 0, A = 1 }
end
icon[1].vis, icon[1].ColorAndOpacity, icon[1].Brush = 4, { R = 1, G = 0, B = 0, A = 1 }, { ImageSize = { X = 64, Y = 32 } }
function FindAllOf(c)
    local out = {}
    for _, o in pairs(objects) do if o.class == c then out[#out + 1] = o end end
    return out
end
local looks = 0                                    -- lookups by path, to see what the frame loop still looks for
function StaticFindObject(p) looks = looks + 1; return objects[p] or { IsValid = function() return false end } end
function StaticConstructObject(class, outer, name) return widget(outer.path .. "." .. name, type(class) == "string" and class or "Made") end

local function live(s, torn)                       -- as MotorHub writes it: end= repeats t= (torn: caught mid-write)
    local t = s:match("\nt=([^\n]*)")
    if t then s = s .. "end=" .. (torn and "0" or t) .. "\n" end
    local f = assert(io.open(dir .. "/live.txt", "w"))
    f:write(s)
    f:close()
end
local function run(reads, per)                     -- the game: `per` frames for every read of live.txt
    for _ = 1, reads do
        delay[1]()
        for _ = 1, per or 2 do frames[1]() end
    end
end
local function texts(w, out)
    out = out or {}
    for _, c in ipairs(w.children) do
        if c.text ~= "" then out[c.text] = true end
        texts(c, out)
    end
    return out
end
local function count(w, key, n)
    n = n or 0
    for _, c in ipairs(w.children) do n = count(c, key, n + (c[key] and 1 or 0)) end
    return n
end
local function copies(w, n)                        -- the band's copies of the game's damage icons
    n = n or 0
    for _, c in ipairs(w.children) do
        n = copies(c, n + ((c.class == "Image" and c.path:find("MotorHub_")) and 1 or 0))
    end
    return n
end
local function painted(w, r, g, n)                 -- widgets in colour (r, g) of 255
    n = n or 0
    for _, c in ipairs(w.children) do
        local k = c.color
        n = painted(c, r, g, n + ((k and math.abs(k.R - r / 255) < 0.01 and math.abs(k.G - g / 255) < 0.01) and 1 or 0))
    end
    return n
end
local function said(pat)
    for _, l in ipairs(log) do if l:find(pat) then return true end end
    return false
end

debug.getinfo = function() return { source = "@" .. dir .. "/Scripts/main.lua" } end   -- the mod finds its folder from this
dofile(main)
assert(said("loaded from"), "no load line")
now = now + 20                                     -- past the start delay
live("on=1\nt=" .. now .. ".25\nshow=tires,fuelg,lampsL,mid,laps,lampsR,boostg\nspeed=123\ngear=3\nrev=0.97\nrpm=6400\n" ..
    "fuel=0.5\nlitres=40\nlo=0\nboost=1.2\nabs=1\ntc=0\nlim=0\nhb=0\nhot=0\ncur=1:02.3\nlast=-\nbest=1:00.1\n" ..
    "t1=0.9,0.7,0.1,97\nt2=0.9,0.7,0.1,96\n")
run(70)
assert(said("drew MotorHub's HUD"), "nothing drawn: " .. table.concat(log))
for _, l in ipairs(log) do
    assert(not l:find("error") and not l:find("can't draw") and not l:find("can't update") and not l:find("can't move"), l)
end
assert(tacho.opacity == 0, "the game's rev counter is still shown")
local band = host.children[1]
assert(band and band.vis == 3, "band not shown")
assert(band.slot.Anchors.Minimum.X == 0.5 and band.slot.Alignment.Y == 1, "band not at the bottom centre")
local t = texts(band)
for _, s in ipairs({ "123", "3", "6400 rpm", "1:02.3", "1:00.1", "40", "1.2", "97", "km/h", "BOOST BAR" }) do
    assert(t[s], "missing text " .. s)
end
local full = band.slot.Size.X
if nobrush then
    assert(said("can't round corners") and count(band, "Brush") == 0, "no fallback to square boxes")
else
    assert(said("round corners") and count(band, "Brush") > 20, "no rounded boxes")
end
assert(count(band, "angle") == 72, "arc bars not turned along the arcs")
assert(copies(band) == 0, "damage icons without the game's part unsealed")

local before = calls
run(30)
assert(calls - before <= 2, "widgets touched with unchanged data: " .. (calls - before))

live("on=1\nt=" .. now .. ".5\nshow=mid\nspeed=50\ngear=2\nrev=0.3\n")
run(3)
assert(band.slot.Size.X < full / 2, "switched-off pieces still take room")
assert(texts(band)["50"], "speed not updated")
live("on=1\nt=" .. now .. ".75\nshow=mid\nspeed=77\ngear=2\nrev=0.3\n", true)   -- half old, half new: skipped
run(3)
assert(texts(band)["50"] and not texts(band)["77"], "a read caught mid-write was drawn")

now = now + 10                                     -- MotorHub stopped: the data gets old
run(3)
assert(band.vis == 2, "band shown with old data")

-- the game's own numbers: a car the mod reads itself (speed, revs, gear, fuel, lamps); MotorHub adds tires, laps, boost
local carp = "/Game/Map.Map:PersistentLevel.Car_C_1"
local car = F.car(widget, chain, carp)
local asked = false                                -- a world loading: the controller is a dead object, never called
function FindFirstOf(c) return { IsValid = function() return false end, K2_GetPawn = function() asked = true end } end
run(31)
assert(not asked and not said("reading the game"), "a dead controller was called")
function FindFirstOf(c) return { IsValid = function() return true end, K2_GetPawn = function() return car.pawn end } end
local ALLP = "show=tires,fuelg,lampsL,mid,laps,lampsR,boostg\n"
local function mhub(t) live("on=1\nt=" .. t .. "\n" .. ALLP .. "speed=123\ngear=5\nrev=0.9\nrpm=6900\nfuel=0.9\nlitres=45\n" ..
    "boost=1.2\nabs=1\ncur=1:02.3\nlast=-\nbest=1:00.1\nt1=0.9,0.7,0.1,97\nt2=0.9,0.7,0.1,96\n") end
mhub(now .. ".1")
run(61)                                            -- the car is looked up once a second; the band is drawn again
assert(said("reading the game"), "game.dat not unsealed: " .. table.concat(log))
assert(#host.children == 1, "the band drawn before unsealing is still there")
band = host.children[1]
t = texts(band)
assert(band.vis == 3 and t["90"] and t["2"] and t["3850 rpm"] and t["25"] and not t["123"], "the game's numbers not used")
assert(t["97"] and t["1:02.3"] and t["1.2"], "MotorHub's tires, laps or boost missing")
assert(copies(band) == 5, "not every damage icon copied: " .. copies(band))
assert(painted(band, 255, 69) >= 1, "damage not lit red")
local yellow = painted(band, 250, 204)
icon[2].vis = 4                                    -- another part gets damaged: the game shows its icon in yellow
run(2)
assert(painted(band, 250, 204) > yellow, "damage not lit yellow")
local both = band.slot.Size.X
car.reverse()
run(2)
assert(texts(band)["R"], "reverse not shown as R")
now = now + 10                                     -- MotorHub closed: the band goes on with the game's numbers
run(3)
assert(band.vis == 3 and texts(band)["90"], "band gone without MotorHub")
assert(band.slot.Size.X < both, "tires, laps and boost still take room without their numbers")
local f = assert(io.open(dir .. "/show.txt", "w")); f:write("mid\n"); f:close()   -- the pieces picked in MotorHub
run(61)
assert(band.slot.Size.X < both / 2, "show.txt not followed")
os.remove(dir .. "/show.txt")
car.fail(true)                                     -- a game update renamed something: MotorHub's numbers alone
mhub(now .. ".2")
run(3)
assert(said("can't read the car") and texts(band)["123"], "no fallback to MotorHub's numbers")
car.fail(false)
local spy = car.spy()
for _, p in ipairs(car.paths) do objects[p] = nil end   -- the game deletes the car (main menu): it must never be
run(40)                                            -- called again (that crashed the game)
assert(not spy.called, "a deleted car was called")
objects[band.path], objects[hud.path] = nil, nil   -- the world is left: its HUD and the band go with it
frames[1]()
local before = looks
frames[1]()
assert(looks == before, "a band of a world left behind is still looked up every frame")
io.write("mod ok" .. (nobrush and " (square boxes)" or "") .. "\n")
