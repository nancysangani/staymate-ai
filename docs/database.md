# Database

## Design

| Table | Holds | Key constraints |
|---|---|---|
| `room_types` | Category, price, capacity, room count, amenities | unique name; price, capacity > 0 |
| `quotes` | Stay, guest, quoted price, status, expiry | FK to `room_types`; valid status; check-out after check-in |
| `bookings` | Stay, guest, price, status | FK to `room_types`; optional unique FK to `quotes` |
| `room_blocks` | Rooms taken without a guest booking (simulated reservations) | FK to `room_types`; quantity > 0 |

Availability is `total_rooms` minus the busiest night's bookings and blocks. Nights and totals are calculated, not stored. A booking copies the stay details from its quote on purpose: it is the permanent record, and old quotes can then be deleted.

Timestamps are `timestamptz` (UTC). Stay dates are plain dates, judged against the hotel's time zone.

## Quote states

`pending` can become `consumed` (booked), `expired` (confirm attempted after 10 minutes), `price_changed` or `discarded` (withdrawn by the agent). `consumed` never changes; `expired` and `price_changed` can still be marked `discarded`. None of them can be booked again. Confirming a `consumed` quote again within 24 hours returns the same booking, so a retry is safe. An unused quote can stay `pending` after its expiry time; it still cannot be confirmed. A quote never holds a room.

## Concurrency

Isolation is READ COMMITTED. Confirmation runs in one transaction:

1. Lock the quote row (`FOR UPDATE`), so one quote cannot be booked twice.
2. Lock the room type row (`FOR NO KEY UPDATE`, which does not block new quotes), so confirmations for that category run one at a time.
3. Recheck dates, price, capacity and availability.
4. Insert the booking, mark the quote `consumed`, commit.

Other categories are not blocked. Waiting longer than 5 seconds for a lock returns 503.

**Rule for new code:** anything that adds a booking or room block, or changes inventory, must lock the room type row first. The database has no constraint that prevents overselling by itself.

## Setup (Windows PowerShell)

Needs Docker Desktop. From the repository root:

1. Generate a password: `python -c "import secrets; print(secrets.token_hex(16))"`
2. Add to `backend\.env`, using that password in all three places:

```
POSTGRES_PASSWORD=<password>
DATABASE_URL=postgresql+psycopg2://staymate:<password>@127.0.0.1:5432/staymate
TEST_DATABASE_URL=postgresql+psycopg2://staymate:<password>@127.0.0.1:5432/staymate_test
```

If port 5432 is taken, also add `POSTGRES_PORT=5433` and use 5433 in both URLs.

3. Start and migrate:

```powershell
docker compose --env-file backend/.env up -d --wait
cd backend
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m alembic upgrade head
python -m pytest -q
python -m uvicorn app.main:app --reload --no-access-log
```

The application refuses to start if the database is unreachable or not migrated.

Tests **erase** the database in `TEST_DATABASE_URL`. Its name must end in `_test`.

## Data retention

| Data | Handling |
|---|---|
| Unused quotes | Deleted 24 hours after they expire |
| Used quotes | Deleted 7 days after they expire; the booking stays |
| Guest details on bookings | Anonymised 90 days after check-out |

From `backend`:

```powershell
python -m app.maintenance.cleanup --dry-run
python -m app.maintenance.cleanup
python -m app.maintenance.cleanup --anonymise-booking STAY-XXXXXXXX
```

The last command is for a guest who asks for removal. None of these can be undone.

To run it daily at 3 am, from `backend`:

```powershell
$dir = (Get-Location).Path
$action = New-ScheduledTaskAction -Execute "$dir\.venv\Scripts\python.exe" -Argument "-m app.maintenance.cleanup" -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -Daily -At 3am
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable
Register-ScheduledTask -TaskName "StayMate cleanup" -Action $action -Trigger $trigger -Settings $settings
```

Docker must be running at the time.

## Logs and tunnels

`docker-compose.yml` stops PostgreSQL logging failed statements and error details. For a server not started by Compose, set `log_min_error_statement`, `log_error_verbosity` and `log_parameter_max_length_on_error` the same way.

ngrok can keep copies of requests, including the token and guest details. Start it with `ngrok http 8000 --inspect=false` and check the traffic settings in your ngrok dashboard.

## Health checks

| Path | Meaning | Response |
|---|---|---|
| `/health` | The application is running | always 200 |
| `/health/ready` | The database answers and is at the latest migration | 200 `ready` or 503 `not_ready` |

Neither needs a token or reveals database details. An unreachable database can take a few seconds to report.

## Migrations

Run from `backend`:

| Task | Command |
|---|---|
| Upgrade | `python -m alembic upgrade head` |
| Show version | `python -m alembic current` |
| New migration (review it before applying) | `python -m alembic revision --autogenerate -m "..."` |
| Undo the last one | `python -m alembic downgrade -1` |

Stop the server before undoing `0003`. It turns `discarded` quotes into `expired`, so they stay unusable.

**Downgrading deletes data.** Undoing `0002` removes all quotes, bookings, blocks and room types. Back up first:

```powershell
docker compose --env-file backend/.env exec db pg_dump -U staymate -f /tmp/backup.sql staymate
docker compose --env-file backend/.env cp db:/tmp/backup.sql .\backup.sql
```

The backup contains guest details, so do not commit it.

Stop the database with `docker compose --env-file backend/.env down`. Data is kept unless you add `-v`, which deletes it.

## Limitations

- Cleanup runs only if it is scheduled.
- Database backups keep removed details until the backups are deleted.
- Renaming a room category changes the name shown on old bookings.
