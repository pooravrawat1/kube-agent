# kube-agent

This project spins up an AI agent in Pods that Kubernetes manages on a local Mac.

## Architecture

```mermaid
flowchart TD
    Browser[Browser UI] -->|kubectl port-forward| Service

    subgraph Cluster["kind cluster on Docker Desktop"]
        Service[Kubernetes Service] --> API[FastAPI Deployment]
        API -->|Creates and inspects| Job[Kubernetes Job]
        Job -->|Starts| Agent[Python agent Pod]
    end

    Agent <-->|Model requests| Ollama[Ollama on macOS]
    API <-->|Task metadata and results| Data[Shared workspace on the Mac]
    Agent <-->|Task input and output| Data
```

kind runs the local Kubernetes cluster, and Ollama runs directly on macOS to use the Mac's GPU. The browser reaches FastAPI through a port-forward. FastAPI creates a Job for each prompt, and Kubernetes starts a Pod to run the agent. The agent calls Ollama and saves its output to a shared folder on the Mac. The report stays available through the API and on disk after the Pod exits.

[Setup and runbooks](docs/project-guide.md)
