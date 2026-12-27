FROM python:3.13-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r requirements-hosted.txt && pip check
COPY server.py intelligence.py provider.py hosted.py storage.py worker.py meetings.py index.html dashboard.html demo-start.sh ./
COPY migrations/ ./migrations/
USER 10001:10001
EXPOSE 8000
CMD ["sh","-c","exec uvicorn hosted:create_app --factory --host 0.0.0.0 --port ${PORT:-8000} --no-access-log --no-proxy-headers"]
