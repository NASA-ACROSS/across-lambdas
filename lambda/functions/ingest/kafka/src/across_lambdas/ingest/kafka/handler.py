"""
Writes every record from the GCN Kafka trigger to the broker alerts bucket.

Infra handler setting: `across_lambdas.ingest.kafka.handler.handle`.
"""

import base64
import json
import os
import time
from datetime import UTC, date, datetime
from typing import Any

from across_lambdas.common.ingest.kafka import s3
from aws_lambda_powertools import Logger
from aws_lambda_powertools.utilities.typing import LambdaContext

logger = Logger(service="kafka-alerts")

MIN_TIMESTAMP_MS = 946_684_800_000  # 2000-01-01T00:00:00Z
MAX_FUTURE_SKEW_MS = 24 * 60 * 60 * 1000
METADATA_LIMIT_BYTES = 2048


@logger.inject_lambda_context
def handle(event: dict[str, Any], context: LambdaContext) -> dict[str, int]:
    bucket = os.environ["ALERTS_BUCKET"]
    bootstrap_servers = event["bootstrapServers"]
    provider = provider_from_bootstrap_servers(bootstrap_servers)
    now_ms = _now_ms()

    written = 0
    for records in event.get("records", {}).values():
        for record in records:
            write_record(bucket, provider, bootstrap_servers, record, now_ms)
            written += 1

    return {"written": written}


def write_record(
    bucket: str,
    provider: str,
    bootstrap_servers: str,
    record: dict[str, Any],
    now_ms: int,
) -> str:
    key = s3.alert_key(
        provider=provider,
        topic=record["topic"],
        day=alert_date(record.get("timestamp"), now_ms),
        partition=record["partition"],
        offset=record["offset"],
    )
    value = record.get("value")
    body = base64.b64decode(value, validate=True) if value else b""

    s3.put_alert(bucket, key, body, build_metadata(record, bootstrap_servers))

    logger.info(
        "message written",
        topic=record["topic"],
        partition=record["partition"],
        offset=record["offset"],
        bucket=bucket,
        key=key,
        size=len(body),
    )
    return key


def provider_from_bootstrap_servers(bootstrap_servers: str) -> str:
    """Hostname of the first bootstrap server, e.g. `kafka.gcn.nasa.gov`."""
    first = bootstrap_servers.split(",")[0].strip()
    host = first.rsplit(":", 1)[0] if ":" in first else first
    if not host:
        raise ValueError(f"Cannot determine provider from {bootstrap_servers!r}")
    return host


def alert_date(timestamp: Any, now_ms: int) -> date:
    """UTC date of the Kafka timestamp, or of processing time if implausible."""
    is_number = isinstance(timestamp, int | float) and not isinstance(timestamp, bool)
    if not (is_number and MIN_TIMESTAMP_MS <= timestamp <= now_ms + MAX_FUTURE_SKEW_MS):
        timestamp = now_ms
    return datetime.fromtimestamp(timestamp / 1000, tz=UTC).date()


def build_metadata(record: dict[str, Any], bootstrap_servers: str) -> dict[str, str]:
    metadata = {
        "topic": str(record["topic"]),
        "partition": str(record["partition"]),
        "offset": str(record["offset"]),
        "bootstrap-servers": bootstrap_servers,
    }
    if record.get("timestamp") is not None:
        metadata["timestamp"] = str(record["timestamp"])
    if record.get("timestampType"):
        metadata["timestamp-type"] = str(record["timestampType"])

    # S3 caps user metadata at 2 KB, so drop optional fields that do not fit.
    optional = {}
    if record.get("key"):
        optional["kafka-key"] = str(record["key"])
    if record.get("headers"):
        optional["kafka-headers"] = encode_headers(record["headers"])
    for name, value in optional.items():
        if metadata_size({**metadata, name: value}) <= METADATA_LIMIT_BYTES:
            metadata[name] = value
        else:
            metadata[f"{name}-omitted"] = "true"

    return metadata


def encode_headers(headers: list[dict[str, list[int]]]) -> str:
    """
    Kafka headers arrive as `[{name: [byte, ...]}]` with possibly signed bytes;
    store them as compact JSON `[[name, base64], ...]` to keep order/duplicates.
    """
    pairs = [
        [name, base64.b64encode(bytes(b & 0xFF for b in value)).decode("ascii")]
        for header in headers
        for name, value in header.items()
    ]
    return json.dumps(pairs, separators=(",", ":"))


def metadata_size(metadata: dict[str, str]) -> int:
    return sum(len(k.encode()) + len(v.encode()) for k, v in metadata.items())


def _now_ms() -> int:
    return int(time.time() * 1000)
