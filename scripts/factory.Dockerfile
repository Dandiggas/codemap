FROM node:22-trixie-slim AS node
FROM python:3.14-slim
COPY --from=node /usr/local/bin/node /usr/local/bin/node
RUN apt-get update && apt-get install --no-install-recommends -y cargo rustc gcc libc6-dev golang-go \
    && rm -rf /var/lib/apt/lists/*
RUN python -m pip install --no-cache-dir pytest==8.4.2 tree-sitter==0.27.0 tree-sitter-go==0.25.0
ENV PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 HOME=/tmp
WORKDIR /studio
COPY sources/ sources/
COPY schema/ schema/
COPY config.py scripts/factory-check.py ./
ENTRYPOINT ["python", "-B", "/studio/factory-check.py"]
