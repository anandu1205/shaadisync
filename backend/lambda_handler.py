"""API Gateway v2 Lambda entry point. Local API startup never imports this module."""

import os
from functools import lru_cache

from backend.main import create_app
from backend.persistence.dynamodb import DynamoRepository


@lru_cache(maxsize=1)
def _adapter():
    import boto3
    from botocore.config import Config
    from mangum import Mangum

    table = os.environ["SHAADISYNC_TABLE_NAME"]
    client_id = os.environ["SHAADISYNC_COGNITO_CLIENT_ID"]
    if not client_id:
        raise RuntimeError("A Cognito app client is required")
    config = Config(connect_timeout=0.5, read_timeout=1.0, retries={"mode": "standard", "total_max_attempts": 1})
    repository = DynamoRepository(boto3.client("dynamodb", config=config), table)
    return Mangum(create_app(cloud_mode=True, gateway_client_id=client_id, repository=repository), lifespan="off")


def handler(event, context):
    return _adapter()(event, context)
