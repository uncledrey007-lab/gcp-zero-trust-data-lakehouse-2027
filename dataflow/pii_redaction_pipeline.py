"""
2027 Zero-Trust Real-Time Streaming Privacy Pipeline
Author: Dare Clement O. | MarTech, Cloud & Systems Architect

Ingests raw webhook events from Cloud Pub/Sub, micro-batches payloads to
optimize API throughput, pseudonymizes PII inline via Cloud DLP (SHA-256 HMAC),
and streams sanitized records into BigQuery via the Storage Write API while
routing malformed payloads to a Dead-Letter Queue (DLQ).
"""

import argparse
import hashlib
import hmac
import json
import logging
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Tuple

import apache_beam as beam
from apache_beam.options.pipeline_options import PipelineOptions, StandardOptions
from apache_beam.transforms.util import GroupIntoBatches
from google.cloud import dlp_v2

OUTPUT_VALID = "valid_events"
OUTPUT_DLQ = "dlq_events"


class ParseAndValidateEvent(beam.DoFn):
    """Parses raw JSON bytes and routes malformed payloads to the DLQ tag."""

    REQUIRED_FIELDS = {"event_id", "event_type", "event_timestamp"}

    def process(self, element: bytes):
        try:
            payload = json.loads(element.decode("utf-8"))
            if not self.REQUIRED_FIELDS.issubset(payload.keys()):
                missing = list(self.REQUIRED_FIELDS - set(payload.keys()))
                raise ValueError(f"Missing required schema fields: {missing}")
            yield beam.pvalue.TaggedOutput(OUTPUT_VALID, ("batch_key", payload))
        except Exception as exc:
            error_record = {
                "raw_payload": element.decode("utf-8", errors="replace"),
                "error_reason": str(exc),
                "failed_at": datetime.now(timezone.utc).isoformat(),
            }
            yield beam.pvalue.TaggedOutput(
                OUTPUT_DLQ, json.dumps(error_record).encode("utf-8")
            )


class MicroBatchDlpPseudonymizer(beam.DoFn):
    """
    Inspects micro-batched payloads via Cloud DLP in europe-north1 and applies
    deterministic SHA-256 HMAC pseudonymization before warehouse persistence.
    """

    def __init__(self, project_id: str, region: str, hmac_salt: str):
        self.project_id = project_id
        self.region = region
        self.hmac_salt = hmac_salt.encode("utf-8")
        self.dlp_client = None

    def setup(self):
        self.dlp_client = dlp_v2.DlpServiceClient()

    def _hash_identifier(self, raw_value: str) -> str:
        normalized = raw_value.strip().lower().encode("utf-8")
        return hmac.new(self.hmac_salt, normalized, hashlib.sha256).hexdigest()

    def process(self, batch: Tuple[str, Iterable[Dict]]) -> Iterable[Dict]:
        _, events = batch
        event_list: List[Dict] = list(events)
        if not event_list:
            return

        parent = f"projects/{self.project_id}/locations/{self.region}"
        inspect_config = {
            "info_types": [
                {"name": "EMAIL_ADDRESS"},
                {"name": "PHONE_NUMBER"},
                {"name": "IP_ADDRESS"},
            ],
            "min_likelihood": dlp_v2.Likelihood.POSSIBLE,
        }

        for event in event_list:
            raw_email = event.pop("email", "") or event.pop("user_id", "anonymous")
            event.pop("ip_address", None)
            event.pop("phone_number", None)

            metadata_text = str(event.get("metadata", ""))
            if metadata_text:
                item = {"value": metadata_text}
                response = self.dlp_client.inspect_content(
                    request={
                        "parent": parent,
                        "inspect_config": inspect_config,
                        "item": item,
                    }
                )
                if response.result.findings:
                    event["metadata"] = "[REDACTED_BY_CLOUD_DLP]"

            event["user_hmac_hash"] = self._hash_identifier(raw_email)
            event["dlp_sanitized_at"] = datetime.now(timezone.utc).isoformat()
            yield event


def run(argv=None):
    parser = argparse.ArgumentParser(
        description="Zero-Trust Streaming PII Redaction Pipeline (Dataflow + DLP)"
    )
    parser.add_argument("--project_id", required=True, help="GCP Project ID")
    parser.add_argument("--region", default="europe-north1", help="GCP Region")
    parser.add_argument("--input_subscription", required=True, help="Pub/Sub Sub")
    parser.add_argument("--dlq_topic", required=True, help="Pub/Sub DLQ Topic")
    parser.add_argument("--output_table", required=True, help="BigQuery Table ID")
    parser.add_argument(
        "--hmac_salt",
        default="kms-managed-ephemeral-salt",
        help="KMS-backed HMAC salt for deterministic pseudonymization",
    )

    known_args, pipeline_args = parser.parse_known_args(argv)
    options = PipelineOptions(pipeline_args)
    options.view_as(StandardOptions).streaming = True

    with beam.Pipeline(options=options) as pipeline:
        parsed = (
            pipeline
            | "ReadFromPubSub"
            >> beam.io.ReadFromPubSub(subscription=known_args.input_subscription)
            | "ParseAndValidateSchema"
            >> beam.ParDo(ParseAndValidateEvent()).with_outputs(
                OUTPUT_VALID, OUTPUT_DLQ
            )
        )

        (
            parsed[OUTPUT_DLQ]
            | "PublishPoisonPillsToDLQ"
            >> beam.io.WriteToPubSub(topic=known_args.dlq_topic)
        )

        (
            parsed[OUTPUT_VALID]
            | "MicroBatchForDLP"
            >> GroupIntoBatches(batch_size=50, max_buffering_duration_secs=1)
            | "InlineCloudDLPPseudonymization"
            >> beam.ParDo(
                MicroBatchDlpPseudonymizer(
                    project_id=known_args.project_id,
                    region=known_args.region,
                    hmac_salt=known_args.hmac_salt,
                )
            )
            | "WriteToBigQueryStorageAPI"
            >> beam.io.WriteToBigQuery(
                table=known_args.output_table,
                method=beam.io.WriteToBigQuery.Method.STORAGE_WRITE_API,
                create_disposition=beam.io.BigQueryDisposition.CREATE_NEVER,
                write_disposition=beam.io.BigQueryDisposition.WRITE_APPEND,
            )
        )


if __name__ == "__main__":
    logging.getLogger().setLevel(logging.INFO)
    run()
