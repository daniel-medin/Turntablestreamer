# Architecture

## Reference review

The upstream guide uses a Pi 3 A+, a UCA202 and an external PP400 phono preamp. Its DarkIce configuration captures 16-bit, 48 kHz stereo on a numeric ALSA device and sends 320 kbps MP3 to Icecast. The UFO202 provides its own switchable phono stage. Turntablestreamer borrows the local-radio topology. Its code, service files and configurations are original. [Reference guide](https://github.com/quebulm/Raspberry-Pi-Vinyl-Streamer) · [DarkIce configuration](https://github.com/quebulm/Raspberry-Pi-Vinyl-Streamer/blob/main/darkice.cfg) · [UFO202 specifications](https://www.behringer.com/en/products/0805-AAF)

The sole upstream release, v0.1.0, is an xz-compressed Pi OS Lite 64-bit image tested upstream on a Pi 3 A+. The sole pull request expanded the hardware guide and related links. The issue tracker includes a missing-mount report, so checking that the live mount actually serves audio is part of startup and diagnostics. [Release](https://github.com/quebulm/Raspberry-Pi-Vinyl-Streamer/releases/tag/v0.1.0) · [Pull request #3](https://github.com/quebulm/Raspberry-Pi-Vinyl-Streamer/pull/3) · [Issue #4](https://github.com/quebulm/Raspberry-Pi-Vinyl-Streamer/issues/4)

## Data flow

```text
Turntable → RIAA → UFO202 → ALSA arecord → stereo PCM blocks
                                               ├─→ metering and signal detector
                                               └─→ Vinyl-EQ
                                                     ├─→ FFmpeg MP3 → Icecast → LAN → Sonos
                                                     ├─→ FFmpeg Ogg FLAC → Icecast → LAN (optional)
                                                     └─→ FFmpeg PCM → FIFO → OwnTone → AirPlay (optional)
```

- One ALSA reader uses the native hardware PCM. The card ID survives USB re-enumeration more reliably than a numeric card index. Capture restarts on open failure, EOF or a stalled read. FFmpeg publishes one stream for all listeners. A bounded PCM queue isolates capture from a blocked encoder, and the encoder restarts instead of building latency. [FFmpeg Icecast protocol](https://ffmpeg.org/ffmpeg-protocols.html#Icecast) · [Icecast configuration](https://www.icecast.org/docs/icecast-2.4.0/config-file.html)
- The Sonos adapter discovers rooms locally and gives one coordinator a reachable IPv4 HTTP URL using SoCo's radio mode. Playback keeps the current stream or chooses an existing group first. Additional selected standalone rooms join once that coordinator reports playback. Failed joins retry without opening parallel streams. Two existing groups require manual regrouping. Automatic playback checks group membership and transport state before claiming a room. Temporary memberships are tracked in memory and released on deselection or stop after checking the coordinator and stream. [SoCo transport and grouping](https://soco.readthedocs.io/en/stable/api/soco.core.html)
- All audio outputs share the high-pass, gain and EQ configuration. The raw stereo meter and automatic signal detection run before those filters. The optional Ogg FLAC encoder uses a separate queue and preserves the capture sample rate. Sonos uses the MP3 stream.
- Vinyl-EQ runs once per 50 ms stereo block before the output queues. The fixed filters use [Audio EQ Cookbook](https://www.w3.org/TR/audio-eq-cookbook/) coefficients. SciPy processes independent channels in float64, with a preamp based on the combined response, followed by rounding and saturation to signed 16-bit little-endian PCM. A curve change primes the new filters with the previous block and crossfades over the next block. Bypass and flat settings pass the original bytes through after the transition. The authenticated TV route accepts only an enable flag and four gains. FFmpeg still applies the existing parametric EQ independently.
- The optional OwnTone adapter writes 44.1 kHz stereo PCM16 to a nonblocking FIFO after choosing the requested AirPlay outputs via the loopback API. It uses a bounded queue and drops stale blocks if OwnTone falls behind. OwnTone can synchronize its own outputs. Sonos and AirPlay time their output independently. Actual receiver pairing, codec negotiation and multiroom timing still need hardware verification. [OwnTone pipe input](https://owntone.github.io/owntone-server/library/#pipes-for-eg-multiroom-with-shairport-sync) · [OwnTone output API](https://owntone.github.io/owntone-server/json-api/#outputs)

FastAPI runs in one process with one capture owner. The appliance exposes a single LAN HTTP port through Nginx. The dashboard and audio mounts are available to the configured IPv4 subnet. Nginx accepts the appliance hostname or its local IP address, and browser controls require same-origin requests. Icecast and FastAPI bind to loopback. Settings are written atomically, and systemd journals provide service diagnostics. A systemd path unit watches for maintenance requests and saved Wi-Fi profile activation. The root helper uses the request filenames and verifies that the profile UUID identifies a Wi-Fi connection before activating it on `wlan0`. Wi-Fi credentials are provisioned outside the web interface.

The Tizen package sends its own scoped credential to the LAN-only Nginx TV API and uses the existing MP3 mount for TV audio. Nginx maps TV requests to state, destination, playback and per-room volume and mute handlers. A selection includes every available room with the same coordinator. Playback verifies that the current group still contains a selected room before starting. Administrative controls are available through the dashboard.
