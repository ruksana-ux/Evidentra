"""Uvicorn event-loop factory compatible with psycopg async on Windows."""

import asyncio


def selector_loop_factory(use_subprocess: bool = False):
    return asyncio.SelectorEventLoop()
