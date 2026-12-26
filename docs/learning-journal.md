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

Prepared a Python 3.12 Dockerfile with a non-root runtime user and a build context limited to the two Python modules. All nine Python tests still pass. `docker version` returned `command not found`, so the image build, host connectivity test, and mounted report check are pending Docker Desktop setup. See the [container runbook](03-container.md).
