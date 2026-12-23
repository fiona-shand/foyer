"""Keep a venue's ElevenLabs agent in step with venues/<slug>.json.

bash start.sh setup [venue] --check   report problems, change nothing
bash start.sh setup [venue]           show the changes, ask, then apply them

A venue with no agent yet gets a new one, copied from your existing agent's voice and model.
"""
import json
import os
import sys
import time

import httpx

import venue as venues

BASE = "https://api.elevenlabs.io/v1/convai"
START, END = "<!-- foyer-tools -->", "<!-- /foyer-tools -->"


def rules(venue):
    rooms = "; ".join(f"{room.name} (up to {room.capacity} guests)" for room in venue.rooms)
    notice = f" It needs {venue.notice_days} days' notice." if venue.notice_days else ""
    return f"""{START}
# The venue
You are {venue.concierge.name}, the AI events concierge for {venue.name}, {venue.city}. It is a fictional demo venue.
Manner: {venue.concierge.tone}
Rooms: {rooms}.{notice}
Budgets and prices are in {venues.CURRENCY_NAMES[venue.currency]}. Do not collect personal or payment details.
To finish, ask the guest to end the call, check the form and click Send for review.

# Checking availability
These rules replace any earlier instructions about checking availability.
- You can check availability yourself with the check_event tool. Never say you will check without calling it in that same turn.
- Before the first check, get the occasion, the date and the guest count, and ask once for the total budget unless the guest has already given it. If they want the lowest price or have no figure, leave budget out and carry on.
- Read the details back once. When the guest agrees in any way ("yes", "that works", "go ahead"), call check_event immediately. Do not ask again.
- Work out dates yourself, such as Christmas Eve or tomorrow, and pass them as YYYY-MM-DD.
- When the result arrives, say the room and estimated price. If options is empty, offer the alternatives it lists.
- If the guest changes anything, call check_event again.
- If the tool returns an error, fix the detail it names and call it once more.
- A message starting "[Foyer system message" comes from the booking page, not the guest. Share the result it contains.
- Never invent a price or claim that a booking has been made.
{END}"""


TOOL = {
    "type": "client",
    "name": "check_event",
    "description": "Checks room availability and estimated price. Call as soon as the guest agrees "
                   "to the details, and again after any change. Returns options, or alternatives if nothing fits.",
    "expects_response": True,
    "response_timeout_secs": 20,
    "parameters": {
        "type": "object",
        "required": ["occasion", "day", "guests"],
        "properties": {
            "occasion": {"type": "string", "description": "Short event name, such as Christmas party"},
            "day": {"type": "string", "description": "Event date as YYYY-MM-DD"},
            "guests": {"type": "integer", "description": "Number of guests"},
            "budget": {"type": "integer", "description": "Total budget as a whole number, in the venue's "
                                                         "currency. Leave out if none was given"},
        },
    },
}


def tool_problems(tool):
    config = tool["tool_config"]
    params = config.get("parameters") or {}
    found = []
    if not config.get("expects_response"):
        found.append("the tool does not wait for a response, so the concierge never hears the result")
    if set(params.get("properties") or {}) != set(TOOL["parameters"]["properties"]):
        found.append("the tool's parameters do not match what Foyer expects")
    elif set(params.get("required") or []) != set(TOOL["parameters"]["required"]):
        found.append("the wrong tool parameters are required (budget should be optional)")
    if "pounds" in json.dumps(params):
        found.append("the tool assumes pounds, which is wrong for venues in other currencies")
    return found


def inspect(call, agent_id, venue):
    """Return the agent, its check_event tool if attached, and a list of problems."""
    agent = call("GET", f"/agents/{agent_id}")
    config = agent["conversation_config"]
    prompt = config["agent"]["prompt"]
    attached = [call("GET", f"/tools/{tool_id}") for tool_id in prompt.get("tool_ids") or []]
    tool = next((t for t in attached if t["tool_config"].get("name") == "check_event"
                 and t["tool_config"].get("type") == "client"), None)
    problems = tool_problems(tool) if tool else ["no check_event client tool is attached to this agent"]
    events = (config.get("conversation") or {}).get("client_events")
    if events is not None and "client_tool_call" not in events:
        problems.append("the agent does not send tool calls to the browser")
    if prompt.get("timezone") != venue.timezone:
        problems.append(f"the agent does not know today's date at the venue (its timezone should be {venue.timezone})")
    if rules(venue) not in (prompt.get("prompt") or ""):
        problems.append(f"the prompt is out of step with venues/{venue.slug}.json")
    return agent, tool, problems


def new_prompt(old, venue):
    if START in old and END in old:
        old = old[:old.index(START)] + old[old.index(END) + len(END):]
    return old.rstrip() + "\n\n" + rules(venue)


def create(call, venue, base, tool=None):
    """Make a new agent for a venue, reusing the base agent's voice, model and working check_event tool."""
    config = base["conversation_config"]
    old = config["agent"]["prompt"]
    tts = {key: value for key, value in (config.get("tts") or {}).items() if key in ("voice_id", "model_id") and value}
    if venue.concierge.voice_id:
        tts["voice_id"] = venue.concierge.voice_id
    prompt = {"prompt": rules(venue), "timezone": venue.timezone} | ({"llm": old["llm"]} if old.get("llm") else {})
    body = {"agent": {"first_message": venue.concierge.greeting, "prompt": prompt}}
    if tool and not tool_problems(tool):
        prompt["tool_ids"] = [tool["id"]]
    if config["agent"].get("language"):
        body["agent"]["language"] = config["agent"]["language"]
    if tts:
        body["tts"] = tts
    return call("POST", "/agents/create", {"name": agent_name(venue), "conversation_config": body})["agent_id"]


def find(call, venue):
    """The venue's agent: from local settings, or by its name in ElevenLabs."""
    known = venues.agent_id(venue.slug)
    if known or venue.slug == venues.DEFAULT:
        return known
    listed = call("GET", "/agents?search=Foyer&page_size=100").get("agents", [])
    return next((agent["agent_id"] for agent in listed if agent["name"] == agent_name(venue)), None)


def agent_name(venue):
    return f"Foyer · {venue.name}"


def remember(slug, agent_id):
    saved = json.loads(venues.AGENTS.read_text()) if venues.AGENTS.exists() else {}
    venues.AGENTS.write_text(json.dumps(saved | {slug: agent_id}, indent=2) + "\n")


def apply(call, agent_id, agent, tool, venue):
    config = agent["conversation_config"]
    prompt = config["agent"]["prompt"]
    ids = list(prompt.get("tool_ids") or [])
    if tool is None:
        ids.append(call("POST", "/tools", {"tool_config": TOOL})["id"])
    elif tool_problems(tool):
        call("PATCH", f"/tools/{tool['id']}", {"tool_config": TOOL})
    changes = {"agent": {"prompt": {"prompt": new_prompt(prompt.get("prompt") or "", venue), "tool_ids": ids,
                                   "timezone": venue.timezone}}}
    events = (config.get("conversation") or {}).get("client_events")
    if events is not None and "client_tool_call" not in events:
        changes["conversation"] = {"client_events": [*events, "client_tool_call"]}
    call("PATCH", f"/agents/{agent_id}", {"conversation_config": changes})


def confirm(question):
    if "--yes" in sys.argv:
        return True
    return input(question + " [y/N] ").strip().lower() == "y"


def main():
    names = [arg for arg in sys.argv[1:] if not arg.startswith("-")]
    venue = venues.load(names[0] if names else None)
    key, base_id = os.getenv("ELEVENLABS_API_KEY"), os.getenv("ELEVENLABS_AGENT_ID")
    if not key or not base_id:
        sys.exit("Set ELEVENLABS_API_KEY and ELEVENLABS_AGENT_ID in this Terminal session first.")
    with httpx.Client(headers={"xi-api-key": key}, timeout=20) as client:
        def call(method, path, body=None):
            response = client.request(method, BASE + path, json=body)
            if response.status_code in (401, 403):
                sys.exit("ElevenLabs refused the API key. It needs read and write access to ElevenLabs Agents.")
            if response.is_error:
                sys.exit(f"ElevenLabs returned {response.status_code} for {method} {path.split('/')[1]}: {response.text[:400]}")
            return response.json()

        agent_id, created = find(call, venue), False
        if not agent_id:
            print(f"{venue.name} has no agent yet.")
            if "--check" in sys.argv:
                return
            if not confirm(f"Create a new ElevenLabs agent called Foyer · {venue.name}?"):
                print("Nothing changed.")
                return
            base, shared, _ = inspect(call, base_id, venue)
            agent_id, created = create(call, venue, base, shared), True

        if venue.slug != venues.DEFAULT:
            remember(venue.slug, agent_id)
        agent, tool, problems = inspect(call, agent_id, venue)
        print(f"Agent: {agent.get('name') or agent_id}")
        if not problems:
            print(f"{venue.concierge.name} matches venues/{venue.slug}.json.")
            return
        backup = None
        if not created:
            print("Problems found:")
            for problem in problems:
                print(f"  - {problem}")
            if "--check" in sys.argv:
                return
            print("\nThis will", "update" if tool else "create and attach",
                  "the check_event tool if needed and refresh Foyer's section at the end of the prompt.")
            if not confirm("Apply these changes to the agent?"):
                print("Nothing changed.")
                return
            backup = f"agent-backup-{time.strftime('%Y%m%d-%H%M%S')}.json"
            with open(backup, "w") as file:
                json.dump({"agent": agent, "tool": tool}, file, indent=2)
            print(f"Backup saved to {backup}")
        apply(call, agent_id, agent, tool, venue)
        after, _, left = inspect(call, agent_id, venue)
        old, new = agent["conversation_config"], after["conversation_config"]
        if old["agent"].get("first_message") != new["agent"].get("first_message") or \
                (old.get("tts") or {}).get("voice_id") != (new.get("tts") or {}).get("voice_id"):
            left.append("the greeting or voice changed unexpectedly" + (f"; the originals are in {backup}" if backup else ""))
        if left:
            sys.exit("Still not right:\n" + "\n".join(f"  - {problem}" for problem in left))
        print(f"Ready. {venue.concierge.name} matches venues/{venue.slug}.json. Start a new call to try it.")


if __name__ == "__main__":
    main()
