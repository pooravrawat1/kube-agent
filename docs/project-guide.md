# Project guide

Build a local platform for submitting AI agent tasks and observing how Kubernetes runs finite workloads. The target system runs on the Mac without a paid model API, cloud cluster, or external database. The first example task is “Read `sample.csv` in your workspace, calculate summary statistics, and write `report.md`.” A Python tool will calculate the statistics from synthetic data. The model will use those values to write the report.

## Planned architecture

```mermaid
flowchart LR
    User[Browser or curl] -->|kubectl port-forward| Service[Backend Service]
    Service --> API[FastAPI Deployment]
    API -->|Creates and inspects| Job[Kubernetes Job]
    Job --> Pod[Agent Pod]
    API <-->|Task metadata and results| Volume[Local task storage]
    Pod <-->|Task input and output| Volume
    Pod <-->|Chat and tool requests| Ollama[Ollama on macOS]
```

1. FastAPI accepts a task, assigns an ID, prepares its workspace, and creates a Job from a fixed template.
2. The Job starts an agent Pod. The agent talks to Ollama over HTTP, validates tool requests, and runs supported Python functions inside the task workspace.
3. The agent writes a structured result and any artifacts to shared local storage. The backend uses Kubernetes for status and logs and reads results from storage.

The backend will have a ServiceAccount with permissions scoped to the project namespace. Agent Pods will run without Kubernetes API credentials. We will choose storage and verify the Pod-to-Mac network path when we have a running cluster. The storage decision will document where files live and what survives Pod, Job, and cluster deletion.

Ollama runs directly on macOS so it can use Apple GPU acceleration. The starter configuration uses `qwen3:8b`, a 4,096-token context, and one request at a time. Model weights, the context cache, and runtime overhead use unified memory. A local cluster runtime will also need memory, so we will measure usage again after adding it. [Ollama macOS support](https://docs.ollama.com/macos) · [Context length](https://docs.ollama.com/context-length)

## Prerequisites by stage

| Stage | What it needs |
| --- | --- |
| Local model | Apple Silicon Mac, Ollama, enough disk for the model download, and `curl`. The current model listing shows about 5.2 GB. [Model listing](https://ollama.com/library/qwen3:8b) |
| Local Python agent | Python, Git, and a running local Ollama server. We will pin the Python runtime when building the agent. |
| Container and Kubernetes | An Apple Silicon compatible container runtime, `kubectl`, and kind. Use a dedicated cluster and check the context before applying resources. kind supports loading locally built images into its nodes. [kind quick start](https://kind.sigs.k8s.io/docs/user/quick-start/) |

## Milestones and completion checks

| Milestone | Completion check |
| --- | --- |
| 1. [Local model](01-local-model.md) | Local CLI chat, HTTP chat, and a valid tool call work. Record model allocation and host memory during the check. |
| 2. [Python agent](02-python-agent.md) | The agent writes a report with correct CSV statistics. Focused tests cover workspace confinement, argument validation, CSV calculations, and the step limit. A separate smoke test uses the real model. |
| 3. [Container](03-container.md) | The non-root container reaches Ollama on the host and leaves its result in a mounted workspace after exit. |
| 4. [Kubernetes Job](04-kubernetes-job.md) | A Job in the dedicated namespace completes. Verify Ollama connectivity and result persistence. Run a separate two-Pod Job to observe parallel work and how Kubernetes counts successful completions. [Kubernetes Job parallelism](https://kubernetes.io/docs/concepts/workloads/controllers/job/#parallel-execution-for-jobs) |
| 5. Task API | FastAPI, deployed behind a Service, creates controlled Jobs and returns task status, logs, and results. Tests cover Job construction and status mapping. |
| 6. [Web interface](06-web-interface.md) | Submit a task and inspect its status, logs, and result from the browser. |
| 7. Failure drills | Observe image pull failures, unreachable Ollama, invalid tool arguments, deadlines, retries, memory limits, Pod replacement, and rollback. |
| 8. Optional extensions | Consider metrics, CI, packaging, or scaling once the core workflow works. |

Pause after each milestone to review the commands and observed behavior. The [learning journal](learning-journal.md) keeps the record of what actually ran.

## Repository layout

| Path | Purpose |
| --- | --- |
| [`README.md`](../README.md) | Project entry point. |
| `docs/` | Project guide, milestone runbooks, and learning journal. |
| [`agent.py`](../agent.py) | Command-line entry point, Ollama client, and tool loop. |
| [`workspace.py`](../workspace.py) | Workspace tools and CSV calculations. |
| [`Dockerfile`](../Dockerfile) | Container build and startup instructions. |
| [`Dockerfile.api`](../Dockerfile.api) | Builds the FastAPI image with the browser assets. |
| `k8s/` | Namespace, Ollama configuration, and sample and parallel Job manifests. |
| `web/` | Task page, CSS, and browser code for the task API. |
| [`examples/sample.csv`](../examples/sample.csv) | Synthetic data for the sample task. |
| `tests/` | Deterministic workspace, CSV, and agent loop checks. |
| `workspaces/` | Local task inputs and results, ignored by Git. |

Keep model weights, secrets and `.env` files, private data, generated workspaces and logs, Python environments and caches, and Kubernetes credentials out of Git. Track synthetic fixtures when the agent needs them.

## Current limits

Local inference, the Python agent, and report persistence are verified on macOS, in Docker Desktop, and in kind. The task API assigns a separate workspace per run and allows one active task. Additional agent Pods share the same Ollama inference capacity. The browser page is implemented, and its live kind check is pending.
