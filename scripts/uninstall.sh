#!/usr/bin/env bash
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
    echo "Run with sudo." >&2
    exit 1
fi
if [[ $# -gt 1 || (${1:-} != "" && ${1:-} != "--purge") ]]; then
    echo "Usage: sudo bash scripts/uninstall.sh [--purge]" >&2
    exit 2
fi

configuration=/etc/turntablestreamer
if [[ -f /etc/systemd/system/owntone.service.d/turntablestreamer.conf ]]; then
    systemctl disable --now owntone
    rm -f -- /etc/systemd/system/owntone.service.d/turntablestreamer.conf
    /usr/sbin/nft destroy table inet turntablestreamer_owntone
fi
if [[ -f /etc/systemd/system/turntablestreamer-system.path ]]; then
    systemctl disable --now turntablestreamer-system.path
    rm -f -- /etc/systemd/system/turntablestreamer-system.path /etc/systemd/system/turntablestreamer-system.service
    rm -f -- /usr/local/libexec/turntablestreamer-system
fi
for service in turntablestreamer turntablestreamer-icecast; do
    if [[ -f /etc/systemd/system/$service.service ]]; then
        systemctl disable --now "$service"
        rm -f -- "/etc/systemd/system/$service.service"
    fi
done
systemctl daemon-reload
rm -f -- /etc/nginx/sites-enabled/turntablestreamer /etc/nginx/sites-available/turntablestreamer
if [[ -f $configuration/nginx-default-disabled && -f /etc/nginx/sites-available/default &&
    ! -e /etc/nginx/sites-enabled/default && ! -L /etc/nginx/sites-enabled/default ]]; then
    ln -s /etc/nginx/sites-available/default /etc/nginx/sites-enabled/default
    rm -f -- "$configuration/nginx-default-disabled"
fi
if systemctl is-active --quiet nginx; then
    nginx -t
    systemctl reload nginx
fi
if [[ -s $configuration/original-hostname && $(hostnamectl --static) == turntablestreamer ]]; then
    hostnamectl set-hostname "$(cat "$configuration/original-hostname")"
fi
rm -rf -- /opt/turntablestreamer
if [[ ${1:-} == "--purge" ]]; then
    rm -rf -- /etc/turntablestreamer /var/lib/turntablestreamer /var/log/turntablestreamer
fi
echo "Turntablestreamer removed."
