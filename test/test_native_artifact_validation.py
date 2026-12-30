"""Regression tests for native validation of real local artifact shapes."""
from pathlib import Path
import tempfile
import unittest

from orchestrator_core.artifact_validator import detect_body_format, outcome_from_results, validate_artifact, resolve_local_parent
from orchestrator_core.ingest import ingest_file, ingest_from_text
from orchestrator_core.output_formats import EPIC_SECTIONS_BY_LANGUAGE, FEATURE_SECTIONS_BY_LANGUAGE, TASK_SECTIONS_BY_LANGUAGE
from orchestrator_core.project_config import ProjectConfig, save_project_config


RAW = "# Show both task counts\n\n[[Specs/counts]]\n\n## Requirements\n\n- Show both counts.\n\n## Acceptance Criteria\n\n- [ ] Counts update.\n"
ORIGINAL = "Original context.\n\n" + RAW


def artifact(kind, body, *, parent=None, language="en"):
    fields = ["---", "type: ticket", f"work_item_type: {kind}", "provider: local",
              f"language: {language}", "title: Show task counts"]
    if kind == "User Story":
        fields.append("story_points: 2")
    if parent:
        fields.append(f'parent_id: "{parent}"')
    return "\n".join([*fields, "---", "", body])


def structured(sections):
    return "\n\n".join(
        f"## {heading}\n\n" + (
            ORIGINAL if heading == sections[-1]
            else "- [ ] Counts update." if "✅" in heading
            else "The behavior is documented here."
        )
        for heading in sections
    )


class NativeArtifactValidationTest(unittest.TestCase):
    def test_english_raw_generated_types_pass_but_remain_raw(self):
        for kind in ("Epic", "Feature", "User Story"):
            with self.subTest(kind=kind):
                record = ingest_from_text(artifact(kind, RAW))
                self.assertEqual(detect_body_format(record), "raw_generate")
                self.assertEqual(outcome_from_results(validate_artifact(record)), "PASS")

    def test_text_under_original_never_becomes_new_format_or_required_content(self):
        for kind, sections, expected in (
            ("Epic", EPIC_SECTIONS_BY_LANGUAGE["en"], "enriched_epic"),
            ("Feature", FEATURE_SECTIONS_BY_LANGUAGE["en"], "enriched_feature"),
        ):
            with self.subTest(kind=kind):
                record = ingest_from_text(artifact(kind, structured(sections)))
                self.assertEqual(detect_body_format(record), expected)
                self.assertEqual(outcome_from_results(validate_artifact(record)), "PASS")
                # A required section placed only in the preserved original is insufficient.
                missing = structured(sections[1:]) + f"\n\n## {sections[0]}\n\nOriginal section."
                invalid = ingest_from_text(artifact(kind, missing))
                self.assertEqual(detect_body_format(invalid), expected)
                self.assertEqual(outcome_from_results(validate_artifact(invalid)), "FAIL")

    def test_local_parent_and_raw_enriched_task_are_distinct(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = root / "work"
            paths.mkdir()
            feature = paths / "feature-counts.md"
            feature.write_text(artifact("Feature", structured(FEATURE_SECTIONS_BY_LANGUAGE["en"])), encoding="utf-8")
            story = paths / "story-counts.md"
            story.write_text(artifact("User Story", RAW, parent="work/feature-counts.md"), encoding="utf-8")
            task = paths / "task-counts.md"
            task.write_text(artifact("Task", "# Staging\n\nPrepare the test environment.", parent="work/story-counts.md"), encoding="utf-8")
            record = ingest_file(task)
            self.assertEqual(detect_body_format(record), "raw_task")
            self.assertEqual(outcome_from_results(validate_artifact(record, project_root=root)), "PASS")
            self.assertEqual(resolve_local_parent(record, root).source_path, story)
            task.write_text(artifact("Task", structured(TASK_SECTIONS_BY_LANGUAGE["en"]), parent="work/story-counts.md"), encoding="utf-8")
            record = ingest_file(task)
            self.assertEqual(detect_body_format(record), "enriched_task")
            self.assertEqual(outcome_from_results(validate_artifact(record, project_root=root)), "PASS")
            task.write_text(artifact("Task", structured(TASK_SECTIONS_BY_LANGUAGE["en"][1:]), parent="work/story-counts.md"), encoding="utf-8")
            record = ingest_file(task)
            self.assertEqual(detect_body_format(record), "enriched_task")
            self.assertEqual(outcome_from_results(validate_artifact(record, project_root=root)), "FAIL")
            # Existing Feature is not a valid Task parent.
            task.write_text(artifact("Task", "# Staging\n\nPrepare environment.", parent="work/feature-counts.md"), encoding="utf-8")
            self.assertEqual(outcome_from_results(validate_artifact(ingest_file(task), project_root=root)), "FAIL")
            self.assertEqual(outcome_from_results(validate_artifact(ingest_file(story), project_root=root)), "PASS")
            story.write_text(artifact("User Story", RAW, parent="work/task-counts.md"), encoding="utf-8")
            self.assertEqual(outcome_from_results(validate_artifact(ingest_file(story), project_root=root)), "FAIL")
            story.write_text(artifact("User Story", RAW), encoding="utf-8")
            self.assertEqual(outcome_from_results(validate_artifact(ingest_file(story), project_root=root)), "PASS")

    def test_configured_external_root_and_exact_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / "project"
            root.mkdir()
            outside = base / "artifacts"
            outside.mkdir()
            save_project_config(root, ProjectConfig(artifacts_path=str(outside)))
            parent = outside / "story-counts.md"
            parent.write_text(artifact("User Story", RAW), encoding="utf-8")
            task = outside / "task-counts.md"
            task.write_text(artifact("Task", "# Review\n\nReview result.", parent=str(parent)), encoding="utf-8")
            self.assertEqual(resolve_local_parent(ingest_file(task), root).source_path, parent)
            unapproved = base / "story-other.md"
            unapproved.write_text(artifact("User Story", RAW), encoding="utf-8")
            task.write_text(artifact("Task", "# Review\n\nReview result.", parent=str(unapproved)), encoding="utf-8")
            self.assertIsNone(resolve_local_parent(ingest_file(task), root))

    def test_portuguese_task_and_quoted_inline_refs(self):
        record = ingest_from_text(
            artifact("Task", structured(TASK_SECTIONS_BY_LANGUAGE["pt-br"]), language="pt-BR")
            .replace("title: Show task counts", 'title: Revisão\nchild_refs: ["work/task-a.md", \'work/task-b.md\']')
        )
        self.assertEqual(record.frontmatter["child_refs"], ["work/task-a.md", "work/task-b.md"])
        self.assertEqual(detect_body_format(record), "enriched_task")
        failures = [check for check in validate_artifact(record) if check.result == "FAIL"]
        self.assertFalse(any(check.name.startswith("body-") for check in failures))

    def test_enriched_task_placeholder_and_empty_acceptance_do_not_pass(self):
        body = structured(TASK_SECTIONS_BY_LANGUAGE["en"])
        for invalid in (body.replace("- [ ] Counts update.", "- [ ]"),
                        body.replace("The behavior is documented here.", "{{TASK_NOTES}}")):
            record = ingest_from_text(artifact("Task", invalid, parent="work/story-counts.md"))
            check_names = [check.name for check in validate_artifact(record) if check.result == "FAIL"]
            self.assertTrue(any(check.startswith("body-") for check in check_names))


if __name__ == "__main__":
    unittest.main()
