FROM python:3.13-slim
WORKDIR /app
RUN pip install --no-cache-dir segno==1.6.6 && mkdir /data && chown 10001 /data
COPY server.py index.html ./
ENV RELAY_DB=/data/conference.sqlite
USER 10001
EXPOSE 8765
CMD ["python","server.py","--lan"]
