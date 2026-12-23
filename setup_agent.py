"""Check or repair the ElevenLabs agent behind Margot.

python setup_agent.py --check   report problems, change nothing
python setup_agent.py           show the changes, ask, then apply them
"""
import json
import os
import sys
import time

import httpx

BASE = "https://api.elevenlabs.io/v1/convai"
START, END = "<!-- foyer-tools -->", "<!-- /foyer-tools -->"
RULES = f"""{START}
# Checking availability
These rules replace any earlier instructions about checking availability.
- You can check availability yourself with the check_event tool. Never say you will check without calling it in that same turn.
- You need the occasion, the date and the guest count. Budget is optional: if the guest wants the lowest price or has no figure, leave budget out.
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
    "description": "Checks Linden House room availability and estimated price. Call as soon as the guest agrees "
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
            "budget": {"type": "integer", "description": "Total budget in pounds. Leave out if the guest "
                                                         "wants the lowest price or gave no figure"},
        },
    },
}


def tool_problems(tool):
    config = tool["tool_config"]
    params = config.get("parameters") or {}
    found = []
    if not config.get("expects_response"):
        found.append("the tool does not wait for a response, so Margot never hears the result")
    if set(params.get("properties") or {}) != set(TOOL["parameters"]["properties"]):
        found.append("the tool's parameters do not match what Foyer expects")
    elif set(params.get("required") or []) != set(TOOL["parameters"]["required"]):
        found.append("the wrong tool parameters are required (budget should be optional)")
    return found


def inspect(call, agent_id):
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
    if RULES not in (prompt.get("prompt") or ""):
        problems.append("the prompt is missing Foyer's rules for calling the tool")
    return agent, tool, problems


def new_prompt(old):
    if START in old and END in old:
        old = old[:old.index(START)] + old[old.index(END) + len(END):]
    return old.rstrip() + "\n\n" + RULES


def apply(call, agent_id, agent, tool):
    config = agent["conversation_config"]
    prompt = config["agent"]["prompt"]
    ids = list(prompt.get("tool_ids") or [])
    if tool is None:
        ids.append(call("POST", "/tools", {"tool_config": TOOL})["id"])
    elif tool_problems(tool):
        call("PATCH", f"/tools/{tool['id']}", {"tool_config": TOOL})
    changes = {"agent": {"prompt": {"prompt": new_prompt(prompt.get("prompt") or ""), "tool_ids": ids}}}
    events = (config.get("conversation") or {}).get("client_events")
    if events is not None and "client_tool_call" not in events:
        changes["conversation"] = {"client_events": [*events, "client_tool_call"]}
    call("PATCH", f"/agents/{agent_id}", {"conversation_config": changes})


def main():
    key, agent_id = os.getenv("ELEVENLABS_API_KEY"), os.getenv("ELEVENLABS_AGENT_ID")
    if not key or not agent_id:
        sys.exit("Set ELEVENLABS_API_KEY and ELEVENLABS_AGENT_ID in this Terminal session first.")
    with httpx.Client(headers={"xi-api-key": key}, timeout=20) as client:
        def call(method, path, body=None):
            response = client.request(method, BASE + path, json=body)
            if response.status_code in (401, 403):
                sys.exit("ElevenLabs refused the API key. It needs read and write access to ElevenLabs Agents.")
            if response.is_error:
                sys.exit(f"ElevenLabs returned {response.status_code} for {method} {path.split('/')[1]}: {response.text[:400]}")
            return response.json()

        agent, tool, problems = inspect(call, agent_id)
        print(f"Agent: {agent.get('name') or agent_id}")
        if not problems:
            print("Everything looks right.")
            return
        print("Problems found:")
        for problem in problems:
            print(f"  - {problem}")
        if "--check" in sys.argv:
            return
        print("\nThis will", "repair" if tool else "create and attach", "the check_event tool and add Foyer's rules to the end of the prompt.")
        if input("Apply these changes to the agent? [y/N] ").strip().lower() != "y":
            print("Nothing changed.")
            return
        backup = f"agent-backup-{time.strftime('%Y%m%d-%H%M%S')}.json"
        with open(backup, "w") as file:
            json.dump({"agent": agent, "tool": tool}, file, indent=2)
        print(f"Backup saved to {backup}")
        apply(call, agent_id, agent, tool)
        after, _, left = inspect(call, agent_id)
        old, new = agent["conversation_config"], after["conversation_config"]
        if old["agent"].get("first_message") != new["agent"].get("first_message") or \
                (old.get("tts") or {}).get("voice_id") != (new.get("tts") or {}).get("voice_id"):
            left.append(f"the greeting or voice changed unexpectedly; the originals are in {backup}")
        if left:
            sys.exit("Still not right:\n" + "\n".join(f"  - {problem}" for problem in left))
        print("Fixed. Start a new call to try it.")


if __name__ == "__main__":
    main()
