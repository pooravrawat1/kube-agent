# Milestone 6 · Browser interface

FastAPI serves the page at `/` and the JavaScript and CSS under `/assets/`. The browser uses the same `/tasks` endpoints as `curl`. It sends the prompt to FastAPI, follows the task's status, and displays the selected task's Pod logs and saved result. [FastAPI static files](https://fastapi.tiangolo.com/tutorial/static-files/)

## Deploy the updated API image

Run these commands from the repository root with Docker Desktop, kind, and Ollama running. `Dockerfile.api` includes the browser files, so the UI and API ship together.

```bash
export PATH="$HOME/.docker/bin:$PATH"
export DOCKER_CONTEXT=desktop-linux
export KUBECONFIG="$PWD/workspaces/kind-kubeconfig"
kubectl config current-context

docker --context desktop-linux build --platform linux/arm64 \
  -f Dockerfile.api -t kube-agent-api:dev .
kind load docker-image kube-agent-api:dev --name kube-agent
kubectl --context kind-kube-agent -n kube-agent rollout restart deployment/kube-agent-api
kubectl --context kind-kube-agent -n kube-agent rollout status deployment/kube-agent-api --timeout=120s
kubectl --context kind-kube-agent -n kube-agent port-forward service/kube-agent-api 8001:8000
```

Expect the `kind-kube-agent` context, a successful rollout, and `Forwarding from 127.0.0.1:8001 -> 8000`. Start a fresh port-forward after replacing the API Pod. If a previous port-forward is still using `8001`, stop it in its terminal first.

## Try a browser task

1. Open [localhost:8001](http://127.0.0.1:8001/). Existing tasks should appear in **Task history**.
2. Click **Use sample prompt**, then **Submit task**. Watch the new entry progress to **Succeeded**.
3. Select **Pod logs** to see the agent's tool activity. Select **Result** to read the report and final reply. Compare the report with the [expected CSV values](02-python-agent.md#run-the-sample-task).
4. Select an older task in the history and confirm its Job name and artifacts replace the selected task's details.

While a task is `Pending` or `Running`, the page refreshes the task list every 2.5 seconds after the previous refresh completes. Use **Refresh** to reload the list when it is idle. The default Job mode accepts one active task. The [optional worker mode](08-worker-mode.md) can queue additional tasks. If the server reports a conflict, the page keeps the prompt so it can be submitted again.

## Inspect Kubernetes workloads

Open **Workloads** in the navigation to see Jobs and Pods in `kube-agent`. A connector line links each Job to its Pods using Kubernetes owner references. The API Pod appears under **Pods outside Jobs** because a ReplicaSet owns it. Search by name, select a Job for its completion count, or select a Pod to check readiness, restarts, container state, exit code, and logs. **Auto-refresh** updates the view every five seconds. [Kubernetes owners and dependents](https://kubernetes.io/docs/concepts/overview/working-with-objects/owners-dependents/)

This view uses the API ServiceAccount's existing permissions to list Jobs and Pods and read Pod logs. To compare against the terminal, run:

```bash
kubectl --context kind-kube-agent -n kube-agent get jobs,pods
```

## Debugging exercise

If the page still returns `404` after a rollout, check `curl -i http://127.0.0.1:8001/healthz`. A healthy API and a missing `/` page suggest the Pod is running an image built before the UI was added. Check that the build used `Dockerfile.api`, load the new tag into kind, and check the Deployment rollout again. If both requests fail to connect, check the port-forward terminal first.

The local browser verification uses simulated task replies. The steps above are the live browser check against kind and Ollama.
