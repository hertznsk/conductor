#!/bin/bash
set -euo pipefail
sock=/var/run/docker.sock
[[ $(realpath -e "$sock") == /run/docker.sock ]]
[[ $(stat -c '%F:%u:%G:%a' "$sock") == socket:0:docker:660 ]]
[[ $(docker context show) == default ]]
ref=$(curl -q --fail --silent --max-time 10 --unix-socket "$sock" http://localhost/info |
      jq -er '.ID | select(type=="string")')
[[ $ref =~ ^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$ ]]
ordinary=$(docker info --format '{{.ID}}')
empty=$(env -i PATH="$PATH" HOME="$D/home" USERPROFILE="$D/home" DOCKER_CONFIG="$D/home" docker info --format '{{.ID}}')
[[ $ordinary == "$ref" && $empty == "$ref" ]] || exit 21
echo "engine=$ref ordinary=$ordinary empty=$empty"
containers=$(docker ps -aq)
volumes=$(docker volume ls -q)
[[ -z $containers && -z $volumes ]]
if [[ $1 == docker ]]; then
    image=busybox@sha256:fd7dc98638c8e305f4dc34e979f1c0fdfdcaeb0fbf8fcff77ae834b6da3d7e6e
    docker pull "$image" >/dev/null
    docker image inspect "$image" >/dev/null
fi
