#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname "$0")" && pwd)"

# Domain list must only contain *.theau.net names served by the VPS
# (82.165.20.195). jellyfin.theau.net and qbit.theau.net were moved to the Kot
# public IP (193.190.211.21) and have their own certificates there — do not
# add them back here, or renewals of this cert will fail.

CERT_NAME=theau-net-services \
DOMAINS="authelia.theau.net coolify.theau.net file.theau.net joal.theau.net lidarr.theau.net music.theau.net musicseerr.theau.net prowlarr.theau.net radarr.theau.net seer.theau.net sonarr.theau.net users.theau.net wg.theau.net" \
CERTBOT_ARGS="--expand" \
  "$SCRIPT_DIR/issue-certificate.sh"
