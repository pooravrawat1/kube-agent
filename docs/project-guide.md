# Project guide

This project runs AI agents in a local Kubernetes cluster on a Mac. It compares Jobs that run one task to completion with a Deployment that keeps two workers available. The sample task asks the agent to read `sample.csv`, calculate summary statistics with a Python tool, and write `report.md`.

## Architecture

```mermaid
flowchart LR
    User[Browser or curl] -->|kubectl port-forward| Service
    subgraph Kind["Single-node kind cluster"]
        Service[Kubernetes Service] --> API[FastAPI Deployment]
        API -->|Job mode| Job[Kubernetes Job]
        Job --> Agent[Agent Pod]
        Workers["Worker Deployment (2 Pods)"]
    end
    API <-->|Task records and results| Volume[Shared Mac workspace]
    Agent <-->|Per-task files| Volume
    Workers <-->|Queue, claims, and attempt files| Volume
    Agent <-->|Model requests| Ollama[Ollama on macOS]
    Workers <-->|Model requests| Ollama
```

FastAPI assigns an ID and prepares a separate directory for each task. The configured mode controls how the agent starts.

| Mode | Execution | Status and logs |
| --- | --- | --- |
| `job` (default) | FastAPI creates a Kubernetes Job from a fixed template. The Job starts a fresh agent Pod. | FastAPI reads Job conditions and Pod logs from Kubernetes. |
| `workers` | FastAPI writes to a file queue. A Deployment keeps two worker Pods available, and either can claim a task. A shared file lock allows one active inference task. | Workers record task status, attempt logs, and results on the shared mount. |

The API uses a namespace-scoped ServiceAccount. The agent and worker Pods run without service account tokens. The Workloads page reads Jobs, Pods, and container logs through the API.

The Mac directory `workspaces/kind-data/` is mounted into the kind node at `/var/local/kube-agent`. The API and workers see that root at `/data`. A Job Pod sees only its own task directory at `/workspace`. The files remain on the Mac after a Pod or the cluster is deleted. The agent reaches `qwen3:8b` through `host.docker.internal:11434`, so model inference uses the Mac's GPU. [Job storage walkthrough](04-kubernetes-job.md#5-check-what-survives-deletion) · [Worker runbook](08-worker-mode.md)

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
| 5. [Task API](05-task-api.md) | FastAPI, deployed behind a Service, creates controlled Jobs and returns task status, logs, and results. Tests cover Job construction and status mapping. |
| 6. [Web interface](06-web-interface.md) | Submit a task and inspect its status, logs, and result from the browser. |
| 7. Failure drills | Observe image pull failures, unreachable Ollama, invalid tool arguments, deadlines, retries, memory limits, Pod replacement, and rollback. |
| 8. Optional extensions | [Persistent workers](08-worker-mode.md) run two replicas against the shared queue. |

Pause after each milestone to review the commands and observed behavior. The [learning journal](learning-journal.md) keeps the record of what actually ran.

## Repository layout

| Path | Purpose |
| --- | --- |
| [`README.md`](../README.md) | Project entry point. |
| `docs/` | Project guide, milestone runbooks, and learning journal. |
| [`agent.py`](../agent.py) | Command-line entry point, Ollama client, and tool loop. |
| [`worker.py`](../worker.py) | Claims queued tasks and runs the same agent in a persistent worker Pod. |
| [`workspace.py`](../workspace.py) | Workspace tools and CSV calculations. |
| [`Dockerfile`](../Dockerfile) | Container build and startup instructions. |
| [`Dockerfile.api`](../Dockerfile.api) | Builds the FastAPI image with the browser assets. |
| `k8s/` | Namespace, API permissions and deployment, Jobs, and worker Deployment. |
| `web/` | Task page and Kubernetes Workloads dashboard. |
| [`examples/sample.csv`](../examples/sample.csv) | Synthetic data for the sample task. |
| `tests/` | Deterministic workspace, CSV, and agent loop checks. |
| `workspaces/` | Local task inputs and results, ignored by Git. |

Keep model weights, secrets and `.env` files, private data, generated workspaces and logs, Python environments and caches, and Kubernetes credentials out of Git. Track synthetic fixtures when the agent needs them.

## Current limits

Both execution modes are verified in kind. The worker queue relies on a shared folder and file lock on a single node. Two worker Pods share one Ollama inference slot, so adding Pods does not increase model throughput in this setup.
