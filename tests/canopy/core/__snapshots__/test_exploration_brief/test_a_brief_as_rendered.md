## What we think now

> Deploys slow down because the cache starts cold.
> Warming it at deploy is the cheapest fix:
>
> - it needs no schema change
> - the index only helps the slowest query

Leading idea: Warm the cache at deploy (`warm-cache`). Confidence: medium.

## Candidates

### Warm the cache at deploy (`warm-cache`)

Most of the slowdown after a deploy is cache misses, so filling the cache first removes it.

For:

- p95 is back to normal 9 minutes after each deploy (docs: notes/a.md)
- misses are 80% of requests in the first minute (docs: log.txt)

Against:

- one deploy was slow for an hour, with a warm cache (docs: notes/b.md)

### Add an index on orders.created_at (`add-index`)

The slowest query scans the whole table.

For: nothing yet.

Against: nothing yet.

## Open questions

- What made the deploy of the 3rd slow for an hour?

## Dead ends

- A bigger connection pool (`bigger-pool`): the pool never passes 40% in the logs
