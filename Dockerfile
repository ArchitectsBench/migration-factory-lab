# Container recipe for the stage 1 chat page. Holds only the page, its server and the workflow reader.
# The demo files, the answer key and the maker scripts are deliberately left out (see .gcloudignore).
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 UV_LINK_MODE=copy
WORKDIR /app

RUN pip install --no-cache-dir uv==0.13.10
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY app ./app
COPY factory ./factory

# The loop may only write under /app/sandbox. On Cloud Run this is memory, and it is lost when the
# instance stops: saved conversations do not survive there yet.
RUN useradd --create-home lab && mkdir -p /app/sandbox && chown -R lab:lab /app/sandbox
USER lab

ENV LAB_HOST=0.0.0.0 LAB_BACKEND=cloud
CMD ["/app/.venv/bin/python", "-m", "app.server"]
