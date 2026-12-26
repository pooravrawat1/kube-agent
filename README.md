# kube-agent

A project for learning Kubernetes by building a local AI agent platform. The goal is to submit a task, run it as a Kubernetes Job, and inspect its logs and saved results while Ollama runs on macOS.

The local Python agent is working. It uses `qwen3:8b` through Ollama to select workspace tools and write a report from synthetic CSV data. The next milestone is to run the same agent in a container.

- [Task checklist](docs/task.md) shows the current task and the remaining work in order.
- [Project guide](docs/project-guide.md) covers the architecture, prerequisites, and milestone plan.
- [Milestone 1 runbook](docs/01-local-model.md) walks through setup, smoke checks, and troubleshooting.
- [Milestone 2 runbook](docs/02-python-agent.md) shows how to run the agent, inspect reports and logs, and reproduce a connection failure.
- [Milestone 3 runbook](docs/03-container.md) covers building the image, reaching Ollama from a container, and checking saved output.
- [Learning journal](docs/learning-journal.md) records commands and observations from this machine.
