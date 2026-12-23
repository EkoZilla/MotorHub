# Your files, logs and updates

## Your files
Everything MotorHub saves is in one folder called `MotorHub`, next to the app:

```
MotorHub/
├─ settings.json   App > Settings
├─ layouts.json    your dashboards
├─ chats.json      App > Claude: your past chats
├─ motorhub-mcp.json  Linux: how Claude starts MotorHub's connector (rewritten each time)
├─ recordings/     your recorded drives
├─ dashboards/     dashboards you exported to share
├─ mod/            Mods > In the game: what it installed, backups of the game folder
├─ mods/           Mods > Game mods: your mods, the last build, backups of your saves
├─ server/         Server: the dedicated server, SteamCMD and the server config
└─ logs/           what happened at each start, errors and crashes
```

**App > Settings > Your files** shows where it is and opens it. Copy or back up that one folder to keep
everything. If it can't be written next to the app (for example under Program Files), MotorHub uses
`~/.local/share/MotorHub` (Linux) or `%APPDATA%\MotorHub` (Windows) instead.

If `settings.json`, `layouts.json` or `chats.json` is ever damaged, MotorHub starts with fresh ones and keeps the damaged
file next to it as `<name>.bad`.

### Logs
Every start of MotorHub writes a new file to `MotorHub/logs` (named by date and time; the newest 20 are
kept). It records what MotorHub did, every error, crashes (also of the window itself) and errors inside
the dashboard page. If something goes wrong, send the newest log along when you report the problem.
It holds no telemetry and nothing personal beyond your folder paths.

## Updates
At start the app asks GitHub once whether a newer MotorHub release exists. If so, a **What's new**
window shows the release notes of every version since yours, with **Download** (opens the release
page) and **Later**. It shows once per new version; after that the header keeps "MotorHub vX.Y is out",
which opens it again. The first time you start a new version, an **Updated to vX** window shows what
changed since the version you had. Your version is shown next to the MotorHub name and in
**App > Settings**. Offline it simply skips the check. This one request is the only thing MotorHub
sends to the internet on its own.

The **Guide** button at the top right opens this guide on GitHub in your browser.

## Check a download
Every release has a `SHA256SUMS.txt` next to the apps: the checksum of each file, made by the same GitHub build that made the apps. Download it into the same folder, then:
- **Linux:** `sha256sum -c SHA256SUMS.txt --ignore-missing` says `OK` for a file that matches.
- **Windows (PowerShell):** `Get-FileHash motorhub-windows.exe` and compare the long number with its line in `SHA256SUMS.txt` (upper or lower case doesn't matter).

GitHub also keeps a signed record of where each app was built (which workflow, from which commit). With the [GitHub CLI](https://cli.github.com) installed: `gh attestation verify motorhub-windows.exe --repo EkoZilla/MotorHub` (or `motorhub-linux`).

The Windows app isn't code-signed, so Windows may show "Windows protected your PC" the first time: **More info** > **Run anyway**. The checks above are how to know the file is the one GitHub built.

[All guide pages](../GUIDE.md)
