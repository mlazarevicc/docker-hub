import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from elasticsearch import Elasticsearch
from elasticsearch.exceptions import TransportError

from analytics.log_shipping import ElasticsearchLogShipper, LogShippingError


class Command(BaseCommand):
    help = "Periodically index application JSON log lines in Elasticsearch."

    def add_arguments(self, parser):
        parser.add_argument("--interval", type=int, default=30)
        parser.add_argument("--batch-size", type=int, default=100)
        parser.add_argument("--retry-attempts", type=int, default=3)
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        if options["interval"] < 1:
            raise CommandError("--interval must be greater than zero.")
        if options["batch_size"] < 1:
            raise CommandError("--batch-size must be greater than zero.")
        if options["retry_attempts"] < 0:
            raise CommandError("--retry-attempts cannot be negative.")

        client = Elasticsearch(
            settings.ELASTICSEARCH_URL,
            request_timeout=5,
            max_retries=0,
        )
        try:
            shipper = ElasticsearchLogShipper(
                client=client,
                log_dir=settings.LOG_DIR,
                checkpoint_file=settings.LOG_SHIPPER_CHECKPOINT_FILE,
                batch_size=options["batch_size"],
                retry_attempts=options["retry_attempts"],
            )
            while True:
                try:
                    indexed_count = shipper.ship_once()
                except (LogShippingError, OSError, TransportError) as error:
                    self.stderr.write(
                        self.style.WARNING(f"Log shipping failed; will retry: {error}")
                    )
                    if options["once"]:
                        raise CommandError("Could not ship application logs.") from error
                else:
                    if indexed_count:
                        self.stdout.write(f"Indexed {indexed_count} application log(s).")

                if options["once"]:
                    return
                time.sleep(options["interval"])
        finally:
            client.close()
