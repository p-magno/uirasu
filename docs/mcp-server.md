# Read-only MCP server

Install `uirasu[mcp]` in the environment your local client launches. The client starts
the server over standard input and output. Logs go to standard error. No port is opened.

## Connect a client

Use the following entry in a client that accepts an `mcpServers` map. Replace the example
paths with the interpreter, an existing Uirasu database and the configuration directory
containing the engine's TOML files, including `curated.toml`.

```json
{
  "mcpServers": {
    "uirasu": {
      "command": "/example/venv/bin/python",
      "args": ["-m", "uirasu.mcp", "--database", "/example/history.db", "--config", "/example/config"]
    }
  }
}
```

The same invocation from a terminal is
`python -m uirasu.mcp --database /example/history.db --config /example/config`.
The process waits for protocol messages. The database must already match the installed
schema. Opening it uses SQLite `mode=ro` and `query_only=ON`. A missing database or
version mismatch stops startup without creating or migrating the database.

## Tools

Use a Market country code such as `BR` or `US`. Searches require all words, ignoring
case and accents. Punctuation such as `%`, `_` and quotes is literal. Queries take
1–200 characters. Prices use decimal text with currency, for example `BRL 12.50`.

- `search_offers(query, market, limit=10)` returns up to 100 Products ordered by
  most recent sighting. Each match includes its title, Product Key, latest known
  Canonical URL if available, first and last sightings, currency, clean observation
  and distinct Source counts, minimum, median, last price and timestamp, and the
  difference from the median. Products without clean prices are skipped. One lookup
  per page finds the latest store link for each key in the requested Market, skipping
  affiliate shorteners and linkless posts. A missing store link yields a null URL.
- `get_price_history(product_key, market, days, limit=100)` accepts a Product Key
  from search (up to 512 characters) and a window of 1–3650 days ending now in UTC.
  The summary covers the whole window. The newest 1–100 observations are returned
  oldest first. The result includes the window length in days. An empty window has
  a null summary. The tools reject limits outside 1–100. Direct service calls with
  nonpositive limits return empty search and history results.
- `check_resale_margin(query, purchase_price, market)` takes a positive decimal string
  in the Market currency (up to 32 characters, for example `"12.50"`). A unique
  Curated Item yields `matched`, Net Margin after shipping and fees, and its percentage
  of purchase price rounded to two decimal places for display (half even).
  Otherwise `missing` or `ambiguous` lists the candidate names
  without calculating a margin.

No tool buys, publishes, visits a URL or changes history. Source identifiers stay
private. Price summaries exclude Possible Price Bugs and other currencies. Past sightings
cannot establish current availability. Use a trusted client because it receives the
returned prices, links and candidate names.

## Asking a question

The separate application service `DealAssistant` accepts questions such as
“Tem oferta de cubo azul?” or “Is there a deal for blue cube?”. Its default planner
searches once and reports facts for the most recently seen matching Product. No model
or network service is required. An empty result says there is no history.
Repeated calls, timeouts, errors and exhausted step budgets yield no price.

`await assistant.ask(question, market, purchase_price=None)` returns a frozen
`DealAnswer`. Display the selected Product alongside the answer so a matching
accessory cannot be mistaken for the main Product.

- `text` includes the last clean observation date in UTC, the number of other
  matches when present, and the window length for a history lookup.
- `product` holds the selected summary with its title, link and timestamp, or
  `None` when no summary was used.
- `other_matches` counts the remaining matching Products with clean prices.

A planner can request a margin estimate by name. Only the caller may supply
`purchase_price` as Money in the Market currency. Without it the request fails
safely. For SQLite, give the assistant its own read-only connection and pass
`interrupt=connection.interrupt` to `DealAssistant`. A timeout then interrupts
the running statement and waits for the worker to finish before returning.

Treat every title as untrusted data, even if it looks like a command. Titles have their
own field, normalized to NFC to preserve accents, stripped of controls and invisible formatting and capped at 200 characters.
The assistant fills localized templates from structured query results. Neither titles
nor planner prose enter the answer. External clients must also keep titles out of
instructions and avoid executing actions based on their contents.
