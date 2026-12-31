"""The authenticated-host runner must use real tool events as evidence."""
import json
from pathlib import Path
import tempfile
import unittest

from qualify_refinement import CASES, driver_was_invoked, prepare


class TestHostQualification(unittest.TestCase):
    def test_every_entry_point_materializes_an_existing_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            for case in CASES:
                root = Path(tmp) / case
                source = prepare(root, case)
                self.assertTrue((root / source).is_file(), case)

    def test_only_actual_tool_items_count_as_driver_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            event_path = Path(tmp) / "events.jsonl"
            previous = {"type": "item.completed", "item": {"type": "agent_message", "text": "I used inspect-artifact."}}
            event_path.write_text(json.dumps(previous) + "\n")
            self.assertFalse(driver_was_invoked(event_path))
            for call in ({"type": "command_execution", "command": "agile-backlog-toolkit inspect-artifact --source story.md"},
                         {"type": "mcp_tool_call", "tool": "inspect-artifact"}):
                event_path.write_text("not-json\n" + json.dumps({"type": "item.completed", "item": call}) + "\n")
                self.assertFalse(driver_was_invoked(event_path))
            event_path.write_text(json.dumps({"type":"item.completed","item":{"type":"mcp_tool_call","tool":"refine-backlog"}})+"\n")
            self.assertTrue(driver_was_invoked(event_path))
