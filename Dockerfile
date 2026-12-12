FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /function/code

COPY build/function.zip /tmp/function.zip

RUN python -m zipfile -e \
    /tmp/function.zip /function/code \
    && rm /tmp/function.zip

COPY requirements-dev.txt .

RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip install \
    --timeout 120 \
    --retries 10 \
    --only-binary=:all: \
    -r requirements-dev.txt

COPY tests/ ./tests/

CMD ["python", "-m", "unittest", "discover", "-s", "tests", "-v"]