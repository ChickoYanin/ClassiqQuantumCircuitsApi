"""Controls the Compose stack that the stack tests run against."""

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from pathlib import Path

ROOT = Path(__file__).parents[1]


class ComposeStack:
    """The real services, in a Compose project of their own.

    The project has its own containers, data and free ports, so it can run next to
    a normal `docker compose up` without touching it.
    """

    PROJECT = "quantum-tasks-stack-test"
    # These take precedence over a developer's .env.
    ENVIRONMENT = {
        "POSTGRES_PASSWORD": "quantum",
        "RABBITMQ_PASSWORD": "quantum",
        # Docker picks a free port for 0.
        "API_PORT": "0",
        "RABBITMQ_UI_PORT": "0",
    }

    def __init__(self) -> None:
        self._url = ""

    # Starting and breaking things

    def start(self) -> None:
        # A run that was aborted may have left something behind.
        self.remove()
        self.compose("up", "--build", "--detach")
        self._url = "http://" + self.compose("port", "api", "8000").strip()
        self.wait_until(lambda: self.request("GET", "/health/ready")[0] == 200, "the API is ready")

    def remove(self) -> None:
        """Delete the containers and data of this project only."""
        self.compose("down", "--volumes", "--remove-orphans")

    def compose(self, *args: str, **environment: str) -> str:
        files = ("-f", "docker-compose.yml", "-f", "tests/stack/compose.yaml")
        return _run("docker", "compose", "-p", self.PROJECT, *files, *args, **environment)

    def kill(self, *services: str) -> None:
        """End containers at once, like a crash or a power cut. They get no chance to clean up."""
        self.compose("kill", "--signal", "SIGKILL", *services)

    def kill_worker_running(self, task_id: str) -> None:
        """Kill only the worker that has this task."""
        log = self.compose("logs", "--no-color", "worker")
        [name] = {
            line.split()[0] for line in log.splitlines() if task_id in line and "claimed" in line
        }
        _run("docker", "kill", "--signal", "SIGKILL", f"{self.PROJECT}-{name}")

    # Looking inside

    def attempts(self, task_id: str) -> int:
        return int(self._sql(f"SELECT attempts FROM tasks WHERE id = '{task_id}'"))

    def is_running(self, task_id: str) -> bool:
        return self._sql(f"SELECT status FROM tasks WHERE id = '{task_id}'") == "running"

    def queued_messages(self) -> int:
        """The messages that RabbitMQ holds. The number can be a few seconds old."""
        output = self._rabbitmqctl("list_queues", "name", "messages", "--formatter", "json")
        return next((q["messages"] for q in json.loads(output) if q["name"] == "tasks"), 0)

    def purge_queue(self) -> None:
        self._rabbitmqctl("purge_queue", "tasks")

    def _sql(self, query: str) -> str:
        psql = ("psql", "-U", "quantum", "-d", "quantum_tasks", "-Atc", query)
        return self.compose("exec", "-T", "postgres", *psql).strip()

    def _rabbitmqctl(self, *args: str) -> str:
        # Not as root, see the health check in docker-compose.yml.
        user = ("--user", "rabbitmq")
        return self.compose("exec", "-T", *user, "rabbitmq", "rabbitmqctl", "-q", *args)

    # Using the API

    def request(self, method: str, path: str, body: object = None) -> tuple[int, dict]:
        """Return the status code and the body. The code is 0 if nothing answers."""
        request = urllib.request.Request(
            self._url + path,
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)
        except OSError:
            return 0, {}

    def submit(self, qc: str) -> str:
        code, body = self.request("POST", "/tasks", {"qc": qc})
        assert code == 202, (code, body)
        return body["task_id"]

    def wait_for(self, task_ids: Iterable[str], seconds: float = 120) -> list[dict]:
        """Wait until all tasks have finished, and return their final responses."""
        waiting = list(task_ids)
        finished = {}

        def all_finished() -> bool:
            for task_id in waiting:
                if task_id not in finished:
                    code, body = self.request("GET", f"/tasks/{task_id}")
                    if code == 200 and body["status"] != "pending":
                        finished[task_id] = body
            return len(finished) == len(waiting)

        try:
            self.wait_until(all_finished, "all tasks have finished", seconds)
        except TimeoutError as error:
            lost = [task_id for task_id in waiting if task_id not in finished]
            log = self.compose("logs", "--no-color", "api", "relay", "worker")
            story = [line for line in log.splitlines() if any(id_ in line for id_ in lost)]
            raise TimeoutError("\n".join([f"{error}. Not finished: {lost}", *story])) from None
        return [finished[task_id] for task_id in waiting]

    def wait_until(self, condition: Callable[[], bool], what: str, seconds: float = 60) -> None:
        deadline = time.monotonic() + seconds
        while not condition():
            if time.monotonic() > deadline:
                raise TimeoutError(f"Waited {seconds} s until {what}")
            time.sleep(0.2)


def _run(*command: str, **environment: str) -> str:
    result = subprocess.run(
        command,
        cwd=ROOT,
        env={**os.environ, **ComposeStack.ENVIRONMENT, **environment},
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"{' '.join(command)} failed:\n{result.stderr[-3000:]}")
    return result.stdout
