FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app/src
WORKDIR /app

# Only the packages. The code is mounted, so changing it needs no new image.
COPY requirements/tests.txt requirements.txt
RUN pip install --no-cache-dir --disable-pip-version-check --root-user-action=ignore -r requirements.txt

RUN useradd --create-home app
USER app
