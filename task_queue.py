"""File records shared by the API and the local agent workers."""

import json
from pathlib import Path
from tempfile import NamedTemporaryFile


JOB_EXECUTOR = "job"
WORKER_EXECUTOR = "workers"
ACTIVE_WORKER_STATES = {"Pending", "Running"}
MAX_QUEUED_TASKS = 16


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def read_records(directory):
    return [record for path in directory.glob("*.json") if (record := read_json(path)) is not None]


def save_record(directory, record):
    destination = directory / f"{record['id']}.json"
    with NamedTemporaryFile(mode="w", dir=directory, encoding="utf-8", delete=False) as file:
        temporary = Path(file.name)
        try:
            json.dump(record, file)
            file.close()
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)


def active_worker(record):
    return record.get("executor") == WORKER_EXECUTOR and record["status"] in ACTIVE_WORKER_STATES


def attempt_directory(workspaces, task_id, attempt_number):
    return workspaces / task_id / "attempts" / str(attempt_number)


def read_log_tail(path):
    limit = 64 * 1024
    try:
        with path.open("rb") as stream:
            size = stream.seek(0, 2)
            stream.seek(max(0, size - limit))
            return stream.read(limit).decode("utf-8", errors="replace")
    except FileNotFoundError:
        return None
