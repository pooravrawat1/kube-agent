"""Claim queued tasks and run the same agent CLI used by Jobs."""

import fcntl
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from agent import log
from task_queue import active_worker, attempt_directory, read_records, save_record


AGENT = Path(__file__).with_name("agent.py")
ATTEMPT_TIMEOUT = 150
MAX_ATTEMPTS = 2


def execute_agent(workspace, prompt, output, lock_fd):
    # Keep the claim held by the child even if the worker process dies first.
    return subprocess.run(
        [sys.executable, str(AGENT), "--workspace", str(workspace), "--", prompt],
        stdout=output, stderr=subprocess.STDOUT, timeout=ATTEMPT_TIMEOUT,
        pass_fds=(lock_fd,),
    ).returncode


def run_next(data_root, worker_name, execute=execute_agent):
    """Claim and finish at most one task while holding the local inference slot."""
    metadata = data_root / "task-metadata"
    workspaces = data_root / "tasks"
    metadata.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (metadata / ".worker-slot.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False

        record = min((item for item in read_records(metadata) if active_worker(item)),
                     key=lambda item: item["created_at"], default=None)
        if record is None:
            return False

        attempts = record["attempts"]
        if record["status"] == "Running":
            attempts[-1].update(status="Failed", reason="WorkerInterrupted")
            if len(attempts) >= MAX_ATTEMPTS:
                record.update(status="Failed", reason="WorkerInterrupted", result_ready=False)
                save_record(metadata, record)
                log("task_finished", task_id=record["id"], status="Failed", reason="WorkerInterrupted")
                return True

        attempt = {"number": len(attempts) + 1, "pod": worker_name, "status": "Running"}
        attempts.append(attempt)
        record.update(status="Running", reason=None, result_ready=False)
        save_record(metadata, record)
        log("task_claimed", task_id=record["id"], attempt=attempt["number"], worker=worker_name)

        directory = attempt_directory(workspaces, record["id"], attempt["number"])
        workspace = directory / "workspace"
        exit_code = None
        result_ready = False
        try:
            workspace.mkdir(mode=0o700, parents=True)
            shutil.copyfile(workspaces / record["id"] / "sample.csv", workspace / "sample.csv")
            with (directory / "agent.log").open("wb") as output:
                exit_code = execute(workspace, record["prompt"], output, lock.fileno())
            result_ready = (workspace / "result.json").is_file()
            if exit_code != 0:
                status, reason = "Failed", "AgentExit"
            elif not result_ready:
                status, reason = "Failed", "ResultMissing"
            else:
                status, reason = "Succeeded", None
        except subprocess.TimeoutExpired:
            status, reason = "Failed", "DeadlineExceeded"
        except OSError as error:
            status, reason = "Failed", "WorkerError"
            log("task_worker_error", task_id=record["id"], error=str(error))

        attempt.update(status=status, reason=reason, exit_code=exit_code)
        record.update(status=status, reason=reason, result_ready=result_ready)
        save_record(metadata, record)
        log("task_finished", task_id=record["id"], status=status, reason=reason)
        return True


def main():
    data_root = Path(os.environ.get("KUBE_AGENT_DATA_ROOT", "/data"))
    worker_name = socket.gethostname()
    log("worker_ready", worker=worker_name)
    while True:
        if not run_next(data_root, worker_name):
            time.sleep(1)


if __name__ == "__main__":
    main()
