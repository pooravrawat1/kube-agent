# Two persistent workers

The API can submit tasks in two ways. In the default `job` mode, Kubernetes starts a Pod for each task and tracks its completion. In `workers` mode, the API adds the task to a queue on the shared Mac workspace. A Deployment keeps two worker Pods running, and either can claim the next task. [Kubernetes Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)

Both workers use the same Python agent and Ollama server. A file lock on the shared workspace gives one worker the inference slot at a time. The second worker stays ready to take the next task. The API accepts up to 16 waiting or running tasks and returns HTTP `409` when the queue is full. This is designed for the project's single kind node and shared Mac directory. [Python file locks](https://docs.python.org/3/library/fcntl.html#fcntl.flock)

## Build and deploy

Run from the repository root with Docker Desktop, kind, and Ollama running. Let existing API-submitted Jobs finish before changing modes.

```bash
export PATH="$HOME/.docker/bin:$PATH"
export DOCKER_CONTEXT=desktop-linux
export KUBECONFIG="$PWD/workspaces/kind-kubeconfig"
kubectl config current-context

release="workers-$(date -u +%Y%m%d%H%M%S)"
docker --context desktop-linux build --platform linux/arm64 -t "kube-agent:$release" .
docker --context desktop-linux build --platform linux/arm64 \
  -f Dockerfile.api -t "kube-agent-api:$release" .
kind load docker-image "kube-agent:$release" "kube-agent-api:$release" --name kube-agent

kubectl set image --local -f k8s/workers.yaml "worker=kube-agent:$release" -o yaml \
  | kubectl --context kind-kube-agent apply -f -
kubectl --context kind-kube-agent -n kube-agent \
  rollout status deployment/kube-agent-worker --timeout=120s
kubectl --context kind-kube-agent -n kube-agent \
  patch deployment kube-agent-api --type=strategic \
  -p "{\"spec\":{\"template\":{\"spec\":{\"containers\":[{\"name\":\"api\",\"image\":\"kube-agent-api:$release\",\"env\":[{\"name\":\"KUBE_AGENT_EXECUTOR\",\"value\":\"workers\"}]}]}}}}"
kubectl --context kind-kube-agent -n kube-agent \
  rollout status deployment/kube-agent-api --timeout=120s
```

Each rollout uses new image tags so the previous API image remains available for rollback.

## Verify the flow

```bash
kubectl --context kind-kube-agent -n kube-agent get pods -l app=kube-agent-worker
kubectl --context kind-kube-agent -n kube-agent port-forward service/kube-agent-api 8001:8000
```

Expect two worker Pods with `1/1 Running`, even when there are no tasks. Use a fresh port-forward after the rollout. Open [localhost:8001](http://127.0.0.1:8001/) and submit two sample prompts. Each task starts as `Pending`, identifies its worker Pod when it runs, and saves a report. One task can run at a time, and the other waits in the queue. The browser can read per-task logs even when the worker is serving a later task.

Kubernetes replaces a worker Pod through the Deployment. The queue records which task it was running. A replacement can claim an interrupted task once more, using a fresh attempt folder so partial output cannot be mistaken for a completed result. Each attempt has a 150-second deadline. [Worker manifest](../k8s/workers.yaml)

To return to the Job workflow, wait for the queue to empty, then remove `KUBE_AGENT_EXECUTOR` from the API Deployment with `kubectl --context kind-kube-agent -n kube-agent set env deployment/kube-agent-api KUBE_AGENT_EXECUTOR-`.
