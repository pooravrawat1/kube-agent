import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import Mock

from fastapi.testclient import TestClient
from kubernetes import client
from kubernetes.client.exceptions import ApiException
from urllib3.exceptions import ReadTimeoutError

from api import app, get_task_service
from task_jobs import MANAGED_SELECTOR, MANAGED_LABEL, MANAGER, TASK_LABEL
from task_service import TaskService


def job_object(name, condition=None):
    return client.V1Job(
        metadata=client.V1ObjectMeta(name=name),
        status=client.V1JobStatus(conditions=[condition] if condition else []),
    )


def pod_object(task_id, phase, name="attempt-1", terminated=None):
    containers = []
    if terminated is not None:
        code, reason = terminated
        containers.append(client.V1ContainerStatus(
            name="agent", image="kube-agent:dev", image_id="test-image", ready=False, restart_count=0,
            state=client.V1ContainerState(terminated=client.V1ContainerStateTerminated(
                exit_code=code, reason=reason,
            )),
        ))
    return client.V1Pod(
        metadata=client.V1ObjectMeta(name=name, labels={TASK_LABEL: task_id}),
        status=client.V1PodStatus(phase=phase, container_statuses=containers),
    )


class TaskAPITests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.jobs = Mock(spec=client.BatchV1Api)
        self.pods = Mock(spec=client.CoreV1Api)
        self.jobs.list_namespaced_job.return_value = client.V1JobList(items=[])
        self.jobs.create_namespaced_job.side_effect = lambda **args: job_object(args["body"]["metadata"]["name"])
        self.pods.list_namespaced_pod.return_value = client.V1PodList(items=[])
        service = TaskService(self.root, self.jobs, self.pods)
        app.dependency_overrides[get_task_service] = lambda: service
        self.addCleanup(app.dependency_overrides.clear)
        self.http = TestClient(app)
        self.addCleanup(self.http.close)

    def submit(self):
        return self.http.post("/tasks", json={"prompt": "Analyze sample.csv and write report.md."})

    def test_health_does_not_initialize_kubernetes(self):
        blocked = Mock(side_effect=AssertionError("Health invoked Kubernetes"))
        app.dependency_overrides[get_task_service] = blocked
        response = self.http.get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
        blocked.assert_not_called()

    def test_submission_creates_controlled_job_and_separate_workspace(self):
        response = self.submit()
        self.assertEqual(response.status_code, 201, response.text)
        task = response.json()
        task_id = task["id"]
        request = self.jobs.create_namespaced_job.call_args.kwargs
        self.assertEqual(request["namespace"], "kube-agent")
        job = request["body"]
        self.assertEqual(job["metadata"]["name"], f"task-{task_id}")
        self.assertEqual(job["metadata"]["labels"], {MANAGED_LABEL: MANAGER, TASK_LABEL: task_id})
        self.assertEqual(job["spec"]["activeDeadlineSeconds"], 150)
        template = job["spec"]["template"]
        self.assertEqual(template["metadata"]["labels"][TASK_LABEL], task_id)
        self.assertIs(template["spec"]["automountServiceAccountToken"], False)
        agent = template["spec"]["containers"][0]
        self.assertEqual(agent["image"], "kube-agent:dev")
        self.assertEqual(agent["args"], [task["prompt"]])
        self.assertEqual(template["spec"]["volumes"][0]["hostPath"]["path"],
                         f"/var/local/kube-agent/tasks/{task_id}")
        self.assertEqual(task["status"], "Pending")
        self.assertEqual(self.jobs.list_namespaced_job.call_args.kwargs["label_selector"], MANAGED_SELECTOR)
        self.assertTrue((self.root / "tasks" / task_id / "sample.csv").is_file())
        record = json.loads((self.root / "task-metadata" / f"{task_id}.json").read_text())
        self.assertEqual(record["submission"], "submitted")

    def test_only_plain_task_prompts_are_accepted(self):
        for payload in ({"prompt": " "}, {"prompt": "hello\x00world"}, {"prompt": "x" * 2001},
                        {"prompt": "Analyze CSV", "image": "another-image"}):
            with self.subTest(payload=payload):
                self.assertEqual(self.http.post("/tasks", json=payload).status_code, 422)
        self.jobs.create_namespaced_job.assert_not_called()

    def test_rejects_extra_submissions_until_the_active_job_is_terminal(self):
        task = self.submit().json()
        self.jobs.list_namespaced_job.return_value.items = [job_object(task["job_name"])]
        self.assertEqual(self.submit().status_code, 409)
        self.jobs.create_namespaced_job.assert_called_once()
        condition = client.V1JobCondition(type="Complete", status="True")
        self.jobs.list_namespaced_job.return_value.items = [job_object(task["job_name"], condition)]
        response = self.submit()
        self.assertEqual(response.status_code, 201)
        self.assertNotEqual(response.json()["id"], task["id"])

    def test_two_simultaneous_submissions_cannot_both_create_a_job(self):
        creating = Event()
        release = Event()

        def slow_create(**request):
            creating.set()
            if not release.wait(5):
                raise AssertionError("Test did not release Job creation")
            return job_object(request["body"]["metadata"]["name"])

        self.jobs.create_namespaced_job.side_effect = slow_create
        with ThreadPoolExecutor(max_workers=1) as executor:
            first = executor.submit(self.submit)
            try:
                self.assertTrue(creating.wait(3), "First submission did not reach Kubernetes")
                response = self.submit()
                self.assertEqual(response.status_code, 409)
                self.assertIn("submission is in progress", response.json()["detail"])
            finally:
                release.set()
            self.assertEqual(first.result(timeout=3).status_code, 201)
        self.jobs.create_namespaced_job.assert_called_once()

    def test_unconfirmed_submission_reserves_its_workspace_and_active_slot(self):
        self.jobs.create_namespaced_job.side_effect = ReadTimeoutError(None, "/jobs", "test timeout")
        response = self.submit()
        self.assertEqual(response.status_code, 503)
        task_id = response.json()["detail"]["task_id"]
        self.assertTrue((self.root / "tasks" / task_id / "sample.csv").is_file())
        self.assertEqual(self.http.get("/tasks").json()[0]["reason"], "SubmissionUnconfirmed")
        self.assertEqual(self.submit().status_code, 409)
        self.jobs.create_namespaced_job.assert_called_once()

    def test_explicitly_rejected_job_does_not_keep_the_active_slot_busy(self):
        self.jobs.create_namespaced_job.side_effect = ApiException(status=403)
        response = self.submit()
        self.assertEqual(response.status_code, 503)
        task_id = response.json()["detail"]["task_id"]
        self.jobs.read_namespaced_job.side_effect = ApiException(status=404)
        self.assertEqual(self.http.get(f"/tasks/{task_id}").json()["reason"], "SubmissionRejected")
        self.jobs.create_namespaced_job.side_effect = lambda **args: job_object(args["body"]["metadata"]["name"])
        self.assertEqual(self.submit().status_code, 201)

    def test_job_conditions_take_precedence_over_pod_exit(self):
        task = self.submit().json()
        task_id = task["id"]
        url = f"/tasks/{task_id}"
        self.jobs.read_namespaced_job.return_value = job_object(task["job_name"])
        self.assertEqual(self.http.get(url).json()["status"], "Pending")
        self.pods.list_namespaced_pod.return_value.items = [pod_object(task_id, "Running")]
        self.assertEqual(self.http.get(url).json()["status"], "Running")
        self.pods.list_namespaced_pod.return_value.items = [pod_object(task_id, "Succeeded", terminated=(0, "Completed"))]
        self.assertEqual(self.http.get(url).json()["status"], "Running")
        self.jobs.read_namespaced_job.return_value.status.conditions = [client.V1JobCondition(type="Complete", status="True")]
        self.assertEqual(self.http.get(url).json()["status"], "Succeeded")

        self.pods.list_namespaced_pod.return_value.items = [pod_object(task_id, "Failed", terminated=(137, "OOMKilled"))]
        self.jobs.read_namespaced_job.return_value.status.conditions = []
        self.assertEqual(self.http.get(url).json()["status"], "Pending")
        self.jobs.read_namespaced_job.return_value.status.conditions = [client.V1JobCondition(
            type="Failed", status="True", reason="BackoffLimitExceeded",
        )]
        status = self.http.get(url).json()
        self.assertEqual((status["status"], status["reason"]), ("Failed", "BackoffLimitExceeded"))
        self.assertEqual((status["pod"]["reason"], status["pod"]["exit_code"]), ("OOMKilled", 137))

    def test_logs_keep_both_attempts_and_results_survive_job_deletion(self):
        task = self.submit().json()
        task_id = task["id"]
        url = f"/tasks/{task_id}"
        self.assertEqual(self.http.get(f"{url}/result").status_code, 409)
        self.pods.list_namespaced_pod.return_value.items = [
            pod_object(task_id, "Failed", name="attempt-1", terminated=(1, "Error")),
            pod_object(task_id, "Succeeded", name="attempt-2", terminated=(0, "Completed")),
        ]
        self.pods.read_namespaced_pod_log.side_effect = ["first attempt", "second attempt"]
        self.assertEqual([pod["log"] for pod in self.http.get(f"{url}/logs").json()["pods"]],
                         ["first attempt", "second attempt"])
        self.assertEqual(self.pods.list_namespaced_pod.call_args.kwargs["label_selector"],
                         f"{TASK_LABEL}={task_id}")
        workspace = self.root / "tasks" / task_id
        (workspace / "result.json").write_text('{"status":"succeeded"}', encoding="utf-8")
        (workspace / "report.md").write_text("Report content", encoding="utf-8")
        self.jobs.read_namespaced_job.side_effect = ApiException(status=404)
        self.assertEqual(self.http.get(url).json()["source"], "workspace")
        result = self.http.get(f"{url}/result").json()
        self.assertEqual(result["result"], {"status": "succeeded"})
        self.assertEqual(result["report"], "Report content")


if __name__ == "__main__":
    unittest.main()
