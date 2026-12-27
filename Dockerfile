FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && mkdir /data && chown 10001 /data
COPY server.py intelligence.py provider.py index.html ./
ENV RELAY_DB=/data/conference.sqlite
USER 10001
EXPOSE 8765
CMD ["python","server.py","--lan"]
