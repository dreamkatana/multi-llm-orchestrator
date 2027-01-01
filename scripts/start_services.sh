#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
run_dir="$root/.runs/runtime"
export IDE_STATE_DIR="${IDE_STATE_DIR:-$root/.runs/ide}"
python_bin="${ORCHESTRATOR_PYTHON:-$root/.venv/bin/python}"
umask 077
mkdir -p "$run_dir"
declare -A services=()

stop_started_services() {
    if (( ${#services[@]} > 0 )); then
        kill "${!services[@]}" 2>/dev/null || true
        wait "${!services[@]}" 2>/dev/null || true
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

listening() {
    ss -H -ltn "sport = :$1" | grep -q LISTEN
}

gpu_script="${ORCHESTRATOR_GPU_SCRIPT:-$run_dir/gpu.sh}"
if ! listening 8088; then
    if [[ -f "$gpu_script" ]]; then
        bash "$gpu_script" >"$run_dir/gpu.log" 2>&1 &
        gpu_pid=$!
        services[$gpu_pid]=GPU
        echo "Loading GPU model..."
    else
        echo "GPU launcher missing. Set ORCHESTRATOR_GPU_SCRIPT."
    fi
fi

if ! listening 20128; then
    if command -v omniroute >/dev/null; then
        OMNIROUTE_SERVER_HOST=127.0.0.1 omniroute serve --port 20128 --no-open --no-tray >"$run_dir/omniroute.log" 2>&1 &
        omni_pid=$!
        services[$omni_pid]=OmniRoute
        echo "Starting OmniRoute..."
    else
        echo "OmniRoute missing from PATH."
    fi
fi

if ! listening 8765; then
    WORKERS="${WORKERS:-gpu,npu}" "$python_bin" "$root/ide_server.py" --port 8765 \
        >"$run_dir/ide_server.log" 2>&1 &
    services[$!]="Editor bridge"
fi

if [[ "${ORCHESTRATOR_START_COLAB:-1}" == 1 ]]; then
    GOAL_GPUS="${GOAL_GPUS:-T4}" "$python_bin" "$root/colab_session.py" --prepare         "$IDE_STATE_DIR/colab_warm" >"$run_dir/colab.log" 2>&1 &
    colab_pid=$!
    services[$colab_pid]="Colab startup"
    echo "Preparing Colab in the background. See $run_dir/colab.log."
fi

check_service() {
    local name=$1 url=$2 pid=$3 deadline=$((SECONDS + 90))
    until endpoint_ready "$url"; do
        if [[ -z $pid ]] || ! kill -0 "$pid" 2>/dev/null || (( SECONDS >= deadline )); then
            echo "$name not ready. Check $run_dir."
            return
        fi
        sleep 1
    done
    echo "$name is ready ($url)."
}

check_service GPU http://127.0.0.1:8088/health "${gpu_pid:-}"
check_service OmniRoute http://127.0.0.1:20128/v1/models "${omni_pid:-}"

echo 'Ctrl+C stops local services started here. Use MCP job_stop("colab") to release a ready VM.'
while (( ${#services[@]} )); do
    for pid in "${!services[@]}"; do
        if ! kill -0 "$pid" 2>/dev/null; then
            if [[ ${services[$pid]} == "Colab startup" ]]; then
                cat "$run_dir/colab.log"
            else
                echo "${services[$pid]} stopped. Check $run_dir."
            fi
            unset 'services[$pid]'
        fi
    done
    if (( ${#services[@]} )); then wait -n || true; fi
done
