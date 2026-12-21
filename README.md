# Turntablestreamer

Stream vinyl from a Raspberry Pi 3 Model B and a Behringer UFO202 to Sonos rooms on the local network. The Pi runs capture, MP3 encoding, the local HTTP stream, speaker discovery, playback control and the Swedish web interface. Normal playback uses the LAN and can start automatically when a record plays.

The current build includes stereo metering, Sonos room selection, volume, mute and grouping, configurable automatic playback, and systemd deployment files. The Pi 3 Model B, UFO202 and Sonos Beam still need an end-to-end hardware check. See [ARCHITECTURE.md](ARCHITECTURE.md) for the reference review and [ROADMAP.md](ROADMAP.md) for AirPlay, lossless audio, recording and hardware acceptance.

## Install on Raspberry Pi OS Lite

1. In Raspberry Pi Imager, choose **Raspberry Pi 3** and **Raspberry Pi OS Lite (64-bit)**. Select your SD card and configure an account, SSH and your time zone. For Wi-Fi, set the SSID, passphrase and country, and use a 2.4 GHz network for the Pi 3 Model B. Ethernet also works. Flash the card, boot and connect over SSH with the initial hostname or the router's assigned IP. [Raspberry Pi setup documentation](https://www.raspberrypi.com/documentation/computers/getting-started.html)
2. Connect the turntable RCA leads to the UFO202 **INPUT**. Set **PHONO** for a cartridge-level output and connect the turntable ground wire to the UFO202 ground terminal if present. Set **LINE** if the turntable or an external preamp already supplies line-level audio. Plug the UFO202 into the Pi. [Behringer UFO202](https://www.behringer.com/en/products/0805-AAF)
3. Copy this repository to the Pi or clone it there, then run the installer in its root. Choose a password for the `admin` account when prompted. Installation and updates use internet access for package downloads.

   ```bash
   sudo bash scripts/install.sh
   ```

   The installer uses the primary IPv4 interface's subnet for access. To specify a different trusted IPv4 subnet, run `sudo bash scripts/install.sh 192.168.1.0/24` with your subnet. It configures the appliance hostname, Nginx (port 80), a dedicated loopback Icecast instance, Avahi, and boot services. Run it on a dedicated Pi with port 80 available. Keep port 80 and the routed subnet private. The web interface uses Basic authentication over local HTTP, so use a trusted network and a dedicated password.

4. Open [turntablestreamer.local](http://turntablestreamer.local) or use the Pi's LAN IPv4 address. Sign in as `admin`. If the input stays unavailable, find the actual ALSA card ID with `arecord -l` and update **Inställningar → Ljud → ALSA-enhet**. The default `hw:CARD=CODEC,DEV=0` assumes the USB device reports `CODEC`.

### First playback

1. Put the Pi and the Sonos rooms on the same LAN. Play a record and check both phono meters. If the clipping indicator lights persistently, check the UFO202 PHONO/LINE switch and the turntable output.
2. Open `http://<Pi-IP>/vinyl.mp3` in VLC or a browser on the same LAN and confirm audible stereo. This is the live mount Sonos uses. It is readable from the configured subnet without the admin password.
3. Select the Beam's room and use **Starta streaming**. For a pre-existing Sonos group, select all rooms in the group. Confirm audio at the speaker and use **Stoppa streaming**. Manual start is an explicit request to replace the selected rooms' audio.
4. Enable **Automatisk uppspelning**. Verify that a sustained record signal starts playback and that short track gaps keep playing. The default silence timeout is 90 seconds. Then verify that long silence stops vinyl, a room already in use is left alone, and settings survive reboot.
5. With the LAN intact, disconnect its internet uplink. Repeat playback, unplug and reconnect the UFO202, and verify recovery. For hardware sign-off, record the Pi OS, Beam firmware, sample rate, stereo result and end-to-end delay for each tested format.

### Diagnostics and maintenance

```bash
arecord -l
systemctl status turntablestreamer turntablestreamer-icecast
sudo journalctl -u turntablestreamer -u turntablestreamer-icecast -f
sudo systemctl restart turntablestreamer
sudo htpasswd -B /etc/turntablestreamer/htpasswd admin
sudo systemctl reboot
# Shut down from the Pi console or SSH when needed.
sudo systemctl poweroff
```

If Icecast responds with 404, check the capture messages, USB connection and published mount. If the stream plays in a browser but discovery finds no rooms, check multicast and client isolation on your LAN. Verify that the speaker can reach the same IPv4 address and Nginx port. Manual playback and automatic playback retain the same browser-independent audio pipeline.

Fetch the updated source, then run `sudo bash scripts/update.sh` from its root. It builds a separate environment and restores the previous release if the new HTTP process fails its health check. Rerun the installer to refresh the systemd units and Nginx configuration. The installer preserves an existing Icecast configuration and source password. Use `sudo bash scripts/uninstall.sh` to remove the application and its service definitions. Pass `--purge` to also delete saved settings, credentials and log files. Shared OS packages remain installed.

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
