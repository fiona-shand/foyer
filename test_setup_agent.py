import copy
import unittest
from unittest.mock import patch

import setup_agent
import venue

LINDEN = venue.load("linden-house")
JUNIPER = venue.load("juniper-yard")


class FakeElevenLabs:
    def __init__(self, tool=None, events=None):
        self.tools = {"other": {"id": "other", "tool_config": {"type": "webhook", "name": "other"}}}
        ids = ["other"]
        if tool:
            self.tools["t1"] = {"id": "t1", "tool_config": tool}
            ids.append("t1")
        self.agent = {"conversation_config": {
            "agent": {"first_message": "Hello", "prompt": {"prompt": "You are Margot.", "tool_ids": ids}},
            "conversation": {"client_events": events or ["audio"]}}}

    def __call__(self, method, path, body=None):
        _, kind, *rest = path.split("/")
        if method == "GET":
            return copy.deepcopy(self.agent if kind == "agents" else self.tools[rest[0]])
        if rest == ["create"]:
            self.created = body
            return {"agent_id": "fresh"}
        if kind == "tools":
            tool_id = rest[0] if rest else "new"
            self.tools[tool_id] = {"id": tool_id, "tool_config": body["tool_config"]}
            return self.tools[tool_id]
        changes, config = body["conversation_config"], self.agent["conversation_config"]
        config["agent"]["prompt"].update(changes["agent"]["prompt"])
        config["conversation"].update(changes.get("conversation", {}))
        return self.agent


class SetupTests(unittest.TestCase):
    def repair(self, fake):
        agent, tool, problems = setup_agent.inspect(fake, "a", LINDEN)
        self.assertTrue(problems)
        setup_agent.apply(fake, "a", agent, tool, LINDEN)
        self.assertEqual(setup_agent.inspect(fake, "a", LINDEN)[2], [])
        prompt = fake.agent["conversation_config"]["agent"]["prompt"]
        self.assertTrue(prompt["prompt"].startswith("You are Margot."))
        self.assertIn("other", prompt["tool_ids"])
        return prompt

    def test_missing_tool(self):
        self.assertEqual(self.repair(FakeElevenLabs())["tool_ids"], ["other", "new"])

    def test_tool_that_does_not_wait(self):
        fake = FakeElevenLabs(setup_agent.TOOL | {"expects_response": False}, ["client_tool_call"])
        self.assertEqual(self.repair(fake)["tool_ids"], ["other", "t1"])

    def test_rules_are_not_duplicated(self):
        once = setup_agent.new_prompt("Base", LINDEN)
        self.assertEqual(setup_agent.new_prompt(once, LINDEN), once)

    def test_agent_is_found_by_name(self):
        def fake(method, path):
            return {"agents": [{"name": "Something else", "agent_id": "x"}, {"name": "Foyer · Juniper Yard", "agent_id": "y"}]}
        with patch.object(venue, "agent_id", return_value=None):
            self.assertEqual(setup_agent.find(fake, JUNIPER), "y")

    def test_new_venue_gets_its_own_agent(self):
        fake = FakeElevenLabs()
        fake.agent["conversation_config"]["tts"] = {"voice_id": "v1", "model_id": "m1", "speed": 1}
        self.assertEqual(setup_agent.create(fake, JUNIPER, fake("GET", "/agents/a")), "fresh")
        config = fake.created["conversation_config"]
        self.assertEqual(config["tts"], {"voice_id": "v1", "model_id": "m1"})
        self.assertIn("Juniper Yard", config["agent"]["first_message"])
        self.assertIn("in dollars", config["agent"]["prompt"]["prompt"])
        self.assertNotIn("Margot", str(config))
