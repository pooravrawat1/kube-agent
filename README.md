# kube-agent

A project for learning Kubernetes by building a local AI agent platform. The goal is to submit a task, run it as a Kubernetes Job, and inspect its logs and saved results while Ollama runs on macOS.

The Python agent runs locally, in an ARM64 Docker container, and as a Kubernetes Job in kind. It uses `qwen3:8b` through Ollama on macOS and saves the report to a mounted workspace. The next milestone is to submit Jobs through a task API.

- [Task checklist](docs/task.md) shows the current task and the remaining work in order.
- [Project guide](docs/project-guide.md) covers the architecture, prerequisites, and milestone plan.
- [Milestone 1 runbook](docs/01-local-model.md) walks through setup, smoke checks, and troubleshooting.
- [Milestone 2 runbook](docs/02-python-agent.md) shows how to run the agent, inspect reports and logs, and reproduce a connection failure.
- [Milestone 3 runbook](docs/03-container.md) covers building the image, reaching Ollama from a container, and checking saved output.
- [Milestone 4 runbook](docs/04-kubernetes-job.md) covers the kind cluster, the agent Job, and the two-Pod exercise.
- [Milestone 5 runbook](docs/05-task-api.md) shows how to submit a task from the local FastAPI app and inspect its Job, logs, and result.
- [Learning journal](docs/learning-journal.md) records commands and observations from this machine.
