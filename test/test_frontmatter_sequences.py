"""Regression: the native worker returned valid block YAML, not a missing relation."""
from pathlib import Path
import tempfile
import unittest

from orchestrator_core.ingest import parse_frontmatter, replace_frontmatter_fields
from orchestrator_core.native_refinement import NativeRefinement
from test_native_refinement import result
from test_refinement_driver import Fixture, FEATURE, STORY


class FrontmatterSequences(unittest.TestCase):
    def test_block_and_flow_relationships_are_equivalent(self):
        flow = '---\nchild_refs: ["story-a.md", "story-b.md", "story-c.md"]\nprovider: local\n---\n\n# Parent\n'
        block = '---\nchild_refs:\n  - story-a.md\n  # preserved comment\n\n  - "story-b.md"\n  - \'story-c.md\'\nprovider: local\n---\n\n# Parent\n'
        self.assertEqual(parse_frontmatter(flow), parse_frontmatter(block))
        self.assertEqual(parse_frontmatter(block)[0]["child_refs"],
                         ["story-a.md", "story-b.md", "story-c.md"])

    def test_indentless_lists_and_colon_paths(self):
        text = '---\ntask_refs:\n- "task:a.md"\n- task-b.md\ntask_roles:\n  - delivery\n  - review\n---\n\n# Plan'
        metadata, body = parse_frontmatter(text)
        self.assertEqual(metadata["task_refs"], ["task:a.md", "task-b.md"])
        self.assertEqual(metadata["task_roles"], ["delivery", "review"])
        self.assertEqual(body, "# Plan")

    def test_replacing_one_block_list_does_not_leave_orphan_items(self):
        old = '---\ntask_refs:\n  - task-a.md\n  - task-b.md\ntask_roles:\n  - delivery\n  - review\n# Keep the comment\nstatus: draft\n---\n\n# Plan\n'
        new = replace_frontmatter_fields(old, {"task_refs": ["task-new.md"]})
        metadata, body = parse_frontmatter(new)
        self.assertEqual(metadata["task_refs"], ["task-new.md"])
        self.assertEqual(metadata["task_roles"], ["delivery", "review"])
        self.assertEqual(metadata["status"], "draft")
        self.assertNotIn("task-a.md", new)
        self.assertNotIn("task-b.md", new)
        self.assertIn("task_roles:\n  - delivery\n  - review", new)
        self.assertIn("# Keep the comment", new)
        self.assertEqual(body, "# Plan\n")

    def test_actual_multi_child_decomposition_shape(self):
        with tempfile.TemporaryDirectory() as temp:
            fixture = Fixture(Path(temp))
            fixture.feature()
            parent = fixture.root / FEATURE
            child_paths = [STORY, STORY.replace("task-counts", "second"), STORY.replace("task-counts", "third")]
            with tempfile.TemporaryDirectory() as draftdir:
                draft = Fixture(Path(draftdir))
                draft.story(raw=True, parent=FEATURE)
                child_text = (draft.root / STORY).read_text() + "\n- [ ] Both totals stay accurate.\n"
            parent_text = parent.read_text().replace("\n---\n", "\nchild_refs:\n" +
                         "".join("  - " + path + "\n" for path in child_paths) + "---\n", 1)
            # No existing children, just like a newly approved Feature with three proposed Stories.
            class Worker:
                def propose(self, skill, inputs, phase, feedback=None):
                    assert skill == "decompose-backlog"
                    if feedback:
                        for path in child_paths:
                            assert Path(path).name in feedback["repair"]
                    invalid = child_text.replace("[[Specs/task-counts-spec]]", "")
                    return result([{"path": FEATURE, "content": parent_text},
                                   *({"path": path, "content": child_text if feedback else invalid}
                                     for path in child_paths)])
            decisions = []
            def ask(message, schema):
                self.assertFalse(any((fixture.root/path).exists() for path in child_paths))
                decisions.append(message)
                return {"decision": "approve"}
            controller = NativeRefinement(fixture.root, Worker(), ask)
            controller.artifacts = fixture.root / "AI_Codex"
            controller._ordinary("decompose-backlog", {"parent": FEATURE, "expected_child_type": "User Story", "existing_children": []})
            self.assertEqual(len(decisions), 2)
            self.assertEqual(parse_frontmatter(parent.read_text())[0]["child_refs"], child_paths)
            self.assertTrue(all((fixture.root/path).is_file() for path in child_paths))
