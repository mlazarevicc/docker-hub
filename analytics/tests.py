import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

from django.test import SimpleTestCase, TestCase, override_settings
from elasticsearch import Elasticsearch
from elasticsearch.exceptions import TransportError

from accounts.models import User, UserRole

from .log_shipping import (
    LOG_MAPPING,
    ElasticsearchLogShipper,
    LogShippingError,
)
from .query_parser import parse_query
from .search import RESULTS_PER_PAGE, build_logical_query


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


def search_response(*, total=1, sources=None):
    sources = sources or [
        {
            "timestamp": "2026-12-13T10:00:00+00:00",
            "level": "ERROR",
            "message": "database connection failed",
        }
    ]
    return {
        "hits": {
            "total": {"value": total, "relation": "eq"},
            "hits": [
                {"_id": str(index), "_score": 1.0, "_source": source}
                for index, source in enumerate(sources)
            ],
        }
    }


@override_settings(ROOT_URLCONF="dockerhub.urls")
class AnalyticsSearchViewTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username="analytics-admin",
            password="example-password",
            role=UserRole.ADMIN,
        )
        self.search_client = Mock()
        self.search_client.search.return_value = search_response()
        self.client_factory = self.enterContext(
            unittest.mock.patch(
                "analytics.views.Elasticsearch",
                return_value=self.search_client,
            )
        )

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get("/analytics/")

        self.assertRedirects(
            response,
            "/login/?next=/analytics/",
            fetch_redirect_response=False,
        )
        self.client_factory.assert_not_called()

    def test_non_admin_user_gets_forbidden(self):
        user = User.objects.create_user(
            username="analytics-user",
            password="example-password",
            role=UserRole.USER,
        )
        self.client.force_login(user)

        response = self.client.get("/analytics/")

        self.assertEqual(response.status_code, 403)
        self.client_factory.assert_not_called()

    def test_admin_and_superadmin_can_search_logs(self):
        for user in (
            self.admin,
            User.objects.create_superuser(
                username="analytics-superadmin",
                password="example-password",
                role=UserRole.SUPER_ADMIN,
            ),
        ):
            with self.subTest(role=user.role):
                self.client.force_login(user)

                response = self.client.get("/analytics/")

                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, "analytics/log_search.html")
                self.assertContains(response, "database connection failed")

    def test_date_range_filters_use_inclusive_utc_bounds(self):
        self.client.force_login(self.admin)

        response = self.client.get(
            "/analytics/",
            {
                "after": "2026-12-13T10:00",
                "before": "2026-12-13T12:30",
            },
        )

        self.assertEqual(response.status_code, 200)
        query = self.search_client.search.call_args.kwargs["query"]
        self.assertEqual(
            query["bool"]["filter"],
            [
                {
                    "range": {
                        "timestamp": {
                            "gte": "2026-12-13T10:00:00+00:00",
                            "lte": "2026-12-13T12:30:00+00:00",
                        }
                    }
                }
            ],
        )

    def test_level_filter_uses_exact_keyword_match(self):
        self.client.force_login(self.admin)

        response = self.client.get("/analytics/", {"level": "WARNING"})

        self.assertEqual(response.status_code, 200)
        query = self.search_client.search.call_args.kwargs["query"]
        self.assertEqual(query["bool"]["filter"], [{"term": {"level": "WARNING"}}])

    def test_message_filter_uses_phrase_search(self):
        self.client.force_login(self.admin)

        response = self.client.get("/analytics/", {"message": "database connection"})

        self.assertEqual(response.status_code, 200)
        query = self.search_client.search.call_args.kwargs["query"]
        self.assertEqual(
            query["bool"]["must"],
            [{"match_phrase": {"message": "database connection"}}],
        )

    def test_logical_query_is_translated_and_combined_with_existing_filters(self):
        self.client.force_login(self.admin)

        response = self.client.get(
            "/analytics/",
            {
                "query": '(level = warning OR level = error) AND '
                'message contains "error occured"',
                "after": "2026-12-13T10:00",
                "message": "application",
            },
        )

        self.assertEqual(response.status_code, 200)
        query = self.search_client.search.call_args.kwargs["query"]
        self.assertEqual(
            query,
            {
                "bool": {
                    "filter": [
                        {
                            "range": {
                                "timestamp": {
                                    "gte": "2026-12-13T10:00:00+00:00",
                                }
                            }
                        }
                    ],
                    "must": [
                        {"match_phrase": {"message": "application"}},
                        {
                            "bool": {
                                "must": [
                                    {
                                        "bool": {
                                            "should": [
                                                {"term": {"level": "WARNING"}},
                                                {"term": {"level": "ERROR"}},
                                            ],
                                            "minimum_should_match": 1,
                                        }
                                    },
                                    {
                                        "match_phrase": {
                                            "message": "error occured"
                                        }
                                    },
                                ]
                            }
                        },
                    ],
                }
            },
        )

    def test_invalid_logical_query_shows_positioned_error_without_searching(self):
        self.client.force_login(self.admin)

        response = self.client.get("/analytics/", {"query": "level contains error"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "position 6.")
        self.assertTrue(response.context["form"].has_error("query"))
        self.search_client.search.assert_not_called()

    def test_reversed_date_range_is_reported_without_searching(self):
        self.client.force_login(self.admin)

        response = self.client.get(
            "/analytics/",
            {
                "after": "2026-12-13T12:30",
                "before": "2026-12-13T10:00",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].has_error("before"))
        self.search_client.search.assert_not_called()

    def test_results_are_sorted_by_score_and_paginated(self):
        sources = [
            {
                "timestamp": "2026-12-13T10:00:00+00:00",
                "level": "INFO",
                "message": f"log entry {index}",
            }
            for index in range(RESULTS_PER_PAGE)
        ]
        self.search_client.search.return_value = search_response(
            total=RESULTS_PER_PAGE + 1,
            sources=sources,
        )
        self.client.force_login(self.admin)

        response = self.client.get("/analytics/?page=2")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].number, 2)
        self.assertTrue(response.context["page_obj"].has_previous())
        self.assertEqual(self.search_client.search.call_args.kwargs["from_"], RESULTS_PER_PAGE)
        self.assertEqual(
            self.search_client.search.call_args.kwargs["sort"][0],
            {"_score": {"order": "desc"}},
        )

    def test_unavailable_elasticsearch_shows_message(self):
        self.search_client.search.side_effect = TransportError("Elasticsearch unavailable")
        self.client.force_login(self.admin)

        response = self.client.get("/analytics/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Log search is temporarily unavailable.")
        self.assertIsNone(response.context["page_obj"])


@unittest.skipUnless(
    os.environ.get("ELASTICSEARCH_TEST_URL"),
    "Set ELASTICSEARCH_TEST_URL to run Elasticsearch analytics integration tests.",
)
class ElasticsearchAnalyticsSearchIntegrationTests(TestCase):
    def setUp(self):
        self.index = f"dockerhub-analytics-test-{uuid4().hex}"
        self.elasticsearch_url = os.environ["ELASTICSEARCH_TEST_URL"]
        self.elasticsearch = Elasticsearch(
            self.elasticsearch_url,
            request_timeout=5,
            max_retries=0,
        )
        self.settings_override = override_settings(
            ELASTICSEARCH_URL=self.elasticsearch_url,
            ANALYTICS_LOG_INDEX=self.index,
        )
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.addCleanup(self.elasticsearch.close)
        self.elasticsearch.indices.create(index=self.index, mappings=LOG_MAPPING)
        for document_id, timestamp, level, message in (
            (
                "before-boundary",
                "2026-01-01T09:59:59+00:00",
                "WARNING",
                "database error",
            ),
            (
                "lower-boundary",
                "2026-01-01T10:00:00+00:00",
                "WARNING",
                "database error",
            ),
            (
                "high-relevance",
                "2026-01-01T12:00:00+00:00",
                "WARNING",
                "database error database error database error",
            ),
            (
                "upper-boundary",
                "2026-01-02T00:00:00+00:00",
                "WARNING",
                "database error",
            ),
            (
                "after-boundary",
                "2026-01-02T00:00:01+00:00",
                "WARNING",
                "database error",
            ),
            (
                "wrong-level",
                "2026-01-01T12:00:00+00:00",
                "ERROR",
                "database error",
            ),
            (
                "query-warning-phrase",
                "2026-01-01T11:00:00+00:00",
                "WARNING",
                "error occured during operation",
            ),
            (
                "query-error-phrase",
                "2026-01-01T13:00:00+00:00",
                "ERROR",
                "error occured during operation",
            ),
            (
                "query-info-phrase",
                "2026-01-01T14:00:00+00:00",
                "INFO",
                "error occured during operation",
            ),
            (
                "query-warning-other-phrase",
                "2026-01-01T15:00:00+00:00",
                "WARNING",
                "error occurred during operation",
            ),
            (
                "query-routine-error",
                "2026-01-01T16:00:00+00:00",
                "ERROR",
                "routine maintenance",
            ),
        ):
            self.elasticsearch.index(
                index=self.index,
                id=document_id,
                document={
                    "timestamp": timestamp,
                    "level": level,
                    "message": message,
                    "logger": "analytics.integration",
                    "event_id": document_id,
                    "log_file": "application.log",
                },
            )
        self.elasticsearch.indices.refresh(index=self.index)

    def tearDown(self):
        self.elasticsearch.indices.delete(index=self.index, ignore_unavailable=True)

    def test_real_search_enforces_access_and_filters_boundaries_by_relevance(self):
        anonymous_response = self.client.get("/analytics/")
        self.assertRedirects(
            anonymous_response,
            "/login/?next=/analytics/",
            fetch_redirect_response=False,
        )

        regular_user = User.objects.create_user(
            username="real-search-user",
            password="example-password",
            role=UserRole.USER,
        )
        self.client.force_login(regular_user)
        self.assertEqual(self.client.get("/analytics/").status_code, 403)

        admin = User.objects.create_user(
            username="real-search-admin",
            password="example-password",
            role=UserRole.ADMIN,
        )
        self.client.force_login(admin)
        response = self.client.get(
            "/analytics/",
            {
                "after": "2026-01-01T10:00",
                "before": "2026-01-02T00:00",
                "level": "WARNING",
                "message": "database error",
            },
        )

        self.assertEqual(response.status_code, 200)
        results = response.context["page_obj"].object_list
        self.assertEqual(
            {result["timestamp"] for result in results},
            {
                "2026-01-01T10:00:00+00:00",
                "2026-01-01T12:00:00+00:00",
                "2026-01-02T00:00:00+00:00",
            },
        )
        self.assertEqual(results[0]["timestamp"], "2026-01-01T12:00:00+00:00")
        self.assertGreater(results[0]["score"], results[1]["score"])

    def test_logical_query_example_matches_phrase_and_level_with_or_semantics(self):
        admin = User.objects.create_user(
            username="logical-query-admin",
            password="example-password",
            role=UserRole.ADMIN,
        )
        self.client.force_login(admin)

        response = self.client.get(
            "/analytics/",
            {
                "query": '(level = warning OR level = error) AND '
                'message contains "error occured"',
            },
        )

        self.assertEqual(response.status_code, 200)
        results = response.context["page_obj"].object_list
        self.assertEqual(
            {item["message"] for item in results},
            {"error occured during operation"},
        )
        self.assertEqual([item["level"] for item in results], ["ERROR", "WARNING"])

    def test_logical_query_nested_not_and_date_ranges_match_known_fixtures(self):
        admin = User.objects.create_user(
            username="nested-query-admin",
            password="example-password",
            role=UserRole.ADMIN,
        )
        self.client.force_login(admin)

        response = self.client.get(
            "/analytics/",
            {
                "query": "NOT (level = warning OR message contains routine) "
                "AND date after 2026-01-01T10:00:00Z "
                "AND date before 2026-01-02T00:00:00Z",
            },
        )

        self.assertEqual(response.status_code, 200)
        results = response.context["page_obj"].object_list
        self.assertEqual(
            {item["message"] for item in results},
            {"database error", "error occured during operation"},
        )
        self.assertEqual({item["level"] for item in results}, {"ERROR", "INFO"})

    def test_invalid_logical_query_displays_error_against_real_index(self):
        admin = User.objects.create_user(
            username="invalid-query-admin",
            password="example-password",
            role=UserRole.ADMIN,
        )
        self.client.force_login(admin)

        response = self.client.get("/analytics/", {"query": "unknown = value"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Unknown field 'unknown' at position 0.")
        self.assertTrue(response.context["form"].has_error("query"))
        self.assertIsNone(response.context["page_obj"])


class LogicalQueryTranslationTests(SimpleTestCase):
    def test_translates_criteria_to_term_phrase_and_strict_range_clauses(self):
        self.assertEqual(
            build_logical_query(parse_query("level = warning")),
            {"term": {"level": "WARNING"}},
        )
        self.assertEqual(
            build_logical_query(parse_query('message contains "disk full"')),
            {"match_phrase": {"message": "disk full"}},
        )
        self.assertEqual(
            build_logical_query(parse_query("date before 2026-01-02T03:04:05Z")),
            {"range": {"timestamp": {"lt": "2026-01-02T03:04:05+00:00"}}},
        )
        self.assertEqual(
            build_logical_query(parse_query("date after 2026-01-02T03:04:05Z")),
            {"range": {"timestamp": {"gt": "2026-01-02T03:04:05+00:00"}}},
        )

    def test_translates_nested_or_and_negation_with_explicit_boolean_semantics(self):
        expression = parse_query(
            "NOT (level = warning OR "
            "(message contains timeout AND date after 2026-01-01T00:00:00Z))"
        )

        self.assertEqual(
            build_logical_query(expression),
            {
                "bool": {
                    "must_not": [
                        {
                            "bool": {
                                "should": [
                                    {"term": {"level": "WARNING"}},
                                    {
                                        "bool": {
                                            "must": [
                                                {
                                                    "match_phrase": {
                                                        "message": "timeout"
                                                    }
                                                },
                                                {
                                                    "range": {
                                                        "timestamp": {
                                                            "gt": (
                                                                "2026-01-01T00:00:00"
                                                                "+00:00"
                                                            )
                                                        }
                                                    }
                                                },
                                            ]
                                        }
                                    },
                                ],
                                "minimum_should_match": 1,
                            }
                        }
                    ]
                }
            },
        )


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
