# API reference

Every response is JSON.

## Swagger page

Open <http://localhost:8000> to try the API in a browser. It forwards to `/docs`. The page loads its scripts from the
internet, so it stays empty without a connection; the API itself does not need one. The machine-readable description
is at `/openapi.json`.

## POST /tasks

Submits a circuit. The body has one field, `qc`: the circuit in QASM3 format.

| Code | Meaning | Body |
|---|---|---|
| 202 | Accepted and safely stored | `{"task_id": "<id>", "message": "Task submitted successfully."}` |
| 413 | The request is larger than 1 MB | `{"status": "error", "message": "..."}` |
| 422 | `qc` is missing, empty or not text | the same |
| 503 | The database is unavailable. Nothing was accepted, so try again later | the same |

A circuit that is not valid QASM3 is still accepted here. The problem is reported when you fetch the result.

## GET /tasks/{task_id}

| Code | Meaning | Body |
|---|---|---|
| 200 | Waiting or running | `{"status": "pending", "message": "Task is still in progress."}` |
| 200 | Done | `{"status": "completed", "result": {"00": 510, "11": 514}}` |
| 200 | The circuit could not be run | `{"status": "failed", "message": "<reason>"}` |
| 404 | No task has this ID | `{"status": "error", "message": "Task not found."}` |
| 503 | The database is unavailable. The task is not affected | `{"status": "error", "message": "..."}` |

`failed` and the HTTP codes are additions; the assignment defines the other bodies, which are matched exactly.

### Reading the result

The result counts how often each outcome was measured in 1024 runs. As usual in Qiskit, the first bit is on the
**right**, and registers are separated by a space. If a circuit has single bits (`bit a`) as well as registers
(`bit[2] b`), all bits are shown without spaces.

### Why a circuit fails

- It is not valid QASM3. The message gives the line and column if they are known.
- It measures nothing, has input parameters, or has more than 24 qubits or 1000 classical bits.
- It ran for more than 5 minutes.
- It crashed 3 times, for example because it needed too much memory.

## Health checks

| Path | Answers `{"status": "ok"}` if |
|---|---|
| `GET /health/live` | the API is running |
| `GET /health/ready` | the API can also reach the database |

## Example: sending a circuit from Qiskit

Needs `pip install qiskit` on your machine.

```python
import json
import time
from urllib.request import Request, urlopen

from qiskit import QuantumCircuit, qasm3

API = "http://localhost:8000/tasks"

qc = QuantumCircuit(2, 2)
qc.h(0)
qc.cx(0, 1)
qc.measure([0, 1], [0, 1])

body = json.dumps({"qc": qasm3.dumps(qc)}).encode()
request = Request(API, data=body, headers={"Content-Type": "application/json"})
task_id = json.load(urlopen(request))["task_id"]

while (task := json.load(urlopen(f"{API}/{task_id}")))["status"] == "pending":
    time.sleep(0.5)
print(task)
```
