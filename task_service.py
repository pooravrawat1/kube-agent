"""Task workspaces and the Kubernetes calls behind the local API."""

import fcntl
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from fastapi import HTTPException
from kubernetes.client.exceptions import ApiException
from urllib3.exceptions import HTTPError

from task_jobs import MANAGED_SELECTOR, NAMESPACE, TASK_LABEL, build_task_job


SAMPLE_CSV = Path(__file__).with_name("examples") / "sample.csv"
REQUEST_TIMEOUT = (3, 10)
REJECTED_CREATE_CODES = {400, 401, 403, 404, 405, 413, 415, 422, 429}
TERMINAL_STATES = {"Complete": "Succeeded", "Failed": "Failed"}


def terminal_condition(job):
    if job is not None and job.status is not None:
        return next((condition for condition in job.status.conditions or []
                     if condition.status == "True" and condition.type in TERMINAL_STATES), None)


def pod_order(pod):
    return str(pod.metadata.creation_timestamp or ""), pod.metadata.name


def pod_details(pod):
    status = pod.status
    details = {"name": pod.metadata.name, "phase": status.phase if status else None}
    containers = status.container_statuses if status else []
    agent = next((container for container in containers or [] if container.name == "agent"), None)
    state = agent.state if agent else None
    if state and state.terminated:
        details["reason"] = state.terminated.reason
        details["exit_code"] = state.terminated.exit_code
    elif state and state.waiting:
        details["reason"] = state.waiting.reason
    return details


def job_status(job, pods):
    condition = terminal_condition(job)
    latest = max(pods, key=pod_order, default=None)
    attempt = pod_details(latest) if latest else None
    if condition:
        return {"status": TERMINAL_STATES[condition.type], "reason": condition.reason,
                "pod": attempt}
    # A successful Pod can finish just before the controller updates its Job.
    status = "Running" if attempt and attempt["phase"] in {"Running", "Succeeded"} else "Pending"
    return {"status": status, "reason": attempt.get("reason") if attempt else None,
            "pod": attempt}


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


class TaskService:
    def __init__(self, data_root, jobs, pods):
        self.workspaces = data_root / "tasks"
        self.metadata = data_root / "task-metadata"
        self.jobs = jobs
        self.pods = pods

    def _save_record(self, record):
        destination = self.metadata / f"{record['id']}.json"
        with NamedTemporaryFile(mode="w", dir=self.metadata, encoding="utf-8", delete=False) as file:
            temporary = Path(file.name)
            try:
                json.dump(record, file)
                file.close()
                temporary.replace(destination)
            finally:
                temporary.unlink(missing_ok=True)

    def _record(self, task_id):
        record = read_json(self.metadata / f"{task_id}.json")
        if record is None:
            raise HTTPException(404, "Task not found")
        return record

    def _records(self):
        return [read_json(path) for path in self.metadata.glob("*.json")]

    def _managed_jobs(self):
        return self.jobs.list_namespaced_job(
            namespace=NAMESPACE, label_selector=MANAGED_SELECTOR, _request_timeout=REQUEST_TIMEOUT,
        ).items

    def submit(self, prompt):
        self.metadata.mkdir(parents=True, mode=0o700, exist_ok=True)
        with (self.metadata / ".submit.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise HTTPException(409, "A task submission is in progress") from error

            jobs = {job.metadata.name: job for job in self._managed_jobs()}
            if any(terminal_condition(job) is None for job in jobs.values()):
                raise HTTPException(409, "An agent task is already active")
            for record in self._records():
                if record["submission"] != "submitting":
                    continue
                if record["job_name"] in jobs:
                    record["submission"] = "submitted"
                    self._save_record(record)
                elif not (self.workspaces / record["id"] / "result.json").exists():
                    raise HTTPException(409, {"message": "A previous submission is unconfirmed",
                                              "task_id": record["id"]})

            task_id = uuid4().hex
            body = build_task_job(task_id, prompt)
            workspace = self.workspaces / task_id
            workspace.mkdir(parents=True, mode=0o700)
            shutil.copyfile(SAMPLE_CSV, workspace / "sample.csv")
            record = {"id": task_id, "prompt": prompt, "job_name": body["metadata"]["name"],
                      "created_at": datetime.now(timezone.utc).isoformat(), "submission": "submitting"}
            self._save_record(record)
            try:
                job = self.jobs.create_namespaced_job(namespace=NAMESPACE, body=body,
                                                      _request_timeout=REQUEST_TIMEOUT)
            except (ApiException, HTTPError, OSError) as error:
                if isinstance(error, ApiException) and error.status in REJECTED_CREATE_CODES:
                    record["submission"] = "rejected"
                    self._save_record(record)
                raise HTTPException(503, {"message": "Kubernetes did not confirm task submission",
                                          "task_id": task_id}) from error
            record["submission"] = "submitted"
            self._save_record(record)
            return self._view(record, job, [])

    def _pods(self, selector):
        return self.pods.list_namespaced_pod(
            namespace=NAMESPACE, label_selector=selector, _request_timeout=REQUEST_TIMEOUT,
        ).items

    def _view(self, record, job, pods):
        view = {key: value for key, value in record.items() if key != "submission"}
        if job is not None:
            return {**view, **job_status(job, pods), "source": "kubernetes"}

        result = read_json(self.workspaces / record["id"] / "result.json")
        if result and result.get("status") in {"succeeded", "failed"}:
            return {**view, "status": result["status"].capitalize(), "reason": "SavedResult",
                    "source": "workspace", "pod": None}
        status, reason = {
            "submitted": ("Failed", "JobMissing"),
            "submitting": ("Pending", "SubmissionUnconfirmed"),
            "rejected": ("Failed", "SubmissionRejected"),
        }[record["submission"]]
        return {**view, "status": status, "reason": reason, "source": "metadata", "pod": None}

    def list_tasks(self):
        records = self._records()
        if not records:
            return []
        jobs = {job.metadata.name: job for job in self._managed_jobs()}
        pods_by_task = {}
        if jobs:
            for pod in self._pods(MANAGED_SELECTOR):
                task_id = (pod.metadata.labels or {}).get(TASK_LABEL)
                pods_by_task.setdefault(task_id, []).append(pod)
        return [self._view(record, jobs.get(record["job_name"]), pods_by_task.get(record["id"], []))
                for record in sorted(records, key=lambda item: item["created_at"], reverse=True)]

    def get_task(self, task_id):
        record = self._record(task_id)
        try:
            job = self.jobs.read_namespaced_job(
                name=record["job_name"], namespace=NAMESPACE, _request_timeout=REQUEST_TIMEOUT,
            )
        except ApiException as error:
            if error.status != 404:
                raise
            job = None
        pods = self._pods(f"{TASK_LABEL}={task_id}") if job else []
        return self._view(record, job, pods)

    def get_logs(self, task_id):
        self._record(task_id)
        logs = []
        for pod in sorted(self._pods(f"{TASK_LABEL}={task_id}"), key=pod_order):
            details = pod_details(pod)
            try:
                output = self.pods.read_namespaced_pod_log(
                    name=pod.metadata.name, namespace=NAMESPACE, container="agent",
                    tail_lines=200, limit_bytes=64 * 1024, _request_timeout=REQUEST_TIMEOUT,
                )
            except ApiException as error:
                if error.status not in {400, 404}:
                    raise
                output = None
            logs.append({**details, "log": output})
        return {"id": task_id, "pods": logs}

    def get_result(self, task_id):
        self._record(task_id)
        workspace = self.workspaces / task_id
        result = read_json(workspace / "result.json")
        if result is None:
            raise HTTPException(409, "The agent has not written a result yet")
        try:
            report = (workspace / "report.md").read_text(encoding="utf-8")
        except FileNotFoundError:
            report = None
        return {"id": task_id, "result": result, "report": report}
