"""Build a Tizen widget for a specific Turntablestreamer server."""

import argparse
from base64 import b64encode
import json
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parent
WIDGET = "http://www.w3.org/ns/widgets"
ET.register_namespace("", WIDGET)
ET.register_namespace("tizen", "http://tizen.org/ns/widgets")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", required=True, help="Turntablestreamer origin, e.g. http://turntablestreamer.local")
    parser.add_argument("--credential-file", type=Path, required=True, help="Private file with the TV account password")
    parser.add_argument("--output-dir", type=Path, required=True, help="Private directory outside the repository")
    args = parser.parse_args()
    server = args.server.rstrip("/")
    origin = urlsplit(server)
    if origin.scheme not in {"http", "https"} or not origin.hostname or origin.username is not None or (
        origin.path or origin.query or origin.fragment
    ):
        parser.error("--server must be an HTTP(S) origin with no credentials, path or query")
    output = args.output_dir.resolve()
    if output.is_relative_to(ROOT.parent):
        parser.error("--output-dir must be outside the repository because the widget contains a TV credential")
    password = args.credential_file.read_text(encoding="utf-8").strip()
    if not password or not password.isascii():
        parser.error("--credential-file must contain an ASCII TV password")
    authorization = "Basic " + b64encode(("tv:" + password).encode("ascii")).decode("ascii")

    manifest = ET.parse(ROOT / "config.xml").getroot()
    ET.SubElement(manifest, f"{{{WIDGET}}}access", {"origin": server, "subdomains": "false"})
    target = output / f"Turntablestreamer-{manifest.attrib['version']}.wgt"
    target.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(target, "w", ZIP_DEFLATED) as widget:
        widget.writestr("config.xml", ET.tostring(manifest, encoding="utf-8", xml_declaration=True))
        widget.writestr("server.js", "const serverOrigin = " + json.dumps(server) + ";\n" +
                        "const tvAuthorization = " + json.dumps(authorization) + ";\n")
        for name in ("index.html", "style.css", "app.js", "vinyl-logo.png"):
            widget.write(ROOT / name, name)
    print(target)


if __name__ == "__main__":
    main()
