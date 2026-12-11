import functools
from datetime import date
from typing import Any

# At runtime, common gets boto3 from the Lambda Python 3.13 runtime.
# If we need this to be locked to a specific version, we have to specify
# it as a dependency.
import boto3


@functools.cache
def client() -> Any:
    return boto3.client("s3")


def put_alert(bucket: str, key: str, body: bytes, metadata: dict[str, str]) -> None:
    # The alerts bucket policy rejects uploads without SSE-S3.
    client().put_object(
        Bucket=bucket,
        Key=key,
        Body=body,
        Metadata=metadata,
        ServerSideEncryption="AES256",
    )


def alert_key(provider: str, topic: str, day: date, partition: int, offset: int) -> str:
    """Deterministic key, so redelivered records overwrite the same object."""

    # Prefix shared by every alert from a provider topic.
    # Transformers subscribe to S3 events by this prefix (e.g. the
    # `gcn-lvk-transform` EventBridge rule), so its format must stay in sync with
    # the infrastructure rules.
    prefix = f"provider={provider}/topic={topic}/"

    return f"{prefix}date={day.isoformat()}/{partition}-{offset}"
