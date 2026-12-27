# Milestone 4 · Run the agent as a Kubernetes Job

**Status:** Verified on kind 0.33.0 with Kubernetes 1.37.0. The sample Job reached `1/1` and the parallel Job reached `2/2`. Both remain available in the dedicated cluster. [Observed results](learning-journal.md#milestone-4--kubernetes-job)

A Job creates Pods from a template and tracks successful exits. In this milestone, kind runs one Kubernetes node as a Docker container. That node runs the agent's Linux container inside a Pod. Ollama stays on macOS, where it can use the GPU. [kind quick start](https://kind.sigs.k8s.io/docs/user/quick-start/) · [Kubernetes Jobs](https://kubernetes.io/docs/concepts/workloads/controllers/job/)

## 1. Create the dedicated cluster

Use kind 0.33.0, the `kubectl` bundled with Docker Desktop, and the image from the [container milestone](03-container.md). Keep Docker Desktop and Ollama running. From the repository root, configure this terminal to use the project kubeconfig and local Docker engine.

```bash
export PATH="$HOME/.docker/bin:$PATH"
export DOCKER_CONTEXT=desktop-linux KIND_EXPERIMENTAL_PROVIDER=docker
export KUBECONFIG="$PWD/workspaces/kind-kubeconfig"
```

If the `kube-agent` cluster is already running, check its context and nodes with the last two commands below. To create it, first prepare the Mac directory and generate the kind config with its absolute path.

```bash
umask 077
mkdir -p workspaces/kind-data/sample
cp -n examples/sample.csv workspaces/kind-data/sample/sample.csv
python3 - <<'PY' > workspaces/kind-config.yaml
import json
from pathlib import Path

host_path = json.dumps(str(Path('workspaces/kind-data').resolve()))
print(f'''kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
networking:
  apiServerAddress: "127.0.0.1"
nodes:
- role: control-plane
  extraMounts:
  - hostPath: {host_path}
    containerPath: /var/local/kube-agent''')
PY
kind create cluster --name kube-agent --config "$PWD/workspaces/kind-config.yaml" \
  --kubeconfig "$KUBECONFIG" --wait 120s
kubectl config current-context
kubectl --context kind-kube-agent get nodes
```

Expect context `kind-kube-agent` and one Ready node, `kube-agent-control-plane`. The API server binds to Mac loopback. The project kubeconfig is ignored by Git and lives under `workspaces/`. Stop and check your `KUBECONFIG` if the context differs. [kind configuration and extra mounts](https://kind.sigs.k8s.io/docs/user/configuration/#extra-mounts)

## 2. Load the local image and probe Ollama

```bash
kind load docker-image kube-agent:dev --name kube-agent
kubectl --context kind-kube-agent apply -f k8s/namespace.yaml -f k8s/configmap.yaml
kubectl --context kind-kube-agent -n kube-agent run ollama-probe \
  --image=kube-agent:dev --image-pull-policy=Never --restart=Never \
  --attach --rm --pod-running-timeout=50s \
  --overrides='{"spec":{"automountServiceAccountToken":false}}' \
  --command -- python -c \
  'from urllib.request import ProxyHandler, build_opener; print(build_opener(ProxyHandler({})).open("http://host.docker.internal:11434/api/version", timeout=5).read().decode())'
```

`kind load` copies the local image from Docker Desktop into the kind node's containerd image store. The Pod probe returned Ollama's version over `host.docker.internal:11434`. The Pod uses the kind network to reach Docker Desktop's host address, which reaches Ollama on macOS. `localhost` in that Pod refers to the Pod itself. The [ConfigMap](../k8s/configmap.yaml) passes the working address to the agent. [Local images in kind](https://kind.sigs.k8s.io/docs/user/quick-start/#loading-an-image-into-your-cluster)

## 3. Run and inspect the sample Job

```bash
kubectl --context kind-kube-agent apply -f k8s/sample-job.yaml
kubectl --context kind-kube-agent -n kube-agent get pods
kubectl --context kind-kube-agent -n kube-agent wait --for=condition=Complete \
  job/sample-agent --timeout=150s
kubectl --context kind-kube-agent -n kube-agent get jobs,pods
kubectl --context kind-kube-agent -n kube-agent describe job sample-agent
kubectl --context kind-kube-agent -n kube-agent logs job/sample-agent
cat workspaces/kind-data/sample/report.md
cat workspaces/kind-data/sample/result.json
```

In `get`, `ContainerCreating` means the Pod is still being prepared. A successful run shows a `Completed` Pod and a Job with `1/1` completions. `describe` shows the Job's policy, resource settings, and events. `logs` shows the agent's Python and Ollama activity. The sample [report values](02-python-agent.md#run-the-sample-task) should match the standalone run.

The [sample Job](../k8s/sample-job.yaml) requests 50 millicores and 32 MiB of memory for scheduling. It limits the agent to 250 millicores and 128 MiB, retries a failed Pod at most once, and has a 150-second deadline. The limits apply to the agent process. Ollama's GPU and memory use occur on the Mac. The Job runs as UID `501` and GID `20` to match this Mac's workspace ownership. If you reproduce on another Mac, check `id -u` and `id -g` and set those fields to match the owner of the mounted folder. [Pod resource management](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/)

If the Pod is waiting, inspect it with `kubectl --context kind-kube-agent -n kube-agent describe pod -l batch.kubernetes.io/job-name=sample-agent`. An `ErrImageNeverPull` event means the image is missing from the node while pull policy is `Never`. Load `kube-agent:dev` into `kube-agent` and check the events again. A mount error points to the kind node path or the Mac directory backing it.

## 4. Watch two Pods from one Job

```bash
kubectl --context kind-kube-agent apply -f k8s/parallel-job.yaml
kubectl --context kind-kube-agent -n kube-agent get pods \
  -l batch.kubernetes.io/job-name=parallel-demo --watch
```

The [parallel Job](../k8s/parallel-job.yaml) requests two Pods and completes after two successful runs. Its workers print their index and wait 30 seconds. The workers have no task mount or Ollama calls. While the Pods are Running, use another terminal with the same kubeconfig to inspect one worker.

```bash
export PATH="$HOME/.docker/bin:$PATH"
export KUBECONFIG="$PWD/workspaces/kind-kubeconfig"
kubectl --context kind-kube-agent -n kube-agent exec job/parallel-demo -- printenv JOB_COMPLETION_INDEX
```

`exec` runs a new command in a running container. After both Pods complete, stop the watch with Ctrl+C and read their separate logs with the Pod names prefixed.

```bash
kubectl --context kind-kube-agent -n kube-agent get job parallel-demo
kubectl --context kind-kube-agent -n kube-agent logs \
  -l batch.kubernetes.io/job-name=parallel-demo --prefix
```

Expect `2/2` and logs for indexes `0` and `1`. Explain why the Job owns two Pods while each Pod runs one worker container. [Fixed completion and indexed Jobs](https://kubernetes.io/docs/concepts/workloads/controllers/job/#parallel-execution-for-jobs)

## 5. Check what survives deletion

In this local setup, the Mac's `workspaces/kind-data/sample/` directory is visible as `/var/local/kube-agent/sample` on the kind node. The Pod uses a `hostPath` volume to mount that node directory at `/workspace`. The bytes live on the Mac. The `hostPath` is specific to this dedicated single-node setup. [Kubernetes hostPath volumes](https://kubernetes.io/docs/concepts/storage/volumes/#hostpath)

Save logs first if you want them after deletion. These commands delete the completed sample Pod and Job from the project context. The saved report and result remain readable at the Mac path above.

```bash
kubectl --context kind-kube-agent -n kube-agent delete pod \
  -l batch.kubernetes.io/job-name=sample-agent
kubectl --context kind-kube-agent -n kube-agent delete job sample-agent
```

To rerun either exercise, delete its completed Job before applying its manifest again. The sample uses one fixed workspace, so run it once at a time. For the API milestone, each task will get its own workspace.

For full cluster cleanup, `kind delete cluster --name kube-agent --kubeconfig "$KUBECONFIG"` removes the dedicated cluster and its Job and Pod state. The Mac directory and Docker image remain. Recreating the cluster requires repeating the image load and Kubernetes applies.

## Learning checkpoint

- Explain what the Job tracks and why `kubectl get pods` can show two completed Pods before `kubectl get job` shows `2/2`.
- Trace the report from `/workspace` in the agent Pod to the kind node mount and then to the Mac directory. Which part makes the report survive deleting the cluster?
