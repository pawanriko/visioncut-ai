FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# ffmpeg/ffprobe: Auto Cut, server renders, transcription audio extraction.
# fonts-dejavu-core: caption/text rendering fallback on the worker.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Collect Django static (admin + WhiteNoise) at build time. The dummy secret
# only satisfies production settings validation during the build; the real
# secret comes from the environment at runtime and is never baked in.
RUN chmod +x docker-entrypoint.sh \
 && DJANGO_SECRET_KEY=build-only-collectstatic DEBUG=0 python manage.py collectstatic --noinput

EXPOSE 8000

ENTRYPOINT ["./docker-entrypoint.sh"]
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "2", "--timeout", "300"]
