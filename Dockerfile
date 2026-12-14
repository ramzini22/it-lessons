FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8787 \
    TZ=Asia/Irkutsk \
    SITE_URL=https://it-lessons.passimx.com

WORKDIR /app

RUN useradd --create-home --uid 10001 app \
    && mkdir -p /app/data \
    && chown app:app /app/data

COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
COPY server.py .
COPY static ./static

RUN chmod 755 /usr/local/bin/docker-entrypoint.sh \
    && chown -R app:app /app

EXPOSE 8787

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/', timeout=2)"

ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["python", "-u", "server.py"]
