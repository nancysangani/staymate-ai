# Deployment

The live demo runs the FastAPI backend on **Render** and PostgreSQL on **Neon**. The voice agent is hosted by ElevenLabs.

| Part | Address |
|---|---|
| Backend | https://staymate-ai-api.onrender.com/ |
| Readiness | https://staymate-ai-api.onrender.com/health/ready |

For running on your own computer, see [Local development](../README.md#local-development).

## Render

Create a web service from this repository with these settings. They are what the repository supports; dashboard settings aren't stored in it, so compare them with your service.

| Setting | Value |
|---|---|
| Runtime | Docker |
| Root directory | `backend` |
| Health check path | `/health/ready` |

The [Dockerfile](../backend/Dockerfile) listens on the port Render provides in `PORT`, runs one worker and writes no access log. Run one instance, because rate limits are kept in memory. Render provides HTTPS.

On the free plan the service sleeps after about 15 minutes without traffic and takes about a minute to wake. The first voice tool call after that can time out, so open the readiness address before a demo. Paid plans don't sleep.

## Environment variables

Set these in Render's environment settings. Never commit them or build them into the image.

| Variable | Value |
|---|---|
| `APP_ENV` | `production` (already set in the image) |
| `STAYMATE_WEBHOOK_TOKEN` | Required, 32 characters or more: `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `DATABASE_URL` | Neon's **direct** connection string |
| `DATABASE_SSLMODE` | Optional, see below |
| `FORWARDED_ALLOW_IPS` | Optional: only proxy addresses that Render documents, never `*` |
| `CORS_ALLOWED_ORIGINS` | Not needed: the agent calls the API server to server |

The same token goes into ElevenLabs as the secret `x-staymate-token` header. To replace it, update both; calls fail until they match.

## Neon

- Use the **direct** connection string, whose host name has no `-pooler`. The application sets timeouts as connection options, which a transaction pooler may reject.
- `postgres://` and `postgresql://` forms are accepted and use the psycopg2 driver.
- A remote database uses `sslmode=require` unless you choose otherwise. This encrypts the connection but **does not verify the server's identity**. Use `sslmode=verify-full` when you have the appropriate CA certificate available to the container.
- `DATABASE_SSLMODE=disable` is only for a private network that the provider guarantees. Don't use it with Neon.
- On the free plan the database suspends after 5 idle minutes and resumes on the next connection.

## Migrations

The image does not migrate on start. Apply migrations before releasing code that needs them, from a trusted computer with the dependencies installed. In `backend`, with the virtual environment active:

```powershell
$env:APP_ENV = "production"
$env:DATABASE_URL = Read-Host "Neon direct connection string" -MaskInput
python -m alembic current
python -m alembic upgrade head
Remove-Item Env:DATABASE_URL, Env:APP_ENV
```

`APP_ENV=production` makes TLS the default for a remote database when no explicit SSL mode is configured. In development mode, this production default is not applied. An explicit `sslmode` in the connection URL or `DATABASE_SSLMODE` setting still takes precedence in either mode. It is a default, not a guarantee. Check that neither is set to `disable`, `allow` or `prefer`.

`-MaskInput` needs PowerShell 7.1 or later; on Windows PowerShell 5.1 leave it out, and close the window afterwards. Session variables override `backend\.env`, so always remove them. Back up before any schema change, and don't run `downgrade` against live data.

## Data cleanup

No cleanup job is configured for the hosted database. To run it by hand, in `backend` with the virtual environment active:

```powershell
$env:APP_ENV = "production"
$env:DATABASE_URL = Read-Host "Neon direct connection string" -MaskInput
python -m app.maintenance.cleanup --dry-run
```

Check the counts. To apply them, run `python -m app.maintenance.cleanup` in the same window. Then always clear the variables:

```powershell
Remove-Item Env:DATABASE_URL, Env:APP_ENV
```

The command applies the [retention rules](database.md#data-retention). Removed data can't be recovered.

## Verify a release

1. `/health/ready` returns `{"status":"ready"}`.
2. A request to `/api/hotel/info` without a token gets 401.
3. One test booking through the demo, followed by a lookup.

## Docker image elsewhere

From the repository root:

```powershell
docker build -t staymate-api backend
```

The container listens on `PORT` (8000 if unset). The host must provide HTTPS.

## Demo data: handle before going live

Migration `0002` inserts the three room types and two **demo inventory blocks** in `room_blocks`. These are not reservations or bookings: there is no guest, quote or booking behind them.

| Room type | Rooms blocked | Dates |
|---|---|---|
| Deluxe (`ROOM001`) | 2 | 10 to 12 January 2027 |
| Premium Sea View (`ROOM002`) | 1 | 15 to 18 January 2027 |

Every new database receives them, and they **reduce availability** for those dates. When initialising production, decide deliberately what to do with them before the application receives traffic: keep them knowingly for a demo, or remove exactly these rows through a reviewed database change. Do not use `alembic downgrade` to remove them: it also deletes bookings, quotes and room types.
