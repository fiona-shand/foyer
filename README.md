# Foyer

A voice concierge prototype for private event enquiries. Try a fictional London venue, get a price based on party size and availability, then review the proposed reply as a member of staff.

## Run locally

Python 3.12, no API keys. From the directory containing this README, on macOS or Linux:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest -v
python -m uvicorn main:app --host 127.0.0.1
```

Open http://127.0.0.1:8000 in your browser. Explore the API at /docs.

## Demo

1. Choose Type instead (or Check availability when offline). Keep the sample Friday or choose another future Friday. Enter a birthday dinner for 25 with a £2,000 budget. Alternatively, select Guide me step by step and answer one question at a time. Dictate individual replies where supported. Choose the date manually.
2. Check availability. The Garden Room estimate is £1,500 because its minimum exceeds £55 × 25. Listen reads the result aloud where supported.
3. Change to Saturday. The Garden Room is unavailable and the Hall exceeds the budget. The reply asks about flexibility.
4. Send for review. Open Staff review, edit the draft and approve or decline. Reload to confirm the decision persists.

## Scope

This is a single-user local sandbox. Keep it on localhost and use fictional data. The review screen has no authentication. The browser may send audio to its speech service. Foyer stores structured briefs and drafts in local SQLite (foyer.db), with no recording or transcript storage. Guided mode uses browser dictation or typing. Live mode sends audio to ElevenLabs and is subject to the agent’s recording and retention settings. Pricing, availability and email drafts are deterministic. No real reservation or email is created.

## Roadmap

- Validate the process with a venue and document a measurable pilot goal.
- Validate live voice calls against the venue scenarios before any pilot.
- Connect a read-only calendar and implement alternative-date search.
- Add staff authentication, tenant isolation, retention rules, consent and request deduplication before a pilot.
- Add an approved-email outbox, call traces and evaluation scenarios using synthetic enquiries.

## Optional ElevenLabs conversation

Use Node 22 or later and run `npm ci && npm run build`. The base app also works without Node or credentials. Run `node flow.cjs` with port 8172 free for a guided DOM test against the local API.

Create a private ElevenLabs agent. Add a **client tool** called `check_event` with “wait for response” enabled. Require these parameters:

| Name | Type | Description |
|---|---|---|
| occasion | string | Short event name |
| day | string | Confirmed calendar date YYYY-MM-DD |
| guests | number | Positive whole number |
| budget | number | Total GBP as a whole number |

Suggested first message: “Hello, I’m Foyer, the AI concierge for this demo. Please use fictional details. What event are you planning?”

Suggested system prompt:

> You handle event enquiries for fictional Linden House, London. Collect the occasion, explicit date including year, guest count and total budget in pounds. Ask only for missing information, one question at a time. Clarify ambiguous dates. Read back details for confirmation. Call check_event with all four confirmed fields and call it again after any change. Only quote rooms, availability and prices from its latest successful response. Never claim a reservation, payment or email has been made. If no rooms fit, ask whether another date or budget is possible. On tool failure, offer manual review. Tell the visitor to end the call, verify the form and click Send for review. Do not collect personal or payment details.

Set ELEVENLABS_API_KEY and ELEVENLABS_AGENT_ID in the local server environment using a secret manager. Do not put secrets in JavaScript, commit them or send them in chat. Start the server at http://127.0.0.1:8000 and choose Talk to Margot. Allow microphone access. Usage may be billed. This is a browser session, not telephone service.

Verify with a future Friday, birthday dinner, 25 guests and £2000. Correct the guest count to 30. Expect £1500 then £1650. End the call, check the fields, send for review and inspect the draft. Live provider audio and tool invocation still need a real account test.

## Troubleshooting Margot

Check the tool is attached to the published version of the correct agent, is a client tool named exactly `check_event` and waits for a response. Add this to the agent instructions, replacing conflicting directions about confirmation.

> After the guest confirms the details once, invoke check_event immediately in that turn. Do not narrate waiting, add stage directions or ask for permission again. Pass occasion, day (YYYY-MM-DD), guests and budget (integer pounds). If the current details already have a demo calendar result in context, share it. If the tool fails, ask the guest to finish by typing. Never invent an estimate or claim a booking.

The label "Checked by Margot" means the client tool returned a result. "Checked from your words" means the browser recognised an explicit event, full UK date, numeric guest count and GBP budget in the guest transcript, then called the same local /quote endpoint. This fallback covers common phrases only. It shows the estimate and sends context for the next turn. It cannot guarantee a spoken response. Check all details before submission. No external calendars are queried.

## Foyer 3.1 on macOS
Use bash start.sh from this release folder to serve on http://127.0.0.1:8011 using the previous Downloads/foyer virtual environment if available. This separate copy uses its own local demo database. The tool also accepts event_type, event_date, guest_count and budget_gbp as aliases. Literal tool markup in agent speech is never executed.
