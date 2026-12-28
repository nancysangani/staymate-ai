# ElevenLabs tool configuration

Derived from the backend code. Nothing here changes the ElevenLabs dashboard: apply it by hand, and compare each field with what your tools have now.

## Settings shared by all seven tools

| Setting | Value |
|---|---|
| Type | Webhook |
| URL | `https://staymate-ai-api.onrender.com` plus the path (for your own deployment, its base URL) |
| Header | `x-staymate-token`, type **Secret**, holding `STAYMATE_WEBHOOK_TOKEN` |
| Error handling mode | Passthrough, so the agent can read `error.code` |
| Body content type | `application/json` (POST tools) |

For local testing only, an ngrok tunnel can stand in for the base URL: `ngrok http 8000 --inspect=false`.

On Render's free plan the first call after an idle period can exceed these timeouts while the service wakes.

Passthrough shows the agent the API's error body. That body holds no secrets or submitted values.

Error bodies look like this:

```json
{"detail": "...", "error": {"code": "bad_request", "message": "...", "request_id": "..."}}
```

| Status | `error.code` | Meaning |
|---|---|---|
| 400 | `bad_request` | Refused by a booking rule |
| 401 | `unauthorized` | Token missing or wrong |
| 404 | `not_found` | No such booking or quote |
| 413 / 422 | `payload_too_large` / `validation_error` | Badly formed request |
| 429 | `rate_limited` | Too many requests |
| 500 / 503 | `internal_error` / `service_unavailable` | Server or database problem |

## 1. get_hotel_information

- **Description:** Get the resort's name, location, description, facilities and check-in and check-out times. Use for general hotel questions.
- **Request:** `GET /api/hotel/info`, no parameters. Timeout 10 s.
- **Response:** `name`, `location`, `description`, `check_in_time`, `check_out_time`, `facilities[]`.
- **Speak:** the part that answers the question.
- **Errors:** say the information can't be checked now.

## 2. get_room_information

- **Description:** Get room types with description, price per night, capacity and amenities. Does not show availability.
- **Request:** `GET /api/hotel/rooms`, no parameters. Timeout 10 s.
- **Response:** a list of `id`, `name`, `description`, `price_per_night`, `capacity`, `amenities[]`.
- **Speak:** names, prices, capacity and amenities. Keep `id` internal.
- **Errors:** as above.

## 3. check_room_availability

- **Description:** Check which room types are free for given dates and guest count. Use before offering or previewing any room.
- **Request:** `POST /api/hotel/rooms/availability`. Timeout 10 s.

| Body parameter | Type | Required | Value | Description for the model |
|---|---|---|---|---|
| `check_in` | string | yes | Model | Arrival date, YYYY-MM-DD |
| `check_out` | string | yes | Model | Departure date, YYYY-MM-DD, after check_in |
| `guests` | integer | yes | Model | Number of guests, 1 to 10 |

- **Response:** `success`, `check_in`, `check_out`, `guests`, `rooms[]` of `id`, `name`, `price_per_night`, `available_quantity`. An empty `rooms` list means nothing is free.
- **Speak:** `name` and `price_per_night`. Keep `id` and `available_quantity` internal.
- **Errors:** 400 explains a date rule; say it in plain words. 422 means fix the values.

## 4. preview_booking

- **Description:** Create a 10-minute price quote for the chosen room and guest. Does not book or hold anything. Use after availability, and again after any change.
- **Request:** `POST /api/bookings/preview`. Timeout 20 s.

| Body parameter | Type | Required | Value | Description for the model |
|---|---|---|---|---|
| `room_id` | string | yes | Model | The `id` from check_room_availability, such as ROOM001 |
| `check_in` | string | yes | Model | YYYY-MM-DD |
| `check_out` | string | yes | Model | YYYY-MM-DD |
| `guests` | integer | yes | Model | Number of guests, 1 to 10 |
| `guest_name` | string | yes | Model | Guest's full name |
| `phone` | string | yes | Model | 8 to 15 digits; only digits, spaces, `+`, `-`, brackets |
| `email` | string | **no** | Model | Omit entirely if the guest gave none. Never send an empty or placeholder value |

- **Response:** `success`, `expires_in_seconds`, and `quote` with `quote_id`, `room_id`, `room_name`, `check_in`, `check_out`, `guests`, `nights`, `price_per_night`, `total_price`.
- **Assignment:** dynamic variable `staymate_quote_id` from response path `quote.quote_id`.
- **Speak:** room, dates, guests, nights, price per night, total. Keep `quote_id` internal.
- **Errors:** 400 gives the reason. 422 names the field in `detail[].loc`; ask the guest for it again. Otherwise offer to retry; a repeated preview books nothing.

## 5. confirm_booking

- **Description:** Make the reservation for the latest quote. Call only after the guest says a clear yes to the final summary. If the result is uncertain, call again once with the same quote.
- **Request:** `POST /api/bookings/confirm`. Timeout 20 s. Interruption mode: disabled during the tool call.

| Body parameter | Type | Required | Value | Description for the model |
|---|---|---|---|---|
| `quote_id` | string | yes | **Dynamic variable** `staymate_quote_id` | (not set by the model) |
| `guest_confirmed` | boolean | yes | Model | true only after the guest explicitly agreed to the final summary. Data type must be Boolean: `"true"`, `"yes"` and `1` get 422 |
| `room_id` | string | yes | Model | Room id the guest just agreed to, such as ROOM001 |
| `check_in` | string | yes | Model | Check-in date the guest just agreed to, YYYY-MM-DD |
| `check_out` | string | yes | Model | Check-out date the guest just agreed to, YYYY-MM-DD |
| `guests` | integer | yes | Model | Number of guests the guest just agreed to |

Do not make `guest_confirmed` a constant.

- **Response:** `booking_id`, `status`, `room_id`, `room_name`, `check_in`, `check_out`, `guests`, `nights`, `price_per_night`, `total_price`.
- **Speak:** `booking_id`, room, dates and total.
- **Mismatch:** if these four values differ from the quote, the call returns 400, even for an already booked quote.
- **Errors:** only `bad_request` is a definite refusal. Everything else is uncertain: retry once with the same quote. Repeating a successful confirmation within 24 hours returns the same booking.

## 6. lookup_booking

- **Description:** Look up an existing booking by its reference.
- **Request:** `GET /api/bookings/{booking_id}`. Timeout 10 s.

| Path parameter | Type | Required | Value | Description for the model |
|---|---|---|---|---|
| `booking_id` | string | yes | Model | Booking reference, STAY- and 8 characters (0-9, A-F). Letter case does not matter |

- **Response:** the same fields as confirm_booking. No guest name, phone or email.
- **Speak:** status, room, dates, guests and total.
- **Errors:** 404 means not found. Anything else means it could not be checked.

## 7. discard_quote

- **Description:** Make the current unbooked quote unusable. Call before changing anything about a previewed booking. Does not cancel a booking.
- **Request:** `POST /api/bookings/quotes/discard`. Timeout 10 s. Interruption mode: disabled during the tool call.

| Body parameter | Type | Required | Value | Description for the model |
|---|---|---|---|---|
| `quote_id` | string | yes | **Dynamic variable** `staymate_quote_id` | (not set by the model) |

- **Response:** `success` and `quote_status`, either `discarded` or `consumed` (already booked).
- **Speak:** nothing about IDs or statuses.
- **Errors:** 404 "Quote not found." means there is nothing left to confirm. Anything else: retry once, and do not preview until it succeeds.

## Not an ElevenLabs tool

`/api/agent/tools` and `/api/agent/execute` offer only three read-only tools. The seven above call the REST routes directly.

## Browser demo

The demo is the ElevenLabs talk-to page for this agent: https://elevenlabs.io/app/talk-to?agent_id=agent_3101mahhgybpfx98c669e2km1ph2. It needs microphone permission. The repository contains no widget or frontend, and no telephone number is connected.

## Manual dashboard steps

1. Replace the system prompt with all of `docs/agent_prompt.md`.
2. In the system prompt editor, set the timezone to `Asia/Kolkata`, so the agent knows today's date.
3. Add the `discard_quote` tool, and add the four new body parameters to `confirm_booking`.
   For each of the seven tools, check the name, method, URL, header, parameters, description, timeout and error handling mode above.
4. Check that `preview_booking` assigns `staymate_quote_id` from `quote.quote_id`, and that `confirm_booking` reads it.
5. Remove any response assignment or prompt text that uses `guest_name`, `phone` or `email` from a tool response. The API no longer returns them.
6. If ElevenLabs asks for a test value for `staymate_quote_id`, leave it empty or use `QUOTE-TEST`.
7. Review how long ElevenLabs keeps conversation transcripts and audio. They contain what the guest said, including contact details.
8. Run the plan in `docs/conversation_tests.md`.
