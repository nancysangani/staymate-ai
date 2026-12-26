# Deployment

## Image

```powershell
docker build -t staymate-api backend
```

The container listens on `PORT` (8000 if unset), runs one worker and writes no access log. Run one instance: rate limits are kept in memory. The host must provide HTTPS.

## Environment

Set these in the host's secret settings, never in the image.

| Variable | Value |
|---|---|
| `APP_ENV` | `production` (already set in the image) |
| `STAYMATE_WEBHOOK_TOKEN` | New random value: `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `DATABASE_URL` | The provider's **direct** connection string |
| `DATABASE_SSLMODE` | Optional, see below |
| `FORWARDED_ALLOW_IPS` | Optional: the proxy addresses the host documents |

Point the host's health check at `/health/ready`.

## Database connection

- A remote database uses `sslmode=require` unless you choose otherwise. This encrypts the connection but **does not verify the server's identity**, so it does not protect against an impostor server. When the provider supplies the appropriate CA certificate, use `verify-full`, which checks the certificate and the host name: add `?sslmode=verify-full&sslrootcert=/path/to/ca.pem` to the URL. The certificate file must be available inside the container; the image does not include one.
- A private network database without TLS needs `DATABASE_SSLMODE=disable`. Use this only where the provider guarantees the network is private.
- Use a direct connection, not a transaction pooler: the application sets timeouts as connection options, which some poolers reject.

## Release

Run once per release, before starting the new version:

```powershell
docker run --rm -e DATABASE_URL -e APP_ENV=production staymate-api python -m alembic upgrade head
```

Set `DATABASE_URL` in your shell first. The application refuses to start if the schema does not match the code.

## Demo data: handle before going live

Migration `0002` inserts the three room types and two **demo inventory blocks** in `room_blocks`. These are not reservations or bookings: there is no guest, quote or booking behind them.

| Room type | Rooms blocked | Dates |
|---|---|---|
| Deluxe (`ROOM001`) | 2 | 10 to 12 January 2027 |
| Premium Sea View (`ROOM002`) | 1 | 15 to 18 January 2027 |

Every new database receives them, and they **reduce availability** for those dates. When initialising production, decide deliberately what to do with them before the application receives traffic: keep them knowingly for a demo, or remove exactly these rows through a reviewed database change. Do not use `alembic downgrade` to remove them: it also deletes bookings, quotes and room types.
