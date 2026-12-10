ARG PYTHON_IMAGE=python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
FROM ${PYTHON_IMAGE}
RUN apt-get update && apt-get install -y --no-install-recommends \
    libssl3t64=3.5.10-1~deb13u1 openssl=3.5.10-1~deb13u1 \
    openssl-provider-legacy=3.5.10-1~deb13u1 libzstd1=1.5.7+dfsg-1+deb13u1 \
    libc6=2.41-12+deb13u6 libc-bin=2.41-12+deb13u6 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.lock /app/
RUN pip install --no-cache-dir --timeout 60 --retries 10 --require-hashes --only-binary=:all: -r requirements.lock
RUN python -m pip uninstall --yes pip && rm -rf /usr/local/lib/python3.13/ensurepip
COPY harness.py service.py openai_client.py openai_model.py /app/
USER 65532:65532
EXPOSE 8080
CMD ["python", "-B", "service.py"]
