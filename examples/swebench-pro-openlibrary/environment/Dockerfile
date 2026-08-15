FROM --platform=linux/amd64 jefzda/sweap-images@sha256:580f9ff4a940397196502069987e7311b5f00a95ffd9c5c7b44aa3974a844544

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTEST_ADDOPTS= \
    PYTHONPATH=/workspace:/opt/theta-deps/infogami

# The official environment contains another repository checkout at /app.
# Preserve only its external infogami dependency, strip that dependency's Git
# pointer, and remove the checkout so solver commands cannot recover selected
# tests from the image filesystem.
RUN install -d /opt/theta-deps
RUN cp -a /app/vendor/infogami /opt/theta-deps/infogami
RUN rm -rf /opt/theta-deps/infogami/.git /app

WORKDIR /workspace
COPY . /workspace

# The upstream SWE-bench Pro image launches Bash by default. The task runner
# supplies an argv directly, so clear the inherited entrypoint.
ENTRYPOINT []
CMD ["python", "-m", "pytest", "-q", "openlibrary/tests/core/test_wikidata.py"]
