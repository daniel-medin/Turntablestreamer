#!/usr/bin/env bash
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
    echo "Run with sudo." >&2
    exit 1
fi
if [[ $# -gt 1 || (${1:-} != "" && ${1:-} != "--install") ]]; then
    echo "Usage: sudo bash scripts/update.sh" >&2
    exit 2
fi
if [[ ! -f /etc/systemd/system/turntablestreamer.service ]]; then
    echo "Run the installer first." >&2
    exit 1
fi

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
base=/opt/turntablestreamer
install -d -m 0755 "$base/releases"
exec 9>"$base/update.lock"
flock -x 9
previous=$(readlink "$base/current" || true)
release=$(mktemp -d "$base/releases/release.XXXXXXXX")
chmod 0755 "$release"
python3 -m venv "$release/venv"
"$release/venv/bin/python" -m pip install "$repo"
# Check the native DSP dependencies before interrupting the running stream.
(cd "$release" && "$release/venv/bin/python" -c 'from turntablestreamer.tone import ToneControl')
ln -sfn "$release" "$base/next"
mv -Tf "$base/next" "$base/current"

if [[ ${1:-} != "--install" ]]; then
    if systemctl restart turntablestreamer; then
        for attempt in {1..20}; do
            if curl -fsS --noproxy '*' --max-time 2 http://127.0.0.1:8080/api/state >/dev/null 2>&1; then
                echo "Turntablestreamer updated."
                exit 0
            fi
            sleep 1
        done
    fi
    if [[ -n $previous ]]; then
        ln -sfn "$previous" "$base/next"
        mv -Tf "$base/next" "$base/current"
        systemctl restart turntablestreamer
        echo "The update failed its health check. Restored the previous version." >&2
    else
        systemctl stop turntablestreamer
        echo "The update failed its health check." >&2
    fi
    exit 1
fi
