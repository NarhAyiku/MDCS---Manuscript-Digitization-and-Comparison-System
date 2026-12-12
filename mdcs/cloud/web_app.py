"""The public site and the application, served from Modal.

Deploy with::

    modal deploy mdcs/cloud/web_app.py

Render carried this container until its bill could not be paid, and then the
site, the sign-in page and every finished book were out of reach together
(EL-199). Nothing that matters had been lost: the photographs are in the
bucket, the readings are in Postgres, and the workers that read pages were
already running on Modal. Only the front door was shut. This file opens the
same door here.

It is the same container, not a second way of building one. The image is the
repository's own ``Dockerfile``, and what runs in it is ``deploy/start.sh``:
Caddy on the port, the public pages from ``site/``, Streamlit behind it. A
change to any of those reaches this deployment and Render's alike.

This is a separate Modal app from :mod:`mdcs.cloud.modal_app`, so that the
site can be redeployed without touching the page workers, and the workers
without signing anybody out of a page they are looking at.

Three numbers decide both how it behaves and what it costs:

- ``max_containers=1``. A Streamlit session lives in the memory of one
  process. A second container would answer a reconnecting browser without
  knowing it, so there is never more than one.
- ``min_containers=0``. With nobody looking, nothing runs and nothing is
  charged. The first visit afterwards waits for the container to start.
- ``scaledown_window``. How long it stays up after the last browser leaves:
  long enough that going to make tea does not cost a cold start.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import modal

APP_NAME = "mdcs-web"

#: The end of the public address: https://<workspace>--mdcs.eu-west.modal.run.
#: The region in it is ROUTING_REGION, so changing that changes the address
LABEL = "mdcs"

#: The port Caddy listens on inside the container (deploy/Caddyfile).
PORT = 10000

#: Where the Dockerfile puts the application.
APP_DIRECTORY = "/app"

#: Where Render's disk was mounted, and where the Dockerfile points
#: MDCS_PROJECT_DIR. Manuscript projects live under it.
DATA_DIRECTORY = "/data"

#: Seconds the container stays up once the last request has ended.
IDLE_SECONDS = 600

#: A browser's websocket is one call for as long as it stays open, and a call
#: ends at ``timeout``. This is the longest Modal allows, and it matches the
#: longest a sign-in lasts (ADR-020).
LONGEST_VISIT_SECONDS = 24 * 60 * 60

#: Beside the database, which is in Ireland. The application opens a
#: connection for each thing it asks, so the distance is paid over and over:
#: measured 2026-12-12, one question cost about 670 ms from us-east, where
#: Modal puts a function by default, and about 195 ms from here. A named
#: region costs more per second; it buys a page that answers.
REGION = "eu"
ROUTING_REGION = "eu-west"

#: Found from this file so the deploy works from any working directory. Three
#: ``.parent`` rather than ``parents[2]``: inside the container this file sits
#: at /root, which has no third parent to index.
REPOSITORY = Path(__file__).resolve().parent.parent.parent

app = modal.App(APP_NAME)

#: What is the same for every deployment and is nobody's secret. Everything
#: that identifies an account or opens a service is in ``mdcs-web-secrets``.
SETTINGS = {
    "PORT": str(PORT),
    "MDCS_PROJECT_DIR": f"{DATA_DIRECTORY}/manuscript_project",
    "MDCS_LOAD_DOTENV": "0",
    # A public address must never open the workspace to whoever finds it.
    "MDCS_REQUIRE_AUTH": "1",
    "MDCS_OAUTH_PROVIDERS": "google",
    "MDCS_VLM_PROVIDER": "openrouter",
    "MDCS_VLM_FALLBACK_PROVIDERS": "gemini",
    "MDCS_HIGH_ACCURACY_VLM_MODEL": "gpt-5.6-terra",
    # Uploads are handed to the page workers rather than read here.
    "MDCS_MODAL_APP": "mdcs",
}

image = modal.Image.from_dockerfile(
    REPOSITORY / "Dockerfile", context_dir=REPOSITORY
).env(SETTINGS)

#: Created once from the owner's own settings; see docs/DEPLOYMENT.md.
secrets = [modal.Secret.from_name("mdcs-web-secrets")]

#: Manuscript projects and the other accounts' folders. Render kept these on
#: its disk; a container here has none of its own that outlives it.
projects = modal.Volume.from_name("mdcs-projects", create_if_missing=True)


@app.function(
    image=image,
    secrets=secrets,
    volumes={DATA_DIRECTORY: projects},
    region=REGION,
    routing_region=ROUTING_REGION,
    cpu=0.25,
    memory=1024,
    min_containers=0,
    max_containers=1,
    scaledown_window=IDLE_SECONDS,
    timeout=LONGEST_VISIT_SECONDS,
)
@modal.concurrent(max_inputs=500)
@modal.web_server(PORT, startup_timeout=180, label=LABEL)
def web() -> None:
    """Start Caddy and Streamlit; Modal sends the visitors to the port."""
    subprocess.Popen(
        ["bash", "deploy/start.sh"], cwd=APP_DIRECTORY, env=os.environ.copy()
    )
