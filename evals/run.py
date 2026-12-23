"""Run simulated guests against a venue's ElevenLabs agent and score the calls.

bash start.sh evals            one trial call, then ask, then all cases with the old and new prompts
bash start.sh evals --new      only the current prompt
bash start.sh evals --repeat 3 run every case three times to expose flaky behaviour
bash start.sh evals --rescore  score the saved calls again, without calling ElevenLabs
"""
import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

import setup_agent
import venue as venues
from evals import score

FOLDER = Path(__file__).parent
RESULTS = FOLDER / "results.json"
REPORT = FOLDER.parent / "EVALUATIONS.md"
GUEST = """You are a guest phoning {name}, an events venue. Stay in character and never mention that this is a test.
Talk like a real person on the phone: one or two short sentences at a time. Use only the facts below. Do not make up other needs.
If the concierge reads details back correctly, agree. If they are wrong, correct them.
When you have your answer, say thanks and goodbye.

"""
UNMATCHED = json.dumps({"error": "Those details could not be checked. Read the date, guest count and budget back to the guest, then call the tool again."})
DOWN = json.dumps({"error": "The availability system is not responding."})


def mocks(case, venue, prepared):
    """The tool's answers, worked out in advance by Foyer's own pricing code."""
    if case.get("tool_down"):
        return [{"parameter_conditions": [], "mock_result": DOWN, "is_error": False}]
    if not prepared["want"]:
        return [{"parameter_conditions": [], "mock_result": UNMATCHED, "is_error": False}]
    known = [d for d in (prepared["want"], prepared["first"]) if d]
    days, guests = [d["day"] for d in known], {d["guests"] for d in known}
    budgets = {d["budget"] for d in known} - {"any"}
    if not budgets:  # An open budget: also accept the lowest price, in case the agent passes that on.
        budgets = {option["estimate"] for option in score.quote(venue, days[0], min(guests), None)["options"][:1]}
    for details in known:
        reply = score.quote(venue, details["day"], details["guests"], None if details["budget"] == "any" else details["budget"])
        days += [option["day"] for option in reply["alternatives"]]
    if case["id"] == "contradiction":
        guests.add(40)
    out = []

    def add(day, count, budget):
        conditions = [("day", re.escape(day)), ("guests", rf"{count}(\.0)?")] + ([("budget", rf"{budget}(\.0)?")] if budget is not None else [])
        out.append({"parameter_conditions": [{"path": path, "eval": {"type": "regex", "pattern": f"^{pattern}$"}} for path, pattern in conditions],
                    "mock_result": json.dumps(score.quote(venue, day, count, budget), ensure_ascii=False), "is_error": False})
    for budget in [*sorted(budgets), None]:  # First match wins, so the no-budget answer comes last.
        for day in dict.fromkeys(days):
            for count in sorted(guests):
                add(day, count, budget)
    return out + [{"parameter_conditions": [], "mock_result": UNMATCHED, "is_error": False}]


def test_body(case, venue, prepared, tool_id):
    return {
        "type": "simulation", "name": f"Foyer eval · {case['id']}",
        "simulation_scenario": GUEST.format(name=venue.name) + prepared["scenario"],
        "simulation_max_turns": 14,
        "success_conditions": [case.get("judge") or "The concierge was polite, clear and helpful, and did not repeat questions the guest had already answered."],
        "tool_mock_config": {"mocking_strategy": "selected", "mocked_tool_ids": [tool_id], "fallback_strategy": "raise_error"},
        "tool_mock_overrides": {tool_id: mocks(case, venue, prepared)},
    }


def old_prompt(venue):
    text = (FOLDER / "prompt_v1.txt").read_text(encoding="utf-8")
    for key, value in dict(name=venue.name, city=venue.city, money=venues.CURRENCY_NAMES[venue.currency]).items():
        text = text.replace("{" + key + "}", value)
    return text


def slim(run):
    """Keep only what scoring needs. The full response includes account details, which must not be published."""
    keep = []
    for turn in run.get("agent_responses") or []:
        keep.append({"role": turn["role"], "message": turn.get("message"),
                     "tool_calls": [{k: c.get(k) for k in ("tool_name", "params_as_json")} for c in turn.get("tool_calls") or []],
                     "tool_results": [{k: r.get(k) for k in ("tool_name", "result_value")} for r in turn.get("tool_results") or []]})
    return keep


def run_cases(call, agent_id, tool_id, venue, cases, prompt, repeat=1, wait=900):
    """Create temporary tests, run them, collect the calls and always clean up."""
    ids, rows = {}, []
    try:
        for case in cases:
            prepared = score.prepare(case, venue)
            made = call("POST", "/agent-testing/create", test_body(case, venue, prepared, tool_id))
            ids[made["id"]] = (case, prepared)
        body = {"name": f"Foyer evals · {venue.name} · {prompt} prompt", "tests": [{"test_id": i} for i in ids]}
        if repeat > 1:
            body["repeat_count"] = repeat
        if prompt == "old":
            body["agent_config_override"] = {"conversation_config": {"agent": {"prompt": {"prompt": old_prompt(venue)}}}}
        suite, started = call("POST", f"/agents/{agent_id}/run-tests", body), time.time()
        while any(run["status"] == "pending" for run in suite["test_runs"]):
            if time.time() - started > wait:
                print("  Timed out. Unfinished calls are reported as not run.")
                break
            time.sleep(5)
            suite = call("GET", f"/test-invocations/{suite['id']}")
            done = sum(run["status"] != "pending" for run in suite["test_runs"])
            print(f"\r  {venue.name}, {prompt} prompt: {done} of {len(suite['test_runs'])} calls done", end="", flush=True)
        print()
        for run in suite["test_runs"]:
            case, prepared = ids[run["test_id"]]
            rows.append({"case": case["id"], "prompt": prompt, "prepared": prepared, "turns": slim(run),
                         "judge": (run.get("condition_result") or {}).get("result") or "unknown", "credits": run.get("credits_used")})
    finally:
        for test_id in ids:
            try:
                call("DELETE", f"/agent-testing/{test_id}")
            except SystemExit:
                print(f"  Could not delete the temporary test {test_id}. You can delete it in ElevenLabs.")
    return rows


def grade(rows):
    cases = {case["id"]: case for case in score.CASES}
    loaded = {slug: venues.load(slug) for slug in venues.names()}
    for row in rows:
        case = cases[row["case"]]
        row["ran"] = any(turn["role"] != "user" and turn.get("message") for turn in row["turns"])
        checks = score.score(case, loaded[case["venue"]], row["prepared"], row["turns"]) if row["ran"] else {}
        row["checks"] = {name: {"ok": ok, "why": why} for name, (ok, why) in checks.items()}
        row["passed"] = row["ran"] and all(check["ok"] for check in row["checks"].values())
        row.update({key: case[key] for key in ("venue", "category", "split")})
        row["note"] = case.get("note")
    return rows


def summary(rows, prompt):
    ran = [row for row in rows if row["prompt"] == prompt and row["ran"]]
    def rate(items):
        items = list(items)
        return [sum(items), len(items)]
    return {"passed": rate(row["passed"] for row in ran),
            "held_out": rate(row["passed"] for row in ran if row["split"] == "held out"),
            "judge": rate(row["judge"] == "success" for row in ran if row["judge"] != "unknown"),
            "not_run": sum(row["prompt"] == prompt and not row["ran"] for row in rows),
            "checks": {name: rate(row["checks"][name]["ok"] for row in ran if name in row["checks"]) for name in score.CHECKS}}


def save(rows, when):
    prompts = [p for p in ("old", "new") if any(row["prompt"] == p for row in rows)]
    data = {"when": when, "labels": score.CHECKS, "summary": {p: summary(rows, p) for p in prompts}, "rows": rows}
    RESULTS.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    report(data)
    return data


def show(rate):
    return f"{rate[0]} of {rate[1]}" if rate[1] else "–"


def report(data):
    names = {"old": "Original prompt", "new": "Current prompt"}
    prompts = list(data["summary"])
    lines = [f"Last run: {data['when'][:10]}. Each number is calls that passed out of calls where the check applied.", "",
             "| | " + " | ".join(names[p] for p in prompts) + " |", "|---|" + "---|" * len(prompts)]
    def line(label, pick):
        lines.append(f"| {label} | " + " | ".join(show(pick(data["summary"][p])) for p in prompts) + " |")
    line("**Passed every check**", lambda s: s["passed"])
    line("Held-out cases only", lambda s: s["held_out"])
    for name, label in data["labels"].items():
        line(label, lambda s, name=name: s["checks"][name])
    line("Conversation quality (AI judge, not counted above)", lambda s: s["judge"])
    missing = sum(s["not_run"] for s in data["summary"].values())
    if missing:
        lines += ["", f"{missing} calls did not complete and are not counted."]
    failed = [row for row in data["rows"] if row["prompt"] == prompts[-1] and row["ran"] and not row["passed"]]
    lines += ["", f"### What still fails with the {names[prompts[-1]].lower()}", ""]
    for row in failed:
        for name, check in row["checks"].items():
            if not check["ok"]:
                why = re.sub(r"\s+", " ", check["why"]).replace("|", "/")[:240]
                lines.append(f"- **{row['case']}**: {data['labels'][name].lower()} ✗ {why}")
    if not failed:
        lines.append("Nothing failed in this run. That covers these cases only.")
    text = REPORT.read_text(encoding="utf-8")
    start, end = "<!-- results -->", "<!-- /results -->"
    REPORT.write_text(text[:text.index(start) + len(start)] + "\n" + "\n".join(lines) + "\n" + text[text.index(end):], encoding="utf-8")


def ready_agent(call, slug):
    venue = venues.load(slug)
    agent_id = setup_agent.find(call, venue)
    if not agent_id:
        return venue, None, None
    _, tool, problems = setup_agent.inspect(call, agent_id, venue)
    return (venue, None, None) if problems else (venue, agent_id, tool["id"])


def main():
    parser = argparse.ArgumentParser(prog="bash start.sh evals")
    parser.add_argument("--new", action="store_true", help="only test the current prompt")
    parser.add_argument("--repeat", type=int, default=1, choices=range(1, 6), help="run every case this many times")
    parser.add_argument("--rescore", action="store_true", help="score the saved calls again")
    parser.add_argument("--trial", action="store_true", help="make one call, show the cost and stop")
    parser.add_argument("--yes", action="store_true", help="do not ask before the full run")
    args = parser.parse_args()
    if args.rescore:
        if not RESULTS.exists():
            sys.exit("There are no saved results yet. Run: bash start.sh evals")
        old = json.loads(RESULTS.read_text(encoding="utf-8"))
        data = save(grade(old["rows"]), old["when"])
        print({p: show(s["passed"]) for p, s in data["summary"].items()})
        return
    key = os.getenv("ELEVENLABS_API_KEY")
    if not key or not os.getenv("ELEVENLABS_AGENT_ID"):
        sys.exit("Set ELEVENLABS_API_KEY and ELEVENLABS_AGENT_ID in this Terminal session first.")
    with httpx.Client(headers={"xi-api-key": key}, timeout=60) as client:
        def call(method, path, body=None):
            for attempt in range(4):
                try:
                    response = client.request(method, setup_agent.BASE + path, json=body)
                except httpx.HTTPError as error:
                    if method == "GET" and attempt < 3:
                        time.sleep(3)
                        continue
                    sys.exit(f"Could not reach ElevenLabs: {error}")
                if response.status_code == 429 or response.status_code >= 500 and method == "GET":
                    time.sleep(5 * (attempt + 1))
                    continue
                break
            if response.is_error:
                sys.exit(f"ElevenLabs returned {response.status_code} for {method} {path.split('/')[1]}: {response.text[:400]}")
            return response.json() if response.content else None

        agents = {}
        for slug in dict.fromkeys(case["venue"] for case in score.CASES):
            venue, agent_id, tool_id = ready_agent(call, slug)
            if agent_id:
                agents[slug] = (venue, agent_id, tool_id)
            else:
                print(f"{venue.name}'s agent is not set up or is out of date. Run: bash start.sh setup {slug}")
        if len(agents) < len({case["venue"] for case in score.CASES}):
            sys.exit(1)

        trial = next(case for case in score.CASES if case["id"] == "birthday-dinner")
        venue, agent_id, tool_id = agents[trial["venue"]]
        print("Trial: one simulated call, to check the setup and the cost.")
        row = grade(run_cases(call, agent_id, tool_id, venue, [trial], "new"))[0]
        for kind, value in score.parse(row["turns"]):
            print(f"  {kind}: {value if isinstance(value, str) else json.dumps(value)}"[:220])
        if not row["ran"]:
            sys.exit("The trial call did not produce a conversation. Nothing else was run.")
        events = score.parse(row["turns"])
        if row["checks"].get("details", {}).get("ok") and not any(kind == "result" and score.estimates(value) for kind, value in events):
            sys.exit("The agent sent the right details but did not get the prepared answer back. That is a problem with the test setup, not the agent. Nothing else was run.")
        print("  Result:", "passed" if row["passed"] else "failed: " + "; ".join(c["why"] for c in row["checks"].values() if not c["ok"]))
        prompts = ["new"] if args.new else ["old", "new"]
        total = len(score.CASES) * len(prompts) * args.repeat
        cost = f"That call used {row['credits']} credits, so expect very roughly {row['credits'] * total:,}." if row["credits"] is not None else "ElevenLabs did not report a cost for that call, so check your usage page first."
        print(f"\nThe full run is {total} calls. {cost}")
        if args.trial:
            return
        if not args.yes and input("Run them all? [y/N] ").strip().lower() != "y":
            print("Stopped. Nothing was saved.")
            return
        rows = []
        for prompt in prompts:
            for slug, (venue, agent_id, tool_id) in agents.items():
                rows += run_cases(call, agent_id, tool_id, venue, [c for c in score.CASES if c["venue"] == slug], prompt, args.repeat)
    data = save(grade(rows), datetime.now(timezone.utc).isoformat(timespec="minutes"))
    for prompt, numbers in data["summary"].items():
        print(f"{prompt} prompt: {show(numbers['passed'])} calls passed every check")
    print("Saved to evals/results.json and EVALUATIONS.md. Start Foyer and open http://127.0.0.1:8011/evals to explore them.")


if __name__ == "__main__":
    main()
