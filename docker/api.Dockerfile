FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app

# Installed before the code is copied, so that code changes do not reinstall it.
COPY requirements/api.txt requirements.txt
RUN pip install --no-cache-dir --disable-pip-version-check --root-user-action=ignore -r requirements.txt

# The migrate service uses this image too.
COPY alembic.ini .
COPY migrations migrations
COPY src src
# The app user cannot write here, so compile now to keep starts fast.
RUN python -m compileall -q src && useradd --create-home app
USER app

CMD ["python", "-m", "quantum_tasks.api"]
