"""Runs a circuit with Qiskit's Aer simulator."""

import io
from contextlib import redirect_stderr

import openqasm3
from openqasm3 import ast
from qiskit import QuantumCircuit, transpile
from qiskit.exceptions import QiskitError
from qiskit.result import Result
from qiskit_aer import AerSimulator
from qiskit_qasm3_import import convert

from quantum_tasks.worker.circuit_error import CircuitError
from quantum_tasks.worker.program_size import measure_program

_MAX_DETAIL_LENGTH = 300


def execute_circuit(qc: str, shots: int, max_qubits: int, max_bits: int) -> dict[str, int]:
    """Return how often each outcome was measured. Raises CircuitError if `qc` is at fault."""
    program = _parse(qc)
    # Checked first, because Qiskit would create every single bit of a huge register.
    _check_size(*measure_program(program), max_qubits, max_bits)
    circuit = _build(program)
    if circuit.parameters:
        raise CircuitError("The circuit has input parameters, which are not supported")

    simulator = AerSimulator()
    result = simulator.run(transpile(circuit, simulator), shots=shots).result()
    if not result.success:
        raise RuntimeError(f"Simulation failed: {result.status}")
    try:
        counts = result.get_counts()
    except QiskitError:
        # The simulation worked, so there was simply nothing to count.
        raise CircuitError("The circuit has no measurements") from None
    if circuit.cregs and any(not circuit.find_bit(bit).registers for bit in circuit.clbits):
        # `bit a` does not belong to a register, unlike `bit[1] a`. If a circuit has
        # both kinds, get_counts silently leaves out the former.
        return _count_all_bits(result, circuit.num_clbits)
    return counts


def _count_all_bits(result: Result, num_bits: int) -> dict[str, int]:
    """Like get_counts, but with every bit and without spaces between registers."""
    raw_counts = result.data()["counts"]
    return {f"{int(value, 16):0{num_bits}b}": count for value, count in raw_counts.items()}


def _check_size(qubits: int, bits: int, max_qubits: int, max_bits: int) -> None:
    if qubits > max_qubits:
        raise CircuitError(f"The circuit has {qubits} qubits, the limit is {max_qubits}")
    if bits > max_bits:
        raise CircuitError(f"The circuit has {bits} classical bits, the limit is {max_bits}")


# These two steps are what qiskit.qasm3.loads does.


def _parse(qc: str) -> ast.Program:
    # The parser reports the position of a syntax error only on stderr.
    parser_output = io.StringIO()
    try:
        with redirect_stderr(parser_output):
            return openqasm3.parse(qc)
    except MemoryError:
        raise
    except Exception as error:
        position = parser_output.getvalue().partition("\n")[0]
        raise _invalid(position or str(error)) from None


def _build(program: ast.Program) -> QuantumCircuit:
    try:
        return convert(program)
    except MemoryError:
        raise
    except Exception as error:
        raise _invalid(str(error)) from None


def _invalid(detail: str) -> CircuitError:
    return CircuitError("Invalid QASM3", detail[:_MAX_DETAIL_LENGTH])
