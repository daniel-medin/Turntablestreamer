# Turntablestreamer

Stream vinyl from a Raspberry Pi 3 Model B and a Behringer UFO202 to Sonos rooms on the local network. The Pi runs capture, MP3 encoding, the local HTTP stream, speaker discovery, playback control and the Swedish web interface. Normal playback uses the LAN and can start automatically when a record plays.

The current build includes stereo metering, Sonos room selection, volume, mute and grouping, configurable automatic playback, and systemd deployment files. A Pi 3 Model B+ captured stereo from the UFO202 while a grouped Sonos Beam and One reported active playback. Automatic start and stop were tested separately using ALSA loopback. See [ARCHITECTURE.md](ARCHITECTURE.md) for the reference review and [ROADMAP.md](ROADMAP.md) for parametric EQ, AirPlay, lossless audio and hardware acceptance.

## Install on Raspberry Pi OS Lite

1. In Raspberry Pi Imager, choose **Raspberry Pi 3** and **Raspberry Pi OS Lite (64-bit)**. Select your SD card and configure an account, SSH and your time zone. For Wi-Fi, set the SSID, passphrase and country, and use a 2.4 GHz network for the Pi 3 Model B. Ethernet also works. Flash the card, boot and connect over SSH with the initial hostname or the router's assigned IP. [Raspberry Pi setup documentation](https://www.raspberrypi.com/documentation/computers/getting-started.html)
2. Connect the turntable RCA leads to the UFO202 **INPUT**. Set **PHONO** for a cartridge-level output and connect the turntable ground wire to the UFO202 ground terminal if present. Set **LINE** if the turntable or an external preamp already supplies line-level audio. Plug the UFO202 into the Pi. [Behringer UFO202](https://www.behringer.com/en/products/0805-AAF)
3. Copy this repository to the Pi or clone it there, then run the installer in its root. Installation and updates use internet access for package downloads.

   ```bash
   sudo bash scripts/install.sh
   ```

   The installer uses the primary IPv4 interface's subnet for access. To specify a different trusted IPv4 subnet, run `sudo bash scripts/install.sh 192.168.1.0/24` with your subnet. It configures the appliance hostname, Nginx (port 80), a dedicated loopback Icecast instance, Avahi, and boot services. Run it on a dedicated Pi with port 80 available. Any device on the configured subnet can use the dashboard, so keep port 80 and the routed subnet private.

4. Open [turntablestreamer.local](http://turntablestreamer.local) or use the Pi's LAN IPv4 address. The dashboard opens without a login. If the input stays unavailable, find the actual ALSA card ID with `arecord -l` and update **Inställningar → Ljud → ALSA-enhet**. The default `hw:CARD=CODEC,DEV=0` assumes the USB device reports `CODEC`.

### First playback

1. Put the Pi and the Sonos rooms on the same LAN. Play a record and check both phono meters. If the clipping indicator lights persistently, check the UFO202 PHONO/LINE switch and the turntable output.
2. Open `http://<Pi-IP>/vinyl.mp3` in VLC or a browser on the same LAN and confirm audible stereo. This is the live mount Sonos uses.
3. Select the Beam's room and use **Starta streaming**. Select a standalone room while playing and check that it joins the same Sonos group. Clear that room to remove it without stopping the Beam. Use **Stoppa streaming** to end playback. Manual start replaces the selected rooms' audio.
4. Enable **Automatisk uppspelning**. Verify that a sustained record signal starts playback and that short track gaps keep playing. The default silence timeout is 90 seconds. Then verify that long silence stops vinyl, a room already in use is left alone, and settings survive reboot.
5. With the LAN intact, disconnect its internet uplink. Repeat playback, unplug and reconnect the UFO202, and verify recovery. For hardware sign-off, record the Pi OS, Beam firmware, sample rate, stereo result and end-to-end delay for each tested format.

### Diagnostics and maintenance

The dashboard's **Inställningar → Underhåll** can restart Turntablestreamer, reboot the Pi or shut it down. Each action requires confirmation. The diagnostics section shows the Pi's network addresses and current logs.

Use **Inställningar → Wi-Fi** to activate a saved NetworkManager profile on the built-in Wi-Fi interface. Add a new network with Raspberry Pi Imager or over SSH with `sudo nmcli --ask device wifi connect "YOUR_SSID" ifname wlan0`. Keep Ethernet connected until diagnostics shows an IPv4 address on `wlan0`. Use a Wi-Fi network in the configured LAN subnet to reach the dashboard and audio mounts. [NetworkManager command reference](https://networkmanager.dev/docs/api/latest/nmcli.html)

```bash
arecord -l
systemctl status turntablestreamer turntablestreamer-icecast
sudo journalctl -u turntablestreamer -u turntablestreamer-icecast -f
sudo systemctl restart turntablestreamer
sudo systemctl reboot
# Shut down from the Pi console or SSH when needed.
sudo systemctl poweroff
```

If Icecast responds with 404, check the capture messages, USB connection and published mount. If the stream plays in a browser but discovery finds no rooms, check multicast and client isolation on your LAN. Verify that the speaker can reach the same IPv4 address and Nginx port. Manual playback and automatic playback retain the same browser-independent audio pipeline.

Fetch the updated source, then run `sudo bash scripts/update.sh` from its root. It builds a separate environment and restores the previous release if the new HTTP process fails its health check. Rerun the installer to refresh the systemd units and Nginx configuration. The installer adds the Ogg FLAC mount to older Icecast configurations and keeps the existing credentials. Use `sudo bash scripts/uninstall.sh` to remove the application and its service definitions. Pass `--purge` to also delete saved settings, credentials and log files. Shared OS packages remain installed.

### Equalizer and local lossless audio

Open **Inställningar → Parametrisk EQ** to configure five peak filters. Each band has a center frequency, gain and Q. The headroom setting reduces the signal before equalization. Keep enough headroom when applying boosts. Saving a change to the audio configuration briefly restarts the stream.

The TV's **Vinyl-EQ** is an independent four-band stage before the web EQ. Both affect all vinyl outputs. Use left and right on a slider to change bands and up and down to change gain in 0.5 dB steps (±12 dB). Adjusting a slider enables EQ. OK resets that band, **Nollställ** resets all four and **EQ av/på** bypasses or restores the saved curve. Back returns to the EQ buttons. Changes are saved on the Pi without restarting the stream. Playback buffers can delay the audible result.

| TV band | Frequency | Filter |
|---|---:|---|
| Lo | 80 Hz | Low shelf, S = 1 |
| Mid | 1 kHz | Peak, Q = 1.0 |
| HiMid | 3.5 kHz | Peak, Q = 1.2 |
| Hight | 8 kHz | High shelf, S = 1 |

These are fixed tone controls. The 80 Hz and 8 kHz labels mark shelf midpoints. Positive settings automatically reserve headroom for the combined boost, so the overall volume can drop. For TV upgrades, refresh the Pi's Nginx template as well as the Python package to enable the scoped `/tv-api/vinyl-eq` route.

Enable the optional FLAC stream under **Ljud** to listen at `http://<Pi-IP>/vinyl.oga` with an Ogg FLAC-capable client such as VLC. It preserves the captured sample rate and stereo. Turntablestreamer uses the MP3 mount for direct Sonos playback.

### Optional AirPlay with OwnTone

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

## Samsung TV

The separate Tizen app supports remote navigation, stereo input meters, Sonos room selection, play and stop, and the Pi's live MP3 stream through the TV's audio output. The Pi remains the Sonos playback controller while another TV app is open.

Under **Sonos-volym**, use up and down to choose a selected room, left and right to adjust its volume, and OK to mute or unmute it. Back returns to the playback controls. Each room has an independent level even when grouped.

The TV and web dashboard select an existing Sonos group together. Extra standalone rooms join the playing group temporarily. Select a room marked **Tillfälligt grupperad** again to remove just that room. Stopping vinyl releases temporary members while the player still controls the stream. Selected rooms remain saved for the next record. If two existing groups are selected, combine them in Sonos first. TV audio and AirPlay use separate playback clocks.

If the Beam switches to TV audio or Sonos pauses playback, choose **Starta i alla valda rum** to resume vinyl in all selected rooms. This replaces any other audio playing there.

The TV uses a dedicated `tv` account for playback status, room selection, play, stop, volume and mute. After refreshing the Pi's Nginx configuration with the installer, set the account's password with `sudo htpasswd -B /etc/turntablestreamer/tv-htpasswd tv`. Save the same ASCII password in a private local file and build the device's package from the repository root.

```powershell
python tizen/build.py --server http://turntablestreamer.local --credential-file PATH_TO_PRIVATE_PASSWORD_FILE --output-dir PATH_TO_PRIVATE_OUTPUT_DIRECTORY
```

Use the Pi's LAN IPv4 address if the TV cannot resolve its hostname. The private package holds the TV's scoped credential so it connects on launch. Keep the file outside the repository and sign it with your Samsung development certificate before installing it on the target TV. Use the same package ID for updates. [Samsung TV installation](https://developer.samsung.com/smarttv/develop/getting-started/using-sdk/tv-device.html)

## Development on Windows or macOS

Use Python 3.11 or newer. From the repository root, create a virtual environment and activate it with `.venv\Scripts\Activate.ps1` on Windows PowerShell or `source .venv/bin/activate` on macOS.

```text
python -m venv .venv
python -m pip install -e ".[test]"
python -m turntablestreamer --simulate
python -m pytest
```

Open [localhost:8080](http://127.0.0.1:8080). The `--simulate` process uses generated input levels, local test rooms and test playback states. It makes no audio or speaker-network connections. The development mode is identified in the terminal and on the status API. Pass `--settings <path>` if you want to use an independent settings file.

The streaming integration test runs when Icecast, FFmpeg and ffprobe are on your path. Set `ICECAST_TEST_BIN` to an Icecast executable to use a standalone copy. The test publishes synthetic stereo PCM through the application and verifies the live mount's codec, sample rate, channel count and bitrate.
