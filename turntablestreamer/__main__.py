import argparse
import logging
from pathlib import Path

import uvicorn

from .audio import AudioEngine
from .config import SettingsStore
from .runtime import Appliance
from .speakers import SimulatedSonos, Sonos
from .streaming import Icecast
from .web import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Turntablestreamer appliance")
    parser.add_argument("--simulate", action="store_true", help="use synthetic input and simulated speakers")
    parser.add_argument("--settings", type=Path, default=Path("settings.local.json"))
    parser.add_argument("--port", type=int, default=8080, help="loopback web port")
    parser.add_argument("--icecast-port", type=int, default=8000)
    parser.add_argument("--icecast-password-file", type=Path)
    parser.add_argument("--lan-port", type=int, default=80, help="HTTP port Sonos should use")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")

    if args.simulate:
        logging.getLogger(__name__).info("Development mode uses generated levels and simulated speakers")
        icecast = None
        output = SimulatedSonos()
    else:
        if not args.icecast_password_file:
            parser.error("--icecast-password-file is required outside simulation")
        try:
            password = args.icecast_password_file.read_text(encoding="utf-8").strip()
        except OSError as exc:
            parser.error(str(exc))
        if not password:
            parser.error("Icecast source password is empty")
        icecast = Icecast(args.icecast_port, password)
        output = Sonos(args.lan_port)
    appliance = Appliance(SettingsStore(args.settings), AudioEngine(icecast, args.simulate), output)
    uvicorn.run(create_app(appliance), host="127.0.0.1", port=args.port,
                ws_max_size=4096, ws_max_queue=4, access_log=False)


if __name__ == "__main__":
    main()
