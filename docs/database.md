# Database

PostgreSQL, accessed through SQLAlchemy. The live demo uses Neon; local development uses Docker Compose.

## Entities and relationships

```mermaid
erDiagram
    room_types ||--o{ quotes : "quoted for"
    room_types ||--o{ bookings : "booked as"
    room_types ||--o{ room_blocks : "blocked by"
    quotes |o--o| bookings : "becomes"
```

A booking links to at most one quote, and a quote produces at most one booking. The link becomes empty when an old quote is deleted. Alembic also keeps its revision in `alembic_version`.

## Design

| Table | Holds | Key constraints |
|---|---|---|
| `room_types` | Category, price, capacity, room count, amenities | unique name; price, capacity > 0 |
| `quotes` | Stay, guest, quoted price, status, expiry | FK to `room_types`; valid status; check-out after check-in |
| `bookings` | Stay, guest, price, status | FK to `room_types`; optional unique FK to `quotes` |
| `room_blocks` | Rooms taken out of inventory without a booking (demo data) | FK to `room_types`; quantity > 0 |

Availability is `total_rooms` minus the busiest night's bookings and blocks. Nights and totals are calculated, not stored. A booking copies the stay details from its quote on purpose: it is the permanent record, and old quotes can then be deleted.

Timestamps are `timestamptz` (UTC). Stay dates are plain dates, judged against the hotel's time zone.

## Inventory

Inventory is **simulated**: there is no connection to a hotel system. Each of the three room types has five rooms. A quote takes nothing from inventory; a confirmed booking does, for each night from check-in up to but not including check-out.

Migration `0002` seeds the room types and two demo blocks in `room_blocks`. They are not reservations or bookings:

| Room type | Rooms blocked | Dates |
|---|---|---|
| Deluxe (`ROOM001`) | 2 | 10 to 12 January 2027 |
| Premium Sea View (`ROOM002`) | 1 | 15 to 18 January 2027 |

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

## Local setup (Windows PowerShell)

Needs Docker Desktop, plus the `backend\.env` file and virtual environment from the [README setup](../README.md#local-development). From the repository root:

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

`--dry-run` changes nothing; the other two commands can't be undone. `--anonymise-booking` is for a guest who asks for removal. It clears that booking and deletes its linked quote only: other quotes or bookings with the same details stay until they are due.

To run it daily at 3 am, from `backend`:

```powershell
$dir = (Get-Location).Path
$action = New-ScheduledTaskAction -Execute "$dir\.venv\Scripts\python.exe" -Argument "-m app.maintenance.cleanup" -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -Daily -At 3am
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable
Register-ScheduledTask -TaskName "StayMate cleanup" -Action $action -Trigger $trigger -Settings $settings
```

Docker must be running at the time.

This schedules cleanup for a local database only. For the hosted database, see [deployment.md](deployment.md#data-cleanup).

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

| Revision | Change |
|---|---|
| `0001` | Creates the four tables |
| `0002` | Seeds room types and demo blocks |
| `0003` | Allows the `discarded` quote status |

The application refuses to start unless the database is at the latest revision. Run from `backend`; these commands act on whatever `DATABASE_URL` points to:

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

- Nothing runs cleanup automatically unless you schedule it.
- Database backups keep removed details until the backups are deleted.
- Renaming a room category changes the name shown on old bookings.
