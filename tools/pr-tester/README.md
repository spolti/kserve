# KServe PR Local Test Automation

Ansible-based tool for testing upstream KServe pull requests locally. Fetches a PR into an isolated sandbox, runs a security scan, builds container images, deploys KServe to a local cluster, and sets up predefined models for testing.

## Prerequisites

- Ansible 2.14+ (see [Installing Ansible](#installing-ansible) below)
- [GitHub CLI](https://cli.github.com/) (`gh`) - authenticated with `gh auth login`
- Container engine: [Docker](https://www.docker.com/) or [Podman](https://podman.io/)
- [kubectl](https://kubernetes.io/docs/tasks/tools/)
- At least one cluster tool:
  - [Kind](https://kind.sigs.k8s.io/) (default, recommended)
  - [Minikube](https://minikube.sigs.k8s.io/)
  - [CRC](https://developers.redhat.com/products/openshift-local/overview) (OpenShift Local)
  - Access to an OpenShift cluster

### Installing Ansible

#### macOS

Using Homebrew (recommended):

```bash
brew install ansible
```

Or with pip:

```bash
python3 -m pip install --user ansible
```

If you use pip, make sure `~/.local/bin` is in your `PATH`:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

#### Linux (Debian / Ubuntu)

```bash
sudo apt update
sudo apt install -y software-properties-common
sudo add-apt-repository --yes --update ppa:ansible/ansible
sudo apt install -y ansible
```

Or with pip (works on any distro):

```bash
python3 -m pip install --user ansible
```

#### Linux (Fedora / RHEL / CentOS)

```bash
sudo dnf install -y ansible-core
```

#### Verify installation

```bash
ansible --version
# Should show ansible [core 2.14+]
```

## Quick Start

```bash
cd tools/pr-tester

# Deploy a PR to a local Kind cluster
./pr-test.sh deploy https://github.com/kserve/kserve/pull/1234

# Or set up a minikube cluster first, then deploy
./pr-test.sh setup-minikube
./pr-test.sh deploy https://github.com/kserve/kserve/pull/1234 --cluster minikube

# When done, clean up everything
./pr-test.sh cleanup 1234


## Usage

### Deploying a PR

Using the wrapper script:

```bash
./pr-test.sh deploy <PR_URL> [OPTIONS]
```

Or directly with ansible-playbook:

```bash
ansible-playbook deploy-pr.yml -e pr_url=https://github.com/kserve/kserve/pull/1234
```

`PR_URL` can also be a GitLab merge request. The source is detected from the URL:

| URL | Source |
|-----|--------|
| `https://github.com/OWNER/REPO/pull/N` | GitHub pull request (needs the `gh` CLI) |
| `https://HOST/GROUP[/SUBGROUP...]/PROJECT/-/merge_requests/N` | GitLab merge request (any GitLab host) |

```bash
./pr-test.sh deploy https://gitlab.com/GROUP/PROJECT/-/merge_requests/42 --cluster minikube
```

GitLab access is anonymous by default. For private projects, export `GITLAB_TOKEN` (a personal or project access token with `read_api` and `read_repository`). The token is passed to `curl` and `git` without appearing in the process list, `.git/config` or the Ansible log. Both tools use the system trust store; if the GitLab CA is not in it, pass `-e gitlab_ca_path=/path/to/ca.pem`.

The GitLab path is read-only: it never comments on, approves or pushes to the MR. `--copilot` applies to GitHub only.

### Options

| Option | ansible-playbook flag | Default | Description |
|--------|----------------------|---------|-------------|
| `--cluster TYPE` | `cTYPE` | `kind` | Target cluster: `kind`, `minikube`, `crc`, `openshift` |
| `--engine ENGINE` | `-e engine=ENGINE` | `docker` | Container engine for image builds: `docker`, `podman` |
| `--mode MODE` | `-e deployment_mode=MODE` | `raw` | Deploy mode: `raw` (standard), `serverless` (Knative) |
| `--skip-scan` | `-e skip_security_scan=true` | `false` | Skip security scan of PR diff |
| `--copilot` | `-e enable_copilot_review=true` | `false` | Post a `@copilot` review request comment on the GitHub PR (requires Copilot code review enabled on the repo) |
| `--canary` | `-e deploy_canary_model=true` | `false` | Deploy the canary example InferenceService (sklearn with multiple canary revisions) |
| `--models LIST` | `-e '{"models_to_deploy": [...]}'` | `sklearn-iris` | Models to deploy; `--models none` deploys none |
| `--no-models` | `-e '{"models_to_deploy": []}'` | — | Deploy no model, e.g. when a smoke model does not fit the cluster; check suites still run |
| `--ssrf-tests` | `-e run_ssrf_tests=true` | `false` | Run the HTTP(S) storageUri SSRF checks (see [SSRF checks](#ssrf-checks)) |
| `--predictor-tests` (alias `--custom-predictor-tests`) | `-e run_predictor_tests=true` | `false` | Run every [predictor check](#predictor-checks), with evidence |
| `--model-cache-tests` (alias `--localmodel-node-gc-tests`) | `-e run_model_cache_tests=true` | `false` | Run every [model cache check](#model-cache-checks), with evidence |
| `--logger-tests` | `-e run_logger_tests=true` | `false` | Run every [logger check](#logger-checks), with evidence |
| `--agent-tests` | `-e run_agent_tests=true` | `false` | Run every [agent check](#agent-checks) (serverless mode), with evidence |
| `--runtime-tests` | `-e run_runtime_tests=true` | `false` | Run every [runtime check](#runtime-checks) inside the deployed InferenceServices, with evidence |
| `--llmisvc-tests` | `-e run_llmisvc_tests=true` | `false` (on for LLMISvc PRs) | Run every [LLMInferenceService check](#llminferenceservice-checks), with evidence |
| `--kueue-tests` | `-e run_kueue_tests=true` | `false` (on for PRs touching `kserve-kueue/`) | Run the [kserve-kueue manager checks](#kueue-checks), with evidence |
| — | `-e <suite>_checks_only=id1,id2` (`predictor`, `model_cache`, `logger`, `agent`, `runtime`, `llmisvc`, `kueue`) | all | Run a subset of a [check suite](#check-suites) |
| — | `-e mc_rwx_storage_class=NAME` | auto | StorageClass for the ReadWriteMany claims of the [shared-PVC cache checks](#shared-pvc-cache-checks). Auto-detection uses `nfs` when it exists (`./pr-test.sh setup-minikube --nfs` creates it), otherwise the minikube hostpath class. On other clusters, set it to an RWX-capable class (NFS, CephFS, ...), or those checks are reported as SKIP. |

### Examplessecu

```bash
# Deploy on minikube with podman
./pr-test.sh deploy https://github.com/kserve/kserve/pull/1234 --cluster minikube --engine podman

# Deploy with multiple models
./pr-test.sh deploy https://github.com/kserve/kserve/pull/1234 --models sklearn-iris,xgboost-iris

# Deploy no model, only run the check suites
./pr-test.sh deploy https://github.com/kserve/kserve/pull/6851 --cluster minikube --engine podman --no-models

# Deploy to existing OpenShift cluster
./pr-test.sh deploy https://github.com/kserve/kserve/pull/1234 --cluster openshift

# Deploy with canary InferenceService (multi-revision traffic split)
./pr-test.sh deploy https://github.com/kserve/kserve/pull/1234 --canary

# Skip security scan (for trusted PRs)
./pr-test.sh deploy https://github.com/kserve/kserve/pull/1234 --skip-scan

# Cleanup but keep the cluster
./pr-test.sh cleanup 1234 --keep-cluster
```

### Live output

Long-running steps stream their output to the terminal while they run, indented under the Ansible task, instead of staying silent until the task ends:

- image builds (the full log is also kept in `build-<image>.log`), image loads and pushes
- `minikube start` and addons, `kind create cluster`, `crc start`
- `hack/kserve-install.sh`, `make deploy-dev`, controller image patches and rollouts, uninstall
- **workload readiness** (`scripts/watch-workload.sh`): while an InferenceService or LLMInferenceService becomes Ready, it shows not-ready conditions, pod and container states (init containers included), new events, and live logs of every container (`storage-initializer`, `kserve-container`, `agent`, ...). On timeout it prints the conditions and a `kubectl describe` tail of each pod.

Ansible runs tasks detached from the terminal, so `scripts/live-run.sh` and `scripts/watch-workload.sh` write to the terminal of the `ansible-playbook` process (override with `PR_TESTER_TTY=/dev/ttysNNN`). Without a terminal (CI) they fall back to captured output. Turn it off with `--no-live` (`-e live_output=false`).

## Pipeline Flow

When you run `./pr-test.sh deploy <PR_URL>`, the automation executes 9 stages in sequence. Each stage is an Ansible role, and each one feeds facts/variables into the next.

```
PR URL
 -> pr_fetch       -> pr_analyze     -> security_scan (gate)
 -> image_build    -> cluster_prepare -> image_import
 -> kserve_deploy  -> models_deploy   -> validate
```

### 1. PR Fetch

Parses the PR URL, creates an isolated sandbox, and fetches only two commits: the current base branch and the PR head, each at depth 1 (no history). The changed files and the diff come from the GitHub/GitLab API and are saved as `changed-files.txt` and `change.diff` in the sandbox. `pr_fetch` detects the source from the URL and either runs its GitHub tasks or hands off to the `gitlab_mr_fetch` role.

**GitLab merge requests** (`gitlab_mr_fetch`):

- Reads the target branch, head SHA and state from the GitLab API
- Clones the target branch at depth 1 into `/tmp/kserve-pr-sandbox/mr-<NUMBER>-<TIMESTAMP>/` and checks out `refs/merge-requests/<NUMBER>/head` at depth 1, which also covers MRs from forks
- Gets the changed files and diff from the MR changes API
- Warns when the MR is not open or moved after the API call
- Tags images `mr-<NUMBER>`

**GitHub pull requests:**

- Validates the URL format (`https://github.com/OWNER/REPO/pull/NUMBER`)
- Verifies the `gh` CLI is installed and authenticated
- Resolves the base branch (e.g. `master` or `main`) and clones it at depth 1 into `/tmp/kserve-pr-sandbox/pr-<NUMBER>-<TIMESTAMP>/`
- Fetches `refs/pull/<NUMBER>/head` at depth 1 and checks it out (works for fork PRs too)
- Gets the changed files and diff with `gh pr diff`
- Optionally posts a `@copilot review this PR for security and correctness` comment on the GitHub PR via `gh pr review --comment` (if `--copilot` is passed). This triggers GitHub Copilot's asynchronous code review on the remote PR — it is **not** a local review. Requires the repository to have GitHub Copilot code review enabled.

**Produces:** `pr_source` (`github` or `gitlab`), `source_dir`, `pr_number`, `pr_base_branch`, `pr_image_tag`, `pr_head_sha`, `pr_changed_files`, `pr_diff_file`; GitLab also sets `pr_title`, `pr_web_url`

### 2. PR Analyze

Determines what to build, deploy, and test based on which files the PR changes.

- Uses the changed files from `pr_fetch` (GitHub/GitLab API)
- Matches each file path against component detection rules (regex patterns mapped to KServe subsystems)
- Sets the install types (e.g. `kserve`, `llmisvc`, `localmodel`), images to build, and test models
- Falls back to `kserve` if no specific component is detected
- Skipped entirely when `--no-auto-detect` is passed (uses manual config instead)

See [Auto-detection](#auto-detection) below for the full mapping table.

**Produces:** `kserve_install_types`, `images_to_build`, `models_to_deploy`

### 3. Security Scan

Static analysis gate that scans the PR diff for suspicious patterns before building anything.

- Runs `scripts/security-scan.sh` on the PR's diff from the GitHub/GitLab API (`change.diff`)
- Checks for: base64 blobs (with `+`/`/`/`=`), AWS credentials, hardcoded secrets/tokens, private keys, shell injection (`eval`, `curl|sh`), binary files, cryptocurrency addresses, and LLM prompt injection patterns
- **Fails the pipeline** if any findings are detected (review output and re-run with `--skip-scan` if benign)
- Skipped when `--skip-scan` is passed

### 4. Image Build

Builds container images from the PR source code using docker or podman.

- Auto-detects the container engine if set to `auto` (prefers docker, falls back to podman)
- Builds each image in `images_to_build` from its mapped Dockerfile and context directory
- Tags images with the PR-specific tag (e.g. `kserve-controller:pr-1234`)
- Timeout controlled by `image_build_timeout` (default: 30 minutes)

**Produces:** `built_images` (list of `image:tag` strings)

### 5. Cluster Prepare

Provisions or connects to the target Kubernetes cluster.

- **Kind** (default): creates a Kind cluster with a local Docker registry, configures containerd to mirror it
- **Minikube**: installs/upgrades minikube, starts the cluster with addons (dashboard, registry), optionally enables CSI hostpath driver and NFS provisioner
- **CRC**: starts CodeReady Containers, logs in, exposes the internal registry
- **OpenShift**: verifies `oc` connectivity, resolves the registry host
- Verifies cluster connectivity with `kubectl get nodes`

**Produces:** `ko_docker_repo` (registry URL for image deployment), `cluster_ready`

### 6. Image Import

Loads the built images into the cluster's registry so deployments can pull them.

- **Kind**: `docker tag` + `docker push` to `localhost:<registry_port>`
- **Minikube**: `minikube image load`
- **CRC / OpenShift**: `docker login` to internal registry, tag, and push

**Produces:** `imported_images` (cluster-registry-qualified references)

### 7. KServe Deploy

Installs KServe controllers and dependencies into the cluster.

- For Kind with all components: uses `make deploy-dev` for a full development deployment
- Otherwise: uses `hack/kserve-install.sh --type <types>` to install only the needed controllers. It runs with `FORCE_UPGRADE=true`: on a cluster that already has KServe (a reused minikube), the install scripts would otherwise log "already installed" and apply nothing, leaving the previous tree's CRDs, configs and LLMInferenceServiceConfig presets, and no controller for a newly requested type. The upgrade re-applies the tree's manifests without uninstalling. `-e kserve_install_force_upgrade=false` restores the skip.
- Installs infrastructure dependencies based on detected components (cert-manager for core, Gateway API + LWS + Envoy Gateway for LLMISvc)
- Patches controller deployments to use the PR-built images
- Points the agent, router and storage-initializer entries in `inferenceservice-config`, and the `default` ClusterStorageContainer, at the PR-built images. The controller reads these images from there, not from environment variables. The ClusterStorageContainer decides the storage-initializer image for `gs://`, `s3://`, `hf://` and `http(s)://` URIs.
- Points the `kserve-sklearnserver`, `kserve-xgbserver` and `kserve-huggingfaceserver` ClusterServingRuntimes at the runtime image built in the run (`sklearn`, `xgboost`, `huggingface-cpu`; map in `kserve_runtime_images`). Runtimes whose image was not built keep the upstream image from `config/runtimes`. In serverless mode on kind or minikube, it also adds the local registry to Knative's `registries-skipping-tag-resolving`, because images loaded into the node can't be resolved to a digest.
- Prints the effective sidecar and storage-initializer images
- Waits for each controller pod to reach Ready state

### 8. Models Deploy

Creates test workloads to verify the deployed KServe controllers are functioning.

- Creates the test namespace (`kserve-pr-test`)
- Deploys each model in `models_to_deploy` using Jinja2-rendered YAML templates
- Uses `InferenceService` for core KServe models (sklearn, xgboost, lightgbm)
- Uses `LLMInferenceService` for LLM models (opt-125m)
- Waits for each resource to reach `Ready` condition (timeout: `isvc_ready_timeout`, default 5 minutes)
- For multi-model InferenceServices (`sklearn-mms`), then deploys their `TrainedModel`s and waits until the predictor reports each one ready

#### Reusable TrainedModel task

`roles/models_deploy/tasks/deploy_trained_model.yml` deploys one TrainedModel and can be called from any role or play:

```yaml
- ansible.builtin.include_role:
    name: models_deploy
    tasks_from: deploy_trained_model.yml
  vars:
    trained_model:
      name: my-model            # required
      isvc: sklearn-mms         # required, a multi-model InferenceService
      storage_uri: gs://...     # required
      framework: sklearn        # default sklearn
      memory: 128Mi             # default 128Mi
      labels: {team: x}         # extra labels
      wait: true                # wait until the predictor reports it ready
      dry_run: false            # server-side dry run (admission only)
      allow_failure: false      # record the outcome instead of failing
```

It sets `trained_model_result` (`applied`, `ready`, `rc`, `stderr`, `status`). Readiness is read from the predictor's `/v1/models/<name>` endpoint through the API server's service proxy, so no port-forward is needed (raw deployment mode).

### 9. Validate

Post-deployment verification and summary.

- Checks controller pod health for each installed component
- Lists InferenceService and/or LLMInferenceService resources and their status
- Optionally runs inference smoke tests (port-forward + HTTP POST to prediction endpoint)
- Optionally runs the [SSRF checks](#ssrf-checks) (`--ssrf-tests`)
- Optionally runs the [check suites](#check-suites): predictor (`--predictor-tests`) and model cache (`--model-cache-tests`)
- Prints a summary with resource status and cleanup instructions

## Auto-detection

When `auto_detect_components` is `true` (the default), the `pr_analyze` role scans the PR diff to determine which KServe subsystems are affected and automatically configures:

- **`kserve_install_types`** - which controller types to install (`kserve`, `llmisvc`, `localmodel`)
- **`images_to_build`** - which container images to build
- **`models_to_deploy`** - which test models/workloads to apply

| PR changes files in... | Detected component | Installs | Builds | Deploys |
|-------------------------|-------------------|----------|--------|---------|
| `cmd/manager`, `pkg/controller/v1beta1`, core config | kserve | KServe controller + deps | controller, agent, router, storage-init | sklearn-iris ISVC |
| `cmd/llmisvc`, `pkg/controller/v1alpha2/llmisvc`, llmisvc config, the v1alpha1 LLMInferenceService API and CRD (`pkg/apis/serving/v1alpha1/llm_inference_service*`, `config/crd/full/llmisvc`: the llmisvc controller serves their conversion) | llmisvc | LLMISvc controller + Gateway API + LWS + Envoy Gateway | llmisvc-controller, storage-init | opt-125m LLMInferenceService; turns on the [LLMISVC checks](#llmisvc-checks) |
| `cmd/localmodel*`, `pkg/controller/v1alpha1/localmodel*` | localmodel | KServe + LocalModel controllers | controller, localmodel-controller, localmodel-agent, storage-init | sklearn-iris ISVC |
| `python/sklearnserver` | runtime_sklearn | KServe controller | controller, sklearn, storage-init | sklearn-iris ISVC |
| `python/xgbserver` | runtime_xgboost | KServe controller | controller, xgboost, storage-init | xgboost-iris ISVC |
| `python/huggingfaceserver` | runtime_huggingface | KServe controller | controller, huggingface-cpu, storage-init | sklearn-iris ISVC |
| `cmd/agent`, `pkg/agent` | agent | KServe controller | controller, agent, storage-init | sklearn-iris ISVC, sklearn-mms ISVC + TrainedModels |
| `python/kserve/` (SDK) | python_sdk | KServe controller | controller, sklearn, storage-init | sklearn-iris ISVC on the sklearn image built from the tree; turns on the [runtime checks](#runtime-checks) |
| `kserve-kueue/`, `kserve-kueue-controller.Dockerfile` | kueue | KServe controller | controller, kserve-kueue-controller | none (the [kueue checks](#kueue-checks) deploy the manager) |

PRs touching multiple components (e.g. both core ISVC and LLMISvc code) will install the union of all required infrastructure.

To disable auto-detection and use manual configuration:

```bash
./pr-test.sh deploy https://github.com/kserve/kserve/pull/1234 --no-auto-detect
# or
ansible-playbook deploy-pr.yml -e pr_url=... -e auto_detect_components=false
```

## Test Models

Predefined models that the playbook deploys to validate that KServe is working after the PR is applied. Auto-detection picks the right ones based on the PR diff, or you can choose manually with `--models`.

| Model key | Kind | Runtime | Model source | Protocol |
|-----------|------|---------|--------------|----------|
| `sklearn-iris` | InferenceService | scikit-learn | `gs://kfserving-examples/models/sklearn/1.0/model` | v1 |
| `xgboost-iris` | InferenceService | XGBoost | `gs://kfserving-examples/models/xgboost/iris` | v1 |
| `lightgbm-iris` | InferenceService | LightGBM | `gs://kfserving-examples/models/lgb/iris` | v1 |
| `llmisvc-opt-125m` | LLMInferenceService | vLLM (CPU) | `hf://facebook/opt-125m` | OpenAI-compatible |
| `sklearn-mms` | InferenceService + TrainedModels | scikit-learn, agent model puller | `mms_trained_models` (default one TrainedModel from `gs://kfserving-examples/models/sklearn/1.0/model`) | v1 |

`sklearn-mms` has no `storageUri`, so KServe treats it as a multi-model predictor and injects the agent sidecar with its model puller. Override its TrainedModels with JSON extra vars:

```bash
ansible-playbook deploy-pr.yml -e pr_url=... -e '{"models_to_deploy": ["sklearn-mms"]}' \
  -e '{"mms_trained_models": [{"name": "m1", "storage_uri": "gs://..."}, {"name": "m2", "storage_uri": "https://..."}]}'
```

## SSRF checks

`--ssrf-tests` (`-e run_ssrf_tests=true`) checks the HTTP(S) `storageUri` SSRF protections in the admission webhook, the Python storage-initializer and the Go agent puller. Every check runs; the summary lists PASS / FAIL / INFO and the play fails if any check failed.

| # | Check | Expected |
|---|-------|----------|
| – | storage-initializer and agent images in use are the PR build | precheck |
| 1–2 | Dry-run create with blocked hosts/IPs in `storageUri` and `storageUris` (loopback, metadata, private, `.svc`, dword/octal, IPv6) | rejected |
| 3 | Dry-run create with public HTTPS, Azure Blob and `gs://` | admitted |
| 4 | Dry-run update of an existing ISVC to a blocked URI | rejected |
| 5 | `<ClusterIP>.nip.io` (passes admission, which does not resolve DNS) pointing at an in-cluster listener | storage-initializer refuses; the listener receives nothing |
| 6 | Public URL redirecting to `169.254.169.254` | storage-initializer refuses |
| 7 | Public HTTPS model | downloads and becomes Ready (regression check for the pinned-IP TLS path) |
| 8 | TrainedModel dry-run with a blocked URI | INFO: upstream has no TrainedModel HTTP check, so the agent is the only guard |
| 9–11 | TrainedModels with a literal ClusterIP, `<ClusterIP>.nip.io` and the metadata redirect | agent refuses |
| 12 | TrainedModel with a public HTTPS model | agent downloads it and the predictor serves it |

Checks 8–12 reuse `sklearn-mms` (deployed if the run did not already include it) and the shared TrainedModel task. Tunables live in `roles/validate/defaults/main.yml` (`ssrf_blocked_uris`, `ssrf_allowed_uris`, `ssrf_redirect_uri`, `ssrf_public_https_model_uri`, `ssrf_test_storage_uris`, `ssrf_test_agent`, `ssrf_cleanup`, ...).

Checks 5, 6 and 9–11 need public DNS (`nip.io`) and egress from the cluster; check 6 and 11 call `httpbin.org` (set `-e ssrf_redirect_uri=""` to skip). If DNS fails inside the pod, check 5 reports INCONCLUSIVE instead of passing.

## Check suites

Checks are grouped into suites, and **one flag runs every check of a suite**. A check describes how KServe must behave, not a PR. Any correct outcome passes, and nothing inspects the source code. A check written from one PR review therefore keeps passing on every later tree once the fix is merged. On a tree that still has the bug, it fails.

| Suite | Flag (alias) | Variable | Evidence and report |
|-------|--------------|----------|---------------------|
| predictor | `--predictor-tests` (`--custom-predictor-tests`) | `run_predictor_tests` | `<sandbox>/evidence/predictor/summary.md` |
| model cache | `--model-cache-tests` (`--localmodel-node-gc-tests`) | `run_model_cache_tests` | `<sandbox>/evidence/model_cache/summary.md` |
| logger | `--logger-tests` | `run_logger_tests` | `<sandbox>/evidence/logger/summary.md` |
| agent | `--agent-tests` | `run_agent_tests` | `<sandbox>/evidence/agent/summary.md` |
| runtime | `--runtime-tests` | `run_runtime_tests` | `<sandbox>/evidence/runtime/summary.md` |
| llmisvc | `--llmisvc-tests` (on automatically for LLMISvc PRs) | `run_llmisvc_tests` | `<sandbox>/evidence/llmisvc/summary.md` |
| kueue | `--kueue-tests` (on automatically for PRs touching `kserve-kueue/`) | `run_kueue_tests` | `<sandbox>/evidence/kueue/summary.md` |

```bash
./pr-test.sh deploy https://github.com/kserve/kserve/pull/1234 --cluster minikube --predictor-tests
./pr-test.sh deploy https://github.com/kserve/kserve/pull/1234 --cluster minikube --predictor-tests --model-cache-tests

# Only the checks for the behaviors a PR touches
ansible-playbook deploy-pr.yml -e pr_url=... -e run_predictor_tests=true \
  -e predictor_checks_only=missing-kserve-container,unnamed-first-predictor
```

How a suite runs (`roles/validate/tasks/run_suite.yml`):

- Every enabled check runs, even after another one failed. When all suites are done, the play fails if any check failed.
- A check that cannot run here is reported as **SKIP** with the reason: disabled, not selected by `<suite>_checks_only`, needs raw (or serverless) mode, needs a ReadWriteMany storage class, or needs an install type this run does not have.
- Each check writes its evidence to `<sandbox>/evidence/<suite>/<check-id>/` along with its own `summary.md`. That report has a results table and a **What happened** section that shows the key evidence of each scenario inline: admission message, InferenceService status, Deployment containers, controller panics. The suite's `summary.md` is the index: every result, grouped by check, linked to its evidence and to the check's report.
- The console shows the same PASS / FAIL / SKIP list, with the evidence path for each result.
- Evidence stays after cleanup.

The registries (`predictor_checks`, `model_cache_checks`, `logger_checks`, `agent_checks`, `runtime_checks`, `llmisvc_checks`, `kueue_checks`) are in `roles/validate/defaults/main.yml`.

A suite can also be turned on by auto-detection: a component in `roles/pr_analyze/defaults/main.yml` lists it under `suites`, and a PR touching that component runs it. `-e run_<suite>_tests=false` still turns it off.

### Adding a check

1. Name it after the behavior, not the PR, and write the expectation so that every correct implementation passes.
2. Write the task file under `roles/validate/tasks/<suite>/`. It receives `suite_check` (its registry entry) and `suite_check_dir` (its evidence directory, already created). Predictor checks start with `predictor/frame_begin.yml` and end with `predictor/frame_end.yml`, which handle the precheck, the run-wide controller results, cleanup, `summary.md` and the hand-off. Pass `chk_controller: llmisvc-controller-manager` (or another control-plane label value) to `frame_begin.yml` when the check is about another controller; the llmisvc checks do. For each InferenceService they call `predictor/isvc_scenario.yml`, which sets `_sc` (outcome, containers, target port, readiness, InferenceService status, panics). See `missing_kserve_container.yml` for the smallest example.
3. Results are `{check, result: PASS|FAIL, detail, evidence}` with `evidence` relative to the check directory. Put the observed fact in `detail` (the status message, the container list, the panic line), not the step the check was on. Never call `fail` from a check.
4. Outside the predictor frame, use the evidence kit directly. Set the `ev_controller_ns`, `ev_controller_selector` and `ev_controller_container` facts, call `tasks/evidence/begin.yml` before each scenario and `tasks/evidence/collect.yml` in its `always:`. `collect.yml` saves the controller log since the scenario started, restart counts, panic lines with a readable summary (`files/panic_summary.py`, registered as `_ev.stdout`), `isvc-status.txt` (`files/isvc_status.py`), object YAML, pods and events.
5. Add the entry to the suite registry: `id`, `title`, `tasks`, and optionally `raw_only`, `serverless_only`, `needs_rwx`, `needs_install`, `enabled`.

## Predictor checks

CustomPredictor container handling. All of them run in raw mode only and need the kserve install. controller-runtime recovers reconcile panics, so the controller pod usually keeps running: panics are found in the controller log, summarized as `Kind ns/name: panic: ... at func (file.go:line)`, and attributed to a scenario by the object name.

| Check id | `spec.predictor.containers` | Passes when |
|----------|-----------------------------|-------------|
| `missing-kserve-container` | `[transformer-container, my-predictor]` | no panic, and either a Deployment with the containers unchanged or InvalidSpec reported on the InferenceService |
| `unnamed-first-predictor` | `[my-predictor, sidecar]` | no panic, and a Deployment `my-predictor sidecar` or `kserve-container sidecar` (the defaulter may rename the first container) |
| `sidecar-before-kserve-container` | `[sidecar (port 9000), kserve-container (port 8080)]` | no panic; Deployment containers `sidecar kserve-container`; Service `targetPort` 8080; Ready and HTTP 200 through the Service |
| `sidecar-before-kserve-container-agent` | `[sidecar (no probe, allowPrivilegeEscalation true), kserve-container (httpGet :8080/, no privilege escalation, drop ALL, RuntimeDefault seccomp)]` + logger, so the agent is injected | no panic; the agent's `SERVING_READINESS_PROBE` is kserve-container's probe, not taken from the first container; the agent's `securityContext` equals kserve-container's, not the sidecar's; Ready (without the probe the agent exits). Judged on the pod (`agent.txt`, `pod.json`) |
| `trainedmodel-without-kserve-container` | TrainedModel on an ISVC `[transformer-container, my-predictor]` | no panic for either object; `MemoryResourceAvailable=False` |
| `defaulter-no-duplicate-names` | `[<unnamed>, kserve-container]`, server-side dry-run | never admitted with two `kserve-container`s; a rejection at admission passes (the message is recorded) |
| `transformer-storage-uri-rejected` | `[transformer-container (STORAGE_URI), my-predictor]` | rejected at admission with `storage uri should not be specified in transformer container` |
| `collocated-transformer` | `[kserve-container, transformer-container]` | no panic; Deployment containers `kserve-container transformer-container` |
| `blocked-pod-reason` | `kserve-container` that cannot run: unresolvable image registry, impossible CPU request, `exit 1`, image name `bad%image`; then the first one fixed | PredictorReady and Ready False with the pod's reason (`ErrImagePull`/`ImagePullBackOff`, `Unschedulable`, `CrashLoopBackOff`, `InvalidImageName`) and its message, `%` unchanged; Ready True once the image is fixed. Waits `cp_pod_reason_timeout` (120s) per scenario; `conditions.txt` has the conditions and each pod's failure after the wait |
| `hpa-unchanged` | one InferenceService with `autoscalerClass: hpa`, min 1 / max 3; an annotation and a label added to its HPA by another client, then a reconcile; a label added to the InferenceService; HPA `maxReplicas` set to 7, then a reconcile; `serving.kserve.io/stop=true` | the other client's annotation and label survive the reconcile (the controller must not replace an HPA that differs only by the API server's `spec.behavior` defaults); the InferenceService label reaches the HPA; `maxReplicas` is set back to 3; the HPA is deleted. The controller does not watch HPAs, so each reconcile is started by annotating the InferenceService and proven by its `Reconciling inference service` log line (`nudge.txt`, with the HPA reconciler's `checkResult` lines). Tunables: `cp_hpa_reconcile_wait`, `cp_hpa_settle` |

Every predictor check also records the precheck that the controller image is the PR build, plus two run-wide results: no panic naming anything other than the check's own objects, and no controller restart.

Each scenario directory holds the manifest applied (`input-isvc.yaml`), the objects read back, `isvc-status.txt`, `deployment-containers.txt`, `pods*.txt`, `events.txt`, `request-through-service.txt` where a request is sent, `admitted-isvc.json` / `admission-stderr.txt` / `containers-after-defaulting.txt` for admission, and the controller evidence (`controller.log` since the scenario started, `controller-panics*.txt` with their `-summary.txt`, restart counts). The check directory adds `controller-image.txt`, `controller-full.log`, `controller-panics-summary.txt`, `controller-panics-unattributed-summary.txt` and the restart counts for the whole check. The cluster objects are deleted unless `-e cp_cleanup=false`.

Tunables: `cp_timeout`, `cp_cleanup`, `cp_image`, `cp_container_resources`, `cp_tm_storage_uri`.

## Logger checks

Inference logger behavior, raw mode only, kserve install. Each check deploys an event sink (a pod that prints every CloudEvent it receives) and an InferenceService whose test predictor answers `POST /ok` with 200 and `POST /reject` with 422; its logger (`mode: all`) points at the sink. Requests are sent from the sink pod through the predictor Service, so they pass through the logger sidecar (the `agent` container the pod webhook injects). Each request carries a unique marker, and the events carrying it are read from the sink log. The logger runs in the agent image: PRs that touch `pkg/logger` or `cmd/agent` get it built and deployed automatically.

| Check id | Logger spec | Passes when |
|----------|-------------|-------------|
| `logger-default-responses` | `mode: all` | agent injected; 200 → request and response events, no `statuscode` attribute; 422 reaches the client, request event only |
| `logger-log-all-responses` | `mode: all`, `logAllResponses: true` | field stored on the InferenceService; agent started with `--log-all-responses=true`; 200 → response event with `ce-statuscode: 200`; 422 reaches the client and its response event has `ce-statuscode: 422` and the 422 body |

The predictor frame adds the controller precheck and the run-wide controller results. Each scenario directory holds the predictor scenario files plus `input-sink.yaml`, `sink-rollout.txt`, `pod-agent.txt` (pod containers, agent image and args), `stored-logger.txt`, `<request>-client.txt` (status and body the client got), `<request>-events.txt` (the events carrying the request's marker, with their `ce-type`, `ce-id`, `ce-statuscode` and body) and `sink.log`.

Tunables: `lg_event_timeout`, `lg_response_wait`, `lg_reject_message`, `lg_predictor_script`, `lg_sink_script`, plus the `cp_*` ones.

## Agent checks

Agent sidecar behavior. Serverless mode only (`--mode serverless`): queue-proxy exists only there.

| Check id | Passes when |
|----------|-------------|
| `queue-proxy-readiness-targets-agent` | With the agent injected (logger on), queue-proxy's `USER_PORT` is 9081 and its readiness probe targets the agent port (9081) as an HTTP GET with `K-Network-Probe: queue`, not the user container's port; the InferenceService still becomes Ready. Also judges pods already deployed with agent + queue-proxy (any runtime) created after the current webhook started. |
| `queue-proxy-readiness-follows-user-probe` | For three user probes (none, so Knative's default tcpSocket; httpGet `/ready` with no port; httpGet HTTPS `/healthz`), queue-proxy's probe is an HTTP GET (never HTTPS, never TCP) on 9081 with `K-Network-Probe: queue` and the user's path, nothing is left on the user port, and the agent keeps the original probe on the user port (tcpSocket, or httpGet with the original scheme and path). In the two gated scenarios the user container stays unready for `aq_gate_seconds` (30s; port closed, or `/ready` answering 404) and the pod must stay not Ready, then become Ready once it is ready (`gate.txt`). The HTTPS scenario judges only the probes: Knative's prober verifies certificates, so a self-signed user container never becomes Ready. |

Tunables: `aq_logger_url`, `aq_scan_existing`.

## Runtime checks

KServe Python SDK behavior inside already deployed InferenceServices, any Python runtime. Nothing is created in the cluster: the check picks one Running predictor pod per `kserve-container` image among the Ready InferenceServices in the test namespace (`targets.txt` lists the others and why), and runs a probe in a separate Python process inside that container. The running server is not touched. By default (`rt_sdk_source: auto`) the probe uses the SDK installed in runtime images built from the tree (SDK PRs build the sklearn image), and in other runtimes `python/kserve/kserve` from the tree, copied into the pod's `/tmp`. `tree` always copies, `image` always uses the SDK in the image. A copied SDK fails to import when the image lacks a dependency the tree needs. The row then names the missing module and says the tree and the image need different dependencies. Containers without Python are SKIP.

| Check id | Passes when |
|----------|-------------|
| `sync-predict-slow-warning` | An inline sync predict over the threshold logs one warning (model, handler, elapsed, threshold) per interval; fast, async and offloaded (`offload_sync_predict`) calls do not; the warning omits exception text and request data; threshold 0 disables it, interval 0 warns every time; invalid settings raise `ValueError`; results and exceptions are unchanged. |
| `repository-load-missing-model-not-ready` | `str()` of a `ModelMissingError` is its path, for a `str` and for a path-like object; `POST /v2/repository/models/<name>/load` for a model whose files are missing answers 503 `ModelNotReady` naming `ModelMissingError` and the path (not a 500), with the path given as `str` and as `pathlib.Path`, and through the sklearn runtime's own repository on an empty model directory (only where `sklearnserver` is installed, SKIP elsewhere). The probe builds the SDK's v2 endpoints and the model server's exception handlers in-process; the path-like load results are blocked by the `str()` one when it fails. |

Python SDK PRs (`python/kserve/`) turn this suite on automatically.

Needs `tar` where Ansible runs and a writable `/tmp` in the runtime container. Tunables: `rt_isvcs`, `rt_max_isvcs`, `rt_sdk_source`, `rt_probe_delay_s`, `rt_exec_timeout`.

## LLMInferenceService checks

What the built-in LLMInferenceServiceConfig presets and the llmisvc controller hand to vLLM, how the controller renders the router scheduler, and whether its status survives the `v1alpha1` API version. Needs the llmisvc install; PRs that touch the llmisvc controller, API (`v1alpha2`, and the `v1alpha1` LLMInferenceService types and conversion), CRDs or presets get the suite automatically. Each scenario creates a small LLMInferenceService whose `main` container runs the **installed preset's real launch script** in a UBI Python image, with a stub `vllm` mounted first on `PATH`. The stub answers the script's version probe, then prints the arguments `vllm serve` receives and stays up. `storageInitializer` is disabled, so nothing is downloaded and no GPU or vLLM image is needed (about 64Mi per pod).

| Check id | Service | Passes when |
|----------|---------|-------------|
| `rust-frontend-launch-args` | `VLLM_USE_RUST_FRONTEND=1`, TLS on | `vllm serve` gets neither `--root-path` nor `--enable-ssl-refresh` (the Rust frontend exits on both), and still gets `--ssl-certfile` |
| `python-frontend-launch-args` | variable unset, and `VLLM_USE_RUST_FRONTEND=0`; TLS on | `vllm serve` gets `--root-path /<namespace>/<name>`, `--enable-ssl-refresh` and `--ssl-certfile` |
| `rust-frontend-tracing-args` | `spec.tracing: {}`, Rust frontend and Python frontend | both main containers get the `OTEL_*` env vars; the Rust one has no `--otlp-traces-endpoint` or `--collect-detailed-traces` in its args, the Python one has both |
| `scheduler-config-file-tls` | managed scheduler, TLS on: `--config-file <path>`, `--config-file=<path>`; the same plus a user-set `--model-server-metrics-scheme=http`, `-path` or `-https-insecure-skip-verify`; then an env change, then the args removed | the `--config-file` ones reconcile with their args unchanged (no `--config-text` added), `--secure-serving=true` kept, no `--model-server-metrics-scheme` left, one `MetricsSchemeNotApplied` warning that an env-only change does not repeat; the user-set flags fail with `SchedulerReconcileError` naming the flag and no Deployment; with the args removed the default `--config-text` comes back with `scheme: https` on `metrics-data-source` |
| `v1alpha1-preserves-status` | an LLMInferenceServiceConfig with an empty spec, and a service with a managed scheduler whose `baseRefs` names it; then a label edit and a status write on the service, and a label edit on the config, each through `v1alpha1` | a `v1alpha1` read shows the same `status.workloads`, `status.appliedConfigs`, `status.router.scheduler.features` (SKIP when the controller sets none) and config `status.referencedBy` as `v1alpha2`; during each `v1alpha1` write, a watch on `v1alpha2` sees no stored version without `status.workloads.primary` (service) or `status.referencedBy` (config), and the write lands |

`v1alpha1-preserves-status` catches a lossy conversion on writes: the API server applies an update to the object converted to the request's version, so a field `v1alpha1` cannot hold is dropped from storage until the controller writes it back. The watch (`watch.txt` per write) records every stored version, so even a short gap shows. Its precheck compares the installed CRDs' `v1alpha1` status schema with the tree's (`crd-compare.txt`), because that schema decides which fields `v1alpha1` keeps. Not covered: routing-group status and the peer HTTPRoute (needs route groups and a gateway), and conversions cached before an upgrade. Tunables: `ls_conversion_timeout`, `ls_conversion_watch_settle`, `ls_conversion_scheduler`.

`scheduler-config-file-tls` judges only the rendered scheduler Deployment, the status and the events (`scheduler.txt` per scenario): the scheduler runs `ls_image` instead of the endpoint picker. Its prechecks are the controller build and the installed `kserve-config-llm-scheduler` adding `--model-server-metrics-scheme=https` with TLS on (`scheduler-preset-check.txt`). Tunables: `ls_scheduler_timeout`, `ls_scheduler_event_wait`, `ls_scheduler_config_path`.

Every other check also records two prechecks: the llmisvc controller runs the PR build, and the installed `kserve-config-llm-template` has the launch script of the tree under test (`preset-compare.txt`, with a diff when it does not). The second one catches a cluster where the install left older presets in place: the other results would then describe those.

The launch-args checks need LLMInferenceService TLS on, because `--enable-ssl-refresh` is only rendered with it. Upstream installs leave it off, so the check sets `enableLLMInferenceServiceTLS: true` in the `ingress` settings of `inferenceservice-config` and restores the saved settings byte for byte afterwards (`tls-setting.txt`, `ingress-before.json`). The setting is global: every LLMInferenceService in the cluster is re-rendered when it changes and again when it is restored. `-e ls_enable_tls=false` leaves it alone; the TLS results then FAIL as blocked. The tokenizer Deployment is not covered: it only exists with a router scheduler that runs one.

Each scenario directory holds `input-llmisvc.yaml`, `deployment.json` (the rendered workload), `main.log` (`main-previous.log` after a restart), `launch.txt` (what `vllm serve` received, the main container's args and `OTEL_*` env, the launch script's `[rust-frontend]` messages), `llmisvc-status.txt`, `pod-state.txt`, and the controller evidence of the other suites.

Tunables: `ls_timeout`, `ls_cleanup`, `ls_enable_tls`, `ls_image`, `ls_resources`, `ls_stub_vllm_version`, `ls_stub_script`, `ls_model_uri`, `ls_model_name`.

## Kueue checks

The kserve-kueue manager: a separate Go module (`kserve-kueue/`) with its own image, built from `kserve-kueue-controller.Dockerfile` (`images_to_build` entry `kserve-kueue-controller`). PRs touching either get the image and the suite automatically. There are no manifests for it yet, so the check deploys the PR-built image itself in the test namespace, one Deployment per scenario, with only the RBAC each option needs (`input-setup.yaml`).

| Check id | Scenarios | Passes when |
|----------|-----------|-------------|
| `kueue-manager` | no arguments; `--leader-elect`; `--metrics-secure=false --metrics-addr=:8080`; `--log-format=otel-json`; `--tls-min-version=VersionTLS99` | the defaults become Ready and stay up, answer `/readyz` and `/healthz` on 8081, serve `/metrics` over HTTPS on 8443 only (401 without a token, 403 to the namespace's default ServiceAccount, 200 with Prometheus metrics to one allowed to GET `/metrics`; nothing on plain-HTTP 8080) and take no Lease; `--leader-elect` holds the Lease `kserve-kueue-manager-leader-lock`; the opt-out serves Prometheus `/metrics` over plain HTTP on 8080; the OTel startup line is JSON with `body`, `severity_text` `INFO` and `service.name` `kserve-kueue`; the invalid TLS version stops the manager with `unable to resolve TLS configuration` |

Its precheck is that the image was built in this run (`image-precheck.txt`); without it every other result is blocked. Probes go through the API server service proxy; the HTTPS requests come from a client pod (`kq-client`, running as `kq-metrics-reader`). Each scenario directory holds `input-manager.yaml`, `pod-state.txt`, `manager.log`, `manager-previous.log` (empty unless it restarted), `describe.txt`, `events.txt` and the probe answers. The cluster-scoped RBAC is named `<kq_cluster_prefix>-metrics-{auth,reader}`; everything is deleted unless `-e kq_cleanup=false`.

Tunables: `kq_timeout`, `kq_stable_seconds`, `kq_cleanup`, `kq_client_image`, `kq_resources`, `kq_cluster_prefix`.

## Model cache checks

### localmodel-node-gc

Checks that deleting a Kubernetes node removes its `LocalModelNode` and the download Jobs it owns, and leaves other nodes' `LocalModelNode`s alone ([kserve#6159](https://github.com/kserve/kserve/issues/6159)). It needs the localmodel controller, which `pr_analyze` installs for PRs that touch LocalModel code; without it the check is reported as SKIP.

The checks create **fake Node objects** (no kubelet), so they run on any cluster, including single-node minikube and shared OpenShift, without removing real nodes; the controller reacts to the Node object being deleted. The fake nodes are cordoned and tainted so real workloads never land on them. Each scenario uses two of them: `gone`, which is deleted, and `keep`, the negative control.

| Scenario | Setup |
|----------|-------|
| a | `LocalModelCache`, one node group selecting both nodes |
| b | `LocalModelCache` with two node groups; only the second selects the deleted node |
| c | `LocalModelNamespaceCache`, one node group selecting both nodes |

For each scenario, after the `gone` node's `LocalModelNode` appears, a Job controller-owned by it and bound to that node is created (its pod stays Pending, as in the issue). Then the node is deleted and the checks assert:

1. the deleted node's `LocalModelNode` is removed;
2. its Job is removed (Kubernetes garbage collection through the owner reference, the same reference real download Jobs carry);
3. the `keep` node's `LocalModelNode` is still there.

The fake nodes have no localmodel agent, so the agent never creates real download Jobs for them; the owned Job stands in for one. On a build without the fix, checks 1 and 2 fail in every scenario. Scenario b can pass on such a build only if some unrelated reconcile of that cache happens to run the cleanup.

Each scenario also asserts that the localmodel controller logged no panic naming the scenario's objects.

Evidence goes to `<sandbox>/evidence/model_cache/localmodel-node-gc/`: `controller-image.txt`, `summary.md`, and one `scenario-<id>/` directory per scenario with:

- the manifests applied (`input-node-*.yaml`, `input-nodegroup-*.yaml`, `input-cache.yaml`, `input-job.yaml`)
- the state right before the node is deleted (`before-nodes.txt`, `before-localmodelnodes.yaml`, `before-job.yaml`, `before-job-pod.txt`) and after (`after-localmodelnode-gone.txt` and `after-job.txt`, which should show `NotFound`; `after-localmodelnode-keep.yaml`, which should show the object), with timestamps in `node-deleted-at.txt` and `after-taken-at.txt`
- the cache and node group YAML, `events.txt`, and the localmodel controller log, restarts and panic lines

Tunables: `lmn_gc_timeout`, `lmn_gc_cleanup`, `lmn_gc_storage_class`, `lmn_gc_scenarios` (set `enabled: false` on one to skip it). Creating Node objects needs cluster-admin.

### Shared-PVC cache checks

Behavior of a `LocalModelNamespaceCache` with `spec.pvcRef` (one import onto a ReadWriteMany claim that every replica mounts) and of the per-workload `serving.kserve.io/local-model-cache-policy` annotation. They use the sklearn iris model (`spvc_model_uri`) and the sklearn runtime, need the kserve and localmodel installs and raw mode, and the ones that create a claim need a storage class that accepts ReadWriteMany claims:

- `-e mc_rwx_storage_class=<name>` when set;
- otherwise `nfs` when it exists (`-e enable_nfs_provisioner=true` creates it on minikube);
- otherwise, on minikube, the default hostpath class: it binds ReadWriteMany claims and, on one node, every pod sees the same directory.

Without one, those checks are reported as SKIP with the reason.

| Check id | Passes when |
|----------|-------------|
| `shared-pvc-import-and-serve` | the cache reaches `Ready` (`ImportSucceeded`) with an import record; an InferenceService created afterwards is bound to it (`internal.serving.kserve.io/localmodel`), its pod mounts the claim with no `storage-initializer`, and it predicts |
| `shared-pvc-selection-oldest-wins` | with two Ready caches for one source on two claims, the InferenceService is bound to the oldest (`spvc-sel-zz-older`, which sorts last by name) and stays bound across `spvc_reselect_rounds` updates. Selection that follows list order can pass this by chance. |
| `cache-required-waits-for-import` | a `CacheRequired` InferenceService created before any cache has its pods rejected by the pod webhook (`FailedCreate` events) and nothing downloads from the source; after a cache is created and imported, it is bound without an edit, mounts the claim with no `storage-initializer`, and predicts |
| `fallback-to-source-default` | with no annotation, a cache that cannot become Ready (claim smaller than `modelSize`, `InsufficientCapacity`) is not bound, and the InferenceService downloads from the source and predicts |
| `cache-policy-annotation-validated` | `local-model-cache-policy: Sometimes` is rejected at admission and `cacherequired` is admitted (server-side dry-run, no storage needed) |

Each scenario directory holds the manifests applied, `admission-stderr.txt`, and either `cache-status.txt` (Ready condition and import record), `cache.yaml`, `pvc.yaml`, `import-job.txt` (Job, describe and import pod log) and `localmodel-controller.log`, or `binding.txt` (binding labels and annotations, pods with their init containers and mounted claims, and the pod creations the cache gate rejected), `request.txt` and the kserve controller evidence. The predictor frame adds the controller precheck and the run-wide controller results, and deletes the objects unless `-e cp_cleanup=false`.

Tunables: `mc_rwx_storage_class`, `spvc_model_uri`, `spvc_model_size`, `spvc_pvc_size`, `spvc_import_timeout`, `spvc_isvc_timeout`, `spvc_hold_timeout`, `spvc_reselect_rounds`, `spvc_isvc_resources`.

## Available Images

Build targets you can add to `images_to_build`:

| Name | Component |
|------|-----------|
| `controller` | KServe controller manager |
| `agent` | Inference agent sidecar |
| `router` | Inference router |
| `storage-initializer` | Model storage init container |
| `llmisvc-controller` | LLM InferenceService controller |
| `kserve-kueue-controller` | kserve-kueue manager (`kserve-kueue/`, built from `kserve-kueue-controller.Dockerfile`) |
| `localmodel-controller` | LocalModel controller |
| `localmodel-agent` | LocalModel node agent |
| `sklearn` | scikit-learn serving runtime |
| `xgboost` | XGBoost serving runtime |
| `huggingface-cpu` | HuggingFace serving runtime (CPU) |

## Minikube Setup

A standalone playbook to install/upgrade minikube to the latest release, start a cluster with dashboard and registry, and optionally deploy [JooHo's NFS Provisioner Operator](https://github.com/Jooho/nfs-provisioner-operator) for a dynamic `nfs` StorageClass with ReadWriteMany support.

> **Note:** Minikube is installed into the local `bin/` directory next to the playbooks (no `sudo` required). The `pr-test.sh` wrapper adds this directory to `PATH` automatically. When using `ansible-playbook` directly, the playbook handles the path internally.

The container driver (`docker` or `podman`) is **auto-detected**. If an existing minikube cluster already exists, the playbook reuses its driver to avoid `GUEST_DRIVER_MISMATCH` errors. To force a specific driver, pass `--driver docker` or `--driver podman` (you may need to `minikube delete` first if switching).

The playbook always checks the [latest minikube release](https://github.com/kubernetes/minikube/releases/latest) from GitHub and upgrades if a newer version is available. This can be disabled with `--minikube_auto_upgrade=false`.

### Using the wrapper script

```bash
# Basic setup: latest minikube + dashboard + registry
./pr-test.sh setup-minikube

# Custom resources (memory defaults to 80% of the host's memory)
./pr-test.sh setup-minikube --cpus 6 --minikube-memory 16384

# Force a specific driver
./pr-test.sh setup-minikube --driver podman

# With CSI hostpath driver for block device PVCs
./pr-test.sh setup-minikube --csi-hostpath

# With NFS Provisioner for RWX storage
./pr-test.sh setup-minikube --nfs

# Combine options
./pr-test.sh setup-minikube --cpus 8 --minikube-memory 32768 --driver podman --csi-hostpath --nfs
```

### Using ansible-playbook directly

```bash
cd tools/pr-tester

# Basic setup: latest minikube + dashboard + registry
ansible-playbook setup-minikube.yml

# Custom resources and driver
ansible-playbook setup-minikube.yml \
  -e minikube_cpus=6 \
  -e minikube_memory=16384 \
  -e minikube_driver=podman

# With CSI hostpath driver for block device PVCs
ansible-playbook setup-minikube.yml -e enable_csi_hostpath=true

# With NFS Provisioner for RWX storage
ansible-playbook setup-minikube.yml -e enable_nfs_provisioner=true

# Pin a specific Kubernetes version
ansible-playbook setup-minikube.yml -e minikube_kubernetes_version=v1.32.0

# Skip minikube auto-upgrade (use whatever is installed)
ansible-playbook setup-minikube.yml -e minikube_auto_upgrade=false

# Full example: custom resources + CSI + NFS + specific K8s version
ansible-playbook setup-minikube.yml \
  -e minikube_cpus=8 \
  -e minikube_memory=32768 \
  -e enable_csi_hostpath=true \
  -e enable_nfs_provisioner=true \
  -e minikube_kubernetes_version=v1.32.0
```

### Minikube setup options

| pr-test.sh flag | ansible-playbook flag | Default | Description |
|-----------------|----------------------|---------|-------------|
| `--cpus N` | `-e minikube_cpus=N` | `4` | Number of CPUs |
| `--minikube-memory N` | `-e minikube_memory=N` | `auto` | Memory in MB, or `auto`: 80% of the host's memory (with docker/podman, 80% of the engine's memory when that is smaller, e.g. the Docker Desktop VM). Applies when the cluster is created; an existing cluster keeps its size until `cleanup-minikube` |
| — | `-e minikube_memory_auto_percent=N` | `80` | Percentage used by `auto` |
| `--driver DRIVER` | `-e minikube_driver=DRIVER` | `auto` | Container driver: `docker`, `podman`, or `auto` |
| `--csi-hostpath` | `-e enable_csi_hostpath=true` | `false` | Enable CSI hostpath driver (`csi-hostpath-sc` StorageClass, block volume mode) |
| `--nfs` | `-e enable_nfs_provisioner=true` | `false` | Deploy NFS Provisioner Operator for RWX storage |
| — | `-e minikube_kubernetes_version=VER` | latest | Pin a specific Kubernetes version |
| — | `-e minikube_auto_upgrade=false` | `true` | Skip minikube binary upgrade |

### Cleanup minikube

```bash
# Using the wrapper script
./pr-test.sh cleanup-minikube

# Using ansible-playbook directly
ansible-playbook cleanup-minikube.yml

# Also explicitly remove the NFS operator resources before deleting
ansible-playbook cleanup-minikube.yml -e remove_nfs_operator=true
```

## Transformer Deployment

A standalone playbook to deploy an InferenceService with a custom **transformer** in front of an [ODH MLServer](https://github.com/opendatahub-io/MLServer) predictor. Uses the [sentiment_transformer](https://github.com/brettmthompson/sentiment_transformer) resources: an ONNX sentiment-analysis model from HuggingFace with a transformer that tokenizes text input and returns sentiment predictions.

The playbook creates:
- A namespace-scoped **MLServer ServingRuntime** (`quay.io/opendatahub/mlserver:odh-v3.4`) with ONNX, sklearn, xgboost, and lightgbm support
- An **InferenceService** with a predictor (ONNX model via `hf://`) and a sentiment transformer container

> **Prerequisites:** KServe must be installed on the target cluster. Use `setup-minikube` + `deploy` first, or install KServe manually.

### Usage

```bash
# Using the wrapper script
./pr-test.sh deploy-transformer

# Using ansible-playbook directly
ansible-playbook deploy-transformer.yml

# With a custom model URI (e.g. from S3)
ansible-playbook deploy-transformer.yml \
  -e model_storage_uri=s3://my-bucket/sentiment-analysis/

# Custom namespace
ansible-playbook deploy-transformer.yml -e transformer_namespace=my-test-ns

# Cleanup
./pr-test.sh cleanup-transformer
ansible-playbook deploy-transformer.yml -e cleanup=true
```

### Transformer options

| pr-test.sh flag | ansible-playbook flag | Default | Description |
|-----------------|----------------------|---------|-------------|
| `--model-uri URI` | `-e model_storage_uri=URI` | `hf://optimum/distilbert-base-uncased-finetuned-sst-2-english` | Model storageUri |
| `--namespace NS` | `-e transformer_namespace=NS` | `kserve-transformer-test` | Namespace for deployment |
| `--transformer-image IMG` | `-e transformer_image=IMG` | ODH sentiment transformer (digest-pinned) | Transformer container image |
| `--mlserver-image IMG` | `-e mlserver_image=IMG` | `quay.io/opendatahub/mlserver:odh-v3.4` | MLServer runtime image |
| `--autoscaler TYPE` | `-e autoscaler=TYPE` | `none` | Autoscaler for the transformer: `none`, `hpa`, `keda` |
| `--min-replicas N` | `-e transformer_min_replicas=N` | `1` | Transformer min replicas (requires `--autoscaler`) |
| `--max-replicas N` | `-e transformer_max_replicas=N` | `5` | Transformer max replicas (requires `--autoscaler`) |
| `--cpu-target N` | `-e autoscale_cpu_target=N` | `50` | CPU utilization % target for autoscaling |

## Using playbooks directly

All playbooks can be run standalone with `ansible-playbook` — no wrapper script needed. Run from the `tools/pr-tester/` directory.

### Deploy a PR

```bash
cd tools/pr-tester

# Basic deploy (Kind cluster)
ansible-playbook deploy-pr.yml -e pr_url=https://github.com/kserve/kserve/pull/1234

# Deploy on minikube with podman, serverless mode
ansible-playbook deploy-pr.yml \
  -e pr_url=https://github.com/kserve/kserve/pull/1234 \
  -e cluster_type=minikube \
  -e engine=podman \
  -e deployment_mode=serverless

# Deploy with multiple models, skip security scan
ansible-playbook deploy-pr.yml \
  -e pr_url=https://github.com/kserve/kserve/pull/1234 \
  -e '{"models_to_deploy": ["sklearn-iris","xgboost-iris"]}' \
  -e skip_security_scan=true

# Disable auto-detection and manually control what gets built
ansible-playbook deploy-pr.yml \
  -e pr_url=https://github.com/kserve/kserve/pull/1234 \
  -e auto_detect_components=false \
  -e '{"images_to_build": ["controller","agent"], "kserve_install_types": ["kserve"]}'
```

Lists must be passed in the JSON form shown above. `-e models_to_deploy=[...]` gives the string `"[...]"`, not a list; the playbook stops right away with the form to use. An empty list is `-e '{"models_to_deploy": []}'`.

### Cleanup a PR deployment

```bash
# Full cleanup: delete resources, destroy cluster, remove sandbox
ansible-playbook cleanup.yml -e pr_number=1234

# Cleanup but keep the cluster running
ansible-playbook cleanup.yml -e pr_number=1234 -e destroy_cluster=false

# Cleanup a minikube-based deployment
ansible-playbook cleanup.yml -e pr_number=1234 -e cluster_type=minikube
```

## Configuration

All defaults are in `group_vars/all.yml`. Override any variable with `-e` on the command line or by editing the file.

## Troubleshooting

**Security scan false positives**: The scan uses pattern matching and may flag legitimate code. Review the output and re-run with `--skip-scan` if the findings are benign.

**Image build failures**: Ensure your container engine has enough resources. For Docker Desktop, allocate at least 4 CPUs and 8GB RAM.

**Kind cluster issues**: If the Kind cluster fails to create, try deleting stale resources first:

```bash
kind delete cluster --name kserve-pr-test
docker rm -f kind-registry
```

**GitHub auth**: The `gh` CLI must be authenticated. Run `gh auth login` and ensure `GH_TOKEN` or `GITHUB_TOKEN` is set in your environment.
