# Architecture

## Components

```
 client ──▶ api ──▶ postgres ──▶ relay ──▶ rabbitmq ──▶ worker × N
                    tasks +      sends      task IDs     └─ one process per circuit
                    outbox       messages                      │
                       ▲                                       │
                       └────── claim / renew lease / result ───┘
```

| Service | Job |
|---|---|
| `api` | Stores new tasks and returns their state. Only talks to PostgreSQL |
| `postgres` | The source of truth for every task, its state and its result |
| `relay` | Announces waiting tasks on RabbitMQ, and rescues tasks that got stuck |
| `rabbitmq` | Hands task IDs to workers that are free |
| `worker` | Runs circuits and saves the results. Two by default |
| `migrate` | Creates or updates the tables at startup, then exits |

## The life of a task

```
pending ──claim──▶ running ──success──▶ completed
   ▲                  │
   │                  ├──faulty circuit, time limit─────▶ failed
   └──attempts left───┴──crash, no attempts left────────▶ failed
```

The API shows `running` as `pending`, because the assignment has one status for "not finished yet".

1. **Submit.** The API adds a row to `tasks` and one to `outbox` in a single transaction, then replies.
2. **Announce.** The relay sends the task's ID to a durable queue, and deletes the outbox row only after RabbitMQ has
   confirmed it. If the relay crashes in between, the ID is sent twice, which step 3 makes harmless.
3. **Claim.** A worker takes one message and claims the task, but only if it is still `pending`. It gets a lease of 30
   seconds and a random token. If the claim fails, the message was a duplicate and is ignored.
4. **Run.** The circuit runs in a process of its own, for at most 5 minutes, while the worker renews the lease every
   10 seconds.
5. **Finish.** The result is saved only if the token is still the current one. The message is acknowledged after that.
6. **Sweep.** Every 10 seconds the relay looks for tasks that nothing is working on. Tasks with an expired lease are
   queued again, or fail after 3 attempts. Tasks that have been pending for over 10 minutes are announced again.

A crash can cause a circuit to be simulated twice, but only one result is ever stored.

**Why a lease, if RabbitMQ delivers unacknowledged messages again?** RabbitMQ does so when a connection drops, which does
not prove that the worker is dead. With the lease, PostgreSQL alone decides who owns a task.

## What happens when something breaks

| Failure | Outcome |
|---|---|
| API stops before saving | The client gets an error and no ID, so nothing was accepted |
| API stops after saving, before replying | The task still runs. If the client tries again, there are two tasks |
| Relay stops | Tasks wait in the outbox until it is back. Submitting still works |
| RabbitMQ is down or refuses messages | The same. The relay tries again at least every 10 seconds |
| RabbitMQ loses all its messages | The sweep announces the tasks again after 10 minutes |
| Worker is killed while running a task | The lease expires and another worker starts over, within about 40 seconds |
| Worker is stopped normally | It has 20 seconds to finish. Otherwise it gives the task back, which costs no attempt |
| Circuit runs forever | It is stopped after 5 minutes and the task fails |
| Circuit needs too much memory | Its process is killed. The task fails after 3 attempts |
| PostgreSQL hangs | Queries give up after 10 seconds. The API answers 503, and workers and the relay try again |
| PostgreSQL restarts | The API answers 503 meanwhile. Saved tasks are kept, and all services reconnect |
| PostgreSQL's disk is destroyed | **Tasks are lost.** Production needs replication and backups |

## Alternatives considered

| Option | For | Against |
|---|---|---|
| PostgreSQL only | Fewest containers. Saving and queueing are one step | Every worker polls the database, which limits growth |
| **PostgreSQL and RabbitMQ** (chosen) | The queue scales separately. Work is pushed to free workers | Two systems to keep in step, hence the outbox and the relay |
| Celery and Redis | Least code for the queue, widely known | Can lose tasks with its default settings, and reports unknown IDs as pending |

**Why are faulty circuits accepted first and rejected later?** Reading an untrusted circuit can be slow, so the worker does it.
This also keeps Qiskit out of the API's image. The cost is that a syntax error shows up only when the result is fetched.

## Limits

| Limit | Default | Setting |
|---|---|---|
| Size of a request | 1 MB | `MAX_REQUEST_BYTES` |
| Qubits per circuit | 24, which takes about 256 MB | `MAX_QUBITS` |
| Classical bits per circuit | 1000, which keeps results small | `MAX_CLASSICAL_BITS` |
| Running time per circuit | 5 minutes, at most 20 | `EXECUTION_TIMEOUT_SECONDS` |
| Attempts after crashes | 3 | `MAX_ATTEMPTS` |
| Memory | 1 GB per worker, 512 MB for the API | `mem_limit` in `docker-compose.yml` |
| Wait for a database query | 10 seconds | `QUERY_LIMIT_SECONDS` in `database/time_limited_connection.py` |

Each additional qubit doubles the memory that a circuit needs, so raise `MAX_QUBITS` together with the memory limit.
