#!/usr/bin/env bash
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
    echo "Run with sudo on Raspberry Pi OS Lite." >&2
    exit 1
fi
if [[ $# -gt 1 ]]; then
    echo "Usage: sudo bash scripts/install.sh [IPv4 LAN CIDR]" >&2
    exit 2
fi

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
configuration=/etc/turntablestreamer
lan=${1:-}
if [[ -z $lan && -f $configuration/lan-cidr ]]; then
    read -r lan < "$configuration/lan-cidr"
fi
if [[ -z $lan ]]; then
    lan=$(python3 - <<'PY'
import ipaddress
import json
import subprocess

def ip(*args):
    return json.loads(subprocess.check_output(["ip", "-j", "-4", *args]))

routes = sorted(ip("route", "show", "default"), key=lambda route: route.get("metric", 0))
if routes:
    for interface in ip("addr", "show", "dev", routes[0]["dev"]):
        for info in interface["addr_info"]:
            if info["scope"] == "global":
                print(ipaddress.IPv4Interface(f'{info["local"]}/{info["prefixlen"]}').network)
                raise SystemExit
PY
    )
fi
lan=$(python3 - "$lan" <<'PY'
import ipaddress
import sys

try:
    subnet = ipaddress.IPv4Network(sys.argv[1], strict=False)
    if "/" not in sys.argv[1] or subnet.prefixlen < 8:
        raise ValueError
except ValueError:
    sys.exit("Supply the local IPv4 subnet, for example 192.168.1.0/24.")
print(subnet)
PY
)

apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    alsa-utils apache2-utils avahi-daemon ca-certificates curl ffmpeg icecast2 nginx python3-venv
# The appliance uses its own loopback-only Icecast instance.
systemctl disable --now icecast2.service
if ! id turntablestreamer >/dev/null 2>&1; then
    useradd --system --user-group --home-dir /var/lib/turntablestreamer \
        --no-create-home --shell /usr/sbin/nologin turntablestreamer
fi
install -d -m 0755 "$configuration"
printf '%s\n' "$lan" > "$configuration/lan-cidr"
if [[ ! -e $configuration/original-hostname ]]; then
    hostnamectl --static > "$configuration/original-hostname"
fi
if [[ ! -f $configuration/htpasswd ]]; then
    credentials=$(mktemp "$configuration/.htpasswd.XXXXXX")
    trap 'rm -f -- "$credentials"' EXIT
    htpasswd -cB "$credentials" admin
    install -o root -g www-data -m 0640 "$credentials" "$configuration/htpasswd"
    rm -f -- "$credentials"
    trap - EXIT
fi
if [[ ! -f $configuration/tv-htpasswd ]]; then
    install -o root -g www-data -m 0640 /dev/null "$configuration/tv-htpasswd"
fi

python3 - "$repo/deploy/icecast.xml" <<'PY'
import grp
import os
from pathlib import Path
import secrets
import sys
import tempfile
import xml.etree.ElementTree as ET

directory = Path("/etc/turntablestreamer")
password_file = directory / "source-password"
gid = grp.getgrnam("turntablestreamer").gr_gid

def write(path, value):
    with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as pending:
        os.fchown(pending.fileno(), 0, gid)
        os.fchmod(pending.fileno(), 0o640)
        pending.write(value)
    os.replace(pending.name, path)

if not password_file.is_file():
    write(password_file, secrets.token_hex(24) + "\n")
config = directory / "icecast.xml"
if not config.is_file():
    content = Path(sys.argv[1]).read_text()
    content = content.replace("@SOURCE@", password_file.read_text().strip())
    write(config, content.replace("@ADMIN@", secrets.token_hex(24)).replace("@RELAY@", secrets.token_hex(24)))
else:
    content = config.read_text()
    existing = ET.fromstring(content)
    if not any(mount.findtext("mount-name") == "/vinyl.oga" for mount in existing.findall("mount")):
        managed_mount = ET.parse(sys.argv[1]).find("mount[mount-name='/vinyl.oga']")
        existing.append(managed_mount)
        sources = existing.find("limits/sources")
        if sources is not None and sources.text == "1":
            sources.text = "2"
        write(config, ET.tostring(existing, encoding="unicode") + "\n")
PY

install -m 0644 "$repo"/deploy/turntablestreamer*.service /etc/systemd/system/
install -m 0644 "$repo/deploy/turntablestreamer-system.path" /etc/systemd/system/
install -D -m 0755 "$repo/deploy/system-actions.sh" /usr/local/libexec/turntablestreamer-system
systemctl daemon-reload
bash "$repo/scripts/update.sh" --install

site=/etc/nginx/sites-available/turntablestreamer
sed "s|@LAN@|$lan|" "$repo/deploy/nginx.conf" > "$site"
ln -sfn "$site" /etc/nginx/sites-enabled/turntablestreamer
default_disabled=false
if [[ $(readlink /etc/nginx/sites-enabled/default || true) == /etc/nginx/sites-available/default ]]; then
    unlink /etc/nginx/sites-enabled/default
    touch "$configuration/nginx-default-disabled"
    default_disabled=true
fi
if ! nginx -t; then
    unlink /etc/nginx/sites-enabled/turntablestreamer
    if $default_disabled; then
        ln -s /etc/nginx/sites-available/default /etc/nginx/sites-enabled/default
        rm -f -- "$configuration/nginx-default-disabled"
    fi
    exit 1
fi
hostnamectl set-hostname turntablestreamer
systemctl enable --now avahi-daemon nginx turntablestreamer-icecast turntablestreamer
systemctl enable --now turntablestreamer-system.path
systemctl restart turntablestreamer-icecast turntablestreamer avahi-daemon
systemctl reload nginx
for attempt in {1..20}; do
    if curl -fsS --noproxy '*' --max-time 2 http://127.0.0.1:8080/api/state >/dev/null 2>&1; then
        echo "Open http://turntablestreamer.local on $lan and sign in as admin."
        exit 0
    fi
    sleep 1
done
echo "The web service did not start. Check journalctl -u turntablestreamer." >&2
exit 1
