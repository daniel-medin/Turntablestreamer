# Turntablestreamer contributor notes

- Read ARCHITECTURE.md and ROADMAP.md before changing capture, output or deployment.
- Keep one ALSA capture owner. Consumers must bound buffering and avoid blocking capture.
- Preserve native stereo PCM and explicit sample formats. Document any conversion.
- Keep network speaker control behind its output adapter. Verify Sonos transport ownership before stopping playback.
- Keep normal runtime local and the simulation independent of audio tools and physical speakers.
- Run `python -m pytest`. Include the actual Pi, interface, speaker model and firmware in any hardware verification.
- Use original implementation and configuration. See ARCHITECTURE.md for the GPL-3.0 reference review.
