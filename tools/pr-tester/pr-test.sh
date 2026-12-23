#!/usr/bin/env bash
# KServe PR Test - convenience wrapper
#
# Usage:
#   ./pr-test.sh deploy <PR_URL> [OPTIONS]
#   ./pr-test.sh cleanup <PR_NUMBER> [OPTIONS]
#
# Examples:
#   ./pr-test.sh deploy https://github.com/kserve/kserve/pull/1234
#   ./pr-test.sh deploy https://github.com/kserve/kserve/pull/1234 --cluster minikube --engine podman
#   ./pr-test.sh deploy https://gitlab.com/group/kserve/-/merge_requests/42 --ssrf-tests
#   ./pr-test.sh cleanup 1234
#   ./pr-test.sh cleanup 1234 --keep-cluster

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Add local bin/ to PATH so minikube (and other locally-installed tools) are found
export PATH="${SCRIPT_DIR}/bin:${PATH}"

check_ansible() {
    if ! command -v ansible-playbook &>/dev/null; then
        echo "Error: ansible-playbook is not installed or not in PATH."
        echo ""
        echo "Install Ansible first:"
        echo ""
        case "$(uname -s)" in
            Darwin)
                echo "  brew install ansible"
                echo "  # or"
                echo "  python3 -m pip install --user ansible"
                ;;
            Linux)
                if command -v dnf &>/dev/null; then
                    echo "  sudo dnf install -y ansible-core"
                elif command -v apt-get &>/dev/null; then
                    echo "  sudo apt update && sudo apt install -y ansible"
                else
                    echo "  python3 -m pip install --user ansible"
                fi
                ;;
            *)
                echo "  python3 -m pip install --user ansible"
                ;;
        esac
        echo ""
        echo "See the README for detailed installation instructions."
        exit 1
    fi
}

usage() {
    cat <<EOF
KServe PR Local Test Automation

Usage:
  $(basename "$0") deploy <PR_URL> [OPTIONS]
  $(basename "$0") cleanup <PR_NUMBER> [OPTIONS]
  $(basename "$0") setup-minikube [OPTIONS]

PR_URL is a GitHub pull request (https://github.com/OWNER/REPO/pull/N) or a
GitLab merge request (https://HOST/GROUP/PROJECT/-/merge_requests/N). Set
GITLAB_TOKEN for private GitLab projects. PR_NUMBER is the PR or MR number.
  $(basename "$0") cleanup-minikube [OPTIONS]
  $(basename "$0") deploy-transformer [OPTIONS]
  $(basename "$0") cleanup-transformer

Commands:
  deploy              Fetch, scan, build, deploy, and validate a KServe PR
  cleanup             Tear down test resources for a given PR
  setup-minikube      Install/upgrade minikube to latest, start cluster with dashboard, registry, and NFS
  cleanup-minikube    Delete the minikube cluster
  deploy-transformer  Deploy an InferenceService with MLServer runtime and sentiment transformer
  cleanup-transformer Tear down the transformer deployment

Deploy options:
  --cluster TYPE      Target cluster: kind (default), minikube, crc, openshift
  --engine ENGINE     Container engine: docker (default), podman
  --mode MODE         Deploy mode: raw (default), serverless
  --skip-scan         Skip the security scan
  --copilot           Post a @copilot review comment on the GitHub PR (not local)
  --no-auto-detect    Disable auto-detection, use manual images/models config
  --canary            Deploy the canary example InferenceService (sklearn with canary revisions)
  --ssrf-tests        Run the HTTP(S) storageUri SSRF admission and storage-initializer checks
  --no-live           Do not stream builds, installs, rollouts and pod logs live
                      (output is still shown when a step fails)
  --predictor-tests   Run every predictor check (alias: --custom-predictor-tests);
                      evidence and summary.md under <sandbox>/evidence/predictor
  --model-cache-tests Run every model cache (LocalModel) check (alias: --localmodel-node-gc-tests);
                      needs the localmodel install, which LocalModel PRs get automatically;
                      evidence and summary.md under <sandbox>/evidence/model_cache
  --logger-tests      Run every inference logger check;
                      evidence and summary.md under <sandbox>/evidence/logger
  --agent-tests       Run every agent sidecar check (needs --mode serverless);
                      evidence and summary.md under <sandbox>/evidence/agent
  --runtime-tests     Run every Python SDK check inside already deployed InferenceServices
                      (any Python runtime); evidence under <sandbox>/evidence/runtime
  --llmisvc-tests     Run every LLMInferenceService check (vLLM launch arguments, tracing,
                      scheduler config with TLS);
                      LLMISvc PRs get it automatically; evidence under <sandbox>/evidence/llmisvc
  --kueue-tests       Run the kserve-kueue manager checks (needs the kserve-kueue-controller image);
                      PRs touching kserve-kueue/ get it automatically; evidence under <sandbox>/evidence/kueue
  --models LIST       Comma-separated models: sklearn-iris,xgboost-iris,lightgbm-iris,sklearn-canary,sklearn-mms,llmisvc-opt-125m
                      ("none" deploys no model)
  --no-models         Deploy no model (same as --models none); check suites still run
                      (sklearn-mms: multi-model ISVC whose TrainedModels load through the agent puller;
                       override them with -e '{"mms_trained_models": [...]}' when calling ansible-playbook)

Cleanup options:
  --cluster TYPE      Target cluster type (default: kind)
  --keep-cluster      Don't destroy the cluster during cleanup
  --engine ENGINE     Container engine (default: docker)

Setup-minikube options:
  --cpus N            CPUs for minikube (default: 4)
  --minikube-memory N Memory in MB for minikube, or auto (default: auto = 80% of host memory)
  --driver DRIVER     Minikube driver: docker, podman, or auto (default: auto-detect)
  --csi-hostpath      Enable CSI hostpath driver for block device PVCs
  --nfs               Deploy NFS Provisioner Operator for RWX storage

Deploy-transformer options:
  --model-uri URI       Model storageUri (default: hf://optimum/distilbert-base-uncased-finetuned-sst-2-english)
  --namespace NS        Namespace for deployment (default: kserve-transformer-test)
  --transformer-image   Transformer container image (default: ODH sentiment transformer)
  --mlserver-image IMG  MLServer runtime image (default: quay.io/opendatahub/mlserver:odh-v3.4)
  --autoscaler TYPE     Autoscaler: none (default), hpa, keda
  --min-replicas N      Transformer min replicas (default: 1, requires --autoscaler)
  --max-replicas N      Transformer max replicas (default: 5, requires --autoscaler)
  --cpu-target N        CPU utilization % target for autoscaling (default: 50)

Examples:
  $(basename "$0") deploy https://github.com/kserve/kserve/pull/1234
  $(basename "$0") deploy https://github.com/kserve/kserve/pull/5678 --cluster minikube --models sklearn-iris,xgboost-iris
  $(basename "$0") deploy https://gitlab.com/group/kserve/-/merge_requests/42 --cluster minikube --ssrf-tests
  $(basename "$0") deploy https://github.com/kserve/kserve/pull/1234 --cluster minikube --llmisvc-tests --no-models
  $(basename "$0") deploy https://github.com/kserve/kserve/pull/1234 --cluster minikube --kueue-tests --no-models
  $(basename "$0") cleanup 1234
  $(basename "$0") cleanup 1234 --keep-cluster
  $(basename "$0") setup-minikube
  $(basename "$0") setup-minikube --cpus 6 --minikube-memory 16384 --nfs
  $(basename "$0") cleanup-minikube
  $(basename "$0") deploy-transformer
  $(basename "$0") deploy-transformer --model-uri s3://my-bucket/sentiment-model/
  $(basename "$0") deploy-transformer --autoscaler keda --max-replicas 10 --cpu-target 60
  $(basename "$0") cleanup-transformer
EOF
    exit "${1:-0}"
}

cmd_deploy() {
    check_ansible
    local pr_url="${1:?PR URL required}"
    shift

    local extra_args=()
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --cluster)
                extra_args+=(-e "cluster_type=$2"); shift 2 ;;
            --engine)
                extra_args+=(-e "engine=$2"); shift 2 ;;
            --mode)
                extra_args+=(-e "deployment_mode=$2"); shift 2 ;;
            --skip-scan)
                extra_args+=(-e "skip_security_scan=true"); shift ;;
            --copilot)
                extra_args+=(-e "enable_copilot_review=true"); shift ;;
            --no-auto-detect)
                extra_args+=(-e "auto_detect_components=false"); shift ;;
            --canary)
                extra_args+=(-e "deploy_canary_model=true"); shift ;;
            --ssrf-tests)
                extra_args+=(-e "run_ssrf_tests=true"); shift ;;
            --predictor-tests|--custom-predictor-tests)
                extra_args+=(-e "run_predictor_tests=true"); shift ;;
            --model-cache-tests|--localmodel-node-gc-tests)
                extra_args+=(-e "run_model_cache_tests=true"); shift ;;
            --logger-tests)
                extra_args+=(-e "run_logger_tests=true"); shift ;;
            --agent-tests)
                extra_args+=(-e "run_agent_tests=true"); shift ;;
            --runtime-tests)
                extra_args+=(-e "run_runtime_tests=true"); shift ;;
            --llmisvc-tests)
                extra_args+=(-e "run_llmisvc_tests=true"); shift ;;
            --kueue-tests)
                extra_args+=(-e "run_kueue_tests=true"); shift ;;
            --no-live)
                extra_args+=(-e "live_output=false"); shift ;;
            --models)
                [[ $# -ge 2 ]] || { echo "--models needs a value (a comma-separated list, or none)"; usage 1; }
                local models_json
                # Empty entries are dropped; "" or "none" deploys no model.
                models_json=$(printf '%s' "$2" | python3 -c "import sys,json; v=sys.stdin.read().strip(); print(json.dumps([] if v.lower() == 'none' else [m.strip() for m in v.split(',') if m.strip()]))")
                # JSON form: -e models_to_deploy=[...] would arrive as a string.
                extra_args+=(-e "{\"models_to_deploy\": ${models_json}}")
                shift 2 ;;
            --no-models)
                extra_args+=(-e '{"models_to_deploy": []}'); shift ;;
            *)
                echo "Unknown option: $1"; usage 1 ;;
        esac
    done

    cd "$SCRIPT_DIR"
    ansible-playbook deploy-pr.yml -e "pr_url=${pr_url}" "${extra_args[@]}"
}

cmd_cleanup() {
    check_ansible
    local pr_number="${1:?PR number required}"
    shift

    local extra_args=()
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --cluster)
                extra_args+=(-e "cluster_type=$2"); shift 2 ;;
            --keep-cluster)
                extra_args+=(-e "destroy_cluster=false"); shift ;;
            --engine)
                extra_args+=(-e "engine=$2"); shift 2 ;;
            *)
                echo "Unknown option: $1"; usage 1 ;;
        esac
    done

    cd "$SCRIPT_DIR"
    ansible-playbook cleanup.yml -e "pr_number=${pr_number}" "${extra_args[@]}"
}

cmd_setup_minikube() {
    check_ansible
    local extra_args=()
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --cpus)
                extra_args+=(-e "minikube_cpus=$2"); shift 2 ;;
            --minikube-memory)
                [[ "${2:-}" =~ ^([0-9]+|auto)$ ]] || { echo "--minikube-memory needs MB or auto, got: ${2:-}"; usage 1; }
                extra_args+=(-e "minikube_memory=$2"); shift 2 ;;
            --driver)
                extra_args+=(-e "minikube_driver=$2"); shift 2 ;;
            --csi-hostpath)
                extra_args+=(-e "enable_csi_hostpath=true"); shift ;;
            --nfs)
                extra_args+=(-e "enable_nfs_provisioner=true"); shift ;;
            *)
                echo "Unknown option: $1"; usage 1 ;;
        esac
    done

    cd "$SCRIPT_DIR"
    ansible-playbook setup-minikube.yml "${extra_args[@]+"${extra_args[@]}"}"
}

cmd_cleanup_minikube() {
    check_ansible
    cd "$SCRIPT_DIR"
    ansible-playbook cleanup-minikube.yml
}

cmd_deploy_transformer() {
    check_ansible
    local extra_args=()
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --model-uri)
                extra_args+=(-e "model_storage_uri=$2"); shift 2 ;;
            --namespace)
                extra_args+=(-e "transformer_namespace=$2"); shift 2 ;;
            --transformer-image)
                extra_args+=(-e "transformer_image=$2"); shift 2 ;;
            --mlserver-image)
                extra_args+=(-e "mlserver_image=$2"); shift 2 ;;
            --autoscaler)
                extra_args+=(-e "autoscaler=$2"); shift 2 ;;
            --min-replicas)
                extra_args+=(-e "transformer_min_replicas=$2"); shift 2 ;;
            --max-replicas)
                extra_args+=(-e "transformer_max_replicas=$2"); shift 2 ;;
            --cpu-target)
                extra_args+=(-e "autoscale_cpu_target=$2"); shift 2 ;;
            *)
                echo "Unknown option: $1"; usage 1 ;;
        esac
    done

    cd "$SCRIPT_DIR"
    ansible-playbook deploy-transformer.yml "${extra_args[@]+"${extra_args[@]}"}"
}

cmd_cleanup_transformer() {
    check_ansible
    cd "$SCRIPT_DIR"
    ansible-playbook deploy-transformer.yml -e cleanup=true
}

case "${1:-}" in
    deploy)
        shift; cmd_deploy "$@" ;;
    cleanup)
        shift; cmd_cleanup "$@" ;;
    setup-minikube)
        shift; cmd_setup_minikube "$@" ;;
    cleanup-minikube)
        shift; cmd_cleanup_minikube ;;
    deploy-transformer)
        shift; cmd_deploy_transformer "$@" ;;
    cleanup-transformer)
        shift; cmd_cleanup_transformer ;;
    -h|--help|help)
        usage 0 ;;
    *)
        echo "Error: unknown command '${1:-}'"
        usage 1 ;;
esac
