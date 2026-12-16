# HUD over the game

![The Mods page: a card per mod across the top, the picked one's settings below](../screenshots/mods.png)

**Mods**, in the column at the bottom left above Settings, opens the Mods page. It shows each mod as a card across the top: a picture, what it does in a few words, and its state (open, installed, how many mods are on, running). Under **Over the screen**, **Open** shows a see-through HUD strip (speed, gear, rev bar, tires, fuel, assist lamps, lap times, boost) that stays on top of the game. The first time it sits along the bottom of your main screen. Everything for it is set on that page; the HUD itself has no buttons.

1. Run the game **windowed or borderless**. Nothing can be drawn over exclusive fullscreen.
2. Move and resize the HUD, then press **Lock** on the Mods page or **Ctrl+Shift+O**. On Linux use its title bar and edges. On Windows it has no frame, so it stays see-through: drag it to move it, and drag the small grip in its bottom-right corner to resize it. Locked, it has no frame and your clicks go through to the game.
3. **Shows** picks what it shows: the HUD, or any dashboard. For the game, make a small dashboard with only the panels you want and pick it here.
4. **Pieces of the HUD** chooses what the HUD shows: tires, fuel, the ABS/TC/P/LIM lamps, speed and gear, lap times, the hot and shift lamps, boost. The band closes up around what's left.
5. To move it again, press **Ctrl+Shift+O**, also while you drive, or **Unlock** on the Mods page. **Ctrl+Shift+O** locks it again. **Close** closes it. Its place and size are saved as soon as you change them, so it opens in the same spot next time. **Reset place and size** puts it back along the bottom of the screen, showing the HUD with all its pieces (it asks first).

On Linux the HUD runs as an X11 window (XWayland on a Wayland desktop), the same as the game under Proton, so it can stay above it.

[All guide pages](../GUIDE.md)
