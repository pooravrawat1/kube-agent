# Milestone 5 · Task API

The FastAPI app prepares a task workspace and uses the [Kubernetes Python client](https://github.com/kubernetes-client/python) to submit a Job. The Job still runs the existing agent image. Start with the API on macOS and the Jobs in the dedicated kind cluster.

## Start the API locally

Run from the repo root. Keep Docker Desktop, kind, and Ollama running. If a previous Uvicorn process is running in another terminal, stop it with Ctrl+C so this run loads the new routes.

```bash
.venv/bin/python -m pip install -r requirements-api.txt
.venv/bin/python -m uvicorn api:app --host 127.0.0.1 --port 8000
```

The app uses `workspaces/kind-kubeconfig`, context `kind-kube-agent`, and namespace `kube-agent` by default. `GET /healthz` reports whether the API process is up and works independently of kind and Ollama.

If `/healthz` returns `200` but `POST /tasks` returns `404`, check the running app at `http://127.0.0.1:8000/openapi.json` for `/tasks`. An older Uvicorn process from the health-check exercise can still occupy the port. Stop that process in its terminal and run the startup command again from the repo root.

## Submit and inspect a task

Run from a separate terminal. The response should have an `id`, a `job_name` starting with `task-`, and status `Pending`.

```bash
curl -fsS http://127.0.0.1:8000/tasks \
  -H 'Content-Type: application/json' \
  -d '{"prompt":"Analyze sample.csv and write the summary statistics to report.md."}'
```

Give your terminal the returned ID, then check the API and the Kubernetes Job. Replace `PASTE_ID_HERE` with the ID only.

```bash
agent_task_id=PASTE_ID_HERE
curl -fsS http://127.0.0.1:8000/tasks
curl -fsS "http://127.0.0.1:8000/tasks/$agent_task_id"
"$HOME/.docker/bin/kubectl" --kubeconfig workspaces/kind-kubeconfig \
  --context kind-kube-agent -n kube-agent get job "task-$agent_task_id"
```

Once the Job reports `Succeeded` through the API, inspect its logs and saved result.

```bash
curl -fsS "http://127.0.0.1:8000/tasks/$agent_task_id/logs"
curl -fsS "http://127.0.0.1:8000/tasks/$agent_task_id/result"
cat "workspaces/kind-data/tasks/$agent_task_id/report.md"
```

Logs are grouped by Pod so failed and retried attempts can be distinguished. The result endpoint reads the most recent artifact the agent wrote. Use the task status to check whether Kubernetes has finished retrying. The sample's expected totals and averages are in the [Python agent runbook](02-python-agent.md#run-the-sample-task).

## What the API controls

- The request takes a single `prompt` of up to 2,000 characters. Extra fields return `422`. The server controls the image, command, resource limits, and mounts through the [Job template](../k8s/sample-job.yaml).
- Submission copies `sample.csv` into `workspaces/kind-data/tasks/<id>/`. Task metadata lives beside the task directories in `workspaces/kind-data/task-metadata/`, outside the agent's mount. The existing kind bind mount makes each workspace visible at `/var/local/kube-agent/tasks/<id>` on the node.
- A file lock serializes submissions, and the API returns `409` if a Job it manages is already active. This limit covers API submissions. Manual Jobs use their own lifecycle.
- `Succeeded` and `Failed` come from the Job's terminal conditions while the Job exists. The returned Pod details can show a waiting reason or exit code. If the Job is deleted and a result was saved, the API identifies that fallback as `source: workspace`. [Kubernetes Job terminal conditions](https://kubernetes.io/docs/concepts/workloads/controllers/job/#terminal-job-conditions)
- On an ambiguous submission error, the API keeps the workspace and returns `503` with the task ID. Check that ID before retrying. New submissions get `409` while the API cannot determine whether that Job was created.

## Verify without starting a Job

```bash
.venv/bin/python -m pip install -r requirements-api-test.txt
.venv/bin/python -m unittest discover -s tests/api -v
```

The tests exercise the HTTP routes with mocked Kubernetes clients. For a local debugging exercise, send `{"prompt":""}` to `POST /tasks` and confirm it returns `422` before a Job is created.

For the later in-cluster run, the backend already supports in-cluster configuration and `KUBE_AGENT_DATA_ROOT`. Its ServiceAccount will need `create`, `get`, and `list` on Jobs, `list` on Pods, and `get` on `pods/log`, scoped to the project namespace. Mount the existing data root so the backend can prepare workspaces the agent Pods can read. The local API and live Job workflow is verified. The backend deployment and port-forward are pending.
