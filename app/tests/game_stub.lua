-- A stand-in for the mod's sealed part (game.dat, whose source isn't published): same shape, but it reads a stand-in
-- car (test_mod.lua) instead of the game. test_connector.py seals it.
return function(api)
    local find, path_of = api.find, api.path_of
    local G, path = { DAMAGE = { "Icon1", "Icon2", "Icon3", "Icon4", "Icon5" } }, nil
    function G.damage(w)                           -- collapsed (1) or hidden (2): fine; else yellow, orange, red
        local vis = w:GetVisibility()
        if vis == 1 or vis == 2 then return 0 end
        local c = w.ColorAndOpacity
        return c.G > 0.75 and 1 or c.G > 0.25 and 2 or 3
    end
    function G.find_car()
        local pawn = api.pawn()                    -- checked before each call (see main.lua)
        path = pawn and path_of(pawn) or nil
    end
    function G.game_data()                         -- looked up by path every time, like the real one
        local o = path and find(path)
        if not o then path = nil; return nil end
        local ok, v = pcall(function() return o:Read() end)
        if not ok then api.once("direct", "can't read the car (" .. tostring(v) .. "): MotorHub's numbers only"); return nil end
        local out = { on = "1" }
        for k, x in pairs(v) do out[k] = x end
        return out
    end
    return G
end
