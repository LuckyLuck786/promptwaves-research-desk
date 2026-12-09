FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1
# A fixed uid, so the Cloud Storage state volume can be mounted for this user (README, Deploy).
RUN pip install --no-cache-dir uv==0.13.7 && useradd --uid 1000 --create-home app
WORKDIR /app

COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project
COPY desk ./desk

USER app
ENV PATH="/app/.venv/bin:$PATH" PORT=8080
EXPOSE 8080
# No --forwarded-allow-ips '*': that trusts the client-supplied start of X-Forwarded-For.
# The rate limiter reads the address Cloud Run appends instead (desk/safety/ratelimit.py, client_address).
CMD ["sh", "-c", "exec uvicorn desk.main:app --host 0.0.0.0 --port ${PORT}"]
