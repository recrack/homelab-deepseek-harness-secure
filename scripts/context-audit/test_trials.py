"""Exercise the integrity failures seen when preparing real ablation runs."""

import unittest

from trials import parse_actions, response_format
from verify_trials import verify_tree_delta


class ControlsTest(unittest.TestCase):
    def test_auxiliary_programs_aliases_and_fixtures_must_match(self):
        for path, mode in [
            (".agents/skills/example/scripts/example.py", "100644"),
            (".agents/skills/.gitignore", "100644"),
            ("CLAUDE.md", "120000"),
            ("packages/foo/tests/case/AGENTS.md", "100644"),
        ]:
            with self.subTest(path=path), self.assertRaises(AssertionError):
                verify_tree_delta({path: (mode, "a")}, {})

    def test_changed_root_and_dropped_skill_are_allowed(self):
        verify_tree_delta(
            {
                "AGENTS.md": ("100644", "a"),
                ".agents/skills/x/SKILL.md": ("100644", "c"),
            },
            {"AGENTS.md": ("100644", "b")},
        )

    def test_strict_provider_receives_all_arguments_as_required(self):
        variants = response_format()["json_schema"]["schema"]["properties"]["actions"][
            "items"
        ]["anyOf"]
        by_op = {v["properties"]["op"]["enum"][0]: v for v in variants}
        self.assertEqual(
            set(by_op["replace"]["required"]), {"op", "path", "old", "new"}
        )
        self.assertEqual(set(by_op["append"]["required"]), {"op", "path", "text"})
        self.assertIn("path", by_op["read"]["required"])
        for variant in variants:
            self.assertEqual(set(variant["required"]), set(variant["properties"]))

    def test_native_calls_are_usable_only_in_sensitivity(self):
        message = {"content": '<tool_call>\n{"op":"read","path":"a"}'}
        self.assertEqual(parse_actions(message, True), [{"op": "read", "path": "a"}])
        with self.assertRaises(ValueError):
            parse_actions(message, False)

    def test_native_function_and_json_action_agree(self):
        expected = [{"op": "read", "path": "a"}]
        for message in [
            {
                "content": "<tool_call><function=read><parameter=path>a</parameter></function>"
            },
            {"content": '{"actions":[{"op":"read","path":"a"}]}'},
            {
                "tool_calls": [
                    {"function": {"name": "read", "arguments": '{"path":"a"}'}}
                ]
            },
        ]:
            self.assertEqual(parse_actions(message, True), expected)


if __name__ == "__main__":
    unittest.main()
