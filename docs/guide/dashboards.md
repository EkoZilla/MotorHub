# Dashboards, window and look

Your own dashboards, sharing them, the window size and the look.

## Your dashboards
The sidebar on the left lists your dashboards; the blue arrows at its bottom fold it down to icons.
Built in are **Cockpit** (driving), **Tunes** (runs and setup A/B) and **Stats** (laps, power curve, G-force, motion, analysis).
- **Edit layout**: drag a panel by its title to move it, drag its bottom-right corner to resize it,
  **×** removes it. Press **Done** (or Esc) when finished.
- **Add panel**: every panel that isn't on the dashboard yet, grouped by colour: cyan for driving,
  blue for the car, magenta for the session and analysis.
- **New dashboard** makes an empty one; **Rename**, **Reset** and **Delete dashboard** are in edit mode.
- **Keyboard**: Up and Down move between the menu buttons; Esc closes a page (Settings, Claude, Mods, Server) and goes back to the dashboard. MotorHub reopens on the dashboard or page you had open.

### Share dashboards
- **Export** (top right of every dashboard) saves it as `MotorHub/dashboards/<name>.json` and
  opens that folder. Send the file to anyone; exporting again with the same name overwrites it.
- **Import dashboard** (sidebar) adds the dashboards from such a file under **Yours**. A `layouts.json`
  from another MotorHub works too and brings all its dashboards. Panels this version doesn't know are
  left out, and a name that's already taken gets a number.

Layouts are saved in `MotorHub/layouts.json`, so they survive browser changes and move with the folder.
On a phone-sized screen the panels stack in one column and editing is off.

## Window size

The MotorHub window opens at 1716 x 900. Resize it and it opens at that size next time (a maximized window isn't kept).

While the window is minimized the dashboards draw nothing and MotorHub does almost no work; the track map and the fuel average still keep your drive, and everything is up to date the moment you open the window again.

## Look

The dashboard is clean and light, in the style of the overlay HUD. The side menu is a column of round icons: hold the mouse over one to see its name. At the top are your dashboards, **+** for a new one and the arrow to import one; Mods and the App buttons (Settings, Claude, Send test data, Quit) are in their own column at the bottom. When MotorHub starts, its logo shows for a moment, and the panels rise in each time you open a page. If your system is set to reduce motion, none of that moves.

In the **Gauges** panel, the choice at its top right shows the rpm as **lights** (the shift lights) or as a **bar** like the overlay's.

Both choices are saved with your dashboards in `layouts.json`, so they come back next time.

[All guide pages](../GUIDE.md)
