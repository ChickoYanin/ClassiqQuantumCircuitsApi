# Quantum Circuit API

An API that runs quantum circuits in the background. You submit a circuit in QASM3 format and get a task ID,
then use that ID to fetch the measured counts.

Central promise: **Once you have a task ID, the task ends as `completed` or `failed`, even if any container
crashes along the way.**

![The path of a task: client, API, PostgreSQL, relay, RabbitMQ, workers, and the result back to the client](docs/flow.svg)

- [Quick start](#quick-start)
- [Using the API](#using-the-api)
- [Packages to install](#packages-to-install)
- [Design decisions](#design-decisions)
- [Operating](#operating)
- [Monitoring](#monitoring)
- [Tests](#tests)
- [Limitations and next steps](#limitations-and-next-steps)

More detail: [architecture](docs/architecture.md), [API reference](docs/api.md),
[troubleshooting](docs/troubleshooting.md), [code structure](docs/code-structure.md).

## Quick start

You need [Docker](https://docs.docker.com/get-started/get-docker/) with Compose 2.24 or newer, about 4 GB of memory for
Docker (so a computer with about 8 GB), and 10 GB of free disk space. Python packages such as FastAPI and Qiskit are
installed inside the containers, not on your computer.

**The easy way** needs Python 3.9 or newer, but no packages. From this folder (on Windows, use `python`):

```bash
python3 start.py
```

It checks your computer and says what to do if something is missing. Then it starts everything, including Grafana, runs a
sample circuit and prints the links. The first time takes several minutes.

| Option | What it does |
|---|---|
| `--check` | Only checks your computer |
| `--no-grafana` | Starts without the log search, which saves up to about 1 GB of memory |
| `--stop` | Takes down the containers and keeps your tasks |

**With Docker alone**, and without Grafana:

```bash
docker compose up --build
```

The API is ready when this prints `{"status":"ok"}`:

```bash
curl http://localhost:8000/health/ready
```

Then open <http://localhost:8000> in a browser. It shows the Swagger page, where you can try the API with an example
circuit already filled in.

### Stopping it

If the logs are filling your terminal, press `Ctrl+C` first. Then take down the containers:

```bash
docker compose down
```

Your tasks are kept and are there again after the next start. Other ways to stop:

| Goal | Command |
|---|---|
| Pause, and continue later with `docker compose start` | `docker compose stop` |
| Take down the containers, including Grafana if you started it | `docker compose --profile logging down` |
| Also **delete all tasks** and stored logs | `docker compose --profile logging down --volumes` |
| Remove everything, including the images built for this project | `docker compose --profile logging down --volumes --rmi local` |

`docker compose ps --all` shows what is left.

## Using the API

The easiest way is the Swagger page at <http://localhost:8000>. The same from the command line:

Submit a circuit. This one is the example from the assignment:

```bash
curl -X POST http://localhost:8000/tasks -H 'Content-Type: application/json' -d '{"qc": "OPENQASM 3.0;\ninclude \"stdgates.inc\";\nbit[2] c;\nqubit[2] q;\nh q[0];\ncx q[0], q[1];\nc[0] = measure q[0];\nc[1] = measure q[1];\n"}'
```

```json
{"task_id": "7eac5519-5e70-4924-9c0e-a815b03c9904", "message": "Task submitted successfully."}
```

Fetch the result with your own task ID:

```bash
curl http://localhost:8000/tasks/<task_id>
```

| State | Response |
|---|---|
| Waiting or running | `{"status": "pending", "message": "Task is still in progress."}` |
| Done | `{"status": "completed", "result": {"00": 510, "11": 514}}` |
| The circuit could not be run | `{"status": "failed", "message": "Invalid QASM3: line 4:5 ..."}` |
| Unknown ID | 404 `{"status": "error", "message": "Task not found."}` |

The [API reference](docs/api.md) lists every response and
shows how to send a circuit from Qiskit.

## Packages to install

**With Docker, nothing else.** The images install every Python package.

**Without Docker,** you need Python 3.13 or newer, a running PostgreSQL and RabbitMQ, and these packages:

```bash
pip install -e ".[api,relay,worker,dev]"
```

| Package | Purpose | Used by |
|---|---|---|
| `sqlalchemy` | Database access | all |
| `psycopg[binary]` | PostgreSQL driver | all |
| `alembic` | Creates and updates the database tables | all (run once, before the others) |
| `pydantic-settings` | Reads settings from environment variables | all |
| `fastapi` | Web framework | API |
| `uvicorn[standard]` | Web server | API |
| `pika` | RabbitMQ client | relay, worker |
| `openqasm3[parser]` | Reads QASM3 text | worker |
| `qiskit` | Circuits | worker |
| `qiskit-aer` | Circuit simulator | worker |
| `qiskit-qasm3-import` | Turns QASM3 into Qiskit circuits | worker |
| `pytest` | Runs the tests | development |
| `httpx2` | Lets the tests call the API | development |
| `ruff` | Checks and formats the code | development |

`pyproject.toml` holds the versions that are allowed, and `requirements/*.txt` the exact versions in the containers.
To run the components, set `DATABASE_URL` and `RABBITMQ_URL` as shown in [.env.example](.env.example), then start each
of the last three in a terminal of its own:

```bash
alembic upgrade head
python -m quantum_tasks.api
python -m quantum_tasks.relay
python -m quantum_tasks.worker
```

## Design decisions

The [architecture document](docs/architecture.md) explains these in full, with every failure that is covered.

- **PostgreSQL holds every task; RabbitMQ only distributes work.** Messages carry nothing but a task ID, so losing one,
  or receiving one twice, can neither lose nor corrupt a task.
- **An outbox connects the two.** The API saves the task and a note to announce it in one transaction. The relay sends
  the announcement, and repeats it until RabbitMQ confirms. Without this, a crash between saving and sending
  would lose the task. It also means that submissions still work while RabbitMQ is down.
- **Leases detect dead workers.** A worker must keep renewing its claim on a task. If it stops, another worker takes
  over, and the old one can no longer save a result.
- **Each circuit runs in a process of its own.** An endless circuit, a crash or a lack of memory ends that process
  and not the worker.
- **Retries are only for problems that may pass.** A crash gets up to 3 attempts. A faulty circuit fails at once.

**Is RabbitMQ necessary?** Not at this load: PostgreSQL alone could serve as the queue, with two containers fewer. I chose
RabbitMQ to show an architecture whose queue can grow separately from its database. The price is the outbox and
the relay.

## Operating

**Settings.** Everything has a default. To change something, copy `.env.example` to `.env` and edit it.

**More workers.** Each one runs one circuit at a time and may use up to 1 GB of memory:

```bash
docker compose up --detach --scale worker=4
```

**Scripts for developers:**

```bash
docker compose run --rm utils python -m utils.list_tasks
docker compose run --rm utils python -m utils.clear_tasks --status failed
docker compose run --rm utils python -m utils.update_task <task_id> --requeue
docker compose run --rm utils python -m utils.update_task <task_id> --fail "Not needed any more."
```

## Monitoring

### Logs

Every line is JSON, and every step of a task carries its `task_id`. Circuits and passwords are never logged. This
shows the story of one task, sorted by time:

```bash
docker compose logs api relay worker | grep '"task_id": "<task_id>"' | sort -t '"' -k 4,4
```

### Grafana

**Searching logs in Grafana** is optional. It needs up to about 1 GB more memory:

```bash
docker compose --profile logging up --build
```

Then open <http://localhost:3000/explore> and search for a task:
`{service=~"api|relay|worker"} | json | task_id="<task_id>"`

### Queue

RabbitMQ's management page is at <http://localhost:15672> (user `quantum`, password `quantum`).

### Database

To start only PostgreSQL, create its tables and open a SQL prompt (`\dt` lists the tables, `\q` leaves):

```bash
docker compose up --detach --wait postgres
docker compose run --rm migrate
docker compose exec postgres psql -U quantum -d quantum_tasks
```

To connect with pgAdmin or a similar program, first open a port. It is closed by default, because the system itself does
not need it. Create the file `docker-compose.override.yml` next to `docker-compose.yml`:

```yaml
services:
  postgres:
    ports:
      - 127.0.0.1:5433:5432
```

Run the first command above again; Docker Compose finds the file by itself. Then connect to host `localhost`, port `5433`,
database `quantum_tasks`, with user `quantum` and password `quantum`. As a connection string:
`postgresql://quantum:quantum@localhost:5433/quantum_tasks`

## Tests

The most important tests are active: the behaviour that the assignment asks for, and that no accepted task is lost.
Tests of finer details are commented out to keep the suite short to read. They can be uncommented at any time.

Both commands use containers and data of their own, so they do not touch a running system.

**Lint, unit and integration tests** need only Docker, and take about a minute after the first build:

```bash
docker compose -f docker-compose.test.yml run --build --rm tests
docker compose -f docker-compose.test.yml down
```

**Stack tests** start the whole system, then kill workers, PostgreSQL and RabbitMQ and check that no task is
lost. They take a few minutes, and need `pytest` on your machine because they control Docker:

```bash
pip install pytest
pytest tests/stack
```

## Limitations and next steps

- **No login, encryption or rate limits.** All ports are therefore reachable from this machine only, and the default
  passwords are for development.
- **One PostgreSQL and one RabbitMQ.** If PostgreSQL's disk is destroyed, its tasks are lost. Production needs
  replication and backups.
- **Sending a request twice creates two tasks.** An idempotency key chosen by the client would prevent that.
- **Tasks are kept forever.** Old ones should be deleted after some time.
- **No metrics or alerts yet**, for example on queue length and failure rate.

## Project layout

The main folders. The [code structure](docs/code-structure.md) lists every file and what it does.

```
start.py             checks the computer and starts everything
src/quantum_tasks/
  api/               receives circuits and returns results
  relay/             announces tasks, and rescues those that got stuck
  worker/            runs the circuits
  repository/        reads and changes tasks
  database/          PostgreSQL: tables and connection
  messaging/         RabbitMQ: connection and publishing
  config/            settings
  runtime/           logging, and the loop that keeps a service running
migrations/          database tables
docker/              Dockerfiles, and the settings of the logging services
requirements/        exact package versions
tests/               unit/, integration/ and stack/
utils/               scripts for developers
docs/                more documentation
```
