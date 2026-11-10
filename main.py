"""Start INO: the web UI and API, the background scheduler, and Discord when configured."""

import logging
import os
import sys

import uvicorn

import config


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    for noisy in ("discord.http", "httpx", "httpcore", "openai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    errors = config.validate_config()
    if errors:
        for error in errors:
            logging.error("Configuration: %s", error)
        sys.exit(1)

    uvicorn.run("api.app:app", host=config.API_HOST, port=config.API_PORT, log_config=None)


if __name__ == "__main__":
    main()
