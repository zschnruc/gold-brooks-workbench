"""Production entrypoint: bind 0.0.0.0 and honor the PORT env var.

Used by single-port hosting platforms (e.g. WorkBuddy Sites) where the port is
injected through the PORT environment variable instead of a CLI flag.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import uvicorn  # noqa: E402

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run("app.main:app", host="0.0.0.0", port=port)
