#!/usr/bin/env bash
set -euo pipefail

state=/var/lib/turntablestreamer
action=
for candidate in restart reboot shutdown; do
    if [[ -f $state/system-$candidate.request && ! -L $state/system-$candidate.request ]]; then
        action=$candidate
    fi
    rm -f -- "$state/system-$candidate.request"
done

case "$action" in
    restart) systemctl --no-block restart turntablestreamer.service ;;
    reboot) systemctl --no-block reboot ;;
    shutdown) systemctl --no-block poweroff ;;
esac

shopt -s nullglob
for request in "$state"/system-wifi-*.request; do
    profile=${request##*/system-wifi-}
    profile=${profile%.request}
    rm -f -- "$request"
    if [[ -z $action && $profile =~ ^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$ &&
        $(nmcli -g connection.type connection show uuid "$profile") == 802-11-wireless ]]; then
        nmcli --wait 25 connection up uuid "$profile" ifname wlan0 || true
    fi
done
