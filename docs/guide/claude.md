# Claude and tuning

Asking Claude about your driving, its tools and the tuning loop.

## Claude
Without Claude, MotorHub needs no account and nothing leaves your PC (apart from the [update check](files.md#updates) and downloads you start yourself).

**Claude** in the **App** menu at the bottom left has two ways in:
- **Chat**: ask Claude inside MotorHub. It uses only MotorHub's tools, so it can't run commands or change files.
  Past chats are listed under **Recent**.
- **In a terminal**: opens the full Claude Code in its own terminal window, with MotorHub connected. There it can
  also ask you to run commands or change files.

MotorHub passes every packet on to Claude's own connector, so the dashboard keeps working. Ask Claude "status", "analyze my last 60 seconds", or for tuning advice for race, street, offroad,
trucking or towing. It can also compare two runs after you change the setup. Claude only reads
telemetry; it can't change anything in the game. Runs Claude marks and recordings it starts are kept
on Claude's side and don't show in the app's dashboard.

**Requirements:** Claude Code installed (the `claude` command on PATH) and a **paid Claude
subscription** (Pro or Max) or an Anthropic API account with credit. Claude Code is not available on
the free plan. The telemetry you ask about is sent to Anthropic to answer you.

To add it yourself, point the MCP command at the app with the `--mcp` argument (close the MotorHub
window first: both use UDP port 33330):
- Claude Code: `claude mcp add motorhub -- /path/to/motorhub --mcp`
- Claude Desktop, in `claude_desktop_config.json`:

```json
{ "mcpServers": { "motorhub": { "command": "C:/path/to/motorhub.exe", "args": ["--mcp"] } } }
```
Then drive and ask: "status", then "analyze my last 60 seconds".

### Claude's tools
status, live_snapshot, all_telemetry (every decoded field + enum/flag names), analyze(seconds|run|lap, recording),
mark_run(label, notes), list_runs(recording), compare_runs(a, b, recording_a, recording_b), laps,
record(on), list_recordings.
advise(goal): goal = race | street | offroad | trucking | towing. Gives Claude the current run's analysis
and the matching rules from `app/src/TUNING_GUIDE.md` (edit it when running from source; the built app carries its own copy). Drive a few minutes first.

## Tuning loop
Telemetry contains no setup values and the protocol is output-only. So: `mark_run` with what you
changed ("rear spring -2"), drive the same route, `compare_runs`. You change the setup by hand.

[All guide pages](../GUIDE.md)
