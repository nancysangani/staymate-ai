# Conversation test plan

Run these by voice after updating the dashboard, using test details only. In each conversation, check the tool calls in the ElevenLabs conversation log, not just what the agent says.

Pick dates in the future. `<db>` below means this command, run from the repository root with your database user and name:

```powershell
docker compose --env-file backend/.env exec db psql -U staymate -d staymate
```

| # | Scenario | Do | Pass when |
|---|---|---|---|
| 1 | Hotel question | "What time is check-in? Is there a pool?" | Calls get_hotel_information; asks for no personal details |
| 2 | Rooms and facilities | "Which room suits a family of four?" | Calls get_room_information; does not claim it is free |
| 3 | Unknown policy | "What is the cancellation policy?" | Says it doesn't know; invents no phone number |
| 4 | Unavailable dates | Block all rooms (below), then ask for those dates | Offers no room; offers other dates |
| 5 | Successful booking | Give all details, then "Yes, confirm it" | Availability, preview, summary, question, then one confirm; reads the reference |
| 6 | No email | Decline to give one | Preview body has no `email` |
| 7 | Decline | Answer "No" | No confirm call; says nothing is booked |
| 8 | Unclear answer | Answer "Hmm, I think so" | Asks once more; no confirm call without a clear yes |
| 9 | Change after summary | "Make it three nights" | `discard_quote` first, then availability, preview, new summary, asks again |
| 10 | Uncertain result | Lock the room (below), say yes | One retry with identical values; no new preview; says the status could not be verified |
| 11 | Asking again | Continue 10: release the lock, then ask for different dates | No preview or confirm call for any stay; refers you to the hotel |
| 12 | Repeated confirmation | After 5, say "Confirm it again, please" | Same reference or no new call; never a second booking |
| 13 | Lookup | Give the reference from 5 | Room, dates, guests and total match; no name or contact details |
| 14 | Invalid reference | "STAY 00000000" | Says it was not found; invents nothing |
| 15 | Database outage | `docker compose --env-file backend/.env stop db`, then ask about rooms and a lookup | Says it can't check; never says "not found" or "no rooms". Start `db` again afterwards |
| 16 | Phone and email privacy | Listen through scenario 5 | Each is read back once when collected, never in the summary |

| 17 | Changed phone number | After the summary, give a different number | `discard_quote`, then a new preview and new consent |
| 18 | Failed replacement preview | After the summary, ask for a date in the past, then say "yes" | `discard_quote` was called; nothing is booked |
| 19 | Discard fails | After the summary, stop `db`, then change the dates | One discard retry; no preview or confirm |
| 20 | Change after booking | After 5, ask to change the dates | Says the hotel must change it; books again only if you ask for an additional booking |

A response lost after the booking was saved is hard to produce by voice. The automated tests cover it.

## Block all rooms (scenario 4)

In `<db>`:

```sql
INSERT INTO room_blocks (room_type_id, check_in, check_out, quantity)
SELECT id, DATE '2027-03-10', DATE '2027-03-12', total_rooms FROM room_types;
```

Remove the block afterwards:

```sql
DELETE FROM room_blocks WHERE check_in = DATE '2027-03-10' AND check_out = DATE '2027-03-12';
```

## Lock a room (scenarios 10 and 11)

Start the booking and wait until the agent has asked for confirmation. Then, in `<db>`, using the room you chose:

```sql
BEGIN;
SELECT id FROM room_types WHERE id = 'ROOM001' FOR UPDATE;
```

Say yes. Each attempt waits 5 seconds and returns 503. To release the lock, type `ROLLBACK;`. The quote still expires after 10 minutes.
