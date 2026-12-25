# Request limits

| Limit | Default | Setting | Response |
|---|---|---|---|
| Wrong or missing token, per IP address | 10 per minute | `RATE_LIMIT_AUTH_FAILURES` | 429 |
| All requests with a valid token | 120 per minute | `RATE_LIMIT_REQUESTS` | 429 |
| Booking confirmations | 20 per minute | `RATE_LIMIT_CONFIRMATIONS` | 429 |
| Request body | 64 KB | `MAX_BODY_BYTES` | 413 |

A 429 response has a `Retry-After` header. Settings can go in `backend/.env`.

- After 10 failures an address is blocked for up to a minute, even with the right token. A misconfigured tool can cause this.
- There is one token, so all guests share the last two request limits.
- Counts are kept in memory. They reset on restart, and each worker counts separately, so run one worker.
- `/`, `/health` and `/health/ready` are not limited.

## Proxies

With ngrok on the same computer, Uvicorn takes the caller's address from `X-Forwarded-For`, which it trusts only from `127.0.0.1`. Behind another proxy, set `FORWARDED_ALLOW_IPS` to that proxy's address. Never set it to `*`, or callers can choose their own address and avoid the block.
