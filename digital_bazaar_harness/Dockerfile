ARG PYTHON_IMAGE=python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
FROM ${PYTHON_IMAGE}
WORKDIR /app
COPY requirements.lock /app/
RUN pip install --no-cache-dir --timeout 60 --retries 10 --require-hashes --only-binary=:all: -r requirements.lock
COPY harness.py service.py openai_client.py openai_model.py /app/
USER 65532:65532
EXPOSE 8080
CMD ["python", "-B", "service.py"]
