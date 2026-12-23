# Third-party notices

Daniel Medin releases the original project code under the [MIT License](LICENSE). The following projects retain their own licenses. The repository contains source code, configuration templates and installation scripts. It does not bundle Python wheels, operating system packages, Samsung tools or signed TV widgets.

## Python packages

[pyproject.toml](pyproject.toml) lists the direct dependencies. The license names below refer to the packages used for development. Consult the license and notice files in each installed distribution for the exact version, its bundled libraries and any additional conditions.

| Project | Use | License |
| --- | --- | --- |
| [FastAPI](https://pypi.org/project/fastapi/) | HTTP and WebSocket application | MIT |
| [Pydantic](https://pypi.org/project/pydantic/) | Settings and request validation | MIT |
| [SoCo](https://pypi.org/project/soco/0.32.5/) | Local Sonos discovery and control | MIT |
| [sonos-websocket](https://pypi.org/project/sonos-websocket/0.2.0/) | Local Sonos audio clips | MIT |
| [NumPy](https://numpy.org/doc/stable/license.html) | Stereo sample processing | BSD-3-Clause and separately licensed components |
| [SciPy](https://scipy.org/) | Digital filters | BSD-3-Clause and separately licensed components |
| [Uvicorn](https://pypi.org/project/uvicorn/) | ASGI server | BSD-3-Clause |
| [websockets](https://pypi.org/project/websockets/) | WebSocket transport | BSD-3-Clause |
| [HTTPX](https://pypi.org/project/httpx/) | API tests | BSD-3-Clause |
| [pytest](https://pypi.org/project/pytest/) | Test runner | MIT |

## Software installed separately on the Pi

| Project | Use | License information |
| --- | --- | --- |
| [ALSA utilities](https://www.alsa-project.org/) | USB audio capture with `arecord` | GPL-2.0 and other component licenses |
| [FFmpeg](https://ffmpeg.org/legal.html) | Encoding and audio filters | Build-dependent. The tested Raspberry Pi OS build reports GPL-2.0-or-later. Run `ffmpeg -L` to check yours. |
| [Icecast](https://icecast.org/) | Local MP3 and Ogg FLAC streams | GPL-2.0 and other component licenses |
| [nginx](https://nginx.org/LICENSE) | LAN reverse proxy | BSD-2-Clause and other component licenses |
| [Apache HTTP Server utilities](https://httpd.apache.org/) | TV password file via `htpasswd` | Apache-2.0 and other component licenses |
| [Avahi](https://avahi.org/) | Local hostname discovery | LGPL and other component licenses |
| [systemd](https://systemd.io/) and [NetworkManager](https://networkmanager.dev/) | Boot services and saved network profiles | Component-specific LGPL and GPL licenses |
| [OwnTone](https://github.com/owntone/owntone-server) and [nftables](https://netfilter.org/projects/nftables/) | Optional AirPlay output and local access rules | GPL-family licenses. See the installed packages for details. |

On Raspberry Pi OS, package-specific notices are in `/usr/share/doc/<package>/copyright`. Anyone distributing a complete SD card image or binaries should review the corresponding source and notice requirements for the actual packages included.

## Design and references

- The [Raspberry Pi Vinyl Streamer guide](https://github.com/quebulm/Raspberry-Pi-Vinyl-Streamer) by quebulm (GPL-3.0) inspired the local radio approach. Turntablestreamer implements its own capture, control and configuration. See the [architecture notes](ARCHITECTURE.md).
- The live EQ implements filter equations described in the [W3C Audio EQ Cookbook](https://www.w3.org/TR/audio-eq-cookbook/), edited by Raymond Toy and based on Robert Bristow-Johnson's work. The W3C document carries its own copyright and license.
- The [vinyl icon](tizen/vinyl-logo.png) was generated for Turntablestreamer with OpenAI's image generation tool from a text prompt. The 256 × 256 PNG is a resized version of that image. No external icon pack or brand logo was used.
- The screenshots show the project's own web and Tizen interfaces connected to the built-in simulator. The stereo test fixture contains test tones.

## Trademarks

Turntablestreamer is an independent hobby project. It is not affiliated with, sponsored by or endorsed by Sonos, Samsung, Technics, Behringer, Raspberry Pi or Apple. Product names and trademarks belong to their respective owners and identify compatible equipment or software.
