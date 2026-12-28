FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN groupadd --gid 10001 agent \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin agent \
    && install -d -o agent -g agent /workspace

WORKDIR /app
COPY agent.py workspace.py worker.py task_queue.py ./

USER 10001:10001
ENTRYPOINT ["python", "/app/agent.py", "--workspace", "/workspace"]
