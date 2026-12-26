FROM steamcmd/steamcmd:ubuntu-24
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-docker ca-certificates \
 && rm -rf /var/lib/apt/lists/*
COPY guidecody /app/guidecody
ENV PYTHONPATH=/app PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DATA_DIR=/data
ENTRYPOINT ["python3", "-m", "guidecody"]
