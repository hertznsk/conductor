#!/bin/bash
set -euo pipefail
umask 077
export LC_ALL=C
lane=$1 arch=$2
[[ $GITHUB_REPOSITORY == hertznsk/conductor && $GITHUB_EVENT_NAME == push ]]
[[ $RUNNER_ENVIRONMENT == github-hosted && $RUNNER_OS == Linux && $(uname -s) == Linux ]]
case "$lane:$arch:$RUNNER_ARCH:$(uname -m)" in
    checks:amd64:X64:x86_64|docker:amd64:X64:x86_64|kind:amd64:X64:x86_64|kind:arm64:ARM64:aarch64) ;;
    *) exit 11 ;;
esac
[[ $GITHUB_REF =~ ^refs/tags/kubernetes-preflight/([0-9a-f]{40})-[0-9]+$ ]]
c=${BASH_REMATCH[1]}
[[ $GITHUB_SHA =~ ^[0-9a-f]{40}$ && $c != "$GITHUB_SHA" ]]
for path in service product; do
    head=$(git -C "$path" rev-parse HEAD)
    dirty=$(git -C "$path" status --porcelain --untracked-files=all --ignored)
    expected=$c
    if [[ $path == service ]]; then expected=$GITHUB_SHA; fi
    [[ $head == "$expected" && -z $dirty ]] || exit 12
done
echo "service=$GITHUB_SHA product=$c lane=$lane arch=$arch run=$GITHUB_RUN_ID attempt=$GITHUB_RUN_ATTEMPT"
uv=$(command -v uv)
D=$(mktemp -d "$RUNNER_TEMP/kb.XXXXXXXX")
trap 'rm -rf --one-file-system -- "$D"' EXIT
mkdir "$D"/{home,bin,config,cache,data,state,run,tmp,docker,conductor}
ln -s "$uv" "$D/bin/uv"
cd product
env -i D="$D" PATH="$D/bin:/usr/local/bin:/usr/bin:/bin" LANG=C.UTF-8 \
    HOME="$D/home" USERPROFILE="$D/home" DOCKER_CONFIG="$D/docker" \
    CONDUCTOR_HOME="$D/conductor" CONDUCTOR_NO_UPDATE_CHECK=1 CONDUCTOR_DISABLE_UPDATE_CHECK=1 \
    TMPDIR="$D/tmp" TEMP="$D/tmp" TMP="$D/tmp" XDG_RUNTIME_DIR="$D/run" \
    XDG_CACHE_HOME="$D/cache" XDG_CONFIG_HOME="$D/config" XDG_STATE_HOME="$D/state" \
    XDG_DATA_HOME="$D/data" UV_PROJECT_ENVIRONMENT="$D/venv" UV_CACHE_DIR="$D/uv" \
    UV_PYTHON=3.12 PYTHONDONTWRITEBYTECODE=1 RUFF_CACHE_DIR="$D/ruff" \
    bash ../service/run.sh "$lane" "$arch"
if [[ $lane == kind ]]; then
    out=$(mktemp -d "$RUNNER_TEMP/verified.XXXXXXXX")
    xml="$out/kind-$arch.xml"
    mv "$D/verified.xml" "$xml"
    echo "xml=$xml" >> "$GITHUB_OUTPUT"
fi
