ARG PYTHON_IMAGE
FROM ${PYTHON_IMAGE}
WORKDIR /app
COPY requirements.lock /app/
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
COPY harness.py service.py /app/
USER 65532:65532
EXPOSE 8080
CMD ["python", "-B", "service.py"]
