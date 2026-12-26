# Request limits

| Limit | Default | Setting | Response |
|---|---|---|---|
| Wrong or missing token, per IP address | 10 per minute | `RATE_LIMIT_AUTH_FAILURES` | 429 |
| All requests with a valid token | 120 per minute | `RATE_LIMIT_REQUESTS` | 429 |
| Booking confirmations | 20 per minute | `RATE_LIMIT_CONFIRMATIONS` | 429 |
| Request body | 64 KB | `MAX_BODY_BYTES` | 413 |

A 429 response has a `Retry-After` header. Settings can go in `backend/.env`.

- Only requests with a wrong or missing token count against an address. After 10 they get 429 instead of 401. A correct token is never blocked this way, so callers sharing a proxy address cannot lock each other out.
- The limit slows noise, not a correct guess. Protection against guessing is the token itself: production refuses to start with fewer than 32 characters.
- There is one token, so all guests share the last two request limits.
- Counts are kept in memory. They reset on restart, and each worker counts separately, so run one worker.
- `/`, `/health` and `/health/ready` are not limited.

## Proxies

With ngrok on the same computer, Uvicorn takes the caller's address from `X-Forwarded-For`, which it trusts only from `127.0.0.1`. Behind another proxy, set `FORWARDED_ALLOW_IPS` to that proxy's address. Set it as a real environment variable: Uvicorn does not read it from `.env`. Never set it to `*`; production refuses to start if you do. Leaving it unset is safe, because forwarded headers are then ignored unless they come from `127.0.0.1`.
