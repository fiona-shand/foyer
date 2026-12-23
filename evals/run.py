"""Run simulated guests against a venue's ElevenLabs agent and score the calls.

bash start.sh evals            one trial call, then ask, then all cases with the old and new prompts
bash start.sh evals --new      only the current prompt
bash start.sh evals --repeat 3 run every case three times to expose flaky behaviour
bash start.sh evals --recover  collect finished calls from an interrupted run, at no cost
bash start.sh evals --rescore  score the saved calls again, without calling ElevenLabs
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

import setup_agent
import venue as venues
from evals import score

FOLDER = Path(__file__).parent
RESULTS = FOLDER / "results.json"
PROGRESS = FOLDER / "progress.json"  # Finished calls from a run that has not completed yet.
REPORT = FOLDER.parent / "EVALUATIONS.md"
TEST_NAME = "Foyer eval · "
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
        "type": "simulation", "name": TEST_NAME + case["id"],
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


def to_row(case, prepared, prompt, run, version):
    return {"case": case["id"], "prompt": prompt, "version": version, "prepared": prepared, "turns": slim(run),
            "judge": (run.get("condition_result") or {}).get("result") or "unknown", "credits": run.get("credits_used")}


def version(venue, prompt):
    """Changes when a prompt changes, so calls made with different prompts are never mixed."""
    text = old_prompt(venue) if prompt == "old" else setup_agent.rules(venue)
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def recover(call, agents):
    """Read finished calls with the original prompt back from ElevenLabs after an interrupted run."""
    cases, rows = {case["id"]: case for case in score.CASES}, {}
    for venue, agent_id, _ in agents.values():
        listed = call("GET", f"/test-invocations?agent_id={agent_id}&page_size=30")["results"]
        for item in sorted(listed, key=lambda item: item["created_at_unix_secs"]):
            suite = call("GET", f"/test-invocations/{item['id']}")
            if suite.get("name") != run_name(venue, "old"):
                continue
            made = datetime.fromtimestamp(item["created_at_unix_secs"], ZoneInfo(venue.timezone)).date()
            for run in suite["test_runs"]:
                case = cases.get((run.get("test_name") or "").removeprefix(TEST_NAME))
                if case and run["status"] in ("passed", "failed"):
                    rows[case["id"]] = to_row(case, score.prepare(case, venue, made), "old", run, version(venue, "old"))
    return list(rows.values())


def run_name(venue, prompt):
    return f"Foyer evals · {venue.name} · {prompt} prompt"


def run_cases(call, agent_id, tool_id, venue, cases, prompt, repeat=1, wait=900):
    """Create temporary tests, run them, collect the calls and always clean up."""
    ids, rows = {}, []
    try:
        for case in cases:
            prepared = score.prepare(case, venue)
            made = call("POST", "/agent-testing/create", test_body(case, venue, prepared, tool_id))
            ids[made["id"]] = (case, prepared)
        body = {"name": run_name(venue, prompt), "tests": [{"test_id": i} for i in ids]}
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
            rows.append(to_row(case, prepared, prompt, run, version(venue, prompt)))
    finally:
        for test_id in ids:
            try:
                call("DELETE", f"/agent-testing/{test_id}")
            except SystemExit:
                print(f"  Could not delete the temporary test {test_id}. You can delete it in ElevenLabs.")
    return rows


FIELDS = ("case", "prompt", "version", "prepared", "turns", "judge", "credits")


def keep(rows, others=()):
    """Save finished calls. Ones that were cut off are left out, so they are tried again."""
    done = [{key: row[key] for key in FIELDS} for row in [*others, *rows] if score.finished(row["turns"])]
    PROGRESS.write_text(json.dumps(done, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def load_progress():
    return json.loads(PROGRESS.read_text(encoding="utf-8")) if PROGRESS.exists() else []


def grade(rows):
    cases = {case["id"]: case for case in score.CASES}
    loaded = {slug: venues.load(slug) for slug in venues.names()}
    for row in rows:
        case = cases[row["case"]]
        row["ran"] = score.finished(row["turns"])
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
    parser.add_argument("--recover", action="store_true", help="collect finished calls from an interrupted run")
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

        cases_by_id = {case["id"]: case for case in score.CASES}
        agents = {}
        for slug in dict.fromkeys(case["venue"] for case in score.CASES):
            venue, agent_id, tool_id = ready_agent(call, slug)
            if agent_id:
                agents[slug] = (venue, agent_id, tool_id)
            else:
                print(f"{venue.name}'s agent is not set up or is out of date. Run: bash start.sh setup {slug}")
        if len(agents) < len({case["venue"] for case in score.CASES}):
            sys.exit(1)

        if args.recover:
            rows = recover(call, agents)
            keep(rows)
            graded = [row for row in grade(rows) if row["ran"]]
            print(f"Recovered {len(graded)} finished calls. {len(rows) - len(graded)} were cut off and will be made again. {sum(row['passed'] for row in graded)} passed every check.")
            for row in graded:
                print(f"  {'pass' if row['passed'] else 'FAIL'} {row['case']} " + "; ".join(c["why"][:300] for c in row["checks"].values() if not c["ok"]))
            print("Credits used by these calls:", sum(row["credits"] or 0 for row in rows))
            return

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
        others = [r for r in load_progress() if r["prompt"] not in prompts]
        rows = [] if args.repeat > 1 else [r for r in load_progress() if r["prompt"] in prompts and r["version"] == version(
            venues.load(cases_by_id[r["case"]]["venue"]), r["prompt"])]
        if args.repeat == 1:
            rows = [r for r in rows if (r["case"], r["prompt"]) != (trial["id"], "new")] + [row]
        done = {(r["case"], r["prompt"]) for r in rows} if args.repeat == 1 else set()
        todo = [(prompt, slug, [c for c in score.CASES if c["venue"] == slug and (c["id"], prompt) not in done]) for prompt in prompts for slug in agents]
        total = sum(len(cases) for _, _, cases in todo) * args.repeat
        if done:
            print(f"\n{len(done)} calls are already done and will be reused.")
        cost = f"That call used {row['credits']} credits, so expect very roughly {row['credits'] * total:,}." if row["credits"] is not None else "ElevenLabs did not report a cost for that call, so check your usage page first."
        print(f"\nThere are {total} calls left to make. {cost}")
        if args.trial:
            return
        if not args.yes and input("Run them all? [y/N] ").strip().lower() != "y":
            print("Stopped. Nothing was saved.")
            return
        for prompt, slug, cases in todo:
            venue, agent_id, tool_id = agents[slug]
            for start in range(0, len(cases), 5):  # Small batches, saved as they finish, so nothing paid for is lost.
                rows += run_cases(call, agent_id, tool_id, venue, cases[start:start + 5], prompt, args.repeat)
                if args.repeat == 1:
                    keep(rows, others)
        if others:
            keep([], others)
        else:
            PROGRESS.unlink(missing_ok=True)
    data = save(grade(rows), datetime.now(timezone.utc).isoformat(timespec="minutes"))
    for prompt, numbers in data["summary"].items():
        print(f"{prompt} prompt: {show(numbers['passed'])} calls passed every check")
    print("Saved to evals/results.json and EVALUATIONS.md. Start Foyer and open http://127.0.0.1:8011/evals to explore them.")


if __name__ == "__main__":
    main()
