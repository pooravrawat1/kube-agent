# Learning journal

Record what ran on the Mac, what the output meant, and what to inspect when something fails. Keep expected output in the runbooks and observed output here.

## Initial inspection · December 24, 2026

The repository was on `main` with a clean working tree and a single README. No applicable `AGENTS.md` was found. Homebrew was on PATH. The inspection found no container runtime, `kubectl`, kind, Minikube, Ollama CLI or app, or Ollama model manifests in the default location. The default kubeconfig was absent and `KUBECONFIG` was unset, so live contexts could not be enumerated.

| Command run | Observed result |
| --- | --- |
| `sw_vers` | macOS 26.6.2, build 25G83. |
| `uname -m` | `arm64`. |
| `system_profiler SPHardwareDataType` | MacBook Pro, Apple M5 Pro, 24 GB unified memory. |
| `memory_pressure -Q` | Reported 52% system-wide memory free at inspection time. This is a host snapshot before running Ollama. |
| `df -h .` | 669 GiB available on the workspace volume. |
| `python3 --version` | Python 3.9.6. |
| `git --version` | Git 2.54.0 (Apple Git-157). |
| `curl --noproxy '*' -fsS --max-time 5 http://127.0.0.1:11434/api/version` | Exit code 7. The client could not connect to the local Ollama endpoint. |

The sandbox blocked `sysctl` hardware and swap queries. `system_profiler` and `memory_pressure -Q` supplied the hardware and memory snapshot above. Swap usage was unverified.

The failed version probe happened before any model request. It establishes that the API was unreachable during inspection. The next diagnostic is the same probe after starting Ollama.

## Milestone 1 · Local model

### December 25, 2026

The user installed the macOS Ollama app. `ollama --version` and `GET /api/version` both reported `0.40.26`. `ollama ls` and `ollama ps` showed no downloaded or running models before the first pull. Before loading the model, `memory_pressure -Q` reported 62% system-wide memory free.

The default command sandbox blocked loopback access with `operation not permitted`. Running the same version and model list checks with loopback access confirmed the server was healthy.

| Command or check | Observed result |
| --- | --- |
| `ollama pull qwen3:8b` and `ollama ls` | Download succeeded. Model ID `500a1f067a9f`, 5.2 GB on disk. |
| `ollama run qwen3:8b --think=false` | The CLI accepted `/set parameter num_ctx 4096` and correctly described a CSV file. |
| Plain `POST /api/chat` from the [runbook](01-local-model.md#3-verify-http-chat) | Returned `done: true` and a one-sentence CSV explanation. |
| Tool-enabled `POST /api/chat` from the [runbook](01-local-model.md#4-verify-a-structured-tool-call) | Returned exactly one call to `analyze_csv` with `{"path":"sample.csv"}`. The function implementation arrives in Milestone 2. |
| `ollama ps` and `memory_pressure -Q` while loaded | Ollama reported 5.1 GB, 100% GPU, a 4,096-token context, and the `llamacpp` runner. macOS reported 29% system-wide memory free. Both smoke requests completed sequentially. |
| `GET /api/version` on ports `11433` and `11434` | The unused port returned curl exit code 7. Ollama's port returned `{"version":"0.40.26"}`. The comparison reproduced a connection failure with the server still running. |
| `ollama stop qwen3:8b`, `ollama ps`, and `memory_pressure -Q` | The loaded model list was empty and macOS reported 52% system-wide memory free. The downloaded model remains available. |

The host memory readings include background apps and macOS. Use the Ollama allocation alongside those readings when deciding how much memory to give the container runtime later. The single-request checks passed. Concurrent requests and longer prompts still need separate measurements if the project adds them.

## Milestone 2 · Python agent

### December 25, 2026

Built a standard library Python runner with four workspace tools. The workspace is opened once, and tool paths are restricted to plain file names under that directory. This makes it possible to change the workspace mount later without changing the agent's tool API.

| Check | Observed result |
| --- | --- |
| `python3 -m unittest discover -s tests -v` | Nine tests passed. The loop tests used mocked model responses, including multiple tool calls, a malformed call, and the model request limit. |
| [Sample run](02-python-agent.md#run-the-sample-task) with `qwen3:8b` | Three model requests. Python executed `analyze_csv` in step 1 and `write_text` in step 2. Step 3 returned a final reply. The process exited `0` and wrote a succeeded result and `report.md`. |
| Report contents | Independently checked all ten numeric values against the four fixture rows. Orders totaled 100 and averaged 25. Revenue totaled 700 and averaged 175. |
| [Unused-port drill](02-python-agent.md#tests-and-debugging) on `11433` | The first network request was refused. The agent exited `1`, emitted a JSON failure log, and saved a failed `result.json`. Port `11434` was the verified Ollama endpoint. |

At the checkpoint, connect exit codes and logs to what a container supervisor can observe, and connect the workspace files to what must persist on a mounted volume.

## Milestone 3 · Container

Prepared a Python 3.12 Dockerfile with a non-root runtime user and a build context limited to the two Python modules. All nine Python tests still passed. At the time, `docker version` returned `command not found`.

### December 26, 2026

After Docker Desktop was installed, `docker --context desktop-linux version` reported Docker Desktop 4.103.0 and Engine 29.10.2 on `linux/arm64`. The restricted command sandbox could not access Docker's local socket. The verified build used the local `desktop-linux` context with socket access.

| Check | Observed result |
| --- | --- |
| Build `kube-agent:dev` | The first build could not find `docker-credential-desktop`. Adding `$HOME/.docker/bin` to the command's `PATH` made the helper available and the build succeeded. |
| Inspect and run the image | Image architecture was `linux/arm64`. The default container process ran as UID and GID `10001:10001`. |
| Probe Ollama from the container | `127.0.0.1:11434` refused the connection. `host.docker.internal:11434` returned Ollama version 0.40.26 with the existing host binding. |
| Run the sample with a bind mount | Three model requests completed with exit code `0`. `report.md` and `result.json` were still readable on the Mac after Docker removed the container. All ten numeric values matched the fixture. |

The [container runbook](03-container.md) shows how to reproduce the checks. At the checkpoint, trace where the agent process runs, how it reaches Ollama, and where the output lives.

## Milestone 4 · Kubernetes Job

### December 27, 2026

Created a single-node kind 0.33.0 cluster running Kubernetes 1.37.0. The project uses context `kind-kube-agent` from `workspaces/kind-kubeconfig` and the `kube-agent` namespace. Docker Desktop's `kubectl` 1.36.1 managed the cluster. The node uses containerd, so we loaded the Docker Desktop image into kind before starting any Pods.

| Check | Observed result |
| --- | --- |
| `kubectl get nodes` | `kube-agent-control-plane` was Ready. |
| `kind load docker-image kube-agent:dev --name kube-agent` and the [Pod probe](04-kubernetes-job.md#2-load-the-local-image-and-probe-ollama) | The image was loaded onto the node. A real Pod reached `host.docker.internal:11434` and got Ollama version 0.40.26. |
| [Sample Job](04-kubernetes-job.md#3-run-and-inspect-the-sample-job) | The Pod went from `ContainerCreating` to `Completed`. The Job completed `1/1` in 12 seconds and all ten report numbers matched the fixture. On recreation the sample completed in 9 seconds with Pod phase `Succeeded` and process exit code `0`. |
| Delete the completed Pod, Job, and dedicated cluster | Both files at `workspaces/kind-data/sample/` retained the same SHA-256 digest after each deletion. Recreated the cluster and restored the sample Job for inspection. |
| [Parallel Job](04-kubernetes-job.md#4-watch-two-pods-from-one-job) | Observed two Running Pods together. `kubectl exec` printed one worker's index. Separate logs recorded success for indexes `0` and `1`. The Pods showed `Completed` before the Job briefly caught up and reported `2/2` at 34 seconds. |

The [runbook](04-kubernetes-job.md) covers the verified commands and where to look for mount and image errors. Both completed Jobs remain in the dedicated cluster for the checkpoint.

## Milestone 5 · Task API

Verified the local `GET /healthz` over HTTP. A server-side dry run accepted a Job generated from the sample template. Reading back its generated name returned HTTP 404, confirming the dry run saved no Job.

The Python backend now supports task submission, status, logs, and results. Nine HTTP tests with mocked Kubernetes clients passed, including the controlled Job template, the single submission slot, and the distinction between Pod termination and Job completion.

Port `8000` initially had an older Uvicorn process serving only `/healthz`, which was visible in `/openapi.json`. Restarted the local API and verified the new routes. `POST /tasks` returned HTTP `201`. The generated kind Job reached `1/1` in 13 seconds, and the API returned `Succeeded`, container exit code `0`, Pod logs, and a report with all ten expected numeric values. The [local workflow](05-task-api.md#submit-and-inspect-a-task) passed end to end.

Deployed the API into kind and verified a second task through the Service port-forward on `8001`. The task succeeded and returned a report with the expected totals and averages. This verified that the API can create a Job using its own ServiceAccount and read its result from the shared mount.

## Milestone 6 · Browser interface

Added the FastAPI page at `/` and included its assets in the API image build. Chrome checks with simulated task responses exercised prompt submission, status polling, Pod logs, saved results, and the single-active-task conflict. Checked the layout at desktop and mobile widths. The [live browser workflow](06-web-interface.md#try-a-browser-task) was confirmed after redeploying the API in kind.

## Optional extension · Persistent workers

Added a worker queue beside the original Job workflow. The two-replica Deployment uses the existing kind workspace, and a file lock keeps one inference task active. In the local smoke test, two worker processes stayed alive while two queued tasks completed sequentially against Ollama. Both reports matched the sample CSV. Tests also covered recovery into a fresh attempt folder after an interruption.

Deployed the API and worker images tagged `workers-20261228235414` to the dedicated kind cluster. Both worker Pods reached `1/1 Running`. The API accepted two synthetic CSV prompts through the Service port-forward. The second task remained `Pending` while the first was `Running`, then ran and succeeded. Both reports matched all ten expected values, both attempts exited `0`, and the two worker Pods stayed running. The API created no Jobs for the queued tasks. The [worker runbook](08-worker-mode.md) documents the rollout and checks.
