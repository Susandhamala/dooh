# Raspberry Pi screens

One Pi is one screen. Each Pi makes its own key when you pair it, so you can add as many as you have digital boards.

## You need

- A Raspberry Pi 3, 4 or 5 with **Raspberry Pi OS** (Bookworm or newer). With desktop, set it to log in by itself. Without desktop (Lite) works
  too: the player then draws on the display itself with `mpv`
- A display on HDMI
- The Pi and the laptop on the same Wi-Fi or cable network

## Connect it

1. **Laptop:** start the portal with a door for screens.

   ```bash
   ./start.sh pi
   ```

   It prints the address. The first time, if your laptop uses the `ufw` firewall, also run the `sudo ufw allow …`
   command it prints.
2. **Laptop:** open http://127.0.0.1:5050, sign in as `user1`, open **My boards**, press **Pair a screen** and then
   **Copy**.
3. **Pi:** open Terminal, paste the command and press Enter. The portal says **Connected** when it worked.
   No way to paste? Turn on SSH on the Pi (`sudo raspi-config`, Interface Options) and run the command over SSH.
4. **Pi with desktop:** `sudo reboot`. **Without desktop:** nothing more to do. The ads fill the display, now and after
   every start.

For a second Pi, press **Pair a screen** on another board. Pairing a second Pi with the same board revokes the first.

## See that it works

**My boards** and **Control room** show each screen: the ad on it, plays today, the Pi's model and temperature, and when
it was last seen.

Things to show an examiner:

| Do this | What happens |
|---|---|
| Take an ad down in the portal | It leaves the display within about 20 seconds |
| Turn off the Pi's Wi-Fi | Ads keep playing; the portal shows Offline after a minute |
| Change a file in `~/.local/share/adsrentcyber/cache` on the Pi | The Pi won't show it, and fetches the real one again |
| Press Revoke | The Pi gets no more playlists and its plays no longer count; what it has runs out within 6 hours |

## Measure it for the thesis

```bash
cd dooh
.venv-player/bin/python -m player.timing | tee timing-pi.csv
```

Run the same on the laptop with `.venv/bin/python -m player.timing` and compare.

## When something is wrong

| You see | Do this |
|---|---|
| Can't reach the portal | Check `./start.sh pi` is running, both are on the same Wi-Fi, and the firewall command was run. Some guest Wi-Fi blocks devices from seeing each other; use a phone hotspot |
| That code is wrong, used or older than 10 minutes | Press **Pair a screen** again and use the new command |
| Refused: … Bad signature or clock | The Pi's clock is wrong. Give it internet, or `sudo date -s "2027-01-01 15:30"` |
| Offline after the laptop changed Wi-Fi | On the Pi: `./pi/install.sh http://NEW-ADDRESS:5051`. The pairing stays |
| A desktop but no ads | `journalctl --user -u adsrentcyber -f` shows what the player is doing |
| No desktop, and no ads on the display | `journalctl --user -u adsrentcyber -n 50`. Something else, such as an old player, may hold the display |
| You want the Pi back | `./pi/install.sh --remove`, then `sudo reboot` |
