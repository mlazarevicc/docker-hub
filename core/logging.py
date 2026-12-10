import json
import logging
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from uuid import uuid4


class JsonLineFormatter(logging.Formatter):
    def format(self, record):
        return json.dumps(
            {
                "id": str(uuid4()),
                "timestamp": datetime.fromtimestamp(
                    record.created, tz=timezone.utc
                ).isoformat(timespec="milliseconds"),
                "level": record.levelname,
                "logger": record.name,
                "message": record.getMessage(),
            },
            ensure_ascii=False,
        )


def application_file_handler(filename, maxBytes, backupCount):
    path = Path(filename)
    path.parent.mkdir(parents=True, exist_ok=True)
    return RotatingFileHandler(
        path, maxBytes=maxBytes, backupCount=backupCount, encoding="utf-8", delay=True
    )
