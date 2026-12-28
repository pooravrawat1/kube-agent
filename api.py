"""Local HTTP entry point for the task API."""

import os
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Path as RoutePath
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
from kubernetes.config.config_exception import ConfigException
from pydantic import BaseModel, ConfigDict, Field
from urllib3.exceptions import HTTPError

from task_service import TaskService


app = FastAPI(title="kube-agent")
PROJECT = Path(__file__).parent
WEB = PROJECT / "web"
TASK_ID = Annotated[str, RoutePath(pattern=r"^[a-f0-9]{32}$")]
app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")


class TaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    prompt: str = Field(min_length=1, max_length=2000, pattern=r"^[^\x00]+$")


def get_task_service():
    data_root = Path(os.environ.get("KUBE_AGENT_DATA_ROOT", PROJECT / "workspaces" / "kind-data"))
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
        yield TaskService(data_root, client.BatchV1Api(api_client), client.CoreV1Api(api_client))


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
