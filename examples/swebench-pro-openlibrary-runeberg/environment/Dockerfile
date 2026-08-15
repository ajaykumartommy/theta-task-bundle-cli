FROM --platform=linux/amd64 jefzda/sweap-images@sha256:bc8926c47ffdb38edd165d80c776044a277cf5fd0c6fab80420d928917d4a65e

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTEST_ADDOPTS= \
    PYTHONPATH=/workspace:/opt/theta-deps/infogami

# The official environment contains another repository checkout at /app.
# Preserve only its external infogami dependency, strip that dependency's Git
# pointer, and remove the checkout so solver commands cannot recover selected
# tests or solution material from the image filesystem.
RUN install -d /opt/theta-deps
RUN cp -a /app/vendor/infogami /opt/theta-deps/infogami
RUN rm -rf /opt/theta-deps/infogami/.git /app

WORKDIR /workspace
COPY . /workspace

# The upstream benchmark image launches Bash by default. The task runner
# supplies an argv directly, so clear the inherited entrypoint.
ENTRYPOINT []
CMD ["python", "-m", "pytest", "-q", "openlibrary/plugins/worksearch/tests/test_worksearch.py"]
