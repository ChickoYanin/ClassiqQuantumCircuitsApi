# Code structure

Where to find what. The [architecture document](architecture.md) explains how the parts work together.

**A good order for reading the code:** `api/routes.py`, then `repository/api_repository.py`, `relay/service.py` and
`worker/service.py`. These four files follow a task from the request to its result.

```
Assignment/
├── README.md                               start here
├── start.py                                checks the computer, starts everything, runs a sample circuit
├── docker-compose.yml                      the whole system: all services, their limits and restarts
├── docker-compose.test.yml                 PostgreSQL, RabbitMQ and a container that runs the tests
├── .env.example                            every setting with its default
├── .dockerignore                           keeps everything but the needed files out of the images
├── .gitignore
├── pyproject.toml                          package versions that are allowed, and settings of pytest and ruff
├── alembic.ini                             settings of the database migrations
├── src/
│   └── quantum_tasks/
│       ├── api/                            SERVICE: receives circuits and returns results
│       │   ├── __main__.py                 starts it: python -m quantum_tasks.api
│       │   ├── app.py                      builds the FastAPI application
│       │   ├── routes.py                   the endpoints: tasks, health check, start page
│       │   ├── errors.py                   gives every error the same format
│       │   ├── size_limit.py               refuses request bodies that are too large
│       │   └── schemas/                    request and response bodies, one per file
│       │       ├── task_request.py         POST /tasks: the circuit
│       │       ├── task_submitted.py       POST /tasks: the new task ID
│       │       ├── task_pending.py         GET /tasks/<id>: queued or running
│       │       ├── task_completed.py       GET /tasks/<id>: the result
│       │       ├── task_failed.py          GET /tasks/<id>: why it could not be run
│       │       ├── error_response.py       any error
│       │       └── health.py               health check
│       ├── relay/                          SERVICE: announces tasks on RabbitMQ
│       │   ├── __main__.py                 starts it: python -m quantum_tasks.relay
│       │   └── service.py                  empties the outbox, and rescues stuck tasks
│       ├── worker/                         SERVICE: runs the circuits
│       │   ├── __main__.py                 starts it: python -m quantum_tasks.worker
│       │   ├── service.py                  claims a task, runs it, saves the outcome or retries
│       │   ├── task_consumer.py            receives messages from the queue
│       │   ├── delivery.py                 one received message
│       │   ├── circuit_process.py          runs a circuit in a process of its own
│       │   ├── circuit.py                  reads a circuit and simulates it with Qiskit
│       │   ├── program_size.py             measures a circuit before it is built
│       │   ├── circuit_error.py            error: the circuit is faulty, so do not retry
│       │   └── execution_crash.py          error: the process broke down, so retry
│       ├── repository/                     reads and changes tasks, with one class for each part that does so
│       │   ├── repository.py               what the four classes below have in common
│       │   ├── api_repository.py           for the API: create, get
│       │   ├── worker_repository.py        for the worker: claim, renew, complete, fail, requeue
│       │   ├── relay_repository.py         for the relay: publish the outbox, sweep
│       │   ├── admin_repository.py         for the scripts in utils/
│       │   ├── statements.py               parts of SQL statements that they share
│       │   ├── task.py                     data: a task as the API sees it
│       │   ├── task_summary.py             data: a task as a developer sees it
│       │   ├── claim.py                    data: a worker's hold on a task
│       │   └── sweep_result.py             data: what a sweep did
│       ├── database/                       PostgreSQL
│       │   ├── schema.py                   the tables: tasks and outbox
│       │   ├── task_status.py              pending, running, completed, failed
│       │   ├── engine.py                   connects to the database
│       │   └── time_limited_connection.py  gives up on queries that get no answer
│       ├── messaging/                      RabbitMQ
│       │   ├── broker.py                   connects, sets up the queue, publishes
│       │   ├── confirms.py                 tracks which messages RabbitMQ has stored
│       │   └── publish_error.py            error: a message was not stored
│       ├── config/                         settings from environment variables
│       │   ├── settings.py                 shared by all services
│       │   ├── broker_settings.py          shared by the relay and the worker
│       │   ├── api_settings.py             only the API
│       │   ├── relay_settings.py           only the relay
│       │   └── worker_settings.py          only the worker, such as qubit and time limits
│       └── runtime/                        what running services have in common
│           ├── service_loop.py             works until told to stop, and carries on after errors
│           ├── logging.py                  sets up the logs
│           └── json_formatter.py           writes each log entry as one line of JSON
├── migrations/                             creates and updates the database tables
│   ├── env.py                              starting point of Alembic, the migration tool
│   ├── script.py.mako                      template for new migrations
│   └── versions/
│       └── 0001_create_tables.py           the first and only migration so far
├── utils/                                  scripts for developers
│   ├── list_tasks.py                       shows tasks
│   ├── clear_tasks.py                      deletes tasks
│   ├── update_task.py                      requeues a task or marks it as failed
│   └── common.py                           what the scripts have in common
├── tests/
│   ├── unit/                               need neither a database nor a queue
│   │   ├── test_api.py                     checking requests, and error responses
│   │   ├── test_broker.py                  what is logged about connections
│   │   ├── test_circuit.py                 running circuits, and refusing faulty or huge ones
│   │   ├── test_circuit_process.py         endless and killed circuits
│   │   ├── test_config.py                  required and invalid settings
│   │   ├── test_confirms.py                confirmed and lost messages
│   │   └── test_logging.py                 the log format
│   ├── integration/                        one component at a time, with a real PostgreSQL and RabbitMQ
│   │   ├── conftest.py                     connections and empty tables for the tests
│   │   ├── test_api.py                     submitting tasks and fetching results
│   │   ├── test_db.py                      the time limit for queries
│   │   ├── test_relay.py                   announcing and rescuing tasks
│   │   ├── test_repository.py              every change of a task's state
│   │   ├── test_utils.py                   the scripts in utils/
│   │   └── test_worker.py                  results, retries, time limit, lost leases
│   ├── stack/                              the whole system in Docker, including crashes
│   │   ├── compose.yaml                    shorter waiting times for these tests
│   │   └── test_stack.py                   killed workers, and outages of database and queue
│   ├── all_repositories.py                 the four repository classes in one
│   ├── circuits.py                         example circuits
│   └── compose_stack.py                    starts, breaks and inspects the system for tests/stack
├── docker/
│   ├── api.Dockerfile                      image of the API, also used by migrations and utils
│   ├── relay.Dockerfile                    image of the relay
│   ├── worker.Dockerfile                   image of the worker, which includes Qiskit
│   ├── tests.Dockerfile                    image for running the tests
│   └── logging/                            optional log search with Grafana
│       ├── config.alloy                    Alloy collects the logs
│       ├── loki.yaml                       Loki stores them
│       └── grafana-datasource.yaml         connects Grafana to Loki
├── requirements/                           exact package versions, one file per image
│   ├── api.txt
│   ├── relay.txt
│   ├── worker.txt
│   └── tests.txt
└── docs/
    ├── architecture.md                     how it works, failures, limits and alternatives
    ├── api.md                              every request and response
    ├── troubleshooting.md                  common problems
    ├── code-structure.md                   this file
    └── flow.svg                            the drawing in the README
```

`__init__.py` files are left out. They only mark a folder as a package, and list what other code may import from it.

## Who uses what

| | `api/` | `relay/` | `worker/` | `utils/` |
|---|---|---|---|---|
| `repository/`, `database/`, `config/` | yes | yes | yes | yes |
| `messaging/` | no | yes | yes | no |
| `runtime/` | logging only | yes | yes | no |

The three services never import each other. They communicate only through PostgreSQL and RabbitMQ.
