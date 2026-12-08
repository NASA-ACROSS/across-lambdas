import base64
import json
from dataclasses import dataclass
from typing import cast
from unittest.mock import MagicMock

import across_lambdas.ingest.kafka.handler as module
import pytest
from across_lambdas.common.ingest.kafka import s3
from aws_lambda_powertools.utilities.typing import LambdaContext

BUCKET = "test-broker-alerts"
NOW_MS = 1_764_892_800_000  # 2025-12-05T00:00:00Z
TS_MS = 1_764_633_600_000  # 2025-12-02T00:00:00Z
BOOTSTRAP = "kafka.gcn.nasa.gov:9092,kafka2.gcn.nasa.gov:9092"


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


@dataclass
class FakeLambdaContext:
    function_name: str = "ingest-kafka"
    memory_limit_in_mb: int = 256
    invoked_function_arn: str = (
        "arn:aws:lambda:us-east-2:123456789012:function:ingest-kafka"
    )
    aws_request_id: str = "request-id"


def kafka_record(**overrides) -> dict:
    record = {
        "topic": "igwn.gwalert",
        "partition": 0,
        "offset": 15,
        "timestamp": TS_MS,
        "timestampType": "CREATE_TIME",
        "key": b64(b"alert-key"),
        "value": b64(b'{"superevent_id": "S251202a"}'),
        "headers": [{"source": [103, 99, 110]}],
    }
    record.update(overrides)
    return {k: v for k, v in record.items() if v is not None}


def kafka_event(*records: dict) -> dict:
    grouped: dict[str, list[dict]] = {}
    for record in records:
        grouped.setdefault(f"{record['topic']}-{record['partition']}", []).append(
            record
        )
    return {
        "eventSource": "SelfManagedKafka",
        "bootstrapServers": BOOTSTRAP,
        "records": grouped,
    }


@pytest.fixture(autouse=True)
def mock_s3_client(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    mock = MagicMock()
    monkeypatch.setattr(s3, "client", lambda: mock)
    return mock


@pytest.fixture(autouse=True)
def env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALERTS_BUCKET", BUCKET)
    monkeypatch.setattr(module, "_now_ms", lambda: NOW_MS)


def put_calls(mock_s3_client: MagicMock) -> list[dict]:
    return [c.kwargs for c in mock_s3_client.put_object.call_args_list]


class TestHandle:
    def test_should_write_one_object_per_record_across_topics_and_partitions(
        self, mock_s3_client: MagicMock
    ):
        event = kafka_event(
            kafka_record(partition=0, offset=1),
            kafka_record(partition=0, offset=2),
            kafka_record(partition=1, offset=7),
            kafka_record(topic="gcn.heartbeat", offset=3),
        )

        result = module.handle(event, cast(LambdaContext, FakeLambdaContext()))

        assert result == {"written": 4}
        assert sorted(c["Key"] for c in put_calls(mock_s3_client)) == [
            "provider=kafka.gcn.nasa.gov/topic=gcn.heartbeat/date=2025-12-02/0-3",
            "provider=kafka.gcn.nasa.gov/topic=igwn.gwalert/date=2025-12-02/0-1",
            "provider=kafka.gcn.nasa.gov/topic=igwn.gwalert/date=2025-12-02/0-2",
            "provider=kafka.gcn.nasa.gov/topic=igwn.gwalert/date=2025-12-02/1-7",
        ]

    def test_should_write_raw_value_encrypted_with_metadata(
        self, mock_s3_client: MagicMock
    ):
        module.handle(
            kafka_event(kafka_record()), cast(LambdaContext, FakeLambdaContext())
        )

        [call] = put_calls(mock_s3_client)
        assert call["Bucket"] == BUCKET
        assert call["Body"] == b'{"superevent_id": "S251202a"}'
        assert call["ServerSideEncryption"] == "AES256"
        assert call["Metadata"] == {
            "topic": "igwn.gwalert",
            "partition": "0",
            "offset": "15",
            "bootstrap-servers": BOOTSTRAP,
            "timestamp": str(TS_MS),
            "timestamp-type": "CREATE_TIME",
            "kafka-key": b64(b"alert-key"),
            "kafka-headers": json.dumps([["source", b64(b"gcn")]]).replace(" ", ""),
        }

    def test_should_write_empty_body_and_skip_absent_fields_when_missing(
        self, mock_s3_client: MagicMock
    ):
        module.handle(
            kafka_event(kafka_record(key=None, value=None, headers=None)),
            cast(LambdaContext, FakeLambdaContext()),
        )

        [call] = put_calls(mock_s3_client)
        assert call["Body"] == b""
        assert not {"kafka-key", "kafka-headers"} & call["Metadata"].keys()

    def test_should_write_same_key_when_record_is_redelivered(
        self, mock_s3_client: MagicMock
    ):
        event = kafka_event(kafka_record())
        module.handle(event, cast(LambdaContext, FakeLambdaContext()))
        module.handle(event, cast(LambdaContext, FakeLambdaContext()))

        first, second = put_calls(mock_s3_client)
        assert first["Key"] == second["Key"]

    def test_should_raise_when_s3_write_fails(self, mock_s3_client: MagicMock):
        mock_s3_client.put_object.side_effect = RuntimeError("AccessDenied")

        with pytest.raises(RuntimeError):
            module.handle(
                kafka_event(kafka_record()), cast(LambdaContext, FakeLambdaContext())
            )

    def test_should_log_one_entry_per_record(self, caplog: pytest.LogCaptureFixture):
        module.handle(
            kafka_event(kafka_record(offset=1), kafka_record(offset=2)),
            cast(LambdaContext, FakeLambdaContext()),
        )

        written = [r for r in caplog.records if r.getMessage() == "message written"]
        assert [(getattr(r, "offset"), getattr(r, "key")) for r in written] == [
            (1, "provider=kafka.gcn.nasa.gov/topic=igwn.gwalert/date=2025-12-02/0-1"),
            (2, "provider=kafka.gcn.nasa.gov/topic=igwn.gwalert/date=2025-12-02/0-2"),
        ]


class TestProvider:
    @pytest.mark.parametrize(
        "servers, expected",
        [
            ("kafka.gcn.nasa.gov:9092", "kafka.gcn.nasa.gov"),
            (" kafka.gcn.nasa.gov:9092 , other:9092", "kafka.gcn.nasa.gov"),
            ("kafka.gcn.nasa.gov", "kafka.gcn.nasa.gov"),
        ],
    )
    def test_should_use_first_bootstrap_host_without_port(
        self, servers: str, expected: str
    ):
        assert module.provider_from_bootstrap_servers(servers) == expected

    def test_should_raise_when_bootstrap_servers_empty(self):
        with pytest.raises(ValueError):
            module.provider_from_bootstrap_servers("")


class TestAlertDate:
    @pytest.mark.parametrize(
        "timestamp",
        [None, 0, -1, "1764633600000", 1_764_633_600, NOW_MS + 2 * 86_400_000],
        ids=["missing", "zero", "negative", "string", "seconds", "future"],
    )
    def test_should_use_processing_date_when_timestamp_implausible(self, timestamp):
        assert module.alert_date(timestamp, NOW_MS).isoformat() == "2025-12-05"

    def test_should_use_record_date_when_timestamp_valid(self):
        assert module.alert_date(TS_MS, NOW_MS).isoformat() == "2025-12-02"


class TestMetadata:
    def test_should_omit_headers_that_exceed_s3_metadata_limit(self):
        record = kafka_record(headers=[{"big": [120] * 3000}])

        metadata = module.build_metadata(record, BOOTSTRAP)

        assert "kafka-headers" not in metadata
        assert metadata["kafka-headers-omitted"] == "true"
        assert metadata["kafka-key"] == b64(b"alert-key")
        assert module.metadata_size(metadata) <= module.METADATA_LIMIT_BYTES

    def test_should_encode_signed_header_bytes(self):
        record = kafka_record(headers=[{"h": [-1, 0]}])

        metadata = module.build_metadata(record, BOOTSTRAP)

        assert json.loads(metadata["kafka-headers"]) == [["h", b64(b"\xff\x00")]]
