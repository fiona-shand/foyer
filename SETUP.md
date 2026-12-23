# Setup guide

How to run Foyer, add a venue, connect a voice agent and fix one that misbehaves. For what Foyer is, see the [README](README.md).

## Run locally

Python 3.12, no API keys. From the repository folder, on macOS or Linux:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest -v
python -m uvicorn main:app --host 127.0.0.1
```

Open http://127.0.0.1:8000 in your browser. Explore the API at /docs.

On a Mac, `bash start.sh [venue]` does all of this and serves the app on http://127.0.0.1:8011. It needs Node 22 or later the first time.

## Try the typed flow

1. Choose Type instead (or Check availability when offline). Keep the sample Friday or choose another future Friday. Enter a birthday dinner for 25 with a £2,000 budget. Alternatively, select Guide me step by step and answer one question at a time. Dictate individual replies where supported. Choose the date manually.
2. Check availability. The Garden Room estimate is £1,500 because its minimum exceeds £55 × 25. Listen reads the result aloud where supported.
3. Change to Saturday. The Garden Room is unavailable and the Hall exceeds the budget. The reply offers the closest alternatives.
4. Send for review. Open Staff review, edit the draft and approve or decline. Reload to confirm the decision persists.

## Add a venue

1. Copy `venues/juniper-yard.json` to `venues/your-venue.json` and put a background image in the same folder.
2. Edit the rooms, prices, opening rules, timezone, currency, colours and concierge. A misspelled or invalid setting stops the app with a message naming it.
3. Run `bash start.sh your-venue`.
4. For voice, export your ElevenLabs settings and run `bash start.sh setup your-venue`. It creates a separate agent with the venue's greeting, manner, rooms and rules, using the voice and model of your existing agent. Set `voice_id` under `concierge` for a different voice.

Run step 4 again after changing the config. Each venue has its own agent and its own enquiry database. Agent IDs for added venues are kept in `agents.local.json`, which git ignores.

**Where config stops:** pricing is a per-guest rate, a room minimum and a service charge. A customer with seasonal rates or packages needs a code change in `venue.py`. The calendar is simulated for every venue. English only.

## Connect a voice agent

Use Node 22 or later and run `npm ci && npm run build`. The base app also works without Node or credentials. Run `node flow.cjs` and `node venue.cjs` with ports 8172 and 8173 free for DOM tests of each venue against the local API.

Create a private ElevenLabs agent. Add a **client tool** called `check_event` with “wait for response” enabled. `bash start.sh setup` can do this for you. Use these parameters, all required except budget:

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

## Fix a concierge that cannot check rooms

If the concierge says it cannot reach the availability system, its ElevenLabs agent is usually missing the `check_event` client tool, or the tool is not set to wait for a response (that setting is off by default). In the Terminal session with your ElevenLabs settings, run:

```sh
bash start.sh setup linden-house --check
bash start.sh setup linden-house
```

The first command only reports what is wrong. The second lists its changes and asks before it applies them. It adds or refreshes Foyer's section at the end of the agent's prompt and leaves the rest of the prompt, the greeting and the voice as they are. A backup is saved to `agent-backup-*.json`, which git ignores. The API key needs read and write access to ElevenLabs Agents.

## How a call finds a room

"Checked by Margot" (or Iris) means the agent's own tool ran. "Checked from your conversation" means the browser understood the four details itself and asked the same local /quote endpoint. It understands number words, dates without a year (the next one coming up), common holidays, "tomorrow", "on Friday" and "as little as possible". It also uses the concierge's own words, but only when the full enquiry is read back. If the concierge stalls while a result is ready, Foyer sends the result over to be said aloud.

This covers common phrases, not everything. Check all details before submission. With no budget, Foyer quotes the lowest price, and a budget is still needed before sending for review. When nothing fits, the reply offers up to three close alternatives. No external calendars are queried.
