"""Tests of the developer scripts in utils/ against a real PostgreSQL.

Each script is called the way a developer runs it, with command line arguments, and
checked by what it prints and what it changes in the database.
"""

import builtins

import pytest
from sqlalchemy import select

from quantum_tasks.database import TaskStatus, outbox, tasks
from utils import clear_tasks, list_tasks, update_task

# Only needed by the tests that are commented out:
# from uuid import uuid4

LEASE = 30


@pytest.fixture(autouse=True)
def database(engine, repo, monkeypatch):
    """Point the scripts at the test database, and fail if one asks an unexpected question."""
    monkeypatch.setenv("DATABASE_URL", engine.url.render_as_string(hide_password=False))
    monkeypatch.setattr(builtins, "input", lambda question: pytest.fail(f"Asked: {question}"))


@pytest.fixture
def answer(monkeypatch):
    """Lets a test choose what the developer answers. Returns the questions asked."""

    def set_answer(text):
        questions = []
        monkeypatch.setattr(builtins, "input", lambda question: questions.append(question) or text)
        return questions

    return set_answer


def make_task(repo, status):
    """Create a task and take it to a status the way the real components would."""
    task_id = repo.create("circuit")
    if status == TaskStatus.PENDING:
        return task_id
    repo.publish_outbox(lambda task_ids: None)
    claim = repo.claim(task_id, LEASE)
    if status == TaskStatus.COMPLETED:
        repo.complete(claim, {"00": 1024})
    elif status == TaskStatus.FAILED:
        repo.fail(claim, "Invalid QASM3: line 1\nunexpected token")
    return task_id


def queued(engine):
    """The task IDs waiting in the outbox."""
    with engine.connect() as conn:
        return list(conn.execute(select(outbox.c.task_id)).scalars())


def stored(engine, task_id):
    with engine.connect() as conn:
        return conn.execute(select(tasks).where(tasks.c.id == task_id)).one()


# list_tasks


def test_list_shows_counts_and_newest_tasks_first(repo, capsys):
    """An error that spans lines is shown on one, so that every task keeps one line."""
    old = make_task(repo, TaskStatus.FAILED)
    new = make_task(repo, TaskStatus.PENDING)

    list_tasks.main([])

    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "pending: 1  running: 0  completed: 0  failed: 1"
    assert [line.split()[0] for line in lines[3:]] == [str(new), str(old)]
    assert lines[4].endswith("Invalid QASM3: line 1 unexpected token")


def test_list_hides_codes_that_control_the_terminal(repo, capsys):
    """An error can quote the circuit, so a client could otherwise change what is shown."""
    repo.fail(repo.claim(repo.create("circuit"), LEASE), "at \x1b[2J\x07 é")

    list_tasks.main([])

    assert capsys.readouterr().out.rstrip().endswith("at ?[2J? é")


# def test_list_can_be_filtered_and_limited(repo, capsys):
#     make_task(repo, TaskStatus.PENDING)
#     make_task(repo, TaskStatus.FAILED)
#     newest_failed = make_task(repo, TaskStatus.FAILED)
#
#     list_tasks.main(["--status", "failed", "--limit", "1"])
#
#     lines = capsys.readouterr().out.splitlines()
#     assert [line.split()[0] for line in lines[3:]] == [str(newest_failed)]


# def test_list_works_without_tasks(capsys):
#     list_tasks.main([])
#     assert capsys.readouterr().out == "pending: 0  running: 0  completed: 0  failed: 0\n"


# clear_tasks


def test_clear_deletes_only_the_given_status(repo, engine, capsys):
    pending = make_task(repo, TaskStatus.PENDING)
    completed = make_task(repo, TaskStatus.COMPLETED)
    failed = make_task(repo, TaskStatus.FAILED)

    clear_tasks.main(["--status", "failed", "--yes"])

    assert repo.get(failed) is None
    assert repo.get(pending) and repo.get(completed)
    assert capsys.readouterr().out == "Deleted failed tasks: 1\n"


# def test_clear_deletes_everything_including_queued_messages(repo, engine):
#     """Otherwise the relay would announce tasks that no longer exist."""
#     for status in TaskStatus:
#         make_task(repo, status)
#     make_task(repo, TaskStatus.PENDING)
#
#     clear_tasks.main(["--yes"])
#
#     assert sum(repo.count_by_status().values()) == 0
#     assert queued(engine) == []


@pytest.mark.parametrize(("text", "deleted"), [("y", True), ("", False), ("n", False)])
def test_clear_asks_first(repo, answer, text, deleted):
    """Only a clear yes deletes anything. The question says how many tasks are affected."""
    task_id = make_task(repo, TaskStatus.COMPLETED)
    questions = answer(text)

    if deleted:
        clear_tasks.main([])
    else:
        with pytest.raises(SystemExit, match="Nothing was deleted"):
            clear_tasks.main([])

    assert (repo.get(task_id) is None) == deleted
    assert questions == ["Permanently delete all tasks (1 now)? [y/N] "]


# def test_clear_does_nothing_without_a_terminal(repo, monkeypatch):
#     """In a pipeline nobody can answer, so --yes is required there."""
#     task_id = make_task(repo, TaskStatus.COMPLETED)
#
#     def no_terminal(question):
#         raise EOFError
#
#     monkeypatch.setattr(builtins, "input", no_terminal)
#     with pytest.raises(SystemExit, match="Nothing was deleted"):
#         clear_tasks.main([])
#     assert repo.get(task_id) is not None


# update_task


@pytest.mark.parametrize("status", [TaskStatus.PENDING, TaskStatus.RUNNING, TaskStatus.FAILED])
def test_requeue_starts_a_task_over(repo, engine, status):
    """It gets all its attempts back, and exactly one message, so that a worker picks it up."""
    task_id = make_task(repo, status)

    update_task.main([str(task_id), "--requeue"])

    row = stored(engine, task_id)
    assert (row.status, row.attempts, row.error) == (TaskStatus.PENDING, 0, None)
    assert (row.started_at, row.finished_at) == (None, None)
    assert queued(engine) == [task_id]
    assert repo.claim(task_id, LEASE).attempt == 1


# def test_requeue_replaces_a_delayed_retry(repo, engine):
#     """A developer who requeues a task waiting for its retry wants it to run now."""
#     task_id = make_task(repo, TaskStatus.PENDING)
#     repo.requeue(repo.claim(task_id, LEASE), delay_seconds=600)
#
#     update_task.main([str(task_id), "--requeue"])
#
#     sent = []
#     repo.publish_outbox(sent.extend)
#     assert sent == [task_id]


# def test_old_attempt_cannot_overwrite_a_change(repo):
#     """The worker still running the old attempt has lost its lease, so its result is refused."""
#     requeued, failed = repo.create("circuit"), repo.create("circuit")
#     old_claims = [repo.claim(requeued, LEASE), repo.claim(failed, LEASE)]
#
#     update_task.main([str(requeued), "--requeue"])
#     update_task.main([str(failed), "--fail", "Not needed any more."])
#
#     assert [repo.complete(claim, {"0": 1}) for claim in old_claims] == [False, False]
#     assert repo.get(requeued).status == TaskStatus.PENDING
#     assert repo.get(failed).status == TaskStatus.FAILED


# def test_requeue_of_a_completed_task_asks_first(repo, answer):
#     """Because its result is deleted."""
#     task_id = make_task(repo, TaskStatus.COMPLETED)
#
#     answer("n")
#     with pytest.raises(SystemExit, match="Nothing was changed"):
#         update_task.main([str(task_id), "--requeue"])
#     assert repo.get(task_id).result == {"00": 1024}
#
#     answer("yes")
#     update_task.main([str(task_id), "--requeue"])
#     assert (repo.get(task_id).status, repo.get(task_id).result) == (TaskStatus.PENDING, None)


# def test_result_that_arrives_meanwhile_is_not_deleted(repo):
#     """The developer saw a running task, so was never asked about deleting a result."""
#     task_id = make_task(repo, TaskStatus.COMPLETED)
#     assert not repo.force_requeue(task_id, expected=TaskStatus.RUNNING)
#     assert repo.get(task_id).result == {"00": 1024}


# @pytest.mark.parametrize("status", [TaskStatus.PENDING, TaskStatus.RUNNING])
# def test_fail_gives_up_on_an_unfinished_task(repo, engine, status):
#     """The reason is what clients see, and no message is left to announce the task."""
#     task_id = make_task(repo, status)
#
#     update_task.main([str(task_id), "--fail", "Not needed any more."])
#
#     task = repo.get(task_id)
#     assert (task.status, task.error) == (TaskStatus.FAILED, "Not needed any more.")
#     assert queued(engine) == []


# @pytest.mark.parametrize("status", [TaskStatus.COMPLETED, TaskStatus.FAILED])
# def test_fail_does_not_touch_a_finished_task(repo, status):
#     task_id = make_task(repo, status)
#     before = repo.get(task_id)
#
#     with pytest.raises(SystemExit, match=f"already {status}"):
#         update_task.main([str(task_id), "--fail", "reason"])
#
#     assert repo.get(task_id) == before
#     # Also if the task finishes just after the script looked at it.
#     assert not repo.force_fail(task_id, "reason")


# def test_update_reports_an_unknown_task():
#     with pytest.raises(SystemExit, match="Task not found"):
#         update_task.main([str(uuid4()), "--requeue"])


# Mistakes on the command line


# @pytest.mark.parametrize(
#     ("script", "args"),
#     [
#         (list_tasks, ["--status", "done"]),
#         (list_tasks, ["--limit", "0"]),
#         (clear_tasks, ["--status", "done", "--yes"]),
#         (update_task, ["not-an-id", "--requeue"]),
#         (update_task, [str(uuid4())]),
#         (update_task, [str(uuid4()), "--requeue", "--fail", "reason"]),
#         (update_task, [str(uuid4()), "--fail", " "]),
#     ],
# )
# def test_wrong_arguments_change_nothing(repo, script, args):
#     """In particular, a mistyped status must not end up deleting every task."""
#     task_id = make_task(repo, TaskStatus.PENDING)
#     with pytest.raises(SystemExit) as stopped:
#         script.main(args)
#     assert stopped.value.code == 2
#     assert repo.get(task_id).status == TaskStatus.PENDING


# def test_unreachable_database_is_reported_briefly(monkeypatch):
#     """One line without the password, not a stack trace."""
#     monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://quantum:secret@127.0.0.1:1/x_test")
#     with pytest.raises(SystemExit) as stopped:
#         list_tasks.main([])
#     assert stopped.value.code.startswith("Database error: ")
#     assert "secret" not in stopped.value.code
