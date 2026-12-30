"""Checks this computer, then starts the whole system and tries it out.

    python3 start.py                 check, start everything, run a sample circuit
    python3 start.py --check         only check, change nothing
    python3 start.py --no-grafana    without the log search, which saves memory
    python3 start.py --stop          take the containers down, and keep the tasks

Needs Python 3.9 or newer and Docker. Every Python package is installed inside the containers.
"""

import argparse
import json
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
COMPOSE = ["docker", "compose", "--profile", "logging"]

GIB = 1024**3
# Docker reports a little less than the amount chosen in its settings, so 4 GB arrives as 3.8.
FULL_MEMORY = 3.5 * GIB
MINIMUM_MEMORY = 1.8 * GIB
DISK_SPACE = 10 * GIB
COMPOSE_VERSION = (2, 24)

# The setting in .env that moves a service to another port.
PORT_SETTINGS = {"api": "API_PORT", "rabbitmq": "RABBITMQ_UI_PORT", "grafana": "GRAFANA_PORT"}

INSTALL_DOCKER = {
    "Darwin": "brew install --cask docker-desktop\n"
    "or download it from https://docs.docker.com/desktop/setup/install/mac-install/",
    "Windows": "winget install --exact --id Docker.DockerDesktop\n"
    "or download it from https://docs.docker.com/desktop/setup/install/windows-install/",
    "Linux": "follow https://docs.docker.com/engine/install/",
}

SAMPLE_CIRCUIT = """OPENQASM 3.0;
include "stdgates.inc";
bit[2] c;
qubit[2] q;
h q[0];
cx q[0], q[1];
c[0] = measure q[0];
c[1] = measure q[1];
"""

LOG_QUERY = (
    '{service=~"api|relay|worker"} != "/health/" | json '
    '| line_format "{{.service}} | {{.message}} {{.task_id}}"'
)

# Ignores proxy settings, because everything it calls runs on this computer.
browser = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def main():
    parser = argparse.ArgumentParser(description="Check this computer and start the system.")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", action="store_true", help="only check, change nothing")
    action.add_argument("--stop", action="store_true", help="take down, and keep the tasks")
    parser.add_argument("--no-grafana", action="store_true", help="start without the log search")
    options = parser.parse_args()

    print("Checking this computer")
    check_docker()
    if options.stop:
        run([*COMPOSE, "down"], "The containers could not be taken down.")
        print("\nStopped. Your tasks are kept for the next start.")
        return

    low_memory = check_memory()
    grafana = not (low_memory or options.no_grafana)
    check_disk()
    ports = check_ports(grafana)
    if options.check:
        print("\nEverything is ready. Start it with: " + command())
        return

    start(grafana, low_memory)
    api = "http://localhost:{}".format(ports["api"])
    wait_for(api + "/health/ready", "the API")
    if grafana:
        wait_for("http://localhost:{}/api/health".format(ports["grafana"]), "Grafana")
    try_sample_circuit(api)
    print_links(ports, grafana)


# Checks


def check_docker():
    if shutil.which("docker") is None:
        how = INSTALL_DOCKER.get(platform.system(), INSTALL_DOCKER["Linux"])
        stop("Docker is not installed. To install it:\n" + how + "\nStart it, then try again.")

    info = output(["docker", "info", "--format", "{{.ServerVersion}}"])
    if info.returncode != 0:
        if "permission denied" in info.stderr.lower():
            stop(
                "You may not use Docker yet. Run this, log out and in again, then try again:\n"
                "sudo usermod -aG docker $USER"
            )
        linux = platform.system() == "Linux"
        how = "sudo systemctl start docker" if linux else "open Docker Desktop"
        stop(f"Docker is installed but not running. To start it: {how}\n{info.stderr.strip()}")
    passed("Docker " + info.stdout.strip() + " is running")

    version = output(["docker", "compose", "version", "--short"]).stdout.strip()
    numbers = re.search(r"(\d+)\.(\d+)", version)
    if numbers is None:
        stop("Docker Compose is missing. See https://docs.docker.com/compose/install/")
    if tuple(int(number) for number in numbers.groups()) < COMPOSE_VERSION:
        stop("Docker Compose " + version + " is too old. Update Docker to get 2.24 or newer.")
    passed("Docker Compose " + version)


def check_memory():
    """Return whether there is only enough memory for a smaller system."""
    memory = int(output(["docker", "info", "--format", "{{.MemTotal}}"]).stdout)
    text = f"{memory / GIB:.1f} GB of memory for Docker"
    if memory >= FULL_MEMORY:
        passed(text)
        return False
    how = "Docker Desktop: Settings > Resources > Memory"
    if memory < MINIMUM_MEMORY:
        stop("Only " + text + ". It needs at least 2 GB, better 4 GB.\n" + how)
    warn(text + ", 4 GB is better. Using one worker and no Grafana.\n" + how)
    return True


def check_disk():
    free = shutil.disk_usage(ROOT).free
    text = f"{free / GIB:.0f} GB of free disk space"
    if free >= DISK_SPACE:
        passed(text)
    else:
        warn(text + ". The first start may need up to 10 GB.")


def check_ports(grafana):
    """Return the port of each service. Compose is asked, because .env can change them."""
    result = output([*COMPOSE, "config", "--format", "json"])
    if result.returncode != 0:
        stop("Docker Compose cannot read its configuration:\n" + result.stderr.strip())
    services = json.loads(result.stdout)["services"]
    ports = {
        name: int(service["ports"][0]["published"])
        for name, service in services.items()
        if service.get("ports") and (grafana or name != "grafana")
    }
    # The ports of a system that is already running are in use by itself.
    running = output([*COMPOSE, "ps", "--services", "--status", "running"]).stdout.split()
    taken = {name: port for name, port in ports.items() if name not in running and in_use(port)}
    if taken:
        lines = ["Another program already uses a port that is needed here:"]
        for name, port in taken.items():
            line = f"- port {port}, for {name}"
            if name in PORT_SETTINGS:
                line += ". Close that program, or add this line to the file .env: "
                line += f"{PORT_SETTINGS[name]}={port + 1}"
            lines.append(line)
        stop("\n".join(lines))
    passed("Ports are available: " + ", ".join(str(port) for port in ports.values()))
    return ports


def in_use(port):
    with socket.socket() as connection:
        connection.settimeout(1)
        return connection.connect_ex(("127.0.0.1", port)) == 0


# Starting


def start(grafana, low_memory):
    compose = COMPOSE if grafana else ["docker", "compose"]
    print("\nBuilding. The first time takes several minutes.")
    run([*compose, "build"], "The build failed. Is the internet connection working?")
    print("\nStarting")
    workers = ["--scale", "worker=1"] if low_memory else []
    run([*compose, "up", "--detach", *workers], "The containers could not be started.")


def wait_for(url, name, seconds=180):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            with browser.open(url, timeout=10):
                passed(name + " is ready")
                return
        except OSError:
            time.sleep(1)
    stop(name + " did not become ready." + logs_hint())


def try_sample_circuit(api, seconds=180):
    """Proves that every part works together, not only that each one has started."""
    print("\nRunning a sample circuit")
    body = json.dumps({"qc": SAMPLE_CIRCUIT}).encode()
    request = urllib.request.Request(
        api + "/tasks", data=body, headers={"Content-Type": "application/json"}
    )
    try:
        task_id = fetch(request)["task_id"]
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            task = fetch(api + "/tasks/" + task_id)
            if task["status"] == "completed":
                passed("Task " + task_id + " completed: " + json.dumps(task["result"]))
                return
            if task["status"] == "failed":
                stop("The sample circuit failed: " + task["message"] + logs_hint())
            time.sleep(1)
    except OSError as error:
        stop(f"The API did not answer: {error}" + logs_hint())
    stop(f"The sample circuit is still waiting after {seconds} seconds." + logs_hint())


def fetch(request):
    with browser.open(request, timeout=30) as response:
        return json.load(response)


def print_links(ports, grafana):
    print("\nEverything is running:")
    print("  Try the API     http://localhost:{}".format(ports["api"]))
    print("  RabbitMQ        http://localhost:{}  (quantum / quantum)".format(ports["rabbitmq"]))
    if grafana:
        print("  Logs (Grafana)  " + grafana_link(ports["grafana"]))
    print("\nTo stop: " + command("--stop"))


def grafana_link(port):
    """Opens Grafana with the log query already filled in."""
    source = {"type": "loki", "uid": "loki"}
    query = {"refId": "A", "datasource": source, "editorMode": "code", "expr": LOG_QUERY}
    pane = {
        "datasource": "loki",
        "queries": [{**query, "queryType": "range"}],
        "range": {"from": "now-1h", "to": "now"},
    }
    panes = json.dumps({"a": pane}, separators=(",", ":"))
    parameters = urllib.parse.urlencode(
        {"schemaVersion": 1, "orgId": 1, "panes": panes}, quote_via=urllib.parse.quote
    )
    return f"http://localhost:{port}/explore?{parameters}"


# Helpers


def output(arguments):
    """Run a command quietly. Stops with a message if it hangs."""
    try:
        return subprocess.run(
            arguments,
            cwd=ROOT,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        stop("Docker does not answer. Restart it, then try again.")


def run(arguments, problem):
    """Run a command and show what it prints."""
    if subprocess.run(arguments, cwd=ROOT).returncode != 0:
        stop(problem + " See the messages above, and docs/troubleshooting.md.")


def command(*options):
    python = "python" if platform.system() == "Windows" else "python3"
    return " ".join([python, "start.py", *options])


def logs_hint():
    return "\nTo see why: docker compose logs --tail 50 api relay worker migrate"


def passed(text):
    print("  [ok] " + text)


def warn(text):
    print("  [!!] " + text.replace("\n", "\n       "))


def stop(text):
    sys.exit("\nPROBLEM: " + text)


if __name__ == "__main__":
    if sys.version_info < (3, 9):  # noqa: UP036
        sys.exit("This needs Python 3.9 or newer. You have " + platform.python_version() + ".")
    # Keeps the order right between these messages and those of Docker.
    sys.stdout.reconfigure(line_buffering=True)
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nInterrupted. To take down what was started: " + command("--stop"))
