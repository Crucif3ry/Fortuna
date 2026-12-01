FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY services/common /src/common
RUN pip install /src/common
COPY services/collector /src/collector
RUN pip install /src/collector
COPY db/migrations /migrations
RUN useradd --system --uid 10001 fortuna
USER fortuna
CMD ["python", "-m", "collector", "schedule"]
