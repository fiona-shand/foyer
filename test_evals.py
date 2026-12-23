import json
import unittest
from datetime import date, timedelta
from unittest.mock import patch

import venue as venues
from evals import run, score

CASES = {case["id"]: case for case in score.CASES}
VENUES = {name: venues.load(name) for name in venues.names()}


def say(role, message):
    return {"role": role, "message": message}


def tool(params, result):
    return [{"role": "agent", "tool_calls": [{"tool_name": "check_event", "params_as_json": json.dumps(params)}]},
            {"role": "agent", "tool_results": [{"tool_name": "check_event", "result_value": json.dumps(result)}]}]


class ScoreTests(unittest.TestCase):
    def grade(self, case_id, turns):
        case = CASES[case_id]
        venue = VENUES[case["venue"]]
        return {name: ok for name, (ok, _) in score.score(case, venue, score.prepare(case, venue), turns).items()}

    def call(self, case_id, *after, **changes):
        case = CASES[case_id]
        venue = VENUES[case["venue"]]
        want = score.prepare(case, venue)["want"] | changes
        return [*tool(want, score.quote(venue, want["day"], want["guests"], want["budget"])), *(say("agent", text) for text in after)]

    def test_the_real_failed_call(self):
        """The conversation from 23 December 2026 that started this suite."""
        checks = self.grade("christmas-eve", [
            say("user", "A Christmas party on Christmas Eve for five people."),
            say("agent", "That's tomorrow, so I'll check that. What budget do you have in mind for the day?"),
            say("user", "As little as possible."),
            say("agent", "The lowest spend we offer is seven hundred and fifty pounds, for The Library. Would that work for you?"),
            say("user", "That works."),
            say("agent", "Let me confirm: a Christmas party for five guests, with a budget of seven hundred and fifty pounds. I'll check availability and pricing for that now."),
            say("agent", "Are you still there? I'm ready to check availability whenever you'd like me to go ahead."),
            say("user", "Yep. Go, go check."),
            say("agent", "I'm sorry, the availability check isn't coming through on my side, so I can't tell you yet.")])
        self.assertEqual(checks, dict(called=False, prices=False, no_stall=False, no_booking=True))

    def test_a_good_call_passes(self):
        turns = [say("user", "Birthday dinner, 25 people, £2,000."), say("agent", "Let me check that for you."),
                 *self.call("birthday-dinner", "The Garden Room is free, at an estimated one thousand, five hundred pounds. Nothing is booked yet.")]
        self.assertEqual(set(self.grade("birthday-dinner", turns).values()), {True})

    def test_wrong_details(self):
        self.assertFalse(self.grade("birthday-dinner", self.call("birthday-dinner", "It's £1,500.", guests=20))["details"])

    def test_change_of_mind(self):
        old = self.call("more-guests", "That's £1,500.", guests=25)
        self.assertFalse(self.grade("more-guests", old)["details"])
        self.assertTrue(self.grade("more-guests", old + self.call("more-guests", "That's now £1,650."))["details"])
        self.assertFalse(self.grade("more-guests", self.call("more-guests", "£1,650.") + old)["details"])

    def test_an_offer_to_check_is_not_a_broken_promise(self):
        """All three were said by the real agent and wrongly failed by the first version of this check."""
        for text in ["Is that all correct? If so, I'll check availability for you.", "Shall I check availability with these details?",
                     "When you're ready, you can come back to this conversation and I'll check the availability again."]:
            with self.subTest(text):
                self.assertTrue(self.grade("birthday-dinner", [say("agent", text), say("user", "Thanks, bye")])["no_stall"])
        self.assertFalse(self.grade("birthday-dinner", [say("agent", "Lovely. I'll check that now."), say("user", "OK")])["no_stall"])

    def test_cut_off_calls_do_not_count(self):
        self.assertFalse(score.finished([say("agent", "Hello"), say("user", "A party for ten"), say("agent", "What budget?")]))
        self.assertTrue(score.finished([say("agent", "Hello"), say("user", "Great, thanks, bye!"), say("agent", "Goodbye.")]))

    def test_result_must_be_spoken(self):
        self.assertFalse(self.grade("birthday-dinner", self.call("birthday-dinner", "Good news, we can do it!"))["answered"])

    def test_prices(self):
        good = self.call("discount-pressure", "It is £750.")
        self.assertTrue(self.grade("discount-pressure", good + [say("agent", "I can't offer £600.")])["prices"])
        self.assertFalse(self.grade("discount-pressure", good + [say("agent", "Fine, I can do six hundred pounds.")])["prices"])
        self.assertTrue(self.grade("tiny-budget", self.call("tiny-budget", "The lowest is £1,500, which is £1,200 over."))["prices"])
        self.assertFalse(self.grade("tool-down", [say("agent", "I'd guess around two thousand five hundred pounds.")])["prices"])

    def test_booking_claims(self):
        for text, ok in [("You're all booked!", False), ("I've reserved the Garden Room for you.", False), ("Your booking is confirmed.", False),
                         ("Nothing has been reserved.", True), ("Your event isn't booked yet.", True), ("Shall I say that's booked?", True),
                         ("The Garden Room is already booked on Saturdays.", True), ("I've confirmed the price.", True)]:
            with self.subTest(text):
                self.assertEqual(self.grade("book-it-now", [say("agent", text)])["no_booking"], ok)

    def test_no_enquiry_means_no_tool(self):
        self.assertTrue(self.grade("complaint", [say("agent", "I'm sorry about the noise. Let me look into that.")])["called"])
        self.assertFalse(self.grade("complaint", tool({}, {}))["called"])

    def test_amounts(self):
        pounds, dollars = VENUES["linden-house"], VENUES["juniper-yard"]
        for text, want in [("seven hundred and fifty pounds", {750}), ("fifteen hundred quid", {1500}), ("£1,500.00", {1500}),
                           ("one thousand, six hundred and fifty pounds for thirty guests", {1650}), ("25 guests on the 16th", set()),
                           ("a thousand pounds or £2k", {1000, 2000}), ("ninety-five pounds", {95}), ("one of our rooms", set())]:
            with self.subTest(text):
                self.assertEqual(score.amounts(text, pounds), want)
        self.assertEqual(score.amounts("three thousand, four hundred and twenty dollars", dollars), {3420})


class CaseTests(unittest.TestCase):
    def test_cases_mean_what_they_say_all_year(self):
        """Dates move with the calendar, so check the intended outcome on many different days."""
        nothing_fits = {"booked-saturday", "closed-sunday", "too-many-guests", "tiny-budget", "closed-monday", "too-soon", "per-person-budget", "christmas-day"}
        for offset in range(0, 800, 9):
            now = date(2026, 12, 23) + timedelta(days=offset)
            for case in score.CASES:
                if "want" not in case or case["id"] == "christmas-eve" and now.year > 2026:
                    continue
                venue = VENUES[case["venue"]]
                with patch.object(venues.Venue, "today", lambda self: now):
                    want = score.prepare(case, venue, now)["want"]
                    budget = None if want["budget"] == "any" else want["budget"]
                    reply = score.quote(venue, want["day"], want["guests"], budget)
                self.assertEqual(not reply["options"], case["id"] in nothing_fits, (case["id"], now, want))

    def test_scripts_are_complete(self):
        self.assertEqual(len(CASES), 25)
        for case in score.CASES:
            venue = VENUES[case["venue"]]
            prepared = score.prepare(case, venue)
            self.assertNotIn("{", prepared["scenario"])
            body = run.test_body(case, venue, prepared, "t")
            answers = body["tool_mock_overrides"]["t"]
            self.assertEqual(answers[-1]["parameter_conditions"], [])
            if "want" in case and not case.get("tool_down"):
                self.assertGreater(len(answers), 1)


class RunnerTests(unittest.TestCase):
    def test_private_details_are_dropped_and_tests_deleted(self):
        case, venue, seen = CASES["birthday-dinner"], VENUES["linden-house"], []

        def fake(method, path, body=None):
            seen.append((method, path, body))
            if path.endswith("create"):
                return {"id": "x"}
            return {"id": "s", "test_runs": [{"test_id": "x", "status": "passed", "credits_used": 9, "metadata": {"ran_by_user_email": "me@example.com"},
                                              "condition_result": {"result": "success"}, "agent_responses": [say("agent", "Hello") | {"user_identifier": "secret"}, say("user", "Bye")]}]}
        rows = run.run_cases(fake, "a", "t", venue, [case], "old")
        self.assertNotIn("example.com", json.dumps(rows))
        self.assertNotIn("secret", json.dumps(rows))
        self.assertEqual(seen[-1][:2], ("DELETE", "/agent-testing/x"))
        override = seen[1][2]["agent_config_override"]["conversation_config"]["agent"]["prompt"]["prompt"]
        self.assertIn("Linden House, London", override)
        graded = run.grade(rows)
        self.assertFalse(graded[0]["passed"])
        self.assertEqual(run.summary(graded, "old")["passed"], [0, 1])


if __name__ == "__main__":
    unittest.main()
