#!/bin/sh
# Installed on the API host as a root-owned SSH forced-command helper.
set -eu

state_and_image=$(/usr/bin/docker inspect --type container \
  --format '{{.State.Running}} {{.Config.Image}}' fridge-backend-api-1)
case "$state_and_image" in
  'true '*) printf '%s\n' "${state_and_image#true }" ;;
  *) exit 1 ;;
esac
