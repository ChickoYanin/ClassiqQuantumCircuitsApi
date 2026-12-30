# Troubleshooting

`python3 start.py --check` looks for common problems on your computer: Docker, memory, disk space and ports.

Then look at the state of the services, and at the logs of the ones that matter:

```bash
docker compose ps --all
docker compose logs --tail 50 api relay worker migrate
```

`migrate` should have exited with code 0. Everything else should be running.

| Problem | Likely cause and solution |
|---|---|
| `port is already allocated` | Another program uses port 8000, 15672 or 3000. Set `API_PORT`, `RABBITMQ_UI_PORT` or `GRAFANA_PORT` in `.env` |
| Compose rejects `env_file` or `required` | Compose is older than 2.24. Update Docker |
| `password authentication failed` after changing a password | Passwords are set only when the data is first created. Change it back, or delete all data with `docker compose down --volumes` |
| pgAdmin says `Connection refused` | PostgreSQL's port is closed by default. Open it as shown under [Operating it](../README.md#operating-it), then check that `docker compose ps` shows port 5433 |
| A task stays `pending` | See below |
| A task failed with "internal error" | Its process crashed 3 times, usually because it needed more than the worker's 1 GB of memory. The log has the reason |
| The API answers 503 | It cannot reach PostgreSQL. Look at `docker compose logs postgres` |
| Everything is slow | Docker may be short of memory. Give it 4 GB or more, or start fewer workers with `--scale worker=1` |

## A task stays pending

Follow the task through the logs:

```bash
docker compose logs api relay worker | grep '"task_id": "<task_id>"' | sort -t '"' -k 4,4
```

| Last message | Meaning |
|---|---|
| `Task submitted` | The relay has not announced it yet. Check that `relay` runs and can reach RabbitMQ |
| `Task published` | It is waiting for a free worker. Check that `worker` runs, or add more workers |
| `Task claimed` | It is running. Large circuits can take minutes |
| `Task will be retried` | Its process crashed. It starts again after a few seconds |
| `Could not claim the task, retrying` | The worker cannot reach PostgreSQL. It keeps the task and tries again |

To run a task again from the start, or to give up on it:

```bash
docker compose run --rm utils python -m utils.update_task <task_id> --requeue
docker compose run --rm utils python -m utils.update_task <task_id> --fail "reason"
```

## Starting from scratch

This deletes all tasks and results:

```bash
docker compose down --volumes
docker compose up --build
```
