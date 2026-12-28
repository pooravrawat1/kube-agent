"""Local HTTP entry point for the task API."""

import os
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Path as RoutePath, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
from kubernetes.config.config_exception import ConfigException
from pydantic import BaseModel, ConfigDict, Field
from urllib3.exceptions import HTTPError

from task_service import TaskService
from task_queue import JOB_EXECUTOR


app = FastAPI(title="kube-agent")
PROJECT = Path(__file__).parent
WEB = PROJECT / "web"
TASK_ID = Annotated[str, RoutePath(pattern=r"^[a-f0-9]{32}$")]
POD_NAME = Annotated[str, RoutePath(max_length=253, pattern=r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$")]
CONTAINER_NAME = Annotated[str, Query(max_length=63, pattern=r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$")]
app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")


class TaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    prompt: str = Field(min_length=1, max_length=2000, pattern=r"^[^\x00]+$")


def get_task_service():
    data_root = Path(os.environ.get("KUBE_AGENT_DATA_ROOT", PROJECT / "workspaces" / "kind-data"))
    executor = os.environ.get("KUBE_AGENT_EXECUTOR", JOB_EXECUTOR)
    if os.environ.get("KUBERNETES_SERVICE_HOST"):
        configuration = client.Configuration()
        config.load_incluster_config(client_configuration=configuration)
        api_client = client.ApiClient(configuration)
    else:
        api_client = config.new_client_from_config(
            config_file=os.environ.get("KUBE_AGENT_KUBECONFIG", str(PROJECT / "workspaces" / "kind-kubeconfig")),
            context=os.environ.get("KUBE_AGENT_CONTEXT", "kind-kube-agent"),
            persist_config=False,
        )
    with api_client:
        yield TaskService(data_root, client.BatchV1Api(api_client), client.CoreV1Api(api_client), executor)


TASKS = Annotated[TaskService, Depends(get_task_service)]


@app.exception_handler(ApiException)
@app.exception_handler(ConfigException)
@app.exception_handler(HTTPError)
async def kubernetes_error(request, error):
    detail = {"message": "Kubernetes is unavailable or rejected the request"}
    if isinstance(error, ApiException):
        detail["kubernetes_status"] = error.status
    return JSONResponse(status_code=503, content={"detail": detail})


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(WEB / "index.html", media_type="text/html")


@app.get("/workloads", include_in_schema=False)
async def workloads_page():
    return FileResponse(WEB / "workloads.html", media_type="text/html")


@app.get("/api/workloads")
def list_workloads(tasks: TASKS):
    return tasks.list_workloads()


@app.get("/api/workloads/pods/{pod_name}/logs")
def get_workload_logs(pod_name: POD_NAME, container: CONTAINER_NAME, tasks: TASKS):
    return tasks.get_workload_log(pod_name, container)


@app.post("/tasks", status_code=201)
def submit_task(request: TaskRequest, tasks: TASKS):
    return tasks.submit(request.prompt)


@app.get("/tasks")
def list_tasks(tasks: TASKS):
    return tasks.list_tasks()


@app.get("/tasks/{task_id}")
def get_task(task_id: TASK_ID, tasks: TASKS):
    return tasks.get_task(task_id)


@app.get("/tasks/{task_id}/logs")
def get_task_logs(task_id: TASK_ID, tasks: TASKS):
    return tasks.get_logs(task_id)


@app.get("/tasks/{task_id}/result")
def get_task_result(task_id: TASK_ID, tasks: TASKS):
    return tasks.get_result(task_id)
