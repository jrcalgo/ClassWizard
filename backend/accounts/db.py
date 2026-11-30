"""Connections to the separate accounts database (ACCOUNTS_DATABASE_URL)."""

from __future__ import annotations

import os

import psycopg
from psycopg.rows import dict_row


def url() -> str:
    return os.environ["ACCOUNTS_DATABASE_URL"]


def connect() -> psycopg.Connection:
    return psycopg.connect(url(), row_factory=dict_row, connect_timeout=5)
