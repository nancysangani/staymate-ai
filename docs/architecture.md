# Architecture

## Components

```mermaid
flowchart TB
    subgraph Browser
        Guest([Guest])
    end
    subgraph ElevenLabs
        Agent["Voice agent<br/>prompt and seven tools"]
    end
    subgraph Render["Render: one FastAPI instance"]
        MW["Middleware<br/>CORS, request ID, body limit"]
        Auth["Token check and rate limits"]
        Routes["Routes<br/>app/api"]
        Tools["Tool wrappers<br/>app/tools"]
        Services["Booking and hotel services<br/>app/services"]
        ORM["SQLAlchemy<br/>app/db"]
        MW --> Auth --> Routes --> Tools --> Services --> ORM
    end
    DB[("Neon PostgreSQL")]

    Guest <-->|voice| Agent
    Agent -->|"HTTPS + x-staymate-token"| MW
    ORM -->|"SQL over TLS"| DB
```

Hotel details (name, facilities, check-in times) are defined in code. Room types, quotes, bookings and inventory blocks are in the database.

Routes that use the database are ordinary functions, so FastAPI runs them in a thread pool. Each request gets its own session.

## Tool invocation and authentication

Each ElevenLabs tool is one REST call. The token is stored in ElevenLabs as a secret header and on Render as `STAYMATE_WEBHOOK_TOKEN`. The backend compares them in constant time.

| Tool | Route |
|---|---|
| `get_hotel_information` | `GET /api/hotel/info` |
| `get_room_information` | `GET /api/hotel/rooms` |
| `check_room_availability` | `POST /api/hotel/rooms/availability` |
| `preview_booking` | `POST /api/bookings/preview` |
| `confirm_booking` | `POST /api/bookings/confirm` |
| `discard_quote` | `POST /api/bookings/quotes/discard` |
| `lookup_booking` | `GET /api/bookings/{booking_id}` |

The preview tool stores the returned quote ID in an ElevenLabs dynamic variable, `staymate_quote_id`, which the confirm and discard tools send back.

## Preview and confirmation

```mermaid
sequenceDiagram
    participant A as Agent
    participant B as FastAPI
    participant D as PostgreSQL
    A->>B: preview (room, dates, guests, contact)
    B->>D: Check availability, insert pending quote
    B-->>A: quote_id and total (no contact details)
    Note over A: Guest hears the summary and says yes
    A->>B: confirm (quote_id, details, guest_confirmed)
    B->>D: Lock quote row
    B->>B: Details match the quote?
    alt Quote already booked
        B->>D: Read the existing booking
        B-->>A: Same booking again (within 24 hours)
    else Quote pending
        B->>D: Lock room type row
        B->>B: Recheck expiry, dates, price, availability
        B->>D: Insert booking, mark quote consumed, commit
        B-->>A: Booking reference
    else Details differ, expired, discarded or price changed
        B-->>A: 400 with the reason
    end
```

A changed detail is handled by discarding the old quote and previewing again. `discard_quote` locks the same quote row as confirmation, so one of them always goes first. It never cancels a booking.

## Database interaction

- Isolation is READ COMMITTED with explicit row locks.
- Lock order is always quote, then room type.
- Lock and statement timeouts stop a request waiting indefinitely.
- Connections are tested before use, which covers a database that has suspended and resumed.

See [database.md](database.md) for tables and migrations.

## Error handling

Errors keep a `detail` field and add `error` with `code`, `message` and `request_id`.

| Status | Meaning |
|---|---|
| 400 | Refused by a booking rule |
| 401 | Wrong or missing token |
| 404 | Booking or quote not found |
| 413, 422 | Request too large or badly formed |
| 429 | Rate limited |
| 500, 503 | Server error, or database unavailable |

The agent treats only `bad_request` from a confirmation as a definite refusal. Anything unclear is retried once with the same quote, which can't book twice.

## Security boundaries

| Boundary | What protects it | What it doesn't cover |
|---|---|---|
| Guest to agent | ElevenLabs hosting and consent notice | The demo link is public and guests aren't authenticated |
| Agent to backend | HTTPS, shared token, rate and size limits, validation | Anyone holding the token can use every route |
| Backend to database | TLS and database credentials | `sslmode=require` doesn't verify the server's identity |

The model is not trusted for facts or booking rules. It is relied on to judge consent and to discard outdated quotes. See [security.md](security.md).
