# MDCS runs as a long-lived Streamlit process, not a serverless function:
# each visitor holds a WebSocket for the length of their session, and batch
# reading runs are detached child processes that must outlive any one request.
FROM python:3.11-slim

# Pages are read by an AI vision service, so the image carries no OCR
# engine. libglib2.0-0 is the one shared library opencv-python-headless
# still links against on slim, and OpenCV is used only to level a tilted
# photograph before it is sent.
#
# The DejaVu fonts are not decoration. A PDF embeds the glyphs it draws, so
# the exporter needs a real font file covering ɔ, ɛ, ŋ and the phonetic
# range on the machine doing the export. In the failing runtime the Word
# edition built fine, the PDF raised "A Unicode font is required", and
# because both editions were built in one call the
# finished Word file was thrown away with it (EL-098). `-extra` is what
# carries the italic serif; without it the book loses its emphasis.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libglib2.0-0 \
        fonts-dejavu-core \
        fonts-dejavu-extra \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

COPY . .

# Streamlit serves a static HTML shell and fills it in from JavaScript
# afterwards, so st.set_page_config cannot reach the served document: it
# ships <title>Streamlit</title>, which is what a crawler reads and what a
# chat window shows when somebody pastes the link. This rewrites the shell
# to carry MDCS's title, description and social card, and it fails the
# build rather than silently doing nothing if a Streamlit upgrade changes
# the file's shape.
RUN python3 scripts/brand_app_shell.py && python3 scripts/brand_app_shell.py --check

# In production the project store is a mounted disk, and credentials arrive
# as real environment variables rather than through a .env file.
ENV MDCS_PROJECT_DIR=/data/manuscript_project \
    MDCS_LOAD_DOTENV=0 \
    PYTHONUNBUFFERED=1

EXPOSE 8501

# Streamlit must bind every interface behind the platform proxy. These CLI
# flags take precedence over the 127.0.0.1 development address in
# .streamlit/config.toml, which stays as it is for local runs.
#
# disconnectedSessionTTL is how long a session outlives its websocket.
# Streamlit's default is two minutes, so a connection that drops for longer
# — a twelve-minute stall in the middle of an hour-long upload — comes back
# to a fresh session: signed out, on the landing page, with the upload
# panel and every file still queued in it gone (EL-111). Two hours covers
# an upload's worth of outages. There is one instance, so the reconnect
# needs no session stickiness.
CMD streamlit run app.py \
      --server.port=${PORT:-8501} \
      --server.address=0.0.0.0 \
      --server.headless=true \
      --server.runOnSave=false \
      --server.disconnectedSessionTTL=7200
