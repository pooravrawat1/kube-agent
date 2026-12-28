# Milestone 3 · Run the agent in a container

**Status:** Verified on this Mac with Docker Desktop 4.103.0 and Docker Engine 29.10.2. The ARM64 container reached Ollama through `host.docker.internal`, and the sample report remained on macOS after the container was removed. [Observed results](learning-journal.md#milestone-3--container)

The [Dockerfile](../Dockerfile) packages the agent and optional worker runner with the official Python 3.12 slim image. The agent uses the standard library, so there are no packages to install with `pip`. The image defaults to UID and GID `10001`, launches the same CLI as Milestone 2, and writes to `/workspace`. The task, inputs, and Ollama address are supplied at runtime. [Official Python image](https://hub.docker.com/_/python)

An image holds the runtime and code. A container is one running instance of that image. A bind mount maps a Mac folder into the container, so files written there can still be read from the Mac after the container is removed. [Docker bind mounts](https://docs.docker.com/engine/storage/bind-mounts/)

## 1. Install and start Docker Desktop

Download Docker Desktop for **Mac with Apple silicon**, open the DMG, drag Docker into Applications, and launch it. Complete the first launch setup, wait for the engine to start, and run `docker version`. Both the Client and Server sections should appear. We'll use this engine for kind in the next milestone. [Docker Desktop installation](https://docs.docker.com/desktop/setup/install/mac-install/)

If your shell cannot find `docker` or `docker-credential-desktop`, add Docker Desktop's CLI directory for that shell session with `export PATH="$HOME/.docker/bin:$PATH"`. Docker Desktop installed both binaries there on this Mac. [Docker CLI installation locations](https://docs.docker.com/desktop/setup/install/mac-permission-requirements/#installing-symlinks)

## 2. Build and inspect the image

```bash
docker context show
docker --context desktop-linux build --platform linux/arm64 --tag kube-agent:dev .
docker --context desktop-linux image inspect --format '{{.Os}}/{{.Architecture}} {{.Config.User}}' kube-agent:dev
```

Run from the repository root and confirm the context points to the local Docker Desktop engine before building. The inspection should show `linux/arm64 10001:10001`.

## 3. Test access to Ollama from inside the container

```bash
docker --context desktop-linux run --rm --entrypoint python kube-agent:dev -c \
  'from urllib.request import ProxyHandler, build_opener; print(build_opener(ProxyHandler({})).open("http://host.docker.internal:11434/api/version", timeout=5).read().decode())'
```

`127.0.0.1` inside the container points to its own loopback interface. Docker Desktop provides `host.docker.internal` for reaching services on the Mac. The probe returned the Ollama version with its existing loopback binding. [Docker Desktop host networking guide](https://docs.docker.com/desktop/features/networking/networking-how-tos/#connect-a-container-to-a-service-on-the-host)

## 4. Run the same sample and check persistence

```bash
mkdir -p workspaces
agent_container_workspace=$(mktemp -d "$PWD/workspaces/container.XXXXXX")
cp examples/sample.csv "$agent_container_workspace/sample.csv"
docker --context desktop-linux run --rm \
  --user "$(id -u):$(id -g)" \
  --mount "type=bind,source=$agent_container_workspace,target=/workspace" \
  --env OLLAMA_URL=http://host.docker.internal:11434 \
  kube-agent:dev \
  'Analyze sample.csv with analyze_csv. Write report.md with a Markdown table whose columns are Column, Count, Sum, Mean, Min, Max, in that order. Include one row per numeric column and copy the numbers from the tool.'
cat "$agent_container_workspace/report.md"
cat "$agent_container_workspace/result.json"
```

`--user` runs the sample with the Mac user's numeric UID and GID to match the owner of the private bind mount. `--rm` removes the stopped container. Check that the files are still readable from the host path and compare the report against the [expected values](02-python-agent.md#run-the-sample-task).

## Debugging exercise and checkpoint

Run the version probe once with `127.0.0.1` inside the container and once with `host.docker.internal`. If both fail, probe `http://127.0.0.1:11434/api/version` directly on the Mac to see whether Ollama is running. Record each result in the [learning journal](learning-journal.md). If Ollama responds from the Mac only, investigate the Docker network path before considering any host binding change.

Explain where Ollama runs, where the agent runs, and where the report lives. The same distinction will matter when kind adds Kubernetes nodes.
