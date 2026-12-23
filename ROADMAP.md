# Roadmap

## 1. Capture and Sonos

- Verified direct playback on a Sonos One in the kitchen (firmware 98.1-83231) from a Raspberry Pi 3 Model B+ running Raspberry Pi OS Lite (64-bit, Trixie). The tests used ALSA loopback as the input and verified 44.1 and 48 kHz stereo MP3.
- With a record playing, the Raspberry Pi 3 Model B+ captured 48 kHz stereo over USB from the Behringer UFO202. The grouped Sonos Beam (Vardagsrum beam) and Sonos One (Kök), both on firmware 98.1-83231, reported active playback over Wi-Fi.
- Confirm audio by ear in both rooms, check channel orientation, levels and clipping, then test USB reconnection, TV-to-vinyl switching, regrouping, LAN interruption and playback without an internet uplink.

## 2. Dashboard and persistent controls

- The dashboard, stereo meters with peak hold and clipping indicators, room selection, volume, mute, grouping and persistent settings are implemented. The mobile layout and simulator were exercised on Windows. The Pi dashboard, authentication and meter connection were verified over Ethernet.
- Network diagnostics, activation of saved Wi-Fi profiles and confirmed restart, reboot and shutdown controls are implemented. Service restart was verified on the Pi.
- Verify Wi-Fi activation with a real network, reboot and shutdown through the dashboard, the simulator on macOS, and mute and grouping with the physical speakers.
- Turntablestreamer 1.0.1 was installed on the Samsung TQ75QN70FAUXXC running Tizen 10.0. The private package connected directly to the Pi, listed the Sonos rooms and accepted directional key events. The TV played a separate continuous 48 kHz stereo MP3 test stream from the Pi. Verify TV playback with the UFO202 connected.
- Turntablestreamer 1.1.0 was installed on the same Samsung TV. The Pi received per-room volume changes from the TV during vinyl playback and Sonos reported the updated levels.

## 3. Appliance operation

- Verified clean installation, automatic start after reboot from microSD and settings persistence. With ALSA loopback, also verified automatic playback on signal, stop after silence, recovery when the input appeared and systemd recovery after process termination.
- Verify Wi-Fi playback and recovery after a network interruption, along with update, rollback and uninstall. Measure playback latency, CPU use, memory and multi-day stability.

## 4. Extended audio

- A five-band parametric EQ with frequency, gain and Q per band, headroom and bypass is implemented. Automated DSP tests verify the response on both channels. Signal detection and the input meter read the unprocessed signal.
- The optional Ogg FLAC stream and Sonos MP3 stream were verified in parallel over Ethernet on the Pi with 48 kHz stereo ALSA loopback. Sonos uses MP3. Evaluate direct lossless compatibility on physical Sonos players.
- OwnTone 29.4 discovers AirPlay 2 receivers on the Pi. The app fed 44.1 kHz stereo PCM from ALSA loopback into OwnTone's FIFO and OwnTone started its player. The kitchen Sonos One (firmware 98.1-83231) rejected the AirPlay 2 session with HTTP 403. Verify an accepted session, pairing and multiroom synchronization on physical receivers.
