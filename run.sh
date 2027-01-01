#!/bin/bash
set -euo pipefail
lane=$1 arch=$2
stage=daemon
report_failure() {
    local rc=$?
    if (( rc )); then
        if [[ $lane == kind && $stage == pytest ]]; then
            timeout -k 1 5 python3 -IB ../service/diagnose.py 2>/dev/null ||
                echo "kind diagnostics unavailable"
        fi
        echo "::error::Failed stage=$stage rc=$rc"
    fi
}
trap report_failure EXIT
if [[ $lane != checks ]]; then
    timeout -k 5 180 bash ../service/daemon.sh "$lane" 2>/dev/null
fi
stage=dependencies
uv python install "$UV_PYTHON" >/dev/null 2>&1
uv sync --locked --group dev --extra telemetry --extra kubernetes >/dev/null 2>&1
"$D/venv/bin/python" -I -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))'
if [[ $lane == checks ]]; then
    stage=lint
    uv lock --check >/dev/null 2>&1
    uv run --locked --extra kubernetes --extra telemetry ruff check src tests docker/kubernetes-runner >/dev/null 2>&1
    stage=format
    uv run --locked --extra kubernetes --extra telemetry ruff format --check src tests docker/kubernetes-runner >/dev/null 2>&1
    stage=typecheck
    uv run --locked --extra kubernetes --extra telemetry ty check src docker/kubernetes-runner >/dev/null 2>&1
    exit 0
fi
if [[ $lane == kind ]]; then
    stage=kind-pin
    case "$arch" in
        amd64) pin=aee6151561422756b764a4ae28e7f44cda5af5a9eead3cc9985112b1de8d8e0d ;;
        arm64) pin=20022bee6cfcd5086cb7234d218e3454e6090022f2a8f55d1fa7fcf42c3867a2 ;;
        *) exit 13 ;;
    esac
    curl -q -fsL --max-time 120 --retry 2 -o "$D/bin/kind" \
        "https://github.com/kubernetes-sigs/kind/releases/download/v0.33.0/kind-linux-$arch" 2>/dev/null
    echo "$pin  $D/bin/kind" | sha256sum --check --status
    chmod 700 "$D/bin/kind"
    kind version
fi
stage=freshness
[[ ! -e $D/$lane.xml && ! -L $D/$lane.xml && ! -e $D/verified.xml ]]
touch "$D/started"
stage=pytest
if [[ $lane == kind ]]; then
    timeout -s INT -k 90 48m uv run --locked --extra kubernetes --extra telemetry pytest -p no:cacheprovider -n 0 -vv -m kubernetes_integration tests/test_execution/test_kubernetes_integration.py --log-level=INFO --junitxml="$D/kind.xml" >"$D/kind.log" 2>&1
else
    timeout -s INT -k 60 20m uv run --locked --extra kubernetes --extra telemetry pytest -p no:cacheprovider -n 0 -vv -m docker_integration tests/test_execution/test_docker_integration.py -k 'spike2 or staging_image_without_command_defaults or oci_docker_step_uses_working_dir' --junitxml="$D/docker.xml" >/dev/null 2>&1
fi
stage=teardown
containers=$(docker ps -aq 2>/dev/null)
volumes=$(docker volume ls -q 2>/dev/null)
[[ -z $containers && -z $volumes ]]
stage=junit
python3 -IB ../service/gate.py "$lane" 2>/dev/null
