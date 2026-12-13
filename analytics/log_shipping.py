import hashlib
import json
import os
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from elasticsearch.exceptions import TransportError


LOG_INDEX = "dockerhub-application-logs"
LOG_MAPPING = {
    "properties": {
        "timestamp": {"type": "date"},
        "level": {"type": "keyword"},
        "message": {"type": "text"},
        "logger": {"type": "keyword"},
        "event_id": {"type": "keyword"},
        "log_file": {"type": "keyword"},
    }
}


class LogShippingError(Exception):
    pass


class ElasticsearchLogShipper:
    def __init__(
        self,
        client,
        log_dir,
        checkpoint_file,
        index=LOG_INDEX,
        batch_size=100,
        retry_attempts=3,
        retry_delay=1,
        sleep=time.sleep,
    ):
        if batch_size < 1:
            raise ValueError("batch_size must be greater than zero.")
        if retry_attempts < 0:
            raise ValueError("retry_attempts cannot be negative.")
        self.client = client
        self.log_dir = Path(log_dir)
        self.checkpoint_file = Path(checkpoint_file)
        self.index = index
        self.batch_size = batch_size
        self.retry_attempts = retry_attempts
        self.retry_delay = retry_delay
        self.sleep = sleep
        self.offsets = self._load_checkpoint()

    def ship_once(self):
        self._ensure_index()
        active_files = set()
        indexed_count = 0

        for path in self._log_files():
            indexed_count += self._ship_file(path, active_files)

        stale_offsets = {
            key: offset for key, offset in self.offsets.items() if key in active_files
        }
        if stale_offsets != self.offsets:
            self._write_checkpoint(stale_offsets)
            self.offsets = stale_offsets
        return indexed_count

    def _ensure_index(self):
        if not self.client.indices.exists(index=self.index):
            self.client.indices.create(index=self.index, mappings=LOG_MAPPING)

    def _log_files(self):
        backups = []
        for path in self.log_dir.glob("application.log.*"):
            suffix = path.name.rpartition(".")[2]
            if suffix.isdigit() and path.is_file():
                backups.append((int(suffix), path))
        backups.sort(reverse=True)

        current = self.log_dir / "application.log"
        paths = [path for _, path in backups]
        if current.is_file():
            paths.append(current)
        return paths

    def _ship_file(self, path, active_files):
        indexed_count = 0
        with path.open("rb") as log_file:
            metadata = os.fstat(log_file.fileno())
            checkpoint_key = f"{metadata.st_dev}:{metadata.st_ino}"
            active_files.add(checkpoint_key)
            offset = self.offsets.get(checkpoint_key, 0)
            if metadata.st_size < offset:
                offset = 0

            log_file.seek(offset)
            contents = log_file.read()
            last_newline = contents.rfind(b"\n")
            if last_newline < 0:
                return 0

            complete_lines = contents[: last_newline + 1]
            cursor = offset
            batch = []
            last_committed_offset = offset

            for raw_line in complete_lines.splitlines(keepends=True):
                line_offset = cursor
                cursor += len(raw_line)
                entry = self._parse_line(
                    raw_line,
                    line_offset,
                    checkpoint_key,
                    path.name,
                )
                if entry is not None:
                    batch.append(entry)

                if len(batch) >= self.batch_size:
                    self._index_batch(batch)
                    indexed_count += len(batch)
                    self._commit_offset(checkpoint_key, cursor)
                    last_committed_offset = cursor
                    batch = []

            if batch:
                self._index_batch(batch)
                indexed_count += len(batch)
                self._commit_offset(checkpoint_key, cursor)
                last_committed_offset = cursor
            elif cursor > last_committed_offset:
                self._commit_offset(checkpoint_key, cursor)

        return indexed_count

    def _parse_line(self, raw_line, offset, checkpoint_key, file_name):
        line = raw_line.rstrip(b"\r\n")
        if not line.strip():
            return None

        try:
            record = json.loads(line)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise LogShippingError(
                f"Invalid JSON log line in {file_name} at byte {offset}."
            ) from error

        if not isinstance(record, dict):
            raise LogShippingError(
                f"Expected a JSON object in {file_name} at byte {offset}."
            )
        try:
            timestamp = datetime.fromisoformat(
                record["timestamp"].replace("Z", "+00:00")
            )
            level = record["level"]
            message = record["message"]
        except (KeyError, AttributeError, TypeError, ValueError) as error:
            raise LogShippingError(
                f"Missing or invalid log fields in {file_name} at byte {offset}."
            ) from error

        if timestamp.tzinfo is None or not isinstance(level, str) or not isinstance(
            message, str
        ):
            raise LogShippingError(
                f"Missing or invalid log fields in {file_name} at byte {offset}."
            )

        document_id = hashlib.sha256(
            f"{checkpoint_key}:{offset}".encode("utf-8")
        ).hexdigest()
        return {
            "_id": document_id,
            "_source": {
                "timestamp": timestamp.astimezone(timezone.utc).isoformat(),
                "level": level,
                "message": message,
                "logger": record.get("logger", ""),
                "event_id": record.get("id", ""),
                "log_file": file_name,
            },
        }

    def _index_batch(self, entries):
        pending = list(entries)
        for attempt in range(self.retry_attempts + 1):
            operations = []
            for entry in pending:
                operations.extend(
                    (
                        {"index": {"_index": self.index, "_id": entry["_id"]}},
                        entry["_source"],
                    )
                )

            try:
                response = self.client.bulk(operations=operations)
            except (TransportError, OSError):
                if attempt >= self.retry_attempts:
                    raise
                self.sleep(self.retry_delay * (2**attempt))
                continue

            items = response["items"]
            if len(items) != len(pending):
                raise LogShippingError(
                    "Elasticsearch returned an unexpected bulk response."
                )

            failed = []
            for entry, result in zip(pending, items):
                outcome = result.get("index", {})
                if outcome.get("status", 500) >= 300 or outcome.get("error"):
                    failed.append(entry)

            if not failed:
                return
            if attempt >= self.retry_attempts:
                raise LogShippingError(
                    f"Elasticsearch failed to index {len(failed)} log document(s)."
                )
            pending = failed
            self.sleep(self.retry_delay * (2**attempt))

    def _commit_offset(self, checkpoint_key, offset):
        updated_offsets = {**self.offsets, checkpoint_key: offset}
        self._write_checkpoint(updated_offsets)
        self.offsets = updated_offsets

    def _load_checkpoint(self):
        try:
            data = json.loads(self.checkpoint_file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise LogShippingError(
                f"Invalid log shipping checkpoint: {self.checkpoint_file}"
            ) from error

        offsets = data.get("files") if isinstance(data, dict) else None
        if not isinstance(offsets, dict) or any(
            not isinstance(key, str)
            or not isinstance(offset, int)
            or offset < 0
            for key, offset in offsets.items()
        ):
            raise LogShippingError(
                f"Invalid log shipping checkpoint: {self.checkpoint_file}"
            )
        return offsets

    def _write_checkpoint(self, offsets):
        self.checkpoint_file.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.checkpoint_file.parent,
                prefix=f".{self.checkpoint_file.name}.",
                suffix=".tmp",
                delete=False,
            ) as checkpoint:
                temporary_path = Path(checkpoint.name)
                json.dump({"files": offsets}, checkpoint, sort_keys=True)
                checkpoint.flush()
                os.fsync(checkpoint.fileno())
            os.replace(temporary_path, self.checkpoint_file)
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink()
                except FileNotFoundError:
                    pass
