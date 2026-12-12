#!/bin/sh
# Try a test build of the app on your own Home Assistant before it is released.
#
# Run on the Home Assistant host, e.g. in the "Advanced SSH & Web Terminal"
# app with protection mode off (it needs docker):
#
#   sh try-on-device.sh 0.2.2     run image 0.2.2 in place of the installed version
#   sh try-on-device.sh --undo    back to the installed version
#
# Supervisor runs <image>:<installed version>. The script points that local
# tag to the test image and restarts the app: same app, same data (token,
# meters, energy counter), only the code changes. Nothing else sees it - other
# installations pull the installed version from ghcr.io unchanged, and --undo
# pulls exactly that again. Home Assistant keeps showing the installed version;
# the app log shows the one that really runs ("Starting ha-solaredge-meterproxy X").
set -eu

usage() { sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
[ $# -eq 1 ] || usage 1
case "$1" in -h|--help) usage ;; esac

container=$(docker ps --format '{{.Names}}' | grep -E '^(app|addon)_[0-9a-f]+_solaredge_meterproxy$' | head -n 1 || true)
[ -n "$container" ] || { echo "SolarEdge MeterProxy app is not running" >&2; exit 1; }
slug=${container#*_}   # app_<slug> (addon_<slug> before HA 2026.x)
installed=$(docker inspect -f '{{.Config.Image}}' "$container")   # ghcr.io/...:<installed version>
case "$installed" in ghcr.io/*:*) ;; *) echo "Unexpected image $installed" >&2; exit 1 ;; esac
repo=${installed%:*}

if [ "$1" = "--undo" ]; then
    echo "Back to $installed"
    docker pull -q "$installed"
else
    echo "Running $repo:$1 as $installed"
    docker pull -q "$repo:$1"
    docker tag "$repo:$1" "$installed"
fi

ha apps restart "$slug" >/dev/null 2>&1 || ha addons restart "$slug"
sleep 8
docker logs "$container" 2>&1 | grep "Starting ha-solaredge-meterproxy" | tail -n 1
