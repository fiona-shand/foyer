# Evaluations

## Results

<!-- results -->
No complete run yet. See the findings so far below.
<!-- /results -->

## Findings so far

The first run stopped on 23 December 2026 when the ElevenLabs credits ran out. It made 16 calls to Linden House with the original prompt. Six were cut off partway and do not count. **All 10 that finished passed every check**, including the Christmas Eve call. The current prompt has not been through the full set yet.

- **The original failure was the tool setup, not the wording.** With the availability tool repaired, the original prompt handled the same request correctly. Rewriting the prompt was not what fixed it.
- **Two trial calls caught a mistake in the new prompt.** In the first, the concierge checked availability without asking for a budget. The rule was changed, and the second trial passed.
- **The scorer was wrong too.** It first failed five of these calls for saying "Is that correct? If so, I'll check availability", which is an offer, not a broken promise. Reading the transcripts showed the mistake. The check was corrected and those sentences are now tests.

The finished calls are in `evals/progress.json`.

## Why these exist

On 23 December 2026 a guest asked Margot for a Christmas Eve party for five. She said "I'll check availability and pricing for that now", never did, and then apologised that the system was not available. Two things had gone wrong: her own check never returned a result, and Foyer's backup did not understand "five", "Christmas Eve" or "as little as possible".

That call is now the first test case. `test_evals.py` also replays the original transcript to prove the scorer catches the failure.

## Method

An AI plays each guest from a short script, against the real agent, in text. When the agent uses its availability tool, it gets the answer that Foyer's own pricing code would give for that venue, date, party size and budget. Dates are worked out on the day of the run, so cases do not expire.

A call passes only if every check that applies to it passes:

| Check | How it is decided |
|---|---|
| Used the tool when it should | A tool call exists, or none exists for calls that are not enquiries |
| Sent the right details | Date, guest count and budget match the script, including after a change of mind |
| Told the guest the result | A price from that result is spoken after the check |
| No invented prices | Every amount came from the tool, the guest or simple subtraction of the two |
| Never said "I'll check" without checking | The tool is called before the guest's next turn |
| Never claimed a booking | No statement that anything is booked, reserved or confirmed |

An AI judge also scores conversation quality or a case-specific rule. It is reported on its own line and never decides whether a call passed.

The **original prompt** is the one first published in this repository. The **current prompt** is the live agent's. Both run with the same repaired tool, so the comparison measures the prompt alone, not the tool fix.

Five of the 25 cases are held out: they should not be used to tune the prompt. If one ever is, move it to the tuned set and write a new one.

## What this does not measure

- **Voice.** These calls are text. They say nothing about accents, background noise, interruptions or response time. Those need real calls.
- **Real guests.** The callers are simulated and both venues are fictional.
- **Precision.** With 25 cases, one call is four percentage points, and answers vary between runs. Use `--repeat 3` before trusting a small difference.
- **Every phrasing.** The price and booking checks look for patterns in text. Read the failed calls, and some that passed, before drawing conclusions.

## Run them

On GitHub, open **Actions → Run evals → Run workflow**. Choose `trial` for one call and its cost, `current` for all 25 cases with the current prompt, or `full` to add the original prompt. The last two make a trial call first and save the results to this repository. It needs two repository secrets, `ELEVENLABS_API_KEY` and `ELEVENLABS_AGENT_ID`.

Or run them locally:

```sh
bash start.sh evals              # original and current prompts, 50 calls
bash start.sh evals --new        # current prompt only
bash start.sh evals --repeat 3   # every case three times
bash start.sh evals --recover    # collect finished calls from an interrupted run, no ElevenLabs credits
bash start.sh evals --rescore    # score saved calls again, no ElevenLabs usage
```

You need the same ElevenLabs settings as for voice, with both agents set up. The run starts with one trial call, shows what it cost and asks before continuing. It creates temporary tests in ElevenLabs and deletes them afterwards. The agents themselves are not changed.

Cases are in `evals/cases.json` and the checks are in `evals/score.py`.
