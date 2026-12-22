"""Run the local MCP server (ADR 0022)."""

import argparse
import logging
import sys
from contextlib import closing
from pathlib import Path

from uirasu.adapters.sqlite_migrations import connect_readonly
from uirasu.adapters.sqlite_repository import SqlitePriceHistoryRepository
from uirasu.app.deal_queries import DealQueries
from uirasu.config.loader import load_config
from uirasu.mcp.server import create_server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    logging.basicConfig(stream=sys.stderr)
    items = load_config(args.config).curated_items_for_radar()
    with closing(connect_readonly(args.database)) as db:
        create_server(DealQueries(SqlitePriceHistoryRepository(db), items)).run(transport="stdio")


if __name__ == "__main__":
    main()
