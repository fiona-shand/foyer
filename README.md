# Foyer

An AI voice concierge for venues that take private event enquiries. Guests say what they are planning, hear a room and an estimated price during the call, and staff approve the draft reply.

| Talk it through | Get alternatives | Keep a person in charge |
|---|---|---|
| ![Voice call screen showing The Library at an estimated £750, with the transcript](docs/call.jpg) | ![Enquiry form offering three close alternatives when nothing fits](docs/alternatives.jpg) | ![Staff review screen with an editable draft reply and approve and decline buttons](docs/review.jpg) |
| Margot checks rooms and prices during the call. | When nothing fits, Foyer suggests nearby dates and prices. | Staff edit, approve or decline every draft. |

<sub>Fictional venue and data. The call screenshot uses a scripted conversation.</sub>

## The problem

Event enquiries arrive at all hours and need the same questions answered before anyone can quote: what, when, how many, how much. Foyer collects those answers, checks them against the venue's rules and hands staff a draft they can edit.

## How it works

1. **The concierge talks, the code decides.** An ElevenLabs agent runs the conversation. Room availability and prices are calculated in Python. The agent is told to repeat only those, and the evaluations check that it does.
2. **It recovers when the agent fails.** If the agent's own check does not run, the browser works out the details from the conversation and gets the same answer.
3. **Staff stay in charge.** Every enquiry becomes a draft to edit, approve or decline. Foyer cannot book a room or send an email.

## One config file per customer

The same code runs two very different venues. A new one needs a JSON file and a background image, not a code change.

| | Linden House, London | Juniper Yard, Brooklyn |
|---|---|---|
| | ![Linden House home page](docs/home.jpg) | ![Juniper Yard home page over a planted roof terrace](docs/juniper-home.jpg) |
| Concierge | Margot, polished and unhurried | Iris, upbeat and quick |
| Pricing | £55 a guest or room minimum | $95 a guest or room minimum, plus 20% service |
| Rules | Closed Sundays | Closed Mondays and holidays, 3 days' notice |
| Dates | 16 January 2027 | January 16, 2027 |

See [how to add a venue](SETUP.md#add-a-venue).

## Does it work?

25 simulated guests call both venues: standard bookings, vague and contradictory guests, closed dates, impossible budgets, a broken availability system and people pushing for discounts. Plain code, not another AI, checks every date, price and booking claim against Foyer's own pricing rules. See [EVALUATIONS.md](EVALUATIONS.md) for the method and results, or open `/evals` in the app to read each call.

## Try it

Python 3.12, no API keys needed for the typed version:

```sh
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m uvicorn main:app
```

Open http://127.0.0.1:8000. The [setup guide](SETUP.md) covers voice, adding venues and troubleshooting.

## How I built this

The main choices, and why:

- **Code sets the prices, not the AI.** A concierge that makes up a price costs a venue money, so rooms and prices come from tested Python.
- **A person approves every reply.** Foyer drafts; it can't book a room or send an email.
- **Venue differences live in config.** A second, very different venue tests that a new customer doesn't need new code.
- **A real failure became the first test.** On one call the concierge promised to check a date and never did. [The evaluations](EVALUATIONS.md) start from that call.

Built with Claude Code.

## What it is not yet

This is a single-user prototype with fictional venues and a simulated calendar. Keep it on localhost and use made-up details: the staff page has no login. Foyer stores enquiries and drafts in a local SQLite file per venue, not recordings or transcripts. During a voice call, audio goes to ElevenLabs under the agent's own retention settings.

Before a real pilot it needs staff login, a live calendar, consent and retention rules, duplicate handling, and tests with real voices.

Built with FastAPI, SQLite, plain JavaScript and ElevenLabs.
