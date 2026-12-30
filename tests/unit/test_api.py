"""Tests of request checking and error handling, without a database."""

import pytest
from fastapi.testclient import TestClient

from quantum_tasks.api.app import create_app
from quantum_tasks.api.routes import get_repository
from quantum_tasks.config import ApiSettings

# Nothing listens on port 1, so every database call fails at once.
UNREACHABLE = "postgresql+psycopg://user:hunter2@127.0.0.1:1/tasks"
UNAVAILABLE = {
    "status": "error",
    "message": "Service temporarily unavailable. Please try again later.",
}


@pytest.fixture
def app():
    return create_app(ApiSettings(database_url=UNREACHABLE, max_request_bytes=1000))


@pytest.fixture
def client(app):
    # Return 500 responses, as a real server does, instead of raising the error here.
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("{}", "qc: Field required."),
        ('{"qc": ""}', "qc: Must not be empty."),
        ('{"qc": " \\n"}', "qc: Must not be empty."),
        ('{"qc": 5}', "qc: Input should be a valid string."),
        ('{"qc": null}', "qc: Input should be a valid string."),
        ('{"qc": "a\\u0000b"}', "qc: Must not contain NUL characters."),
        ('{"qc": "\\ud800"}', "qc: Must be valid Unicode text."),
    ],
)
def test_invalid_circuit_is_rejected(client, body, message):
    """The caller learns what is wrong, and the database is never reached."""
    response = client.post("/tasks", content=body, headers={"Content-Type": "application/json"})

    assert response.status_code == 422
    assert response.json() == {"status": "error", "message": message}


# @pytest.mark.parametrize("body", ["", "not json", "[]"])
# def test_malformed_body_is_rejected(client, body):
#     response = client.post("/tasks", content=body, headers={"Content-Type": "application/json"})
#
#     assert response.status_code == 422
#     assert response.json()["status"] == "error"


def test_large_body_is_rejected(client):
    """Protects the API's memory and the database from huge uploads."""
    response = client.post("/tasks", json={"qc": "x" * 1000})

    assert response.status_code == 413
    assert response.json() == {"status": "error", "message": "Request body is too large."}


# def test_large_body_is_rejected_without_a_declared_length(client):
#     """A chunked upload does not announce its size, so the limit counts what arrives."""
#     response = client.post("/tasks", content=(b"x" * 100 for _ in range(20)))
#
#     assert response.status_code == 413


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/tasks"),
        ("GET", "/tasks/00000000-0000-0000-0000-000000000000"),
        ("GET", "/health/ready"),
    ],
)
def test_database_outage_gives_503(client, method, path):
    """Above all, a submission that was not stored must not look accepted."""
    body = {"qc": "circuit"} if method == "POST" else None

    response = client.request(method, path, json=body)

    assert response.status_code == 503
    assert response.json() == UNAVAILABLE


# def test_live_does_not_depend_on_the_database(client):
#     """Otherwise a database outage would make Docker consider the API broken too."""
#     response = client.get("/health/live")
#
#     assert response.status_code == 200
#     assert response.json() == {"status": "ok"}


def test_unexpected_error_hides_the_details(app, client):
    """Details go to the logs, not to the caller."""

    def broken():
        raise RuntimeError("internal detail")

    app.dependency_overrides[get_repository] = broken

    response = client.post("/tasks", json={"qc": "circuit"})

    assert response.status_code == 500
    assert response.json() == {"status": "error", "message": "Internal server error."}


# def test_unknown_path_and_wrong_method_use_the_same_error_format(client):
#     not_found = client.get("/nope")
#     wrong_method = client.get("/tasks")
#
#     assert (not_found.status_code, wrong_method.status_code) == (404, 405)
#     assert not_found.json()["status"] == wrong_method.json()["status"] == "error"
#     assert wrong_method.headers["Allow"] == "POST"


def test_start_page_opens_swagger(client):
    """Opening the plain address in a browser shows the page where the API can be tried out."""
    response = client.get("/")

    assert response.url.path == "/docs"
    assert "swagger-ui" in response.text


# def test_swagger_offers_a_circuit_that_is_accepted(client, app):
#     """So that a first task can be submitted without typing anything."""
#     schema = client.get("/openapi.json").json()["components"]["schemas"]["TaskRequest"]
#     [example] = schema["properties"]["qc"]["examples"]
#     submitted = []
#
#     class FakeRepository:
#         def create(self, qc):
#             submitted.append(qc)
#             return "id"
#
#     app.dependency_overrides[get_repository] = FakeRepository
#     assert client.post("/tasks", json={"qc": example}).status_code == 202
#     assert submitted == [example]
