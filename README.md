# StayMate AI

An AI-powered voice receptionist for **The Grand Azure Resort**, Goa.

StayMate AI enables guests to ask hotel-related questions, check room availability, preview booking details, confirm reservations with explicit consent, and retrieve existing bookings through a conversational voice interface.

## Core capabilities

- Hotel information and room discovery
- Date-based room availability checks
- Booking previews with pricing
- Explicit-consent booking confirmation
- Booking lookup using a booking reference
- Persistent PostgreSQL storage
- Transaction-safe booking confirmation and idempotent retries
- API authentication, request limits, and input validation
- Database readiness checks and data-retention maintenance

## Technology stack

- Python, FastAPI, Pydantic
- PostgreSQL, SQLAlchemy, Alembic
- Docker Compose
- ElevenLabs Conversational AI integration

## Project structure

```text
staymate-ai/
├── backend/
│   ├── app/
│   ├── migrations/
│   ├── tests/
│   └── requirements.txt
├── docker/
├── docs/
├── docker-compose.yml
└── README.md
```

## Local setup

1. Copy `backend/.env.example` to `backend/.env`.
2. Configure the required environment variables.
3. Start PostgreSQL using Docker Compose.
4. Install backend dependencies in a virtual environment.
5. Apply database migrations.
6. Start the FastAPI application.

See [Database Setup](docs/database.md) and the other files in `docs/` for configuration and operational details.

## Verification

Run the backend test suite from the `backend` directory:

```powershell
pytest -v
```

## Demo limitations

This project currently uses simulated hotel inventory and pricing. It is not connected to a real hotel property-management system or live reservation inventory. Payments and booking cancellations are not implemented.

## Security

Never commit `.env` files, API keys, access tokens, database credentials, or other secrets. Use `.env.example` as the configuration template.

## Project status

Milestone 3 — backend persistence, reliability, and hardening completed. Final integration, agent refinement, deployment preparation, and delivery work remain.
