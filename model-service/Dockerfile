FROM python:3.12-slim
ARG REQUIREMENTS=requirements.txt
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY requirements*.txt ./
RUN pip install -r $REQUIREMENTS
COPY engine engine
COPY server.py make_test_model.py ./
RUN useradd --uid 10001 --create-home app
USER app
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8100", "--no-server-header", "--no-access-log"]
