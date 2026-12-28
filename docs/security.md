# Security and privacy

## Authentication

Every `/api` route needs the `x-staymate-token` header, matching `STAYMATE_WEBHOOK_TOKEN`. `/`, `/health` and `/health/ready` are public. Production refuses to start without a token of at least 32 characters. There is one shared token and no per-guest login.

The ElevenLabs tools authenticate with this header. The backend receives no ElevenLabs post-call webhooks, so there is no signature to verify.

## Data handling

- Names, phone numbers and emails are stored in PostgreSQL. Preview, confirm and lookup responses don't return them.
- Application logs hold no request bodies, headers or exception messages.
- The public demo may record and store conversations according to the ElevenLabs consent notice and settings. Visitors should use fictitious data.
- Database server logging is restricted by `docker-compose.yml` for local use only. Review the equivalent settings of a hosted database.
- Old quotes and guest details are removed by a [cleanup command](database.md#data-retention) that has to be run or scheduled.

## Request limits

| Limit | Default | Setting | Response |
|---|---|---|---|
| Wrong or missing token, per connecting address | 10 per minute | `RATE_LIMIT_AUTH_FAILURES` | 429 |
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

The failed-token limit counts the address Uvicorn reports for a request. Uvicorn takes that from `X-Forwarded-For` only when the connection comes from a trusted proxy, by default the same machine. Otherwise it is the address of whatever connected, which behind a hosting proxy is the proxy.

So on Render, different callers may be counted together. Which address the application actually sees there has not been measured. If it is shared:

- A correct token is still accepted, however many wrong attempts others made.
- After 10 failures, other wrong or missing tokens from the same address get 429 instead of 401.
- The two limits for valid requests are not affected: they never depended on the address.

To count callers separately, set `FORWARDED_ALLOW_IPS` to the proxy addresses, only if Render documents them. Set it as a real environment variable, because Uvicorn does not read it from `.env`. Never set it to `*`: production refuses to start.
