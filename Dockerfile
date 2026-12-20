ARG BASE_IMAGE=python:3.12-slim
FROM ${BASE_IMAGE}
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1
COPY shadow_review/*.py shadow_review/
COPY scripts/*.py scripts/
COPY tests/*.py tests/
USER 65532:65532
CMD ["python3", "-m", "shadow_review", "--help"]
