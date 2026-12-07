# The bug needs Linux: run it here even on macOS or Windows.
FROM python:3.14-slim
RUN pip install --no-cache-dir --root-user-action=ignore gevent==26.9.0
WORKDIR /app
COPY demo demo
CMD ["python", "demo/run.py"]
