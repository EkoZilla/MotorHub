# Hosting a server (optional, experimental)

**Server** (in the **Mods** menu; while your server runs it has its own entry under **Mods** in the column at the bottom left) hosts a Motor Town dedicated server on this PC.

- **Get SteamCMD** downloads Valve's command-line Steam. **Install / Update** opens it in a terminal: log in there with a Steam account that owns Motor Town. Your password and Steam Guard code go to SteamCMD only, never to MotorHub. The server goes to `MotorHub/server`, on the beta branch the game uses.
- Set the name, join password and player count, then **Start**. On Linux it runs through Proton. **Closing MotorHub does not stop the server**: use **Close** for that. MotorHub finds a running server again when it starts.
- The page shows the server's log and its players (through the server's Web API, with a password MotorHub makes).
- **Install mods into the server** puts your built mods (Mods > Game mods) into it, with UE4SS and MotorHub's loader; **Save as a zip for a rented server** writes the same files as a zip to unpack into a server's folder. Share your mod list so players can match it.
- Players reach the server through the game's ports: allow it in the firewall, and forward the ports on your router to play over the internet.

[All guide pages](../GUIDE.md)
