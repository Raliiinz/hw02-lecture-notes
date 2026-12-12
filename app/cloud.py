import os
from app.storage import (
    ObjectStorage,
    STORAGE_ENDPOINT,
    STORAGE_REGION,
)

from app.dead_letter import DeadLetterQueue
from app.job_state import YdbJobStateStore
from functools import lru_cache

import boto3
import ydb
import ydb.iam

from botocore.config import Config

from app.web import WebApp
from app.ydb_storage import YdbJobRepository
from app.ymq import YmqJobQueue, YMQ_ENDPOINT, YMQ_REGION


@lru_cache(maxsize=1)
def get_ydb_pool() -> ydb.QuerySessionPool:
    driver = ydb.Driver(
        endpoint=os.environ["YDB_ENDPOINT"],
        database=os.environ["YDB_DATABASE"],
        credentials=ydb.iam.MetadataUrlCredentials(),
    )

    driver.wait(
        timeout=5,
        fail_fast=True,
    )

    return ydb.QuerySessionPool(driver)


@lru_cache(maxsize=1)
def get_repository() -> YdbJobRepository:
    return YdbJobRepository(
        pool=get_ydb_pool(),
        table_name=os.environ["YDB_TABLE"],
    )


@lru_cache(maxsize=1)
def get_queue() -> YmqJobQueue:
    client = boto3.client(
        "sqs",
        endpoint_url=YMQ_ENDPOINT,
        region_name=YMQ_REGION,
        aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
        config=Config(
            connect_timeout=3,
            read_timeout=5,
            retries={
                "mode": "standard",
                "total_max_attempts": 2,
            },
        ),
    )

    return YmqJobQueue(
        client=client,
        queue_url=os.environ["YMQ_QUEUE_URL"],
    )


@lru_cache(maxsize=1)
def get_web_app() -> WebApp:
    return WebApp(
        repository=get_repository(),
        queue=get_queue(),
    )


def handler(event, context):
    return get_web_app().handle(event)

@lru_cache(maxsize=1)
def get_storage() -> ObjectStorage:
    client = boto3.client(
        "s3",
        endpoint_url=STORAGE_ENDPOINT,
        region_name=STORAGE_REGION,
        aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
        config=Config(
            signature_version="s3v4",
            connect_timeout=5,
            read_timeout=30,
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            s3={"addressing_style": "path"},
            retries={"total_max_attempts": 2},
        ),
    )

    return ObjectStorage(
        client=client,
        bucket_name=os.environ["BUCKET_NAME"],
    )


@lru_cache(maxsize=1)
def get_state_store() -> YdbJobStateStore:
    return YdbJobStateStore(
        pool=get_ydb_pool(),
        table_name=os.environ["YDB_TABLE"],
    )


@lru_cache(maxsize=1)
def get_dead_letter() -> DeadLetterQueue:
    return DeadLetterQueue(
        client=get_queue().client,
        queue_url=os.environ["YMQ_DLQ_URL"],
    )