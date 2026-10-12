"""Start the API using API_HOST / API_PORT from .env.

    python run_api.py            (from the backend/ folder)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import uvicorn  # noqa: E402

from config.settings import settings  # noqa: E402

if __name__ == "__main__":
    reload = "--reload" in sys.argv
    uvicorn.run(
        "api.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=reload,
        app_dir=str(Path(__file__).resolve().parent),
    )
