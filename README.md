<p align="center">
  <img src="tizen/vinyl-logo.png" width="104" height="104" alt="Turntablestreamer vinyl record logo">
</p>

<h1 align="center">Turntablestreamer</h1>
<p align="center">Play a record on a Technics turntable and hear it in your Sonos rooms over Wi-Fi.</p>
<p align="center">
  <a href="https://github.com/daniel-medin/Turntablestreamer">GitHub</a> ·
  <a href="#install-on-the-pi">Installation</a> ·
  <a href="#optional-samsung-tv-app">Samsung TV</a> ·
  <a href="ARCHITECTURE.md">Architecture</a> ·
  <a href="LICENSE">MIT license</a>
</p>

A Raspberry Pi takes stereo audio from a USB phono preamp and serves it as a local radio stream. Select the rooms once, put on a record and let the Pi start playback when it detects music. The browser and TV can be closed while the record plays.

**The web dashboard is included and works on its own.** The [Samsung Tizen app](tizen/) is an optional remote control for the same Pi. Both interfaces are in Swedish.

[![Turntablestreamer on Tizen with stereo input meters, a grouped kitchen and living room, room volumes and the four-band vinyl EQ](docs/images/tizen.png)](docs/images/tizen.png)

*The optional Tizen app, version 1.3.0. Both screenshots in this guide use the built-in simulator. The TV screen was captured from the packaged app in Chromium.*

## How it works

```text
Technics turntable ── RCA ──► Behringer UFO202 ── USB ──► Raspberry Pi 3 Model B+
                                                                │
                                              MP3 over the local network
                                                                │
                                                  Sonos group coordinator
                                                        ├─ Living room
                                                        └─ Kitchen
```

The Pi captures 16-bit stereo at 48 kHz by default. FFmpeg encodes a 320 kbps MP3 stream and Icecast serves it locally. One Sonos speaker receives the stream and synchronizes its group. Buffering adds a delay between the stylus and the speakers. TV speakers and AirPlay receivers have separate playback clocks.

- **Automatic playback** starts on sustained input. Both manual and automatic playback stop after 30 continuous seconds below −50 dBFS on both channels. The adjustable silence timer (90 seconds by default) handles less quiet gaps.
- **Room controls** let you adjust volume or mute individual speakers. Select a standalone room during playback to add it temporarily to the playing group.
- **Audio controls** include stereo meters, clipping indicators, a five-band parametric EQ in the browser and four live tone controls on the TV.
- **Local operation** keeps audio on the LAN. Installation and updates need internet access for package downloads.

## Hardware used

| Component | Setup |
| --- | --- |
| Turntable | Technics with analog stereo RCA leads |
| RIAA phono preamp and USB audio interface | [Behringer U-PHONO UFO202](https://behringer.com/en/products/0805-AAF) with built-in moving-magnet phono stage |
| Streamer | Raspberry Pi 3 Model B+, microSD card, power supply and Wi-Fi |
| OS | Raspberry Pi OS Lite, 64-bit, Debian Trixie |
| Speakers | Sonos Beam and Sonos One, grouped for playback, firmware 98.1-83231 |
| Optional TV | Samsung TQ75QN70FAUXXC running Tizen 10.0 |

### Connect the turntable

1. Connect the left and right RCA leads to **INPUT** on the UFO202. Connect the turntable's ground wire to the ground terminal if present.
2. Choose the input mode below. This setup uses the UFO202's built-in RIAA stage in **PHONO** mode.
3. Plug the UFO202 into a USB port on the Pi. Keep the Pi and the Sonos speakers on the same local network.

| Signal coming from the turntable | UFO202 setting |
| --- | --- |
| Moving-magnet cartridge with no preamp in the signal path | **PHONO** |
| Turntable set to line output or a separate phono preamp already connected | **LINE** |
| Moving-coil cartridge requiring an MC preamp | Use a compatible external preamp, then **LINE** |

## Install on the Pi

Use a dedicated Pi. The installer changes its hostname, configures Nginx on port 80, disables the default Nginx site and stock Icecast service, and installs a separate local Icecast instance. systemd starts the streamer on boot without a console login.

> **Network access**
> Anyone on the configured subnet can open the dashboard without a password, control playback and request a restart or shutdown. Use a trusted private network. Keep port 80 off the public internet.

1. Use [Raspberry Pi Imager](https://www.raspberrypi.com/documentation/computers/getting-started.html) to write Raspberry Pi OS Lite (64-bit) to the card. Configure a user, hostname, SSH, Wi-Fi country, network name and password. A saved Wi-Fi profile lets the Pi reconnect on boot.
2. Boot the Pi. Connect over SSH using the hostname or IP address you configured.
3. Run these commands on the Pi.

```bash
sudo apt-get update
sudo apt-get install -y git
git clone https://github.com/daniel-medin/Turntablestreamer.git
cd Turntablestreamer
sudo bash scripts/install.sh
```

The installer detects the primary IPv4 subnet. If your Pi has multiple network interfaces, you can pass the trusted subnet explicitly, for example `sudo bash scripts/install.sh 192.168.1.0/24`. Use the subnet for your own network.

After installation, open [turntablestreamer.local](http://turntablestreamer.local/) on a phone or computer on the same network. If the name does not resolve, use the Pi's LAN IP address. For subsequent SSH connections use the new hostname or IP address.

## Play your first record

1. Start at a low speaker volume. Lower the stylus and check both **Phonoingång** meters. The meters show the raw input before EQ.
2. Select a room under **Högtalare**. Selecting a member of an existing Sonos group includes the whole group.
3. With **Automatisk uppspelning** enabled, the default trigger is 1.5 seconds above −38 dBFS. To start manually, choose **Starta streaming**. Manual start can replace other audio in the selected rooms.
4. Add another standalone room to listen in sync. Select that extra room again to remove it. **Stoppa streaming** stops vinyl and releases temporary members while the Pi still controls playback. The original group stays together. Combine two existing groups in Sonos first.

[![Web dashboard showing both stereo channels, individual volume and mute controls, speaker grouping and automatic playback](docs/images/dashboard.png)](docs/images/dashboard.png)

## Optional Samsung TV app

The [tizen directory](tizen/) includes the HTML, CSS, JavaScript, icon, manifest and build script. You can skip this entire section and use the browser. The TV controls the Pi and can also play its MP3 stream directly with **Spela på TV**.

### Build and install a private widget

1. On the Pi, set a unique ASCII password for the dedicated TV account. The Nginx configuration limits this account to playback status, room selection, play and stop, volume, mute, vinyl EQ and the end-of-side alert.

```bash
sudo htpasswd -B /etc/turntablestreamer/tv-htpasswd tv
```

2. On your computer, save the same password as a single line of plain text in a private file outside the repository. The example uses `~/turntablestreamer-private/tv-password.txt`. From your local checkout, run the following with Python 3.11 or newer. If the TV cannot resolve the Pi's hostname, use its LAN IPv4 address in the server URL.

```bash
python tizen/build.py --server http://turntablestreamer.local --credential-file ~/turntablestreamer-private/tv-password.txt --output-dir ~/turntablestreamer-private/build
```

3. Follow Samsung's [TV device setup](https://developer.samsung.com/smarttv/develop/getting-started/using-sdk/tv-device.html) to enable Developer Mode, connect the TV in Tizen Studio and create a Samsung certificate profile for that device. Allow app installation on the TV.
4. Sign the generated widget with your profile and install it. The example below uses the [Tizen CLI](https://developer.samsung.com/smarttv/develop/getting-started/using-sdk/command-line-interface.html) in a Bash shell with the SDK tools on the path. Replace the profile and target names with yours. Use a fresh private staging directory for each build.

```bash
cd ~/turntablestreamer-private/build
sdb devices
stage=$(mktemp -d)
python -m zipfile -e Turntablestreamer-1.5.1.wgt "$stage"
tizen package -t wgt -s YOUR_CERTIFICATE_PROFILE -- "$stage"
tizen install -t YOUR_TV_TARGET -n Turntablestreamer.wgt -- "$stage"
```

Use the signed filename printed by the packaging command if it differs. Launch **Turntablestreamer** on the TV. Keep the author certificate and package ID for updates.

> **Keep the widget private.** The generated `server.js` contains the Pi address and a reversible Base64 encoding of the TV credentials. The TV uses HTTP Basic authentication over the local network. Keep the password file, extracted files, signed and unsigned widgets and signing keys out of Git and public releases. If the password changes, rebuild and reinstall the widget.

### Remote controls

| Focus | Remote | Result |
| --- | --- | --- |
| Sonos-rum | OK | Select or clear a room |
| Sonos-volym | ↑ ↓ then ← → | Choose a room and adjust volume |
| Sonos-volym | OK | Mute or unmute that room |
| Tre pip vid skivslut | OK | Toggle the end-of-side alert |
| Vinyl-EQ | ← → then ↑ ↓ | Choose a band and adjust gain in 0.5 dB steps, up to ±12 dB |
| Vinyl-EQ | OK | Reset the focused band |
| Vinyl-EQ | Back | Return to the EQ buttons |

If a soundbar switches to TV audio within three seconds of an in-app volume change on the group coordinator, the Pi tries to resume vinyl once. This requires an unchanged group that was playing the Pi's stream immediately before the adjustment. There may be a short gap while Sonos buffers the stream. TV autoplay stays enabled if you had it on.

To resume vinyl manually, choose **Starta i alla valda rum**. This replaces the current audio in the selected rooms.

## End-of-side alert

**Tre pip vid skivslut** is on by default. Change it below the room volumes in Tizen or on **Översikt** in the browser. The Pi saves one setting for both interfaces. Neither needs to stay open.

The Pi learns the level of the music and looks for a quieter groove. It ignores brief pops and checks for noise repeating once per turn at 33⅓ or 45 rpm. After a minute of likely runout, you hear **three short beeps every 30 seconds** through the vinyl stream. Both dashboards show the countdown. Automatic playback stays active during reminders.

On compatible Sonos speakers the Pi sends the three notes as a separate [audio clip](https://docs.sonos.com/reference/audioclip-loadaudioclip-playerid). Each playing room gets its current volume plus 10 steps, capped at 100. Muted and zero-volume rooms are skipped. The music volume stays unchanged. If no speaker accepts the clip, the regular stream carries the notes at their original level.

Play the next side, stop streaming or switch off the alert to silence it. If both raw inputs stay below −50 dBFS for 30 consecutive seconds, playback and reminders stop, even during manual playback. A pop reaching that threshold resets this timer. A very quiet groove may therefore stop playback before the first reminder. The Pi keeps monitoring the input and serving the live URL for the next side. External players that open this URL directly manage their own connections.

## Audio settings

The TV's **Vinyl-EQ** works on the Pi before the web EQ. Both affect all vinyl outputs. Adjusting a slider enables the TV EQ. **Nollställ** resets all four bands. **EQ av/på** bypasses or restores the saved curve. Changes are saved without restarting the stream. Playback buffers can delay the audible result.

| TV band | Frequency | Filter |
| --- | ---: | --- |
| Lo | 80 Hz | Low shelf, S = 1 |
| Mid | 1 kHz | Peak, Q = 1.0 |
| HiMid | 3.5 kHz | Peak, Q = 1.2 |
| Hight | 8 kHz | High shelf, S = 1 |

The outer frequencies mark shelf midpoints. At ordinary levels, boosting bass or treble leaves the midrange level intact. A stereo limiter briefly reduces both channels together when boosted peaks approach full scale.

In the browser, open **Inställningar → Parametrisk EQ** to configure five peak filters with frequency, gain and Q. The headroom setting reduces the signal before equalization. Saving changes to the browser's audio configuration briefly restarts the stream.

For a separate lossless stream, enable **Publicera även en lokal FLAC-ström** under **Ljud** and open [vinyl.oga](http://turntablestreamer.local/vinyl.oga) in a compatible player such as VLC. Sonos uses [vinyl.mp3](http://turntablestreamer.local/vinyl.mp3).

## Optional AirPlay with OwnTone

AirPlay is experimental. The tested Sonos One rejected an AirPlay session. For Sonos rooms use the direct Sonos controls above.

Install OwnTone using its Raspberry Pi instructions and dedicate the instance to Turntablestreamer. Leave `general.bind_address` unset so OwnTone can discover AirPlay receivers via Avahi. Set `general.trusted_networks` to `{ "localhost" }`, `library.directories` to `{ "/var/lib/turntablestreamer/airplay" }`, and `library.pipe_autostart` to `true`. Disable local audio with `audio.type = "disabled"` and MPD with `mpd.port = 0`. The systemd drop-in below blocks access to OwnTone's API and WebSocket ports from every interface except loopback. [OwnTone installation](https://owntone.github.io/owntone-server/installation/) · [OwnTone configuration example](https://github.com/owntone/owntone-server/blob/master/owntone.conf.in)

Create a FIFO called `Vinyl` in the library. It must be readable by the OwnTone service and writable by `turntablestreamer`. For an OwnTone service running with group `owntone`, use the following commands on a new installation.

```bash
sudo install -d -o root -g root -m 0755 /var/lib/turntablestreamer/airplay
sudo mkfifo /var/lib/turntablestreamer/airplay/Vinyl
sudo chown turntablestreamer:owntone /var/lib/turntablestreamer/airplay/Vinyl
sudo chmod 0660 /var/lib/turntablestreamer/airplay/Vinyl
sudo apt-get install nftables
sudo install -m 0644 deploy/owntone-local.nft /etc/turntablestreamer/
sudo install -D -m 0644 deploy/owntone-local.conf /etc/systemd/system/owntone.service.d/turntablestreamer.conf
printf 'TTS_AIRPLAY_FIFO=/var/lib/turntablestreamer/airplay/Vinyl\n' |
  sudo tee /etc/turntablestreamer/airplay.env >/dev/null
sudo systemctl daemon-reload
sudo systemctl restart owntone turntablestreamer
```

Choose the AirPlay destinations on the dashboard. AirPlay starts on demand by default. Enable automatic AirPlay in audio settings if you want the Pi to start it from signal detection, since a receiver may replace its current audio. Turntablestreamer sends 44.1 kHz stereo PCM16 to OwnTone and converts other capture rates only for this branch. OwnTone handles receiver pairing and negotiation. If you change the API port from 3689, set `TTS_OWNTONE_PORT` in `airplay.env` and update the firewall rule. [OwnTone pipe input](https://owntone.github.io/owntone-server/library/#pipes-for-eg-multiroom-with-shairport-sync) · [OwnTone output API](https://owntone.github.io/owntone-server/json-api/#outputs)

## Troubleshooting

| Symptom | Check |
| --- | --- |
| No meter movement | Check the RCA **INPUT** and PHONO/LINE switch. Run `arecord -l` and compare the card ID with **Inställningar → Ljud → ALSA-enhet**. The default is `hw:CARD=CODEC,DEV=0`. |
| Distorted sound or persistent CLIP indication | Check for a line-level source feeding the phono input. The meter reads the source before software gain. |
| Meters move but speakers are silent | Try the MP3 link above on the same LAN. Check room selection, mute and the active Sonos source. |
| No speakers discovered | Check multicast, guest Wi-Fi isolation and reachability of the Pi on port 80. |
| Stream returns HTTP 404 | Check USB capture and the Icecast service logs below. |
| TV app cannot connect | Verify the Pi address, saved TV password and Nginx configuration. Rebuild if the address or password changed. |

## Maintenance and updates

**Inställningar → Diagnostik** shows network details and logs. **Underhåll** provides confirmed service restart, reboot and shutdown actions. Use **Wi-Fi** to activate a saved NetworkManager profile. To add one over SSH, use `sudo nmcli --ask device wifi connect "YOUR_SSID" ifname wlan0`. Verify connectivity before removing Ethernet if you used it for setup.

```bash
systemctl status turntablestreamer turntablestreamer-icecast
sudo journalctl -u turntablestreamer -u turntablestreamer-icecast -f
```

For application updates, run the following in the Pi checkout.

```bash
git pull --ff-only
sudo bash scripts/update.sh
```

The updater creates a separate Python environment and restores the previous release if the new HTTP process fails its health check. Rerun `sudo bash scripts/install.sh` to refresh systemd units, Nginx routes or Icecast configuration. Upgrading from a version before Tizen 1.4.0 requires refreshing the Nginx routes for the TV alert switch.

Use `sudo bash scripts/uninstall.sh` to remove the application and its service definitions. Adding `--purge` deletes saved settings, credentials and logs. Shared OS packages remain installed.

## Try it without hardware

Use Python 3.11 or newer. From a checkout, run `python -m venv .venv`. Activate the environment with `.venv\Scripts\Activate.ps1` in Windows PowerShell or `source .venv/bin/activate` in a Linux or macOS shell.

```bash
python -m pip install -e ".[test]"
python -m turntablestreamer --simulate
```

Open [127.0.0.1:8080](http://127.0.0.1:8080/). The simulator uses generated levels and virtual Sonos rooms. It does not open a sound card or contact speakers. Stop it with Ctrl+C, then run `python -m pytest`. The streaming integration test uses Icecast, FFmpeg and ffprobe when available. Set `ICECAST_TEST_BIN` to specify an Icecast executable.

## Project and license

Created by [Daniel Medin](https://daniel-medin.github.io/cv/#hobby). See the [architecture](ARCHITECTURE.md), [hardware checks and roadmap](ROADMAP.md) and [GitHub issues](https://github.com/daniel-medin/Turntablestreamer/issues).

The project code is available under the [MIT License](LICENSE). See [third-party notices](THIRD_PARTY_NOTICES.md) for dependencies and artwork. Turntablestreamer is an independent hobby project with no affiliation with or endorsement from Sonos, Samsung or Technics.
