# StayMate AI

A browser-based AI hotel receptionist for **The Grand Azure Resort**, Goa. You talk to it: it answers questions about the hotel, checks room availability, takes a booking once you clearly agree, and looks bookings up again.

**▶ [Try the live voice demo](https://elevenlabs.io/app/talk-to?agent_id=agent_3101mahhgybpfx98c669e2km1ph2)** · [Backend](https://staymate-ai-api.onrender.com/) · [Health check](https://staymate-ai-api.onrender.com/health/ready)

> This is a portfolio project with a fictional hotel and simulated inventory. **Use made-up names and contact details.** Read [before you try it](#before-you-try-it) first.

## Contents

- [Try the demo](#try-the-demo)
- [Problem and objectives](#problem-and-objectives)
- [Features](#features)
- [Technology stack](#technology-stack)
- [Architecture](#architecture)
- [Booking lifecycle](#booking-lifecycle)
- [Safety and reliability](#safety-and-reliability)
- [API overview](#api-overview)
- [Local development](#local-development)
- [Testing](#testing)
- [Deployment](#deployment)
- [ElevenLabs agent setup](#elevenlabs-agent-setup)
- [Security and privacy](#security-and-privacy)
- [Known limitations](#known-limitations)
- [Future improvements](#future-improvements)
- [License](#license)

## Try the demo

The voice interface is a page hosted by ElevenLabs. This repository has no frontend or embedded widget: it holds the backend, the agent prompt and the tool specification.

### Before you try it

- **Wake the backend first.** Open the [health check](https://staymate-ai-api.onrender.com/health/ready) and wait for `{"status":"ready"}`. On Render's free plan the service sleeps after about 15 idle minutes and takes about a minute to wake, which is longer than a voice tool call waits. A Neon database on the free plan also suspends after 5 idle minutes, and resumes quickly.
- **Use fictitious data.** Never give a real name, phone number, email address or any payment or ID detail.
- **Your voice is processed by third parties.** The demo may record, store and process audio and transcripts, as described in the ElevenLabs consent notice and the agent's settings.
- **Nothing is real.** No room is reserved at any hotel and no payment is taken.

### Start a conversation

1. Open the [demo link](https://elevenlabs.io/app/talk-to?agent_id=agent_3101mahhgybpfx98c669e2km1ph2) in a desktop or mobile browser.
2. Accept the consent notice if shown, and start the call.
3. When the browser asks, **allow microphone access**. If you blocked it earlier, change the site's microphone permission from the icon beside the address bar and reload.

### Things to ask

- "What time is check-in, and what facilities do you have?"
- "Which room suits a family of four?"
- "Do you have a room for two people for two nights, starting a month from today?"
- "What is your cancellation policy?" (it should say it doesn't have that information)

### Sample booking walkthrough

1. "I'd like to book a room for two adults for two nights, starting a month from today."
2. Choose one of the rooms offered.
3. Give test details, for example the name **Test Guest**, the phone number **+91 00000 12345** and, optionally, **test.guest@example.com**.
4. Listen to the summary: room, dates, guests, nights and total price.
5. Say "Yes, confirm it." Note the reference, which looks like `STAY-1A2B3C4D`.
6. Ask it to look up that reference.

To see the safety checks, change the dates after hearing the summary, or answer "I'm not sure" when asked to confirm.

## Problem and objectives

A voice agent that takes bookings must not invent prices, book without consent or book twice when a network call fails. A language model alone can't guarantee any of that.

StayMate AI explores how to build such an agent so that the facts and the booking rules live in a tested backend, and the model handles the conversation:

- Prices, availability and references come only from the API.
- A booking needs a quote, then explicit consent.
- Retries and simultaneous requests can't create a second booking from one quote or oversell a room type.
- Guest details are kept to what is needed.

## Features

- Hotel and room information
- Availability by date and guest count
- 10-minute price quotes, then confirmation on explicit consent
- Discarding a quote when the guest changes their mind
- Booking lookup by reference, without returning contact details
- PostgreSQL persistence with versioned migrations
- Token authentication, rate limits and request validation
- Health and readiness checks
- A data retention command

## Technology stack

| Area | Technology |
|---|---|
| Voice agent | ElevenLabs Conversational AI |
| API | Python, FastAPI, Pydantic, Uvicorn |
| Database | PostgreSQL, SQLAlchemy 2, Alembic, psycopg2 |
| Hosting | Render (backend), Neon (PostgreSQL) |
| Packaging | Docker; Docker Compose for the local database |
| Testing | pytest against a real PostgreSQL server |

## Architecture

```mermaid
flowchart LR
    Guest([Guest in a browser]) <-->|voice| Agent[ElevenLabs agent]
    Agent -->|"HTTPS tool calls<br/>x-staymate-token"| API[FastAPI on Render]
    API -->|"SQL over TLS"| DB[(PostgreSQL on Neon)]
```

The agent never touches the database. It calls seven webhook tools, and the backend validates every request. See [docs/architecture.md](docs/architecture.md) for components, sequence diagrams and trust boundaries.

## Booking lifecycle

```mermaid
sequenceDiagram
    participant G as Guest
    participant A as Agent
    participant B as Backend
    G->>A: Dates and number of guests
    A->>B: POST /api/hotel/rooms/availability
    B-->>A: Free room types and prices
    G->>A: Room choice and contact details
    A->>B: POST /api/bookings/preview
    B-->>A: Quote with total price (10 minutes)
    A->>G: Reads the summary and asks to confirm
    G->>A: Clear yes
    A->>B: POST /api/bookings/confirm
    B-->>A: Booking reference
    A->>G: Booking confirmed
```

A quote moves from `pending` to `consumed`, `expired`, `price_changed` or `discarded`. It never holds a room: availability is checked again at confirmation.

## Safety and reliability

**Enforced by the backend**

- Confirmation needs a real boolean `guest_confirmed: true`.
- The room, dates and guest count sent at confirmation must match the quote.
- Expired or discarded quotes can't be booked, and a changed price is detected.
- Confirmation locks the quote and then the room type in one transaction, so simultaneous requests can't oversell.
- Confirming the same quote again within 24 hours returns the same booking.
- Stays are limited to 30 nights, up to 365 days ahead, judged by the hotel's time zone (Asia/Kolkata). These are configurable.

**Enforced only by the agent's instructions**

- Judging whether the guest really agreed.
- Discarding the old quote when details change.
- Retrying an uncertain confirmation once, then booking nothing more in that conversation.

The backend can't hear the conversation, so these depend on the model following [the prompt](docs/agent_prompt.md).

## API overview

| Method and path | Purpose | Token |
|---|---|---|
| `GET /` | Service status message | No |
| `GET /health` | Process is running | No |
| `GET /health/ready` | Database reachable and migrated | No |
| `GET /api/hotel/info` | Hotel details | Yes |
| `GET /api/hotel/rooms` | Room types | Yes |
| `POST /api/hotel/rooms/availability` | Free rooms for dates and guests | Yes |
| `POST /api/bookings/preview` | Create a quote | Yes |
| `POST /api/bookings/confirm` | Book a quote | Yes |
| `POST /api/bookings/quotes/discard` | Withdraw an unbooked quote | Yes |
| `GET /api/bookings/{booking_id}` | Look up a booking | Yes |
| `GET /api/agent/tools` | List three read-only tools | Yes |
| `POST /api/agent/execute` | Run one of those tools | Yes |

The token goes in the `x-staymate-token` header. The voice agent uses the seven hotel and booking routes; the two `/api/agent` routes are not part of its configuration. Request and response fields are in [docs/elevenlabs_tools.md](docs/elevenlabs_tools.md). Interactive API docs (`/docs`) are available in development only.

## Local development

### Prerequisites

- Python 3.13 (the image pins 3.13.18; the tests have also passed on 3.12)
- Docker Desktop
- Git

### Setup (Windows PowerShell)

Clone the repository and open its folder. Then create the environment file and a virtual environment:

```powershell
Copy-Item backend\.env.example backend\.env
py -3.13 -m venv backend\.venv
backend\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
```

### Environment variables

Edit `backend\.env`. [`.env.example`](backend/.env.example) lists every common setting; never commit `.env`.

| Variable | Set it to |
|---|---|
| `APP_ENV` | `development` |
| `STAYMATE_WEBHOOK_TOKEN` | Output of `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `POSTGRES_PASSWORD` | Output of `python -c "import secrets; print(secrets.token_hex(16))"` |
| `DATABASE_URL` | `postgresql+psycopg2://staymate:<password>@127.0.0.1:5432/staymate` |
| `TEST_DATABASE_URL` | `postgresql+psycopg2://staymate:<password>@127.0.0.1:5432/staymate_test` |

**Port 5432 conflict:** if PostgreSQL is also installed on your computer, it may answer instead of Docker and reject the password. Add `POSTGRES_PORT=5433` and use port 5433 in both URLs.

### Database, migrations and server

From the repository root:

```powershell
docker compose --env-file backend/.env up -d --wait
cd backend
python -m alembic upgrade head
python -m alembic current
python -m uvicorn app.main:app --reload --no-access-log
```

`current` should end at `0003 (head)`. In another window, `curl.exe http://127.0.0.1:8000/health/ready` should return `{"status":"ready"}`. Schema details and migration commands are in [docs/database.md](docs/database.md).

## Testing

> **The test suite erases the database in `TEST_DATABASE_URL`.** Use a dedicated database whose name ends in `_test`. Never point it at development or production data.

The tests need a running PostgreSQL server. Docker Compose creates `staymate_test` when it first creates its data volume. From `backend`:

```powershell
python -m pytest -q
```

They cover validation, authentication, limits, the booking lifecycle, concurrency, retries, migrations and persistence across server restarts. Voice behaviour is checked by hand with the [conversation test plan](docs/conversation_tests.md).

## Deployment

The backend runs on Render and the database on Neon. In short:

- Build from [`backend/Dockerfile`](backend/Dockerfile).
- Set `STAYMATE_WEBHOOK_TOKEN` (32 characters or more) and Neon's **direct** connection string as `DATABASE_URL` in Render's environment settings.
- Apply migrations before releasing code that needs them.
- Use `/health/ready` as the health check.

Full steps, including Neon settings and migrations, are in [docs/deployment.md](docs/deployment.md).

## ElevenLabs agent setup

The agent is configured by hand in the ElevenLabs dashboard. To recreate it:

1. Create an agent and use [docs/agent_prompt.md](docs/agent_prompt.md) as its system prompt, with the timezone set to Asia/Kolkata.
2. Add the seven tools in [docs/elevenlabs_tools.md](docs/elevenlabs_tools.md), pointing at your backend, with the token stored as a secret header.
3. Publish a talk-to link for the browser demo.
4. Run the [conversation tests](docs/conversation_tests.md).

## Security and privacy

- Guest names, phone numbers and emails are stored in PostgreSQL. Booking responses don't return them.
- Application logs leave out request bodies, headers and exception messages.
- The cleanup command deletes old quotes and anonymises bookings 90 days after check-out. It must be run or scheduled; this repository schedules nothing on Render.
- One shared token authenticates the agent. There are no per-guest accounts, so the lookup tool works for anyone who has a reference.
- The demo link is public: visitors can create test bookings.

Details: [docs/security.md](docs/security.md).

## Known limitations

- Room inventory and prices are simulated.
- No live hotel property-management system (PMS) or reservation system integration.
- No payment processing.
- No cancellation or changes to a confirmed booking.
- No telephone or PSTN integration: the demo runs in the browser only.
- Seeded demo blocks reduce availability for some dates in January 2027.
- Rate limits live in memory, so the service runs as a single instance.
- Consent and some safety steps rely on the agent's behaviour.
- After an uncertain confirmation the guest has no way to check without the reference, and no hotel contact number is provided.

## Future improvements

- Integration with a property-management system
- Cancellation and booking changes, with guest verification
- Payments
- A telephone channel and handoff to staff
- Scheduled cleanup, monitoring and continuous integration
- Shared rate limiting for more than one instance

## License

Released under the [MIT License](LICENSE). Copyright © 2026 Nancy Sangani.
