# Game on another PC
MotorHub can run on a second PC (or a laptop) while the game runs on your gaming PC. The game sends
its data over your home network. Both PCs must be on the same network: the same router, wired or
Wi-Fi. A guest Wi-Fi or a VPN on either PC usually blocks this.

**On the MotorHub PC**
1. Start MotorHub and open **App > Settings**.
2. Under **Receive game data on**, pick one:
   - **Any network**: the simplest. Anything on your network that sends to the port gets in.
   - **Only from one game PC**: safer. Type the game PC's address (see "Finding the game PC's
     address" below). Data from anything else is ignored.
3. Press **Save**. It works right away and is kept for next time.
4. Press **Setup steps** under it: the window shows **this PC's address** as the Telemetry Target
   Address, for example `192.168.1.20`. Press **Copy** or write it down: the game needs it.
5. Let the data through the firewall:
   - **Windows** asks the first time data comes in: allow MotorHub on **Private networks**. Missed it?
     Windows Security > Firewall & network protection > Allow an app through firewall, tick MotorHub.
     If your network is set to **Public**, switch it to **Private** in Windows network settings.
   - **Linux**: if a firewall runs, the box with **Setup steps** shows the command to open the port (firewalld or ufw).

**On the game PC**, in Motor Town, open **Options > Gameplay** and set:

| Setting | Set it to |
|---|---|
| Enable Telemetry Output | **On** |
| Telemetry Output Format | **Motor Town v1** |
| Telemetry Target Address | **the MotorHub PC's address** from step 4, not `127.0.0.1` |
| Telemetry Port | **33330** |

Nothing needs installing on the game PC.

**Check it:** get in the driver's seat and drive. On the MotorHub PC, the line under **Setup steps**
in Settings (and step 2 in the Setup steps window) turns green and says where the data comes from.

**Finding the game PC's address** (only for **Only from one game PC**)
- Windows: press Win+R, type `cmd`, press Enter, type `ipconfig` and look for **IPv4 Address**.
- Linux: run `ip -4 addr` and take the address after `inet` that isn't `127.0.0.1`.
- Easier: pick **Any network** first and drive. The green line shows the address the data comes
  from. Type that into **Only from one game PC** and press **Save**.

**If the line doesn't turn green**
- **Nothing received yet**: the game sends to a wrong address or port, the firewall blocks it, or
  the two PCs aren't on the same network. Check the address in the game against step 4 again, then
  the firewall.
- **Data arrives from X, but only Y is let in**: the game PC's address you typed is wrong. Type the
  address it shows (X), or pick **Any network**.
- **Packets arrive but can't be read**: set Telemetry Output Format to **Motor Town v1**, and update
  the game.
- Home router addresses can change after a restart. If it stops working one day, check step 4 again.

Also good to know:
- The dashboard itself is still only shown on the MotorHub PC.
- To use another port, change it in the game and start MotorHub with `MT_PORT=<port>`. Both must match.

[All guide pages](../GUIDE.md)
