# Roadmap

## 1. Capture and Sonos

- Implement ALSA capture, FFmpeg MP3 encoding, Icecast, SoCo discovery and direct Sonos playback.
- On the target Pi, verify stereo orientation, 44.1/48 kHz capture, actual Beam playback, group playback, recovery and disconnected-WAN operation.

## 2. Dashboard and persistent controls

- Exercise dashboard meters, peak and clipping feedback, live format, room selection, volume, mute and grouping on desktop and mobile.
- Validate the Windows and macOS simulation and persistent configuration across restart.

## 3. Appliance operation

- Validate signal start, silence stop, competing Sonos playback, service restart, unattended boot and USB/network recovery.
- Verify installation, update and uninstall on clean Raspberry Pi OS Lite. Measure latency, CPU, memory and multi-day stability on the Pi 3 Model B.

## 4. Extended audio

- Implement the OwnTone AirPlay sender and test multiple paired and unpaired receivers. Measure synchronization and confirm PCM/ALAC behavior for each tested device.
- Evaluate live lossless Sonos compatibility before exposing a lossless profile. Add optional WAV/FLAC recording with storage limits and downloads.
