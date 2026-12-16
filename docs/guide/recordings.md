# Recording sessions

Press **Record** in the dashboard header (or ask Claude to record) to save the live telemetry to disk;
press it again to stop. Each recording is a folder:
- `session.json`: when, which vehicles, your run labels and notes, wheel layout, laps, what every
  column means, and a summary analysis per run (written when you stop).
- `run01.csv`, `run02.csv`, ...: one row per sample, 20 per second, one file per run. Opens in any
  spreadsheet; columns are named with units (`speed_kmh`, `FL_tire_c`, ...).

Saved in `MotorHub/recordings` (see [Your files](files.md)); set `MT_RECORD_DIR` to use another folder. Roughly
15-35 MB per hour of driving, depending on the number of wheels. Paused time is not recorded.

To look at one later, pick it under **Show runs, laps and analysis from** (the Data source panel):
runs, laps and analysis then come from the file. **Compare** can pair any two runs, live or saved,
e.g. yesterday vs today. Claude can do the same with `list_recordings`, `analyze(recording=...)` and
`compare_runs(...)`.

[All guide pages](../GUIDE.md)
