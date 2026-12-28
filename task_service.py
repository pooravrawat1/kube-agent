"""Task workspaces and the Kubernetes calls behind the local API."""

import fcntl
import shutil
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from kubernetes.client.exceptions import ApiException
from urllib3.exceptions import HTTPError

from task_jobs import MANAGED_SELECTOR, NAMESPACE, TASK_LABEL, build_task_job
from task_queue import (
    JOB_EXECUTOR, MAX_QUEUED_TASKS, WORKER_EXECUTOR, active_worker, attempt_directory,
    read_json, read_log_tail, read_records, save_record,
)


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


def workload_job(job):
    condition = terminal_condition(job)
    status = job.status
    active = (status.active or 0) if status else 0
    return {
        "uid": job.metadata.uid, "name": job.metadata.name,
        "created_at": job.metadata.creation_timestamp,
        "status": TERMINAL_STATES[condition.type] if condition else ("Running" if active else "Pending"),
        "reason": condition.reason if condition else None,
        "succeeded": (status.succeeded or 0) if status else 0,
        "failed": (status.failed or 0) if status else 0,
        "completions": job.spec.completions if job.spec else None,
    }


def workload_pod(pod):
    status = pod.status
    metadata = pod.metadata
    owner = next((ref for ref in metadata.owner_references or [] if ref.controller), None)
    containers = {item.name: item for item in (status.container_statuses or [])} if status else {}
    details = []
    for container in pod.spec.containers if pod.spec else []:
        observed = containers.get(container.name)
        state = observed.state if observed else None
        view = {"name": container.name, "image": container.image, "ready": bool(observed and observed.ready),
                "restarts": observed.restart_count if observed else 0, "state": "Waiting"}
        if state and state.terminated:
            view.update(state="Terminated", reason=state.terminated.reason, exit_code=state.terminated.exit_code)
        elif state and state.running:
            view["state"] = "Running"
        elif state and state.waiting:
            view["reason"] = state.waiting.reason
        details.append(view)
    return {
        "uid": metadata.uid, "name": metadata.name, "created_at": metadata.creation_timestamp,
        "phase": (status.phase or "Unknown") if status else "Unknown",
        "reason": status.reason if status else None,
        "node": pod.spec.node_name if pod.spec else None,
        "owner": {"kind": owner.kind, "name": owner.name, "uid": owner.uid} if owner else None,
        "containers": details,
    }


class TaskService:
    def __init__(self, data_root, jobs, pods, executor=JOB_EXECUTOR):
        if executor not in {JOB_EXECUTOR, WORKER_EXECUTOR}:
            raise ValueError("KUBE_AGENT_EXECUTOR must be 'job' or 'workers'")
        self.workspaces = data_root / "tasks"
        self.metadata = data_root / "task-metadata"
        self.jobs = jobs
        self.pods = pods
        self.executor = executor

    def _record(self, task_id):
        record = read_json(self.metadata / f"{task_id}.json")
        if record is None:
            raise HTTPException(404, "Task not found")
        return record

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
            records = read_records(self.metadata)
            queued = sum(active_worker(record) for record in records)
            if self.executor == JOB_EXECUTOR and queued:
                raise HTTPException(409, "Wait for the worker queue to finish before submitting a Job")
            if self.executor == WORKER_EXECUTOR and queued >= MAX_QUEUED_TASKS:
                raise HTTPException(409, "The worker queue is full")
            for record in records:
                if record.get("submission") != "submitting":
                    continue
                if record["job_name"] in jobs:
                    record["submission"] = "submitted"
                    save_record(self.metadata, record)
                elif not (self.workspaces / record["id"] / "result.json").exists():
                    raise HTTPException(409, {"message": "A previous submission is unconfirmed",
                                              "task_id": record["id"]})

            task_id = uuid4().hex
            workspace = self.workspaces / task_id
            workspace.mkdir(parents=True, mode=0o700)
            shutil.copyfile(SAMPLE_CSV, workspace / "sample.csv")
            record = {"id": task_id, "prompt": prompt, "executor": self.executor,
                      "created_at": datetime.now(timezone.utc).isoformat()}
            if self.executor == WORKER_EXECUTOR:
                record.update(job_name=None, status="Pending", reason=None, attempts=[], result_ready=False)
                save_record(self.metadata, record)
                return self._view(record, None, [])

            body = build_task_job(task_id, prompt)
            record.update(job_name=body["metadata"]["name"], submission="submitting")
            save_record(self.metadata, record)
            try:
                job = self.jobs.create_namespaced_job(namespace=NAMESPACE, body=body,
                                                      _request_timeout=REQUEST_TIMEOUT)
            except (ApiException, HTTPError, OSError) as error:
                if isinstance(error, ApiException) and error.status in REJECTED_CREATE_CODES:
                    record["submission"] = "rejected"
                    save_record(self.metadata, record)
                raise HTTPException(503, {"message": "Kubernetes did not confirm task submission",
                                          "task_id": task_id}) from error
            record["submission"] = "submitted"
            save_record(self.metadata, record)
            return self._view(record, job, [])

    def _pods(self, selector=None):
        return self.pods.list_namespaced_pod(
            namespace=NAMESPACE, label_selector=selector, _request_timeout=REQUEST_TIMEOUT,
        ).items

    def list_workloads(self):
        jobs = self.jobs.list_namespaced_job(namespace=NAMESPACE, _request_timeout=REQUEST_TIMEOUT).items
        return {"namespace": NAMESPACE, "jobs": [workload_job(job) for job in jobs],
                "pods": [workload_pod(pod) for pod in self._pods()]}

    def _read_pod_log(self, name, container):
        return self.pods.read_namespaced_pod_log(
            name=name, namespace=NAMESPACE, container=container,
            tail_lines=200, limit_bytes=64 * 1024, _request_timeout=REQUEST_TIMEOUT,
        )

    def get_workload_log(self, name, container):
        try:
            output = self._read_pod_log(name, container)
        except ApiException as error:
            if error.status == 404:
                raise HTTPException(404, "Pod no longer exists") from error
            if error.status != 400:
                raise
            output = None
        return {"name": name, "container": container, "log": output}

    def _view(self, record, job, pods):
        view = {key: value for key, value in record.items() if key not in {"submission", "result_ready", "attempts"}}
        if record.get("executor") == WORKER_EXECUTOR:
            attempts = record["attempts"]
            return {**view, "source": "worker", "pod": None,
                    "worker_name": attempts[-1]["pod"] if attempts else None}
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
        records = read_records(self.metadata)
        if not records:
            return []
        jobs = {}
        if any(record.get("job_name") for record in records):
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
        if record.get("executor") == WORKER_EXECUTOR:
            return self._view(record, None, [])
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
        record = self._record(task_id)
        logs = []
        if record.get("executor") == WORKER_EXECUTOR:
            for attempt in record["attempts"]:
                directory = attempt_directory(self.workspaces, task_id, attempt["number"])
                logs.append({"name": attempt["pod"], "attempt": attempt["number"],
                             "status": attempt["status"], "reason": attempt.get("reason"),
                             "exit_code": attempt.get("exit_code"),
                             "log": read_log_tail(directory / "agent.log")})
            return {"id": task_id, "pods": logs}

        for pod in sorted(self._pods(f"{TASK_LABEL}={task_id}"), key=pod_order):
            details = pod_details(pod)
            try:
                output = self._read_pod_log(pod.metadata.name, "agent")
            except ApiException as error:
                if error.status not in {400, 404}:
                    raise
                output = None
            logs.append({**details, "log": output})
        return {"id": task_id, "pods": logs}

    def get_result(self, task_id):
        record = self._record(task_id)
        workspace = self.workspaces / task_id
        if record.get("executor") == WORKER_EXECUTOR:
            if not record["result_ready"]:
                raise HTTPException(409, "The worker has not saved a result for this task")
            attempt = record["attempts"][-1]["number"]
            workspace = attempt_directory(self.workspaces, task_id, attempt) / "workspace"
        result = read_json(workspace / "result.json")
        if result is None:
            raise HTTPException(409, "The agent has not written a result yet")
        try:
            report = (workspace / "report.md").read_text(encoding="utf-8")
        except FileNotFoundError:
            report = None
        return {"id": task_id, "result": result, "report": report}
