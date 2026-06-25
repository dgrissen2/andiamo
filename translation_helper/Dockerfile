FROM python:3.11-slim

WORKDIR /app

# Install system dependencies for audio duration probing.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Pre-train/cache the verbecc Italian conjugation model at build time so the
# first request doesn't cold-train (~2-3 min). Baked into the image.
RUN python -c "from verbecc import CompleteConjugator; CompleteConjugator('it')"

# Copy runtime code and assets. Keep local data files out of the image.
COPY *.py .
COPY b1_curriculum.json .
COPY plida_scenario_catalog.json .
COPY verb_prepositions_b1.json .
COPY prompts/ ./prompts/
COPY static/ ./static/
COPY tools/ ./tools/

# Environment variables
ENV PYTHONUNBUFFERED=1
ENV PORT=8080
ENV DATA_DIR=/data

# Expose port
EXPOSE 8080

# Run with Gunicorn + Uvicorn workers (ASGI: Flask + MCP on same port)
CMD ["gunicorn", "asgi_app:app", "-k", "uvicorn.workers.UvicornWorker", "--bind", "0.0.0.0:8080", "--workers", "2", "--timeout", "120"]
