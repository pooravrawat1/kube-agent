# Project tasks

Work through the checklist in order. Check off an item after verifying its outcome and put commands, observations, and failures in the [learning journal](learning-journal.md). Pause for a learning checkpoint after each milestone.

**Current task:** [Deploy the browser interface in kind](06-web-interface.md#deploy-the-updated-api-image) and submit a live task from the page. The in-cluster API workflow is verified.

## Milestone 1 · Run a local model

- [x] Inspect the repository, Mac, installed tools, local model cache, and cluster configuration.
- [x] Install and launch Ollama on macOS. Verify `ollama --version` and `GET /api/version`.
- [x] Pull `qwen3:8b` and confirm it appears in `ollama ls`.
- [x] Record a memory baseline and verify a CLI chat with a 4,096-token context.
- [x] Verify a non-streaming chat request through `POST /api/chat`.
- [x] Verify the API returns a structured `analyze_csv` call for `sample.csv`.
- [x] Record the loaded model's size, processor placement, context, and host memory readings.
- [x] Compare a failed probe on an unused port with a successful probe on Ollama's port and record the results.

## Milestone 2 · Build the Python agent

- [x] Add a synthetic CSV fixture and implement workspace tools for listing files, reading and writing text, and calculating CSV statistics.
- [x] Enforce workspace confinement and validate tool names and arguments.
- [x] Implement the bounded Ollama loop with HTTP timeouts, support for multiple tool calls, structured logs, and a machine-readable result.
- [x] Test path confinement, invalid arguments, CSV calculations, and step limits with mocked model responses where needed.
- [x] Run the sample task against Ollama and check the saved report against Python's calculations.

## Milestone 3 · Containerize the agent

- [x] Prepare the Dockerfile and build context for the Python agent.
- [x] Install and verify the local Docker Desktop engine.
- [x] Build an Apple Silicon compatible image with explicit dependencies, a non-root user, and a mounted workspace.
- [x] Verify the container can reach Ollama on the Mac and document the working address.
- [x] Run the sample task and verify its files persist after the container exits.

## Milestone 4 · Run a Kubernetes Job

- [x] Set up a dedicated kind cluster, verify the context, and load the agent image.
- [x] Apply a namespace, ConfigMap, and Job with resource requests, limits, a deadline, and bounded retries.
- [x] Test Ollama connectivity from a Pod and document the network path.
- [x] Run the sample task and verify where data lives and what survives Pod, Job, and cluster deletion.
- [x] Run a disposable Job with `parallelism: 2` and `completions: 2`. Watch both Pods, read their logs separately, and verify that the Job completes after two successes. Use a short task that does not call Ollama.
- [x] Practice `kubectl get`, `describe`, `logs`, `exec`, `apply`, and `delete` on project resources.

## Milestone 5 · Build the task API

- [x] Start FastAPI locally and verify `GET /healthz` returns HTTP 200 without contacting Ollama or Kubernetes.
- [x] Implement task submission, listing, status, logs, and result endpoints with FastAPI and the Kubernetes Python client.
- [x] Use unique workspaces, durable task metadata, and a fixed Job template. Enforce one active agent task and define how excess submissions are handled.
- [x] Map Job conditions and container termination details to Pending, Running, Succeeded, and Failed.
- [x] Run the [local API workflow](05-task-api.md#submit-and-inspect-a-task) against the kind cluster and inspect the Job and report.
- [x] Configure the backend ServiceAccount and namespace-scoped RBAC. Disable token mounting for agent Pods.
- [x] Deploy the backend with a Service and lightweight health checks. Verify the workflow through `kubectl port-forward` and test Job construction and status mapping.

## Milestone 6 · Add the web interface

- [x] Add a page for task submission, task listing, status, logs, and results.
- [ ] Rebuild the API image and verify the complete browser workflow against kind and Ollama.

## Milestone 7 · Practice failures and recovery

- [ ] Diagnose an invalid image, an unreachable Ollama endpoint, and a malformed tool call.
- [ ] Observe a Job deadline and retries, and check the effects of repeated execution on workspace files.
- [ ] Observe an out-of-memory termination in a disposable workload.
- [ ] Replace an API Pod, then roll out and roll back a backend change.
- [ ] Document each symptom, diagnostic command, fix, and the behavior Kubernetes handled.

## Milestone 8 · Optional extensions

- [x] Add an optional queue mode and a Deployment for two persistent agent workers.
- [x] [Deploy and verify the two-worker flow in kind](08-worker-mode.md#build-and-deploy).
- [ ] After the core workflow passes, decide whether metrics, CI, packaging, GitOps, or autoscaling solves a concrete problem.
