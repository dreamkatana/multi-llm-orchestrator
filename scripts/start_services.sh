#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
run_dir="$root/.runs/runtime"
python_bin="${ORCHESTRATOR_PYTHON:-$root/.venv/bin/python}"
umask 077
mkdir -p "$run_dir"
pids=()

stop_started_services() {
    if (( ${#pids[@]} > 0 )); then
        kill "${pids[@]}" 2>/dev/null || true
        wait "${pids[@]}" 2>/dev/null || true
    fi
}
trap stop_started_services EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

endpoint_ready() {
    curl --noproxy '*' --max-time 2 --silent --fail --output /dev/null "$1"
}

if endpoint_ready http://127.0.0.1:13305/api/v1/models; then
    echo "NPU endpoint is responding."
else
    echo "NPU endpoint unavailable. Start your local server if you need it."
fi

if endpoint_ready http://127.0.0.1:8088/v1/models; then
    echo "GPU endpoint is responding."
elif [[ -n ${ORCHESTRATOR_GPU_SCRIPT:-} ]]; then
    [[ -f "$ORCHESTRATOR_GPU_SCRIPT" ]] || { echo "GPU launcher does not exist." >&2; exit 2; }
    bash "$ORCHESTRATOR_GPU_SCRIPT" >"$run_dir/gpu.log" 2>&1 &
    pids+=("$!")
    echo "GPU launcher started. Check .runs/runtime/gpu.log for readiness."
fi

if ! ss -H -ltn 'sport = :8765' | grep -q LISTEN; then
    WORKERS="${WORKERS:-gpu,npu}" "$python_bin" "$root/ide_server.py" --port 8765 \
        >"$run_dir/ide_server.log" 2>&1 &
    pids+=("$!")
    echo "Editor bridge starting. Check .runs/runtime/ide_server.log."
fi

if (( ${#pids[@]} > 0 )); then
    wait -n "${pids[@]}"
fi
