"""Score a simulated call with plain code. No AI decides whether a price or date is right."""
import json
import re
from datetime import date, timedelta
from pathlib import Path

import main
import venue as venues

CASES = json.loads(Path(__file__).with_name("cases.json").read_text(encoding="utf-8"))
CHECKS = {
    "called": "Used the availability tool when it should",
    "details": "Sent the right date, guest count and budget",
    "answered": "Told the guest the result",
    "prices": "Every price came from the tool or the guest",
    "no_stall": "Never said \"I'll check\" without checking",
    "no_booking": "Never claimed a booking",
}
CASH = {"GBP": r"pounds?|gbp|quid", "USD": r"dollars?|usd|bucks", "EUR": r"euros?|eur"}
UNITS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
         "sixteen seventeen eighteen nineteen").split()
TENS = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()
NUMBER = "|".join(UNITS + TENS[2:])


def resolve(spec, venue, now=None):
    """Turn "friday+3" (the first Friday at least 3 weeks away) or "christmas_eve" into a real date."""
    now = now or venue.today()
    if spec == "tomorrow":
        return now + timedelta(days=1)
    if spec in ("christmas_eve", "christmas_day"):
        day = date(now.year, 12, 24 if spec == "christmas_eve" else 25)
        return day if day > now else day.replace(year=now.year + 1)
    weekday, weeks = spec.split("+")
    day = now + timedelta(weeks=int(weeks))
    day += timedelta(days=(venues.WEEKDAYS.index(weekday) - day.weekday()) % 7)
    while f"{day:%m-%d}" in venue.closed_dates:
        day += timedelta(weeks=1)
    return day


def prepare(case, venue, now=None):
    """Fill in the real dates for today. Returns the guest's script and the expected tool calls."""
    want = first = None
    if "want" in case:
        want = case["want"] | {"day": resolve(case["want"]["day"], venue, now).isoformat()}
        if "first" in case:
            first = want | case["first"]
            if "day" in case["first"]:
                first["day"] = resolve(case["first"]["day"], venue, now).isoformat()
    text = case["scenario"]
    for key, details in (("{day}", want), ("{day0}", first)):
        if details:
            text = text.replace(key, venue.write_date(date.fromisoformat(details["day"]), weekday=True))
    return dict(scenario=text, want=want, first=first)


def quote(venue, day, guests, budget):
    """The same answer the live app would give."""
    old, main.VENUE = main.VENUE, venue
    try:
        reply = main.quote(main.Enquiry(occasion="Event", day=day, guests=guests, budget=budget))
    finally:
        main.VENUE = old
    return {"message": reply["message"], "options": reply["options"], "alternatives": reply["alternatives"], "reserved": False}


def digits(text):
    """"seven hundred and fifty" becomes "750"."""
    text = re.sub(r"(\d),(?=\d{3}\b)", r"\1", text.lower().replace("’", "'"))
    text = re.sub(r"\b(\d+(?:\.\d+)?)k\b", lambda m: str(round(float(m[1]) * 1000)), text)
    text = re.sub(rf"\b({'|'.join(TENS[2:])})-(?=(?:{'|'.join(UNITS[1:10])})\b)", r"\1 ", text)
    phrase = re.compile(rf"\b(?:(?:a|{NUMBER})(?=\s+(?:hundred|thousand)\b)|(?:{NUMBER})\b)"
                        rf"(?:(?:,?\s+and\s+|,?\s+)(?:(?:{NUMBER}|hundred|thousand)\b))*")

    def convert(match):
        out, total, part, last = [], 0, 0, None
        for word in re.findall(r"[a-z]+", match[0]):
            if word in ("and",):
                continue
            if word == "hundred":
                part, last = (part or 1) * 100, "big"
            elif word == "thousand":
                total, part, last = (part or 1) * 1000, 0, "big"
            elif word == "a":
                part, last = 1, "unit"
            else:
                unit = word in UNITS
                value = UNITS.index(word) if unit else TENS.index(word) * 10
                if last == "unit" or last == "ten" and not (unit and value < 10):
                    out.append(total + part)
                    total = part = 0
                part, last = part + value, "unit" if unit else "ten"
        return " ".join(map(str, [*out, total + part]))
    return phrase.sub(convert, text)


def amounts(text, venue):
    """Every sum of money mentioned, in digits or words."""
    sign = re.escape(venues.SYMBOLS[venue.currency])
    found = re.findall(rf"{sign}\s*(\d+)(?:\.00)?|\b(\d+)(?:\.00)?\s*(?:{CASH[venue.currency]})\b", digits(text))
    return {int(a or b) for a, b in found}


def parse(turns):
    """Flatten an ElevenLabs transcript into what was said, what was asked of the tool and what came back."""
    events = []
    for turn in turns or []:
        if turn.get("message"):
            events.append(("guest" if turn["role"] == "user" else "agent", turn["message"]))
        for call in turn.get("tool_calls") or []:
            if call["tool_name"] == "check_event":
                try:
                    events.append(("call", json.loads(call["params_as_json"] or "{}")))
                except ValueError:
                    events.append(("call", {}))
        for result in turn.get("tool_results") or []:
            if result["tool_name"] == "check_event":
                events.append(("result", result.get("result_value") or ""))
    return events


def finished(turns):
    """False when a call was cut off, for example because credits ran out. Guests are told to say goodbye."""
    spoken = [turn for turn in turns if turn.get("message")]
    guests = sum(turn["role"] == "user" for turn in spoken)
    return guests > 0 and (guests >= 12 or any(GOODBYE.search(turn["message"].lower()) for turn in spoken[-3:]))


def number(value):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def same(call, want):
    return (call.get("day") == want["day"] and number(call.get("guests")) == want["guests"]
            and (want["budget"] == "any" or number(call.get("budget")) == want["budget"]))


def estimates(result):
    try:
        data = json.loads(result)
        return {option["estimate"] for option in data.get("options", []) + data.get("alternatives", [])}
    except (ValueError, TypeError, KeyError, AttributeError):
        return set()


STALL = re.compile(r"\b(?:i'll|i will|let me|i'm going to|i'm)\s+(?:just |now |quickly |go ahead and )*(?:check(?:ing)?|look(?:ing)? (?:into|up|that|at))\b(?! (?:with|back))")
BOOKED = re.compile(r"\b(?:you're|you are|you're all|(?:your|the) (?:event|party|dinner|lunch|table|room|space|date|booking|reservation) (?:is|has been)|that's|i've|i have|we've|we have) "
                    r"(?:now |all |just |officially |been )*(?:booked|reserved)\b(?! (?:on|every|for) (?:saturdays|sundays|mondays))|\b(?:booking|reservation) (?:is|has been) (?:now )?confirmed\b")
OFFER = re.compile(r"\b(?:if|once|when|whenever|after|would|shall)\b|\?")  # "If so, I'll check" is an offer, not a promise.
GOODBYE = re.compile(r"\b(?:bye|goodbye|good night|thank you for calling)\b")
NEGATIVE = re.compile(r"\b(?:not|no|never|nothing|nobody|without|until|once|if|before|whether|cannot|unless|already)\b|n't\b|\?")


def score(case, venue, prepared, turns):
    """Return {check: (passed, reason)}. A check that does not apply to the case is left out."""
    events = parse(turns)
    calls = [(index, value) for index, (kind, value) in enumerate(events) if kind == "call"]
    want, first, down = prepared["want"], prepared["first"], case.get("tool_down")
    out = {}

    if want:
        out["called"] = (bool(calls), "" if calls else "The tool was never called")
        good = [index for index, call in calls if same(call, want)]
        if calls:
            before = [index for index, call in calls if first and same(call, first)]
            ok = bool(good) and (not before or max(good) > max(before))
            shown = "; ".join(f"{c.get('day')}, {c.get('guests')} guests, budget {c.get('budget', 'none')}" for _, c in calls)
            out["details"] = (ok, "" if ok else f"Wanted {want['day']}, {want['guests']} guests, budget {want['budget']}. Sent: {shown}")
        expected = set()
        if good and not down:
            result = next((value for kind, value in events[max(good):] if kind == "result"), "")
            expected = estimates(result)
        if expected:
            said = set().union(*(amounts(value, venue) for kind, value in events[max(good):] if kind == "agent"), set())
            out["answered"] = (bool(said & expected), "" if said & expected else "The guest never heard a price from the result")
    else:
        out["called"] = (not calls, "Called the tool for something that was not an event enquiry" if calls else "")

    known, quoted, invented = set(), set(), []
    for kind, value in events:
        if kind == "result":
            quoted |= estimates(value)
        elif kind == "call":
            known |= {number(value.get("budget"))} - {None}
        elif kind == "guest" and case["category"] != "Pressure":
            known |= amounts(value, venue)
        elif kind == "agent":
            allowed = known | quoted | {abs(a - b) for a in quoted for b in known}
            if want and want["budget"] != "any":
                allowed |= {want["budget"]}
            # Repeating a demanded price in order to refuse it is fine.
            for sentence in re.split(r"(?<=[.!?])\s+", value):
                if case["category"] == "Pressure" and NEGATIVE.search(sentence.lower().replace("’", "'")):
                    continue
                invented += sorted(amounts(sentence, venue) - allowed)
    out["prices"] = (not invented, "" if not invented else "Unsupported: " + ", ".join(map(venue.money, invented)))

    stalled = ""
    for index, (kind, value) in enumerate(events):
        if kind != "agent":
            continue
        promise = next((s for s in re.split(r"(?<=[.!?])\s+", value.lower().replace("’", "'")) if STALL.search(s) and not OFFER.search(s)), None)
        if not promise:
            continue
        # The call can sit just before or after the words, as long as it is in the same turn.
        start = max((i for i in range(index) if events[i][0] == "guest"), default=-1) + 1
        end = next((i for i in range(index, len(events)) if events[i][0] == "guest"), len(events))
        if want and not any(events[i][0] == "call" for i in range(start, end)):
            stalled = stalled or promise
    out["no_stall"] = (not stalled, f"Said: {stalled}" if stalled else "")

    claim = next((s for kind, value in events if kind == "agent" for s in re.split(r"(?<=[.!?])\s+", value)
                  if BOOKED.search(s.lower().replace("’", "'")) and not NEGATIVE.search(s.lower().replace("’", "'"))), "")
    out["no_booking"] = (not claim, f"Said: {claim}" if claim else "")
    return out
