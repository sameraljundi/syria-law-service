# backend/Dockerfile
FROM python:3.11-slim

WORKDIR /app

# System dependencies for psycopg2 and C compilation
RUN apt-get update && apt-get install -y \
    build-essential \
    libpq-dev \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Install CPU-only PyTorch first.
# PyPI resolves torch to the CUDA build on Linux (~2 GB of nvidia_* wheels).
# Pre-installing the CPU wheel prevents that; pip skips torch when processing requirements.txt.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000
ENV PYTHONPATH=/app
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
