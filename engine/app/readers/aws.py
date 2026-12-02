"""AWS clients from the standard credential chain: a named profile locally, the instance role
on the server. No access keys are ever read from app config."""

from functools import lru_cache
from typing import Any

import boto3
from botocore.config import Config

from app.config import get_settings


@lru_cache
def _session() -> Any:
    s = get_settings()
    return boto3.Session(profile_name=s.aws_profile or None, region_name=s.aws_region)


def client(service: str, attempts: int = 2) -> Any:
    """5 s to connect, 40 s to answer. The reader passes attempts=1 and owns its retries in one
    place (qwen._converse), so botocore and app retries never multiply."""
    return _session().client(
        service,
        config=Config(
            retries={"total_max_attempts": attempts, "mode": "standard"},
            connect_timeout=5,
            read_timeout=90,  # long invoices: the reader writes out every line
        ),
    )
