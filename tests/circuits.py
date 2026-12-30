"""Circuits used by several tests."""

_HEADER = 'OPENQASM 3.0;\ninclude "stdgates.inc";\n'

# The example from the assignment: always 00 or 11, about half of the time each.
BELL = _HEADER + "bit[2] c;\nqubit[2] q;\nh q[0];\ncx q[0], q[1];\nc = measure q;\n"
ENDLESS = _HEADER + "bit c;\nqubit q;\nx q;\nc = measure q;\nwhile (c) { c = measure q; }\n"
# Runs for several seconds, so that a test can interrupt it.
LONG = (
    _HEADER
    + "bit[24] c;\nqubit[24] q;\n"
    + "".join(
        f"rx(0.{layer}) q[{i}];\nh q[{i}];\ncx q[{i}], q[{(i + 1) % 24}];\n"
        for layer in (1, 2, 3)
        for i in range(24)
    )
    + "c = measure q;\n"
)
SYNTAX_ERROR = _HEADER + "qubit[2] q;\nh q[0;\n"
NO_MEASUREMENTS = _HEADER + "bit c;\nqubit q;\nh q;\n"
INPUT_PARAMETER = _HEADER + "input float a;\nbit c;\nqubit q;\nrx(a) q;\nc = measure q;\n"
# Always measures a = 1, b[0] = 0 and b[1] = 1.
_MEASURE_A_AND_B = """bit[2] b;
qubit[2] q;
x q[0];
a{} = measure q[0];
b[0] = measure q[1];
b[1] = measure q[0];
"""
TWO_REGISTERS = _HEADER + "bit[1] a;\n" + _MEASURE_A_AND_B.format("[0]")
BIT_AND_REGISTER = _HEADER + "bit a;\n" + _MEASURE_A_AND_B.format("")
