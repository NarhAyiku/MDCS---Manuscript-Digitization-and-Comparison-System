# MDCS runs as a long-lived Streamlit process, not a serverless function:
# each visitor holds a WebSocket for the length of their session, and batch
# reading runs are detached child processes that must outlive any one request.
FROM python:3.11-slim

# The public pages and the application share one address, so one container
# serves both: Caddy answers on the platform's port, serves site/ itself,
# and forwards the application's own requests to Streamlit beside it
# (deploy/Caddyfile, deploy/start.sh). The binary is the pinned release tarball, checked
# against its published digest, and nothing else: the first cut copied it
# out of the official image, whose recipe grants the file a capability
# (cap_net_bind_service), and Render's runtime refuses to execute a file
# carrying one — "Operation not permitted" at start, after a build in which
# `caddy validate` had run happily (EL-147). A file extracted from a tar
# has no such attribute.
ADD https://github.com/caddyserver/caddy/releases/download/v2.8.4/caddy_2.8.4_linux_amd64.tar.gz /tmp/caddy.tar.gz
RUN echo "a7e8306c54138cf88e371c5ec0caf7baf142ecc1d60a30897dfb67d65d3748c8  /tmp/caddy.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/caddy.tar.gz -C /usr/bin caddy \
    && chmod 0755 /usr/bin/caddy \
    && rm /tmp/caddy.tar.gz \
    && caddy version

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

# constraints.txt holds the exact versions the test suite passed on, so a
# rebuild installs those and not whatever was published that morning.
COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt -c constraints.txt

COPY . .

# The public pages Caddy serves have to be in the image. .dockerignore once
# excluded them (EL-148); an image without them answers 404 to every
# public address while the application behind it looks perfectly healthy.
RUN test -f site/index.html && test -f site/404.html && test -d site/assets

# Streamlit serves a static HTML shell and fills it in from JavaScript
# afterwards, so st.set_page_config cannot reach the served document: it
# ships <title>Streamlit</title>, which is what a crawler reads and what a
# chat window shows when somebody pastes the link. This rewrites the shell
# to carry MDCS's title, description and social card, and it fails the
# build rather than silently doing nothing if a Streamlit upgrade changes
# the file's shape.
RUN python3 scripts/brand_app_shell.py && python3 scripts/brand_app_shell.py --check

# A proxy configuration that will not load should fail the build, not the
# first request after a deploy.
RUN caddy validate --config deploy/Caddyfile --adapter caddyfile

# In production the project store is a mounted disk, and credentials arrive
# as real environment variables rather than through a .env file.
ENV MDCS_PROJECT_DIR=/data/manuscript_project \
    MDCS_LOAD_DOTENV=0 \
    PYTHONUNBUFFERED=1

# Caddy binds the platform's port (PORT, 10000 when unset); Streamlit stays
# on loopback behind it. The Streamlit flags, including the two-hour
# disconnectedSessionTTL that lets a session outlive a dropped websocket
# (EL-111), moved into deploy/start.sh with the proxy.
EXPOSE 10000

CMD ["bash", "deploy/start.sh"]
