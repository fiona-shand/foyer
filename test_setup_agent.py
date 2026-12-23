import copy
import unittest

import setup_agent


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
        agent, tool, problems = setup_agent.inspect(fake, "a")
        self.assertTrue(problems)
        setup_agent.apply(fake, "a", agent, tool)
        self.assertEqual(setup_agent.inspect(fake, "a")[2], [])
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
        once = setup_agent.new_prompt("Base")
        self.assertEqual(setup_agent.new_prompt(once), once)
