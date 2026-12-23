# Foyer

A voice concierge prototype for private event enquiries. Try a fictional London venue, get a price based on party size and availability, then review the proposed reply as a member of staff.

![Foyer home page with a Talk to Margot button over a garden view of Linden House](docs/home.jpg)

| Talk it through | Get alternatives | Keep a person in charge |
|---|---|---|
| ![Voice call screen showing The Library at an estimated £750, with the transcript](docs/call.jpg) | ![Enquiry form offering three close alternatives when nothing fits](docs/alternatives.jpg) | ![Staff review screen with an editable draft reply and approve and decline buttons](docs/review.jpg) |
| Margot checks rooms and prices during the call. | When nothing fits, Foyer suggests nearby dates and prices. | Staff edit, approve or decline every draft. |

<sub>Fictional venue and data. The call screenshot uses a scripted conversation.</sub>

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
3. Change to Saturday. The Garden Room is unavailable and the Hall exceeds the budget. The reply offers the closest alternatives.
4. Send for review. Open Staff review, edit the draft and approve or decline. Reload to confirm the decision persists.

## Scope

This is a single-user local sandbox. Keep it on localhost and use fictional data. The review screen has no authentication. The browser may send audio to its speech service. Foyer stores structured briefs and drafts in local SQLite (foyer.db), with no recording or transcript storage. Guided mode uses browser dictation or typing. Live mode sends audio to ElevenLabs and is subject to the agent’s recording and retention settings. Pricing, availability and email drafts are deterministic. No real reservation or email is created.

## Roadmap

- Validate the process with a venue and document a measurable pilot goal.
- Validate live voice calls against the venue scenarios before any pilot.
- Connect a read-only calendar.
- Add staff authentication, tenant isolation, retention rules, consent and request deduplication before a pilot.
- Add an approved-email outbox, call traces and evaluation scenarios using synthetic enquiries.

## Optional ElevenLabs conversation

Use Node 22 or later and run `npm ci && npm run build`. The base app also works without Node or credentials. Run `node flow.cjs` with port 8172 free for a guided DOM test against the local API.

Create a private ElevenLabs agent. Add a **client tool** called `check_event` with “wait for response” enabled. `bash start.sh repair` can do this for you. Use these parameters, all required except budget:

| Name | Type | Description |
|---|---|---|
| occasion | string | Short event name |
| day | string | Confirmed calendar date YYYY-MM-DD |
| guests | number | Positive whole number |
| budget | number | Total GBP as a whole number. Not required: leave out if the guest wants the lowest price |

Suggested first message: “Hello, I’m Foyer, the AI concierge for this demo. Please use fictional details. What event are you planning?”

Suggested system prompt:

> You handle event enquiries for fictional Linden House, London. Collect the occasion, explicit date including year, guest count and total budget in pounds. Ask only for missing information, one question at a time. If the guest wants the lowest price, do not press for a budget. Clarify ambiguous dates. Read back details for confirmation. Call check_event with the confirmed fields, leaving out budget if none was given, and call it again after any change. Only quote rooms, availability and prices from its latest successful response. Never claim a reservation, payment or email has been made. If no rooms fit, offer the alternatives it returned. On tool failure, offer manual review. Tell the visitor to end the call, verify the form and click Send for review. Do not collect personal or payment details.

Set ELEVENLABS_API_KEY and ELEVENLABS_AGENT_ID in the local server environment using a secret manager. Do not put secrets in JavaScript, commit them or send them in chat. Start the server at http://127.0.0.1:8000 and choose Talk to Margot. Allow microphone access. Usage may be billed. This is a browser session, not telephone service.

Verify with a future Friday, birthday dinner, 25 guests and £2000. Correct the guest count to 30. Expect £1500 then £1650. End the call, check the fields, send for review and inspect the draft. Live provider audio and tool invocation still need a real account test.

## Repair Margot's setup

If Margot says she cannot reach the availability system, her ElevenLabs agent is usually missing the `check_event` client tool, or the tool is not set to wait for a response (that setting is off by default). In the Terminal session with your ElevenLabs settings, run:

```sh
bash start.sh repair --check
bash start.sh repair
```

The first command only reports what is wrong. The second lists its changes and asks before it creates or repairs the tool, attaches it and adds calling rules to the end of the agent's prompt. Your existing prompt and voice stay as they are. A backup is saved to `agent-backup-*.json`, which git ignores. The API key needs write access to ElevenLabs Agents.

## How a call finds a room

"Checked by Margot" means her tool ran. "Checked from your conversation" means the browser understood the four details itself and asked the same local /quote endpoint. It understands number words, dates without a year (the next one coming up), common holidays, "tomorrow", "on Friday" and "as little as possible". It also uses Margot's own words, but only when she reads the full enquiry back. If Margot stalls while a result is ready, Foyer sends her the result so she can say it.

This covers common phrases, not everything. Check all details before submission. With no budget, Foyer quotes the lowest price, and a budget is still needed before sending for review. When nothing fits, the reply offers up to three close alternatives. No external calendars are queried.

## Foyer 3.2 on macOS
Use bash start.sh from this release folder to serve on http://127.0.0.1:8011 using the previous Downloads/foyer virtual environment if available. This separate copy uses its own local demo database. The tool also accepts event_type, event_date, guest_count and budget_gbp as aliases. Literal tool markup in agent speech is never executed.
