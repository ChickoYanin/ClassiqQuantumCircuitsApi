"""Runs a circuit in a process of its own.

This way a circuit can be stopped at any moment, and one that crashes or uses up
the memory does not take the worker with it.
"""

import multiprocessing
import os
import signal
import traceback
from multiprocessing.connection import Connection
from typing import Self

from quantum_tasks.worker.circuit_error import CircuitError
from quantum_tasks.worker.execution_crash import ExecutionCrash

# Children are copies of a helper process that has already loaded Qiskit, which
# takes seconds. Copying the worker itself is unsafe, because it has threads.
_processes = multiprocessing.get_context("forkserver")
# Children also import the worker's main module, so that is loaded in advance too.
_processes.set_forkserver_preload(["quantum_tasks.worker.circuit", "quantum_tasks.worker.__main__"])


def warm_up() -> None:
    """Load Qiskit now. Otherwise the first task's lease might expire meanwhile."""
    process = _processes.Process(target=_do_nothing)
    process.start()
    process.join()


def _do_nothing() -> None:
    pass


class CircuitProcess:
    """Starts at once. Leaving the `with` block stops the process if it still runs."""

    def __init__(self, qc: str, shots: int, max_qubits: int, max_bits: int) -> None:
        self._receiver, sender = _processes.Pipe(duplex=False)
        self._process = _processes.Process(
            target=_run, args=(sender, qc, shots, max_qubits, max_bits), daemon=True
        )
        self._process.start()
        # Only the child may hold the sending end, so that its death is noticed.
        sender.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_) -> None:
        self._process.kill()
        self._process.join()
        self._receiver.close()

    def wait(self, seconds: float) -> bool:
        """Wait for the process to finish or die. Returns whether it has."""
        return self._receiver.poll(max(seconds, 0))

    def result(self) -> dict[str, int]:
        """Raises CircuitError or ExecutionCrash if there is no result."""
        try:
            outcome = self._receiver.recv()
        except EOFError:
            self._process.join()
            raise ExecutionCrash(f"Process died with exit code {self._process.exitcode}") from None
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _run(sender: Connection, qc: str, shots: int, max_qubits: int, max_bits: int) -> None:
    # Ctrl+C reaches every process, but stopping is up to the worker.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    # Libraries may print parts of the circuit, which must not reach the logs.
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, 1)
    os.dup2(nowhere, 2)

    try:
        # Imported here, so that the worker itself never has to load Qiskit.
        from quantum_tasks.worker.circuit import execute_circuit

        outcome = execute_circuit(qc, shots, max_qubits, max_bits)
    except CircuitError as error:
        outcome = error
    except Exception as error:
        trace = "".join(traceback.format_tb(error.__traceback__))
        outcome = ExecutionCrash(type(error).__name__, trace)
    sender.send(outcome)
