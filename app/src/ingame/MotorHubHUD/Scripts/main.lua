-- MotorHub in Motor Town (Overlay > In the game). Two jobs, both in the game's driving HUD (W_DrivingHUD_C):
-- 1. Hide the game's own parts listed in hide.txt (part names, one per line; MotorHub rewrites it, read every 2 s).
--    Render opacity, not visibility: the game sets the visibility of some parts itself, which made them flicker.
-- 2. Draw MotorHub's HUD: the band of the over-the-screen overlay (overlay.html), bottom centre. Its numbers come from
--    the game itself first (speed, revs, gear, fuel, lamps, damage icons: the sealed part, game.dat, see unseal), so
--    the band works without MotorHub. While MotorHub runs, live.txt adds what only telemetry has: tires, lap times,
--    boost, ABS (pieces that need them drop out without it). live.txt: key=value lines MotorHub writes ~30 times a second (on=0: no data or
--    paused; t= older than 3 s: MotorHub has stopped; end= repeats t= as the last line, so a read caught mid-write is
--    skipped). The picked pieces are in show.txt, kept by MotorHub. Without a car to read: MotorHub's numbers alone.
--    Linux: live.txt is in RAM (/dev/shm/motorhub, Z: in Wine); Windows: this mod's folder, a temporary file Windows
--    keeps in memory.
--    Pieces are TextBlocks copied from the game's own speed and unit texts (its font) and plain Images as coloured
--    boxes, added with UFUNCTIONs only: UE4SS can't write the engine's object pointers in UE 5.5, so parts are found
--    by object path (<HUD>.WidgetTree_<n>.<name>) instead of HUD fields. Round corners: UE 5's RoundedBox brush,
--    passed to SetBrush as a table (square boxes if UE4SS refuses it); arcs: short bars turned along a half ring.
-- Everything runs on the game thread in UE4SS's own loops: live.txt is read ~30 times a second, the bars move every
-- frame. (Jobs queued from another thread came in uneven steps, and piled up while a world loaded until UE4SS aborted.)
-- No hotkeys: UE4SS gets no keys under Proton.
local DIR = (debug.getinfo(1, "S").source:sub(2):gsub("[/\\][^/\\]*[/\\][^/\\]*$", ""))   -- .../Mods/MotorHubHUD
local DEFAULT = { "TachoMeter", "TachometerCanvas", "Gear", "GearWidget", "CircleImage", "DigitalSpeedometer",
    "LevelGauges", "ExtraGauges", "FuelGaugesHorizontalBox", "FuelGauge", "BoostGauge", "CoolantTempGauge",
    "MPG", "DashboardMFDWidget", "VehicleKeys" }
-- Proton (Steam sets STEAM_COMPAT_DATA_PATH, Proton WINEPREFIX): MotorHub writes live.txt in Linux's RAM, Z: in Wine.
-- Windows: only this mod's folder, so a Z: drive of Windows' own (an offline network drive) is never tried 30 times a second.
local WINE = os.getenv("STEAM_COMPAT_DATA_PATH") or os.getenv("WINEPREFIX")
local LIVE = WINE and { "Z:/dev/shm/motorhub/live.txt", DIR .. "/live.txt" } or { DIR .. "/live.txt" }

local broke = {}
local function once(key, msg)                      -- a problem is logged once, not 30 times a second
    if not broke[key] then print("[MotorHubHUD] " .. msg .. "\n"); broke[key] = true end
end

local function read(paths)                         -- the whole of the first file that opens
    for _, p in ipairs(paths) do
        local f = io.open(p, "r")
        if f then
            local s = f:read("*a")
            f:close()
            return s
        end
    end
end

local function path_of(o) return (o:GetFullName():match("^%S+ (.+)$")) end
local function valid(o)                            -- FindAllOf can hand back odd entries while the game loads
    if type(o) ~= "userdata" and type(o) ~= "table" then return false end
    local ok, v = pcall(function() return o:IsValid() end)
    return ok and v == true
end

local trees = {}                                   -- HUD path -> its WidgetTree path
local function tree_of(hud)
    local hp = path_of(hud)
    if trees[hp] then return trees[hp] end
    for _, t in ipairs(FindAllOf("WidgetTree") or {}) do
        local tp = valid(t) and path_of(t)
        if tp and tp:sub(1, #hp + 1) == hp .. "." and not tp:sub(#hp + 2):find(".", 1, true) then
            trees[hp] = tp
            return tp
        end
    end
end

-- The game's objects are never kept from one call to the next: they're looked up by path each time (a quick hash
-- lookup). The game deletes them when it leaves a world (main menu, map change); a kept one could then be freed
-- memory, and calling it crashed the game (2026-12-09). A fresh lookup only finds objects that still exist.
local function find(p)
    local w = StaticFindObject(p)
    return valid(w) and w or nil
end

local function huds()                              -- the driving HUDs in use (not the class default) and their trees
    local out = {}
    for _, hud in ipairs(FindAllOf("W_DrivingHUD_C") or {}) do
        if valid(hud) and not hud:GetFName():ToString():find("^Default__") then
            local tree = tree_of(hud)
            if tree then out[#out + 1] = { hud = hud, path = path_of(hud), tree = tree } end
        end
    end
    return out
end

-- ---- 1. hiding the game's parts ----
local hide, ALL, shown, said = {}, {}, {}, ""
for _, n in ipairs(DEFAULT) do ALL[n] = true; hide[n] = true end

local function apply_hide(list)
    local n, missing = 0, {}
    for _, h in ipairs(list) do
        for name in pairs(ALL) do
            local p = h.tree .. "." .. name
            local w = find(p)
            if w then
                if hide[name] then w:SetRenderOpacity(0.0); shown[p] = true; n = n + 1
                elseif shown[p] then w:SetRenderOpacity(1.0); shown[p] = nil end   -- switched back on in MotorHub
            elseif hide[name] then missing[#missing + 1] = name end
        end
    end
    table.sort(missing)
    return n, missing
end

-- ---- 2. MotorHub's own HUD: the overlay's band, its sizes in rem of overlay.html ----
local R = 30                                       -- units per rem: this one number sizes the whole band
local BIG, SMALL = 90, 24                          -- em of the game's SpeedTextBlock / UnitTextBlock in units (from a screenshot)
local FS = 0.8 * R                                 -- small labels: bigger than the overlay's .42-.5rem, to read in the game
local function rgba(r, g, b, a) return { R = r / 255, G = g / 255, B = b / 255, A = a or 1.0 } end
-- the overlay's colours; dim and off a little stronger than its .55 and .22, to read over the game
local TXT, DIM, OFF = rgba(242, 245, 251), rgba(225, 232, 245, 0.75), rgba(225, 232, 245, 0.3)
local RING = rgba(52, 56, 64)                      -- an arc's empty part: off over the band, opaque (its bars overlap)
local WARN, BAD, RPM, INK, BEST = rgba(255, 176, 32), rgba(255, 69, 69), rgba(250, 204, 21), rgba(10, 13, 20), rgba(192, 132, 252)
local CLEAR = rgba(0, 0, 0, 0)
local ORDER = { "tires", "fuelg", "lampsL", "mid", "laps", "lampsR", "boostg" }   -- the overlay's pieces, left to right
local PAD, GAP, FADE = 2 * R, 1.1 * R, 6           -- band padding, gap between pieces, strips per faded end
local REV = 10 * R                                 -- the rev bar's length; its fill reaches 10% past the end at the limiter
local REVFILL = 1.1 * REV
local drawn, seq, tints, rounded = {}, 0, true, true

local function template(h, ending)                 -- one of the game's own TextBlocks of this HUD, for its font
    for _, t in ipairs(FindAllOf("TextBlock") or {}) do
        local tp = valid(t) and path_of(t)
        if tp and tp:sub(1, #h.path) == h.path and tp:find(ending) then return t end
    end
end

local function new(class, outer, tmpl)
    seq = seq + 1
    local name = FName("MotorHub_" .. seq)
    if tmpl then return StaticConstructObject(tmpl:GetClass(), outer, name, 0, 0, false, false, tmpl) end
    return StaticConstructObject(StaticFindObject(class), outer, name)
end

local function at(c, w, x, y, sw, sh, ax, ay)      -- w into canvas c, its point (ax, ay) (0..1 of its size) at x, y
    local s = c:AddChildToCanvas(w)
    s:SetAutoSize(sw == nil)
    if sw then s:SetSize({ X = sw, Y = sh }) end
    if ax then s:SetAlignment({ X = ax, Y = ay }) end
    s:SetPosition({ X = x, Y = y })
    return s
end

-- line: an outline only, in colour oc. The game draws a rounded outline in the brush's own colour, ignoring the
-- Image's colour and render opacity (seen in the game 2026-12-09): outlines get their colour here, the band hides by visibility.
local function brush(round, line, oc)              -- UE 5's RoundedBox brush (anti-aliased), filled or only its outline
    local n = type(round) == "number" and round or 0
    local r = type(round) == "table" and round or { n, n, n, n }
    local on, none = { R = 1, G = 1, B = 1, A = 1 }, { R = 1, G = 1, B = 1, A = 0 }
    return { ImageSize = { X = 32, Y = 32 }, DrawAs = 4,
        TintColor = { SpecifiedColor = line and none or on, ColorUseRule = 0 },
        OutlineSettings = { CornerRadii = { X = r[1], Y = r[2], Z = r[3], W = r[4] }, Width = line or 0,
            Color = { SpecifiedColor = line and (oc or on) or none, ColorUseRule = 0 },
            RoundingType = round == "pill" and 1 or 0, bUseBrushTransparency = false } }
end

-- a box; round: a corner radius, {top left, top right, bottom right, bottom left} or "pill" (half its height);
-- line: only an outline that wide. If UE4SS can't set the brush, boxes stay square from then on.
local function rect(d, c, x, y, w, h, col, round, line)
    local i = new("/Script/UMG.Image", d.outer)
    if round and rounded then
        local ok, err = pcall(function()
            i:SetBrush(brush(round, line, col))
            local okr, kind = pcall(function() return tonumber(i.Brush.DrawAs) end)   -- nil: can't read it back, trust it
            if okr and kind and kind ~= 4 then error("brush came out as kind " .. kind) end
        end)
        if not ok then rounded = false; once("brush", "can't round corners (" .. tostring(err) .. "): square boxes instead") end
    end
    i:SetColorAndOpacity((line and rounded) and { R = 1, G = 1, B = 1, A = 1 } or col)
    return i, at(c, i, x, y, w, h)
end

local function outline(d, c, x, y, w, h, col, round, b)   -- one rounded outline, or four thin boxes
    if rounded then
        local i = rect(d, c, x, y, w, h, col, round, b)
        if rounded then return { i, round = round, line = b } end
        i:SetVisibility(2)                         -- the brush was refused just now: this one came out filled
    end
    return { (rect(d, c, x, y, w, b, col)), (rect(d, c, x, y + h - b, w, b, col)),
             (rect(d, c, x, y, b, h, col)), (rect(d, c, x + w - b, y, b, h, col)) }
end

local function tint(t, col)                        -- text colour (an FSlateColor); if UE4SS can't pass one: white, dimmed
    pcall(function() t:SetShadowColorAndOpacity({ R = 0, G = 0, B = 0, A = col == INK and 0 or 0.85 * col.A }) end)
    if tints and pcall(function() t:SetColorAndOpacity({ SpecifiedColor = col, ColorUseRule = 0 }) end) then return end
    if tints then tints = false; once("tint", "can't colour text: white, dimmed instead") end
    t:SetOpacity(col.A)
end

local function label(d, c, x, y, size, ax, ay, s, col, big)
    local t = new("/Script/UMG.TextBlock", d.outer, big and d.big or d.small)
    t:SetText(FText(s or ""))
    local k = size / (big and d.bigem or d.smallem)
    t:SetRenderTransformPivot({ X = ax, Y = ay })  -- scaled around the point that is placed
    t:SetRenderScale({ X = k, Y = k })
    pcall(function() t:SetShadowOffset({ X = 1.5, Y = 1.5 }) end)   -- the overlay's dark edge, readable over bright scenery
    at(c, t, x, y, nil, nil, ax, ay)
    tint(t, col or TXT)
    return t
end

local P = {}                                       -- each piece draws into its own canvas and returns its width, height

P.tires = function(d, c)                           -- four blocks laid out like the car: colour = temperature, number = tread
    local w, h, gx, gy, m, rr = 1.05 * R, 1.6 * R, 1.2 * R, 0.35 * R, 1.6 * R, 0.3 * R   -- m: room for the numbers
    local W, H = 2 * w + gx + 2 * m, 2 * h + gy
    outline(d, c, W / 2 - 0.25 * R, 0.15 * H, 0.5 * R, 0.7 * H, OFF, 0.25 * R, math.max(1.5, 0.05 * R))   -- the axle
    d.tires = {}
    for i = 1, 4 do
        local col, row = (i - 1) % 2, math.floor((i - 1) / 2)
        local x, y = m + col * (w + gx), row * (h + gy)
        local t = { box = rect(d, c, x, y, w, h, OFF, rr) }
        rect(d, c, x, y, w, 0.22 * h, rgba(255, 255, 255, 0.2), { rr, rr, 0, 0 })   -- the overlay's sheen, in two steps
        rect(d, c, x, y + 0.22 * h, w, 0.22 * h, rgba(255, 255, 255, 0.08))
        if col == 0 then t.text = label(d, c, x - 0.3 * R, y + h / 2, FS * 0.9, 1, 0.5, "", DIM)
        else t.text = label(d, c, x + w + 0.3 * R, y + h / 2, FS * 0.9, 0, 0.5, "", DIM) end
        d.tires[i] = t
    end
    return W, H
end

local function arc(d, c, key, name)                -- the overlay's arc gauge (radius 16 of its 40-wide svg): 36 short
    local W, N = 3.6 * R, 36                       -- bars turned along a half ring, round ends
    local cx, cy, r, t = W / 2, 1.76 * R, 1.28 * R, 0.32 * R
    local L = 2 * (r + t / 2) * math.sin(math.pi / N / 2) * 1.1   -- long enough to close the ring's outer edge
    local g = { segs = {}, lit = {}, f = 0, t = 0, cx = cx, cy = cy, r = r, cap = t }
    if rounded then
        g.c0 = rect(d, c, cx - r - t / 2, cy - t / 2, t, t, RING, "pill")
        rect(d, c, cx + r - t / 2, cy - t / 2, t, t, RING, "pill")
    end
    for i = 1, N do
        local a = math.pi * (1 - (i - 0.5) / N)
        local s = rect(d, c, cx + r * math.cos(a) - L / 2, cy - r * math.sin(a) - t / 2, L, t, RING)
        s:SetRenderTransformAngle(90 - math.deg(a))
        g.segs[i] = s
    end
    if rounded and g.c0 then g.c1, g.c1s = rect(d, c, cx - r - t / 2, cy - t / 2, t, t, RING, "pill") end   -- the value's end
    g.val = label(d, c, cx, 0.85 * R, 0.85 * R, 0.5, 0, "-", TXT)
    label(d, c, cx, 2.05 * R, FS * 0.85, 0.5, 0, name, DIM)
    d[key] = g
    return W, 2.05 * R + FS
end
P.fuelg = function(d, c) return arc(d, c, "fuelg", "FUEL L") end
P.boostg = function(d, c) return arc(d, c, "boostg", "BOOST BAR") end

local function pill(d, c, x, y, w, name, red)      -- a lamp: outlined and dim when off, filled when lit
    local h = 1.15 * R
    local p = { red = red, fill = rect(d, c, x, y, w, h, CLEAR, "pill") }
    p.edges = outline(d, c, x, y, w, h, OFF, "pill", math.max(1.5, 0.06 * R))
    p.text = label(d, c, x + w / 2, y + h / 2, FS * 0.85, 0.5, 0.5, name, OFF)
    return p
end

P.lampsL = function(d, c)
    local w, g, h = 2.1 * R, 0.3 * R, 1.15 * R
    for i, l in ipairs({ { "abs", "ABS" }, { "tc", "TC" }, { "hb", "P", true }, { "lim", "LIM" } }) do
        d.lamps[l[1]] = pill(d, c, ((i - 1) % 2) * (w + g), math.floor((i - 1) / 2) * (h + g), w, l[2], l[3])
    end
    return 2 * w + g, 2 * h + g
end

local G                                            -- the sealed part (see unseal): nil until unsealed, false if it can't be

-- the game's damage icons (G.DAMAGE): copied with the game's Image as template, so they bring its picture; dim until
-- the game shows its own, then in its colour (G.damage)
P.lampsR = function(d, c)                          -- HOT, SHIFT; under them the damage icons, two rows like lampsL
    local W, g, h, gi = 5.3 * R, 0.3 * R, 1.15 * R, 0.25 * R
    d.lamps.hot = pill(d, c, 0, 0, 2.1 * R, "HOT", true)
    d.lamps.shift = pill(d, c, 2.4 * R, 0, 2.9 * R, "SHIFT")
    local icons, total = {}, 0
    for _, name in ipairs(G and G.DAMAGE or {}) do
        local src = find(d.tree .. "." .. name)
        if src then
            local ok, a = pcall(function() local z = src.Brush.ImageSize; return z.X / z.Y end)   -- width per height
            a = ok and a and a > 0.2 and a < 5 and a or 1
            icons[#icons + 1] = { src = d.tree .. "." .. name, tmpl = src, a = a }
            total = total + a
        else once("dmg" .. name, "no " .. name .. " in the game's HUD: that damage icon is left out") end
    end
    local ih = math.min(R, (W - (#icons - 1) * gi) / math.max(total, 1))   -- icon height: the row fits under HOT, SHIFT
    local x = (W - ih * total - (#icons - 1) * gi) / 2
    d.dmg = {}
    for _, e in ipairs(icons) do
        local i = new(nil, d.outer, e.tmpl)
        at(c, i, x, h + g + (h - ih) / 2, ih * e.a, ih)
        i:SetVisibility(3); i:SetRenderOpacity(1.0); i:SetColorAndOpacity(OFF)   -- the copy starts as the game's was
        d.dmg[#d.dmg + 1] = { src = e.src, img = i }
        x = x + ih * e.a + gi
    end
    return W, 2 * h + g
end

P.mid = function(d, c)                             -- rev bar, then speed | gear, then km/h and rpm
    local b = 0.22 * R
    rect(d, c, R, 0, REV, b, OFF, "pill")
    d.rev, d.revs = rect(d, c, R, 0, 0, b, TXT, "pill")
    d.revf, d.revt = 0, 0
    local cy, x = 1.97 * R, 6.27 * R               -- the row's middle, the speed's right edge
    d.speed = label(d, c, x, cy, 2.5 * R, 1, 0.5, "0", TXT, true)
    rect(d, c, x + 0.8 * R, cy - 1.2 * R, math.max(2, 0.07 * R), 2.4 * R, rgba(242, 245, 251, 0.8))
    d.gear = label(d, c, x + 1.67 * R, cy, 3 * R, 0, 0.5, "N", TXT, true)
    label(d, c, 4.8 * R, 3.72 * R, FS, 1, 0, "km/h", DIM)
    d.rpm = label(d, c, 7.2 * R, 3.72 * R, FS, 0, 0, "0 rpm", DIM)
    return 12 * R, 3.72 * R + 1.2 * FS
end

P.laps = function(d, c)
    for i, l in ipairs({ { "cur", "LAP" }, { "last", "LAST" }, { "best", "BEST" } }) do
        local y = (i - 0.5) * 0.95 * R
        label(d, c, 0, y, FS * 0.85, 0, 0.5, l[2], DIM)
        d.laps[l[1]] = label(d, c, 2.0 * R, y, FS, 0, 0.5, "-", l[1] == "best" and BEST or TXT)
    end
    return 4.9 * R, 2.85 * R
end

local function build(h)
    local host = find(h.tree .. ".CanvasPanel_0")  -- the driving HUD's full-screen canvas
    if not host then return nil end
    local big = template(h, "DigitalSpeedometer%.WidgetTree_%d+%.SpeedTextBlock$")
    local small = template(h, "DigitalSpeedometer%.WidgetTree_%d+%.UnitTextBlock$")
    local d = { tree = h.tree, outer = find(h.tree), big = big, small = small or big, last = {}, pieces = {}, lamps = {}, laps = {} }
    d.bigem = big and BIG or 24                    -- no game font: UMG's default text, 24
    d.smallem = small and SMALL or d.bigem
    d.band = new("/Script/UMG.CanvasPanel", d.outer)
    d.bandpath = path_of(d.band)
    d.band:SetVisibility(2)                        -- Hidden (2) / HitTestInvisible (3): see brush()
    d.slot = host:AddChildToCanvas(d.band)
    d.slot:SetAnchors({ Minimum = { X = 0.5, Y = 1.0 }, Maximum = { X = 0.5, Y = 1.0 } })
    d.slot:SetAlignment({ X = 0.5, Y = 1.0 })
    d.slot:SetAutoSize(false)
    d.slot:SetPosition({ X = 0.0, Y = -0.5 * R })
    -- the background: dark in the middle, fading out to both ends, a thin light line on top (placed by layout)
    local _, mid = rect(d, d.band, 0, 0, 0, 0, rgba(6, 9, 16, 0.68))
    local _, line = rect(d, d.band, 0, 0, 0, 0, rgba(255, 255, 255, 0.28))
    d.bg = { mid = mid, line = line, ends = {} }
    for i = 1, FADE do
        for side = 0, 1 do
            local _, bg = rect(d, d.band, 0, 0, 0, 0, rgba(6, 9, 16, 0.68 * (i - 0.5) / FADE))
            local _, ln = rect(d, d.band, 0, 0, 0, 0, rgba(255, 255, 255, 0.28 * (i - 0.5) / FADE))
            d.bg.ends[#d.bg.ends + 1] = { i = i, side = side, bg = bg, line = ln }
        end
    end
    for _, id in ipairs(ORDER) do
        local c = new("/Script/UMG.CanvasPanel", d.outer)
        local s = d.band:AddChildToCanvas(c)
        s:SetAutoSize(false)
        local w, hh = P[id](d, c)
        s:SetSize({ X = w, Y = hh })
        d.pieces[id] = { c = c, s = s, w = w, h = hh }
    end
    print("[MotorHubHUD] drew MotorHub's HUD" .. (big and "" or ", without the game's font") .. (rounded and ", round corners" or "") .. "\n")
    return d
end

local function layout(d, show)                     -- the shown pieces side by side, centred; hidden ones take no room
    local x, H = PAD, 0
    for _, id in ipairs(ORDER) do if show[id] then H = math.max(H, d.pieces[id].h) end end
    for _, id in ipairs(ORDER) do
        local p = d.pieces[id]
        p.c:SetVisibility(show[id] and 3 or 2)
        if show[id] then
            p.s:SetPosition({ X = x, Y = 0.3 * R + (H - p.h) / 2 })
            x = x + p.w + GAP
        end
    end
    local W, BH, lh = x - GAP + PAD, H + 0.65 * R, math.max(1, 0.04 * R)
    local e, f = PAD / FADE, 0.2 * W / FADE        -- strip widths: the dark ends span 3rem, the line's ends 20%
    d.slot:SetSize({ X = W, Y = BH })
    d.bg.mid:SetPosition({ X = PAD, Y = 0 }); d.bg.mid:SetSize({ X = W - 2 * PAD, Y = BH })
    d.bg.line:SetPosition({ X = 5 * f, Y = 0 }); d.bg.line:SetSize({ X = W - 10 * f, Y = lh })
    for _, s in ipairs(d.bg.ends) do               -- strip 1 is the outermost, the faintest
        s.bg:SetPosition({ X = s.side == 0 and (s.i - 1) * e or W - s.i * e, Y = 0 }); s.bg:SetSize({ X = e, Y = BH })
        s.line:SetPosition({ X = s.side == 0 and (s.i - 1) * f or W - s.i * f, Y = 0 }); s.line:SetSize({ X = f, Y = lh })
    end
end

local function changed(d, key, v)                  -- widgets are only touched when what they show changes
    if d.last[key] == v then return false end
    d.last[key] = v
    return true
end
local function text(d, key, t, s) if changed(d, key, s) then t:SetText(FText(s)) end end

local function light(p, col)                       -- a lamp lit in col, or off (col nil/false)
    p.fill:SetColorAndOpacity(col or CLEAR)
    if p.edges.round then p.edges[1]:SetBrush(brush(p.edges.round, p.edges.line, col or OFF))
    else for _, e in ipairs(p.edges) do e:SetColorAndOpacity(col or OFF) end end
    tint(p.text, col and INK or OFF)
end

local function update(d, v)                        -- new numbers, ~30 times a second (see merge)
    local on = v.on == "1"
    if changed(d, "show", on and v.show or "") and on then
        local show, any = {}, false
        for id in v.show:gmatch("[^,]+") do if d.pieces[id] then show[id] = true; any = true end end
        layout(d, show)
        d.any = any
    end
    on = on and d.any
    if changed(d, "on", on) then d.band:SetVisibility(on and 3 or 2) end
    d.on = on
    if not on then return end
    local rev = tonumber(v.rev) or 0
    local shift = rev > 0.95
    d.revt = rev
    text(d, "speed", d.speed, v.speed or "0")
    text(d, "gear", d.gear, v.gear or "N")
    if changed(d, "gearc", shift) then tint(d.gear, shift and BAD or TXT) end
    text(d, "rpm", d.rpm, (v.rpm or "0") .. " rpm")
    d.fuelg.t, d.fuelg.lo = tonumber(v.fuel) or 0, v.lo == "1"
    text(d, "litres", d.fuelg.val, v.litres or "-")
    d.boostg.t = math.max(0, math.min(1, (tonumber(v.boost) or 0) / 2))
    text(d, "boost", d.boostg.val, v.boost or "-")
    for k, p in pairs(d.lamps) do
        local lit = (k == "shift" and shift) or v[k] == "1"
        if changed(d, "lamp" .. k, lit) then light(p, lit and (p.red and BAD or WARN)) end
    end
    for i, p in ipairs(d.dmg or {}) do              -- the game's yellow, orange, red in the band's own tones
        local ok, lv = pcall(G.damage, find(p.src))   -- fails without the icon: dim
        local col = ok and ({ RPM, WARN, BAD })[lv] or nil
        if changed(d, "dmg" .. i, col or false) then p.img:SetColorAndOpacity(col or OFF) end
    end
    for k, t in pairs(d.laps) do text(d, k, t, v[k] or "-") end
    for i, t in ipairs(d.tires) do
        local s = v["t" .. i] or ""
        if changed(d, "t" .. i, s) then
            local r, g, b, n = s:match("([%d.]+),([%d.]+),([%d.]+),(-?%d+)")
            t.box:SetColorAndOpacity(r and { R = tonumber(r), G = tonumber(g), B = tonumber(b), A = 1.0 } or OFF)
            t.text:SetText(FText(n or ""))
        end
    end
end

local K = 0.35                                     -- how far a bar moves towards its value per frame: set from the
local function ease(a, b)                          -- frames counted per read (~40 ms to get there), see the loops
    local n = a + (b - a) * K
    return math.abs(b - n) < 0.002 and b or n
end
local function mix(a, b, t)
    return { R = a.R + (b.R - a.R) * t, G = a.G + (b.G - a.G) * t, B = a.B + (b.B - a.B) * t, A = a.A + (b.A - a.A) * t }
end

local function frame(d)                            -- every frame: the bars glide to the newest numbers
    d.revf = ease(d.revf, d.revt)
    if changed(d, "revw", math.floor(REVFILL * d.revf + 0.5)) then d.revs:SetSize({ X = d.last.revw, Y = 0.22 * R }) end
    local c = d.revf > 0.95 and BAD or d.revf > 0.8 and RPM or TXT
    if changed(d, "revc", c) then d.rev:SetColorAndOpacity(c) end
    for _, g in ipairs({ d.fuelg, d.boostg }) do
        g.f = ease(g.f, g.t)
        local col = g.lo and BAD or TXT
        for i, s in ipairs(g.segs) do                -- the bar the value ends in is partly lit
            local a = math.floor(math.max(0, math.min(1, g.f * #g.segs - (i - 1))) * 10 + 0.5) / 10
            local key = a .. (g.lo and "lo" or "")
            if g.lit[i] ~= key then g.lit[i] = key; s:SetColorAndOpacity(mix(RING, col, a)) end
        end
        if g.c1 then                                 -- round ends: the start, and one that follows the value
            local key = g.f > 0.005 and (g.lo and "lo" or "on") or "off"
            if g.lit.c ~= key then
                g.lit.c = key
                g.c0:SetColorAndOpacity(key == "off" and RING or col); g.c1:SetColorAndOpacity(key == "off" and RING or col)
            end
            local a = math.pi * (1 - g.f)
            local x = math.floor((g.cx + g.r * math.cos(a) - g.cap / 2) * 2 + 0.5) / 2
            local y = math.floor((g.cy - g.r * math.sin(a) - g.cap / 2) * 2 + 0.5) / 2
            if g.lit.x ~= x or g.lit.y ~= y then g.lit.x, g.lit.y = x, y; g.c1s:SetPosition({ X = x, Y = y }) end
        end
    end
end

-- ---- loops, both on the game thread ----
-- ---- 3. the numbers: the game's own first, MotorHub's for what only telemetry has ----
-- What the mod reads from the game itself is kept sealed in game.dat (its source isn't published).
-- Without it, or if it can't be opened: MotorHub's numbers alone, no damage icons.
local M31 = 2147483647
local function hash(s, h) for i = 1, #s do h = (h * 131 + s:byte(i)) % M31 end; return h end
local SEALED = read({ DIR .. "/game.dat" })
-- the player's pawn, or nil. Each object is checked before it's called: a method on a null UObject (no PlayerController
-- yet, or one with no pawn, as in the main menu) crashes the game natively, which pcall can't catch. Nil: tried again
-- a second later, like a missing HUD.
local function player_pawn()
    local okc, pc = pcall(FindFirstOf, "PlayerController")
    if not (okc and valid(pc)) then return nil end
    local okp, pawn = pcall(function() return pc:K2_GetPawn() end)
    return okp and valid(pawn) and pawn or nil
end
local api = { find = find, valid = valid, path_of = path_of, once = once, pawn = player_pawn }
local function unseal()                            -- true once G is ready
    if G ~= nil then return G ~= false end
    local check, hex = (SEALED or ""):match("^(%d+)%s+(%x+)")
    if not check then G = false; once("seal", "no game.dat: MotorHub's numbers only"); return false end
    local pawn, cls = player_pawn(), nil
    if pawn then pcall(function() cls = pawn:GetClass() end) end
    for _ = 1, 12 do
        if not valid(cls) then return false end
        local ok, key = pcall(function() return cls:GetFName():ToString() end)
        if ok and type(key) == "string" and hash(key, 7) == tonumber(check) then
            local s, out = hash(key, 1), {}
            if s == 0 then s = 1 end
            for i = 1, #hex, 2 do
                s = s * 16807 % M31
                out[#out + 1] = string.char((tonumber(hex:sub(i, i + 1), 16) - s % 256) % 256)
            end
            local okl, res = pcall(function() return assert((loadstring or load)(table.concat(out), "=game"))()(api) end)
            G = okl and res or false
            if okl then print("[MotorHubHUD] reading the game\n") else once("seal", "can't load game.dat: " .. tostring(res)) end
            return okl
        end
        local okp, sup = pcall(function() return cls:GetSuperStruct() end)
        cls = okp and sup or nil
    end
    return false
end

local EXTRA = { "abs", "boost", "cur", "last", "best", "t1", "t2", "t3", "t4" }   -- only telemetry has these
local NEEDS = { tires = "t1", laps = "cur", boostg = "boost" }   -- pieces drawn only while MotorHub sends their numbers
local SHOW                                         -- the pieces picked in MotorHub (show.txt); nil: not written yet
local function merge(g, mh)                        -- g: the game's numbers, mh: MotorHub's (nil when it isn't running)
    if not g then return mh or { on = "0" } end    -- no car the mod can read: MotorHub's numbers alone, if any
    for _, k in ipairs(EXTRA) do g[k] = mh and mh[k] end
    local show = {}
    for id in (SHOW or (mh and mh.show) or table.concat(ORDER, ",")):gmatch("[^,]+") do
        if not NEEDS[id] or g[NEEDS[id]] then show[#show + 1] = id end
    end
    g.show = table.concat(show, ",")
    return g
end

local START = 15                                   -- seconds after loading: UE4SS v4 sets up its object search first
local t0, n, raw, live, list, tries = os.time(), 0, nil, { on = "0" }, {}, {}
local frames, seen = 0, 0                          -- frames counted by the frame loop; frames at the last read
local stat = { from = 0, reads = 0, new = 0, frames = 0, age = 0, every = 10 }   -- timing, logged while data comes in

LoopInGameThreadWithDelay(33, function()
    if os.time() - t0 < START then return end
    local ok, err = pcall(function()
        n = n + 1
        local per = math.max(frames - seen, 0.25)   -- frames since the last read (~33 ms): the bars' step per frame,
        seen = frames                               -- time-based, however often UE4SS runs the frame loop
        K = 1 - math.exp(-0.033 / per / 0.04)
        local s = read(LIVE)
        if s and s ~= raw then
            raw = s
            local v = {}
            for k, x in s:gmatch("([%w_]+)=([^\n]*)") do v[k] = x end
            if v.on and (v.on ~= "1" or v["end"] == v.t) then   -- on=1 with end= unlike t=: caught mid-write (Windows
                live = v                                        -- overwrites the file in place): skipped
                if v.on == "1" and v.t then stat.new = stat.new + 1; stat.age = stat.age + os.time() - tonumber(v.t) end
            end
        end
        local fresh = math.abs(os.time() - (tonumber(live.t) or 0)) <= 3
        stat.reads = stat.reads + 1
        if not fresh or live.on ~= "1" then stat.from = 0
        elseif stat.from == 0 then stat.from, stat.reads, stat.new, stat.age, stat.frames = os.time(), 0, 0, 0, frames
        elseif os.time() - stat.from >= stat.every then   -- os.time() has whole seconds: age averaged over reads, +0.5 s
            local secs = os.time() - stat.from
            print(string.format("[MotorHubHUD] timing: %.0f reads/s, %.0f new data/s, %.0f frames/s, data %.0f ms old on average\n",
                stat.reads / secs, stat.new / secs, (frames - stat.frames) / secs, stat.new > 0 and 1000 * (stat.age / stat.new + 0.5) or -1))
            stat.from, stat.reads, stat.new, stat.age, stat.frames, stat.every = os.time(), 0, 0, 0, frames, 60
        end
        if n % 60 == 1 then                        -- hide.txt and show.txt every 2 s; none: the defaults
            local sh = read({ DIR .. "/show.txt" })
            if sh then SHOW = sh:match("[%w_,]+") or "" end
            local h = read({ DIR .. "/hide.txt" })
            if h then
                hide = {}
                for l in h:gmatch("[^\r\n]+") do
                    l = l:match("^%s*(.-)%s*$")
                    if l ~= "" then hide[l] = true; ALL[l] = true end
                end
            end
        end
        if n % 30 == 1 then                        -- the HUDs, the game's parts and the car: once a second
            list = huds()
            if G == nil and unseal() then          -- bands drawn before have no damage icons: drawn again
                for p, d in pairs(drawn) do
                    local b = find(d.bandpath)
                    if b then b:RemoveFromParent() end
                    drawn[p], tries[p] = nil, nil
                end
            end
            if G then G.find_car() end
            local k, missing = apply_hide(list)
            local now = string.format("%d HUD(s), %d part(s) hidden%s", #list, k, #missing > 0 and ("; not found: " .. table.concat(missing, ", ")) or "")
            if now ~= said then print("[MotorHubHUD] " .. now .. "\n"); said = now end
        end
        local mh = fresh and live.on == "1" and live or nil   -- MotorHub's numbers, while it runs
        local v = merge(G and G.game_data(), mh)
        for _, h in ipairs(list) do
            local d = drawn[h.path]
            if not (d and find(d.bandpath)) then
                d, drawn[h.path] = nil, nil
                local t = tries[h.path]
                if (t == nil or n % 60 == 0) and (t or 0) < 5 then   -- a new HUD at once, then every 2 s; 5 failures at
                    local okb, res = pcall(build, h)                  -- most: a failed try may leave pieces behind
                    if okb then d = res; drawn[h.path] = res; tries[h.path] = t or 0   -- tried: again only every 2 s
                    else tries[h.path] = (t or 0) + 1; once("build", "can't draw: " .. tostring(res)) end
                end
            end
            if d then
                local oku, e = pcall(update, d, v)
                if not oku then once("update", "can't update: " .. tostring(e)) end
            end
        end
    end)
    if not ok then once("loop", "error: " .. tostring(err)) end
end)

LoopInGameThreadAfterFrames(1, function()
    frames = frames + 1
    local ok, err = pcall(function()
        for k, d in pairs(drawn) do
            if not find(d.bandpath) then drawn[k] = nil   -- gone with its world (map change, main menu): forgotten
            elseif d.on then frame(d) end
        end
    end)
    if not ok then once("frame", "can't move the bars: " .. tostring(err)) end
end)
print("[MotorHubHUD] loaded from " .. DIR .. "; live data from " .. LIVE[1] .. "\n")
