"""Finds out how large a circuit is before it is built."""

from openqasm3 import ast
from openqasm3.visitor import QASMVisitor

from quantum_tasks.worker.circuit_error import CircuitError


def measure_program(program: ast.Program) -> tuple[int, int]:
    """Return the number of qubits and classical bits."""
    size = ProgramSize()
    size.visit(program)
    return max(size.declared_qubits, size.hardware_qubits), size.bits


class ProgramSize(QASMVisitor):
    """Adds up the sizes while it walks through a parsed program."""

    def __init__(self) -> None:
        self.declared_qubits = 0
        self.hardware_qubits = 0
        self.bits = 0

    def visit_QubitDeclaration(self, node: ast.QubitDeclaration) -> None:
        self.declared_qubits += _register_size(node.size)

    def visit_ClassicalDeclaration(self, node: ast.ClassicalDeclaration) -> None:
        if isinstance(node.type, ast.BitType):
            self.bits += _register_size(node.type.size)
        self.generic_visit(node)

    def visit_Identifier(self, node: ast.Identifier) -> None:
        # Hardware qubits such as `$3` are used without declaring them, and Qiskit
        # then creates all qubits up to that number.
        if node.name.startswith("$"):
            self.hardware_qubits = max(self.hardware_qubits, int(node.name[1:]) + 1)


def _register_size(size: ast.Expression | None) -> int:
    """The size of one register. None stands for a single bit."""
    # Never negative, or it could hide the size of another register.
    return 1 if size is None else max(_calculate(size), 0)


def _calculate(size: ast.Expression) -> int:
    if isinstance(size, ast.IntegerLiteral):
        return size.value
    if isinstance(size, ast.BinaryExpression):
        left, right = _calculate(size.lhs), _calculate(size.rhs)
        match size.op.name:
            case "+":
                return left + right
            case "-":
                return left - right
            case "*":
                return left * right
    raise CircuitError("A register size is not a plain number")
