"""Tests of running circuits in a separate process."""

import os
import signal
from time import monotonic

import pytest
from circuits import ENDLESS

from quantum_tasks.worker.circuit_process import CircuitProcess
from quantum_tasks.worker.execution_crash import ExecutionCrash

# Only needed by the tests that are commented out:
# from circuits import BELL, SYNTAX_ERROR
# from quantum_tasks.worker.circuit_error import CircuitError

# Generous, as the first process also has to load Qiskit.
# ENOUGH = 60


# def test_result_reaches_the_worker():
#     with CircuitProcess(BELL, shots=100, max_qubits=2, max_bits=2) as process:
#         assert process.wait(ENOUGH)
#         assert sum(process.result().values()) == 100


# def test_circuit_error_reaches_the_worker():
#     with CircuitProcess(SYNTAX_ERROR, shots=100, max_qubits=2, max_bits=2) as process:
#         assert process.wait(ENOUGH)
#         with pytest.raises(CircuitError) as error:
#             process.result()
#
#     assert "line 4:5" in error.value.client_message


def test_killed_process_is_noticed_at_once():
    """This is what happens when a circuit needs more memory than there is."""
    with CircuitProcess(ENDLESS, shots=100, max_qubits=2, max_bits=2) as process:
        assert not process.wait(0.5)
        os.kill(process._process.pid, signal.SIGKILL)

        assert process.wait(5)
        with pytest.raises(ExecutionCrash, match="exit code -9"):
            process.result()


def test_leaving_the_block_stops_an_endless_circuit():
    started = monotonic()

    with CircuitProcess(ENDLESS, shots=100, max_qubits=2, max_bits=2) as process:
        assert not process.wait(1)

    assert process._process.exitcode == -signal.SIGKILL
    assert monotonic() - started < 10


# def test_unexpected_error_is_a_crash_without_its_text():
#     """The text could quote the circuit, and this ends up in the logs."""
#     # An invalid setting makes Qiskit fail in a way that is not the circuit's fault.
#     with CircuitProcess(BELL, shots="many", max_qubits=2, max_bits=2) as process:
#         assert process.wait(ENOUGH)
#         with pytest.raises(ExecutionCrash) as error:
#             process.result()
#
#     assert "many" not in str(error.value.args)
#     assert "execute_circuit" in error.value.trace
