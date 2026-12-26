FROM python:3.13-slim-bookworm
RUN pip install --no-cache-dir discord.py==2.7.1 \
 && useradd --uid 1000 --create-home bot \
 && install -d -o bot /state
COPY bot/guidecody_bot /app/guidecody_bot
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER bot
CMD ["python", "-m", "guidecody_bot"]
