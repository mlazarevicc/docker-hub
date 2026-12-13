import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

from django.test import SimpleTestCase
from elasticsearch import Elasticsearch

from .log_shipping import (
    LOG_MAPPING,
    ElasticsearchLogShipper,
    LogShippingError,
)


def make_log_line(message, *, level="INFO", timestamp="2026-12-13T10:00:00+00:00"):
    return json.dumps(
        {
            "id": str(uuid4()),
            "timestamp": timestamp,
            "level": level,
            "logger": "core.views",
            "message": message,
        }
    )


def successful_bulk(operations):
    return {
        "items": [
            {"index": {"status": 201}}
            for _ in range(len(operations) // 2)
        ]
    }


class ElasticsearchLogShipperTests(SimpleTestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.log_dir = Path(self.temporary.name) / "logs"
        self.log_dir.mkdir()
        self.checkpoint_file = Path(self.temporary.name) / "state" / "checkpoint.json"
        self.client = Mock()
        self.client.indices.exists.return_value = True
        self.client.bulk.side_effect = successful_bulk

    def make_shipper(self, **options):
        return ElasticsearchLogShipper(
            client=self.client,
            log_dir=self.log_dir,
            checkpoint_file=self.checkpoint_file,
            sleep=Mock(),
            **options,
        )

    def test_parses_records_and_creates_typed_index(self):
        (self.log_dir / "application.log").write_text(
            make_log_line("A useful message", level="WARNING") + "\n",
            encoding="utf-8",
        )
        self.client.indices.exists.return_value = False

        indexed = self.make_shipper().ship_once()

        self.assertEqual(indexed, 1)
        self.client.indices.create.assert_called_once_with(
            index="dockerhub-application-logs",
            mappings=LOG_MAPPING,
        )
        operations = self.client.bulk.call_args.kwargs["operations"]
        self.assertEqual(operations[1]["timestamp"], "2026-12-13T10:00:00+00:00")
        self.assertEqual(operations[1]["level"], "WARNING")
        self.assertEqual(operations[1]["message"], "A useful message")
        self.assertEqual(operations[1]["logger"], "core.views")
        self.assertEqual(LOG_MAPPING["properties"]["timestamp"]["type"], "date")
        self.assertEqual(LOG_MAPPING["properties"]["level"]["type"], "keyword")
        self.assertEqual(LOG_MAPPING["properties"]["message"]["type"], "text")

    def test_batches_complete_lines_and_defers_partial_line(self):
        log_file = self.log_dir / "application.log"
        complete_lines = [make_log_line(f"message-{index}") for index in range(3)]
        partial_line = make_log_line("message-3")
        log_file.write_text(
            "\n".join(complete_lines) + "\n" + partial_line[:20],
            encoding="utf-8",
        )
        shipper = self.make_shipper(batch_size=2)

        self.assertEqual(shipper.ship_once(), 3)
        self.assertEqual(self.client.bulk.call_count, 2)
        log_file.write_text(
            "\n".join(complete_lines) + "\n" + partial_line + "\n",
            encoding="utf-8",
        )

        self.assertEqual(shipper.ship_once(), 1)
        self.assertEqual(self.client.bulk.call_count, 3)

    def test_rotation_and_restart_resume_without_reindexing_old_lines(self):
        active_log = self.log_dir / "application.log"
        active_log.write_text(make_log_line("before rotation") + "\n", encoding="utf-8")
        shipper = self.make_shipper()

        self.assertEqual(shipper.ship_once(), 1)
        active_log.rename(self.log_dir / "application.log.1")
        active_log.write_text(make_log_line("after rotation") + "\n", encoding="utf-8")

        self.assertEqual(shipper.ship_once(), 1)
        restarted_shipper = self.make_shipper()
        self.assertEqual(restarted_shipper.ship_once(), 0)
        self.assertEqual(self.client.bulk.call_count, 2)

    def test_retries_failed_bulk_and_checkpoints_only_after_acknowledgement(self):
        (self.log_dir / "application.log").write_text(
            make_log_line("retry me") + "\n",
            encoding="utf-8",
        )
        self.client.bulk.side_effect = [
            OSError("Elasticsearch unavailable"),
            {"items": [{"index": {"status": 201}}]},
        ]
        shipper = self.make_shipper(retry_attempts=1, retry_delay=0)

        self.assertEqual(shipper.ship_once(), 1)
        checkpoint = json.loads(self.checkpoint_file.read_text(encoding="utf-8"))
        self.assertTrue(checkpoint["files"])
        self.assertEqual(self.client.bulk.call_count, 2)

    def test_partial_bulk_failure_retries_only_unacknowledged_documents(self):
        (self.log_dir / "application.log").write_text(
            make_log_line("already indexed")
            + "\n"
            + make_log_line("retry this one")
            + "\n",
            encoding="utf-8",
        )
        self.client.bulk.side_effect = [
            {
                "items": [
                    {"index": {"status": 201}},
                    {"index": {"status": 429, "error": {"type": "busy"}}},
                ]
            },
            {"items": [{"index": {"status": 201}}]},
        ]

        self.assertEqual(
            self.make_shipper(batch_size=2, retry_delay=0).ship_once(),
            2,
        )
        first_operations = self.client.bulk.call_args_list[0].kwargs["operations"]
        retry_operations = self.client.bulk.call_args_list[1].kwargs["operations"]
        self.assertEqual(len(first_operations), 4)
        self.assertEqual(len(retry_operations), 2)
        self.assertEqual(retry_operations[1]["message"], "retry this one")

    def test_permanently_failed_batch_is_replayed_after_restart(self):
        (self.log_dir / "application.log").write_text(
            make_log_line("replay me") + "\n",
            encoding="utf-8",
        )
        self.client.bulk.side_effect = lambda operations: {
            "items": [{"index": {"status": 429, "error": {"type": "busy"}}}]
        }
        shipper = self.make_shipper(retry_attempts=0)

        with self.assertRaises(LogShippingError):
            shipper.ship_once()
        self.assertFalse(self.checkpoint_file.exists())

        self.client.bulk.side_effect = successful_bulk
        restarted_shipper = self.make_shipper()
        self.assertEqual(restarted_shipper.ship_once(), 1)
        self.assertTrue(self.checkpoint_file.exists())


@unittest.skipUnless(
    os.environ.get("ELASTICSEARCH_TEST_URL"),
    "Set ELASTICSEARCH_TEST_URL to run Elasticsearch integration tests.",
)
class ElasticsearchLogShippingIntegrationTests(SimpleTestCase):
    def test_real_index_handles_restart_and_retries_failed_request(self):
        client = Elasticsearch(
            os.environ["ELASTICSEARCH_TEST_URL"],
            request_timeout=5,
            max_retries=0,
        )
        index = f"dockerhub-log-test-{uuid4().hex}"

        class FailFirstBulk:
            def __init__(self, real_client):
                self.real_client = real_client
                self.indices = real_client.indices
                self.failed = False

            def bulk(self, **kwargs):
                if not self.failed:
                    self.failed = True
                    raise OSError("Simulated temporary connection failure.")
                return self.real_client.bulk(**kwargs)

        try:
            with tempfile.TemporaryDirectory() as temporary:
                log_dir = Path(temporary) / "logs"
                log_dir.mkdir()
                log_file = log_dir / "application.log"
                checkpoint = Path(temporary) / "state" / "checkpoint.json"
                log_file.write_text(make_log_line("first event") + "\n", encoding="utf-8")

                first_run = ElasticsearchLogShipper(
                    client,
                    log_dir,
                    checkpoint,
                    index=index,
                    retry_delay=0,
                )
                self.assertEqual(first_run.ship_once(), 1)

                restarted = ElasticsearchLogShipper(
                    client,
                    log_dir,
                    checkpoint,
                    index=index,
                )
                self.assertEqual(restarted.ship_once(), 0)

                with log_file.open("a", encoding="utf-8") as log:
                    log.write(make_log_line("retried event") + "\n")
                retrying_shipper = ElasticsearchLogShipper(
                    FailFirstBulk(client),
                    log_dir,
                    checkpoint,
                    index=index,
                    retry_delay=0,
                )
                self.assertEqual(retrying_shipper.ship_once(), 1)

                client.indices.refresh(index=index)
                response = client.search(
                    index=index,
                    query={"match_all": {}},
                    size=10,
                )
                self.assertEqual(response["hits"]["total"]["value"], 2)
                self.assertEqual(
                    client.indices.get_mapping(index=index)[index]["mappings"][
                        "properties"
                    ]["timestamp"]["type"],
                    "date",
                )
        finally:
            client.indices.delete(index=index, ignore_unavailable=True)
            client.close()
