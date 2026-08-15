FROM --platform=linux/amd64 jefzda/sweap-images@sha256:580f9ff4a940397196502069987e7311b5f00a95ffd9c5c7b44aa3974a844544

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTEST_ADDOPTS= \
    PYTHONPATH=/workspace:/app/vendor/infogami

WORKDIR /workspace
COPY . /workspace

# The upstream SWE-bench Pro image launches Bash by default. The task runner
# supplies an argv directly, so clear the inherited entrypoint.
ENTRYPOINT []
CMD ["python", "-m", "pytest", "-q", "openlibrary/tests/core/test_wikidata.py"]
