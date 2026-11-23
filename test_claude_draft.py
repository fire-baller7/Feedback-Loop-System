import copy
import json
import unittest
from unittest.mock import patch

import claude_draft as draft


class ClaudeContractTests(unittest.TestCase):
    def setUp(self):
        self.package = draft.evidence_package("opaque-run-id", "synthetic-version", {
            "id": "Q01", "prompt": "Teachers explain lessons in a way I can understand.", "valid_ratings": 20,
            "distribution": [{"label": "Favourable", "count": 20, "percent": 100.0}],
        })
        self.good = json.loads(draft.demo_response(self.package))
        self.settings = draft.Settings("anthropic", "test-model", "test-key", "test-workspace")

    def test_rejects_invalid_contract_unknown_references_and_unsafe_prose(self):
        cases = (
            ("schema", lambda value: value.update(extra="Unexpected"), "invalid_contract"),
            ("shape", lambda value: value.update(themes=None), "invalid_contract"),
            ("too long", lambda value: value["summary"].update(text="a" * 601), "invalid_contract"),
            ("invalid role", lambda value: value["priorities"][0].update(owner_role="teacher"), "invalid_contract"),
            ("invalid horizon", lambda value: value["priorities"][0].update(timeframe_id="tomorrow"), "invalid_contract"),
            ("hidden evidence", lambda value: value["summary"].update(evidence_refs=["M999"]), "unknown_evidence"),
            ("text reference", lambda value: value["summary"].update(evidence_refs=["T001"]), "unknown_evidence"),
            ("no supporting reference", lambda value: value["summary"].update(evidence_refs=[]), "invalid_contract"),
            ("duplicate evidence", lambda value: value["summary"].update(evidence_refs=["M001", "M001"]), "invalid_contract"),
            ("missing limitation", lambda value: value["limitations"].pop(), "invalid_contract"),
            ("invented count", lambda value: value["summary"].update(text="All 98 students agreed."), "unsafe_narrative"),
            ("spelled number", lambda value: value["summary"].update(text="Ninety students agreed."), "unsafe_narrative"),
            ("spelled percentage", lambda value: value["summary"].update(text="Most agreed, a high percentage."), "unsafe_narrative"),
            ("identified school", lambda value: value["summary"].update(text="Acacia was rated highly."), "unsafe_narrative"),
            ("contact", lambda value: value["summary"].update(text="Contact teacher@example.test."), "unsafe_narrative"),
        )
        for name, mutate, outcome in cases:
            with self.subTest(name=name):
                value = copy.deepcopy(self.good)
                mutate(value)
                with self.assertRaises(draft.GenerationError) as error:
                    draft.validate_draft(value, self.package, {"acacia"})
                self.assertEqual(error.exception.outcome, outcome)
        with self.assertRaises(draft.GenerationError):
            draft.parse_draft('{"summary": {}, "summary": {}}')

    def test_retries_only_once_for_malformed_json(self):
        with patch.object(draft, "anthropic_response", side_effect=["bad json", json.dumps(self.good)]) as call:
            self.assertEqual(draft.generate(self.settings, self.package, set()), self.good)
            self.assertEqual([args.args[1:] for args in call.call_args_list],
                             [(self.package, False), (self.package, True)])
        with patch.object(draft, "anthropic_response", return_value="bad json") as call:
            with self.assertRaises(draft.InvalidJSON):
                draft.generate(self.settings, self.package, set())
            self.assertEqual(call.call_count, 2)

    def test_live_adapter_sends_only_the_supplied_package_without_tools(self):
        with patch.object(draft.http.client, "HTTPSConnection") as connection_class:
            connection = connection_class.return_value
            response = connection.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = json.dumps({
                "stop_reason": "end_turn", "content": [{"type": "text", "text": json.dumps(self.good)}],
            }).encode()
            self.assertEqual(draft.generate(self.settings, self.package, set()), self.good)
            connection_class.assert_called_once_with("api.anthropic.com", timeout=20)
            method, route, body, headers = connection.request.call_args.args
            self.assertEqual((method, route), ("POST", "/v1/messages"))
            self.assertEqual(headers["Authorization"], "Bearer test-key")
            self.assertEqual(headers["anthropic-workspace-id"], "test-workspace")
            body = json.loads(body)
            self.assertEqual(set(body), {"model", "max_tokens", "system", "messages"})
            self.assertEqual(len(body["messages"]), 1)
            self.assertEqual(json.loads(body["messages"][0]["content"]), self.package)
            response.status = 429
            with self.assertRaises(draft.GenerationError) as error:
                draft.generate(self.settings, self.package, set())
            self.assertEqual(error.exception.outcome, "provider_error")
            self.assertEqual(connection.request.call_count, 2)

    def test_disabled_and_unconfigured_modes_do_not_read_or_send_credentials(self):
        with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
            self.assertEqual(draft.Settings.from_environment("demo").api_key, "")
            self.assertEqual(draft.Settings.from_environment("off").api_key, "")
        with patch.object(draft.http.client, "HTTPSConnection") as connection:
            with self.assertRaises(draft.GenerationError) as error:
                draft.generate(draft.Settings("anthropic", "test-model"), self.package, set())
            self.assertEqual(error.exception.outcome, "provider_not_configured")
            connection.assert_not_called()
