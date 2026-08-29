# MDCS runs as a long-lived Streamlit process, not a serverless function:
# each visitor holds a WebSocket for the length of their session, and batch
# reading runs are detached child processes that must outlive any one request.
FROM python:3.11-slim

# Pages are read by an AI vision service, so the image carries no OCR
# engine. libglib2.0-0 is the one shared library opencv-python-headless
# still links against on slim, and OpenCV is used only to level a tilted
# photograph before it is sent.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

COPY . .

# In production the project store is a mounted disk, and credentials arrive
# as real environment variables rather than through a .env file.
ENV MDCS_PROJECT_DIR=/data/manuscript_project \
    MDCS_LOAD_DOTENV=0 \
    PYTHONUNBUFFERED=1

EXPOSE 8501

# Streamlit must bind every interface behind the platform proxy. These CLI
# flags take precedence over the 127.0.0.1 development address in
# .streamlit/config.toml, which stays as it is for local runs.
CMD streamlit run app.py \
      --server.port=${PORT:-8501} \
      --server.address=0.0.0.0 \
      --server.headless=true \
      --server.runOnSave=false
