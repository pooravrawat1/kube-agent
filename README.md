# kube-agent

This project spins up an AI agent in Pods that Kubernetes manages on a local Mac.

## Architecture

```mermaid
flowchart TD
    Browser[Browser UI] -->|kubectl port-forward| Service

    subgraph Cluster["kind cluster on Docker Desktop"]
        Service[Kubernetes Service] --> API[FastAPI Deployment]
        API -->|Job mode| Job[Kubernetes Job]
        Job -->|Starts| Agent[Python agent Pod]
        Workers["Worker Deployment (2 Pods)"]
    end

    API <-->|Task queue and results| Data[Shared workspace on the Mac]
    Workers <-->|Claim tasks and save results| Data
    Agent <-->|Read inputs and save results| Data
    Workers <-->|Model requests| Ollama[Ollama on macOS]
    Agent <-->|Model requests| Ollama
```

Yes. **Kubernetes keeps one API Pod and two agent worker Pods running** as long as Docker Desktop and the kind cluster are up.

An **image** is the package that contains the code and everything it needs to run. Docker builds the image, and `kind load` copies it into the Kubernetes node. When Kubernetes starts a Pod, the node starts a **container** from that image.

```text
Your Mac
├── Ollama                         runs directly on macOS
└── Docker Desktop
    └── kind Kubernetes node
        ├── API Pod                serves the web UI
        ├── Agent worker Pod       waits for tasks
        └── Agent worker Pod       waits for tasks
```

When you submit a prompt, one worker picks it up, calls Ollama, saves the result, and goes back to waiting. **The worker stays running after the task finishes.** If a worker Pod disappears, the Deployment tells Kubernetes to bring the count back to two. The old `Completed` Pods you see in the dashboard were from one-off Jobs. Their containers have already exited.

[Setup and runbooks](docs/project-guide.md)
