"""Run the dashboard with the host and port from the environment."""

from __future__ import annotations

import uvicorn

from scalify_calling.config import load_settings


def main() -> None:
    settings = load_settings()
    uvicorn.run(
        "scalify_calling.app:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
