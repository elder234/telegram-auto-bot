FROM python:3.11-slim

# Install system dependencies including ffmpeg (provides both ffmpeg and ffprobe)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    python3-dev \
    build-essential \
    git \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Set working directory
WORKDIR /app

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Create directories for temp files
RUN mkdir -p /tmp/renamed /tmp/encoded /tmp/bot_uploads

# Expose port 7860 for FastAPI health endpoint
EXPOSE 7860

# Environment variables (set via .env or environment)
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=7860

# Health check for container platforms
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:7860/health || exit 1

# Start the bot and FastAPI server
CMD ["python", "app.py"]