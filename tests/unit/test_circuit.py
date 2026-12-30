"""Tests of running circuits with the real simulator."""

from time import monotonic

import pytest
from circuits import BELL, INPUT_PARAMETER, NO_MEASUREMENTS, SYNTAX_ERROR
from qiskit import QuantumCircuit, qasm3

from quantum_tasks.worker.circuit import execute_circuit
from quantum_tasks.worker.circuit_error import CircuitError

# Only needed by the tests that are commented out:
# from circuits import BIT_AND_REGISTER, TWO_REGISTERS


def run(qc, shots=1024, max_qubits=24, max_bits=1000):
    return execute_circuit(qc, shots, max_qubits, max_bits)


def test_bell_circuit():
    """The two qubits always agree, and each outcome is about equally likely."""
    counts = run(BELL)

    assert set(counts) == {"00", "11"}
    assert sum(counts.values()) == 1024
    # Further off than this happens less than once in a billion runs.
    assert 400 < counts["00"] < 624


def test_circuit_exported_by_qiskit():
    """The way the assignment suggests that clients create the text."""
    circuit = QuantumCircuit(1, 1)
    circuit.x(0)
    circuit.measure(0, 0)

    assert run(qasm3.dumps(circuit), shots=10) == {"1": 10}


# def test_registers_are_separated_by_a_space():
#     """Qiskit's own format, with the last register first."""
#     assert run(TWO_REGISTERS, shots=10) == {"10 1": 10}


# def test_no_measured_bit_is_left_out():
#     """Qiskit would drop `a` here, because it is a single bit next to a register."""
#     assert run(BIT_AND_REGISTER, shots=10) == {"101": 10}


@pytest.mark.parametrize(
    ("qc", "message"),
    [
        (SYNTAX_ERROR, "Invalid QASM3: line 4:5 no viable alternative at input 'hq[0;'"),
        ("OPENQASM 3.0;\nqubit q;\nfoo q;", "Invalid QASM3: 3,0: gate 'foo' is not defined."),
        ("OPENQASM 2.0;\nqreg q[1];", "Invalid QASM3: program reports being unsupported"),
        (NO_MEASUREMENTS, "The circuit has no measurements."),
        (INPUT_PARAMETER, "The circuit has input parameters, which are not supported."),
        ("OPENQASM 3.0;\nqubit[25] q;", "The circuit has 25 qubits, the limit is 24."),
    ],
)
def test_faulty_circuit(qc, message):
    """The client is told what to fix."""
    with pytest.raises(CircuitError) as error:
        run(qc)

    assert error.value.client_message.startswith(message)


@pytest.mark.parametrize(
    ("declarations", "message"),
    [
        ("qubit[2000000000] q;", "The circuit has 2000000000 qubits"),
        ("qubit[2 * 1000000000] q;", "The circuit has 2000000000 qubits"),
        ("qreg q[2000000000];", "The circuit has 2000000000 qubits"),
        ("qubit[20] q; qubit[20] r;", "The circuit has 40 qubits"),
        ("bit[2000000000] c;", "The circuit has 2000000000 classical bits, the limit is 1000."),
        # Together these would be small, but the first alone is not.
        ("bit[2000000000] c; bit[1 - 2000000000] d;", "The circuit has 2000000000 classical bits"),
        ("reset $2000000000;", "The circuit has 2000000001 qubits"),
        ("bit c; c = measure $2000000000;", "The circuit has 2000000001 qubits"),
        ("qubit[4000000000 / 2] q;", "A register size is not a plain number."),
    ],
)
def test_huge_circuit_is_refused_before_it_is_built(declarations, message):
    """Building it would take minutes or use up the memory. Large results are avoided too."""
    started = monotonic()

    with pytest.raises(CircuitError) as error:
        run(f"OPENQASM 3.0;\n{declarations}")

    assert error.value.client_message.startswith(message)
    assert monotonic() - started < 2


# def test_register_size_may_be_calculated():
#     qc = "OPENQASM 3.0;\nqubit[2 * 2 - 1] q;\nbit[1 + 2] c;\nc = measure q;"
#     assert run(qc, shots=10) == {"000": 10}


# def test_hardware_qubits():
#     qc = 'OPENQASM 3.0;\ninclude "stdgates.inc";\nbit c;\nx $1;\nc = measure $1;'
#     assert run(qc, shots=10) == {"1": 10}


def test_circuit_cannot_read_files_on_the_server():
    with pytest.raises(CircuitError, match="non-stdgates imports"):
        run('OPENQASM 3.0;\ninclude "/etc/passwd";')


# def test_loggable_part_of_an_error_does_not_quote_the_circuit():
#     with pytest.raises(CircuitError) as error:
#         run(SYNTAX_ERROR)
#
#     assert error.value.summary == "Invalid QASM3"
