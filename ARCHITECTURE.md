# Architecture

## Reference review

The upstream guide uses a Pi 3 A+, a UCA202 and an external PP400 phono preamp. Its DarkIce configuration captures 16-bit, 48 kHz stereo on a numeric ALSA device and sends 320 kbps MP3 to Icecast. The UFO202 provides its own switchable phono stage. Turntablestreamer borrows the local-radio topology. Its code, service files and configurations are original. [Reference guide](https://github.com/quebulm/Raspberry-Pi-Vinyl-Streamer) · [DarkIce configuration](https://github.com/quebulm/Raspberry-Pi-Vinyl-Streamer/blob/main/darkice.cfg) · [UFO202 specifications](https://www.behringer.com/en/products/0805-AAF)

The sole upstream release, v0.1.0, is an xz-compressed Pi OS Lite 64-bit image tested upstream on a Pi 3 A+. The sole pull request expanded the hardware guide and related links. The issue tracker includes a missing-mount report, so checking that the live mount actually serves audio is part of startup and diagnostics. [Release](https://github.com/quebulm/Raspberry-Pi-Vinyl-Streamer/releases/tag/v0.1.0) · [Pull request #3](https://github.com/quebulm/Raspberry-Pi-Vinyl-Streamer/pull/3) · [Issue #4](https://github.com/quebulm/Raspberry-Pi-Vinyl-Streamer/issues/4)

## Data flow

```text
Turntable → RIAA → UFO202 → ALSA arecord → stereo PCM blocks
                                               ├─→ metering and signal detector
                                               └─→ FFmpeg MP3 → Icecast → LAN → Sonos
```

- One ALSA reader uses the native hardware PCM. The card ID survives USB re-enumeration more reliably than a numeric card index. Capture restarts on open failure, EOF or a stalled read. FFmpeg publishes one stream for all listeners. A bounded PCM queue isolates capture from a blocked encoder, and the encoder restarts instead of building latency. [FFmpeg Icecast protocol](https://ffmpeg.org/ffmpeg-protocols.html#Icecast) · [Icecast configuration](https://www.icecast.org/docs/icecast-2.4.0/config-file.html)
- The Sonos adapter discovers rooms locally and hands each existing group coordinator a reachable IPv4 HTTP URL using SoCo's radio mode. Playback is owned only while the matching transport URL is selected. Group commands are explicit. Automatic playback checks group membership and transport state before claiming a room. [SoCo transport and grouping](https://soco.readthedocs.io/en/stable/api/soco.core.html)
- OwnTone is the candidate for a separate AirPlay sender. It can ingest a PCM16 FIFO, discover AirPlay 1/2 outputs and select multiple outputs through its API. Phase 4 will verify input format negotiation, ALAC, pairing and multiroom timing on devices. Sonos and AirPlay would have separate timing domains. [OwnTone pipe input](https://owntone.github.io/owntone-server/library/#pipes-for-eg-multiroom-with-shairport-sync) · [OwnTone output API](https://owntone.github.io/owntone-server/json-api/#outputs)

FastAPI runs in one process with one capture owner. The appliance exposes a single LAN HTTP port through Nginx. Administrative requests require credentials and a same-origin browser request. Only the MP3 mount is public to the configured LAN. Icecast and FastAPI bind to loopback. Settings are written atomically, and systemd journals provide service diagnostics.
