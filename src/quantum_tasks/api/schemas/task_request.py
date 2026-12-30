"""The body of POST /tasks."""

from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field
from pydantic_core import PydanticCustomError

# The circuit from the assignment, already filled in on the Swagger page.
_EXAMPLE = """OPENQASM 3.0;
include "stdgates.inc";
bit[2] c;
qubit[2] q;
h q[0];
cx q[0], q[1];
c[0] = measure q[0];
c[1] = measure q[1];
"""


def _check_circuit(qc: str) -> str:
    if not qc.strip():
        raise PydanticCustomError("blank", "Must not be empty")
    # PostgreSQL cannot store the following, although JSON allows both.
    if "\x00" in qc:
        raise PydanticCustomError("nul", "Must not contain NUL characters")
    try:
        qc.encode()
    except UnicodeEncodeError:
        raise PydanticCustomError("unicode", "Must be valid Unicode text") from None
    return qc


class TaskRequest(BaseModel):
    qc: Annotated[
        str,
        AfterValidator(_check_circuit),
        Field(description="A circuit in QASM3 format", examples=[_EXAMPLE]),
    ]
