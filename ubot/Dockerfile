FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY pyproject.toml README.md ./
COPY src ./src
COPY scripts ./scripts
RUN python -m pip install --no-cache-dir . \
    && useradd --create-home --uid 10001 ubot

USER 10001
ENTRYPOINT ["python", "-m", "ubot"]
CMD ["--help"]
