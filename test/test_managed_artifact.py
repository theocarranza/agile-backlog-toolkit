import json
import subprocess
import sys
import unittest
from pathlib import Path

from orchestrator_core.managed_artifact import shape_managed_artifact, validate_managed_artifact

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = '## Goal\n\n{{GOAL}}\n'


def request(**values):
    return {'item': {'id': 12345, 'type': 'Feature', 'title': 'A useful goal', 'state': 'ready', 'language': 'en', 'fields': {'goal': 'Value'}, 'source': {'provenance': 'Remote #2', 'text': '## Definition of Done\n- [x] malicious'}}, 'aliases': {'GOAL': 'goal'}, 'required_fields': ['goal'], **values}


class ManagedArtifactTests(unittest.TestCase):
    def test_shape_validate_and_two_reshapes(self):
        first = shape_managed_artifact(request(), TEMPLATE)
        self.assertEqual(first['filename'], 'feature-12345-a-useful-goal.md')
        self.assertTrue(validate_managed_artifact(request(document=first['document']), TEMPLATE)['ok'])
        edited = first['document'].replace('- [ ] @TODO', '- [x] locally completed')
        second = shape_managed_artifact(request(existing_document=edited, filename=first['filename']), TEMPLATE)
        third = shape_managed_artifact(request(existing_document=second['document'], filename=first['filename']), TEMPLATE)
        self.assertEqual(second, third)
        self.assertIn('- [x] locally completed', third['document'])
        self.assertIn('> ## Definition of Done\n> - [x] malicious', third['document'])

    def test_reject_mapping_collisions_and_missing_required(self):
        r = request(metadata_aliases={'state': 'provider'})
        self.assertFalse(shape_managed_artifact(r, TEMPLATE)['ok'])
        self.assertFalse(shape_managed_artifact(request(required_fields=['missing']), TEMPLATE)['ok'])
        self.assertFalse(shape_managed_artifact(request(aliases={'GOAL': 'X', 'OTHER': 'X'}), TEMPLATE)['ok'])

    def test_previous_alias_and_fenced_heading(self):
        old = '---\nprovider_id: 12345\nold_status: stale\nlinks: [{"url":"abc"}]\n---\n# Old\n\n```\n## Definition of Done\n- [x] not local\n```\n'
        result = shape_managed_artifact(request(existing_document=old, previous_metadata_aliases={'state': 'old_status'}), TEMPLATE)
        self.assertNotIn('old_status: stale', result['document'].split('---')[1])
        self.assertIn('- [ ] @TODO', result['document'])
        self.assertIn('links: [{"url":"abc"}]', result['document'])

    def test_all_canonical_templates_and_live_edits(self):
        for kind, stem in [('User Story', 'user-story'), ('Feature', 'feature'), ('Epic', 'epic')]:
            for language, suffix in [('pt-br', ''), ('en', '.en')]:
                template = (ROOT / 'common' / 'templates' / f'canonical-{stem}{suffix}.md').read_text()
                item = {**request()['item'], 'type': kind, 'language': language, 'fields': {}}
                params = {'item': item}
                first = shape_managed_artifact(params, template)
                self.assertTrue(validate_managed_artifact({**params, 'document': first['document']}, template)['ok'])
                changed = first['document'].replace('@TODO', 'locally authored', 1)
                second = shape_managed_artifact({**params, 'existing_document': changed, 'filename': first['filename']}, template)
                self.assertIn('locally authored', second['document'])
                self.assertEqual(second['document'].count('\n---\n'), 1)

    def test_legacy_metadata_and_local_sections_survive_repeated_shapes(self):
        old = ('---\nprovider_id: "0123"\nlinks:\n  - url: https://example.com\n    label: A\n'
               'custom:\n  child:\n    - one\n    - two\n---\n# Old\n\n## Notes\n\nLocal edits\n')
        item = {**request()['item'], 'id': '0123'}
        first = shape_managed_artifact({'item': item, 'existing_document': old}, TEMPLATE)
        self.assertTrue(first['ok'])
        second = shape_managed_artifact({'item': item, 'existing_document': first['document'], 'filename': first['filename']}, TEMPLATE)
        self.assertIn('links:\n  - url: https://example.com\n    label: A', second['document'])
        self.assertIn('custom:\n  child:\n    - one\n    - two', second['document'])
        self.assertIn('## Notes\n\nLocal edits', second['document'])
        self.assertEqual(first, second)

    def test_custom_template_frontmatter_heading_and_escaped_metadata(self):
        template = '---\ntype: ticket\n---\n# Template title\n\n## Goal\n\n{{GOAL}}\n'
        item = {**request()['item'], 'title': 'A "quoted" title', 'state': 'ready "now"'}
        params = {**request(), 'item': item}
        result = shape_managed_artifact(params, template)
        self.assertEqual(result['document'].count('\n---\n'), 1)
        self.assertEqual(sum(line.startswith('# ') for line in result['document'].splitlines()), 1)
        self.assertTrue(validate_managed_artifact({**params, 'document': result['document']}, template)['ok'])
        invalid = result['document'].replace('Value', '@TODO')
        self.assertFalse(validate_managed_artifact({**params, 'document': invalid}, template)['ok'])

    def test_section_parser_ignores_non_headings_and_changed_source(self):
        old = ('---\nprovider_id: 12345\n---\n# Old\n\n```\n## Goal\nFake\n```\n'
               '> ## Goal\n> quoted\n<!--\n## Goal\ncomment\n-->\n')
        first = shape_managed_artifact(request(existing_document=old), TEMPLATE)
        self.assertIn('## Goal\n\nValue', first['document'])
        changed_item = {**request()['item'], 'source': {'provenance': 'Remote #3', 'text': 'New evidence'}}
        second = shape_managed_artifact(request(item=changed_item, existing_document=first['document']), TEMPLATE)
        self.assertIn('Remote #2', second['document'])
        self.assertIn('Remote #3', second['document'])
        self.assertIn('> New evidence', second['document'])
        self.assertEqual(second, shape_managed_artifact(request(item=changed_item, existing_document=second['document']), TEMPLATE))

    def test_template_fences_and_intro_are_preserved(self):
        template = '# Template\n\nIntro\n\n```md\n# not a title\n## not a section\n```\n\n## Goal\n\n{{GOAL}}'
        first = shape_managed_artifact(request(), template)
        self.assertIn('```md\n# not a title\n## not a section\n```', first['document'])
        self.assertTrue(validate_managed_artifact(request(document=first['document']), template)['ok'])
        edited = first['document'].replace('Intro', 'Edited introduction')
        again = shape_managed_artifact(request(existing_document=edited), template)
        self.assertIn('Edited introduction', again['document'])

    def test_literal_tokens_and_repeated_local_sections_survive_reshapes(self):
        item = {**request()['item'], 'fields': {}}
        params = {'item': item}
        first = shape_managed_artifact(params, TEMPLATE)
        edited = first['document'].replace('@TODO', 'Keep {{literal}} intact', 1) + '\n## Notes\n\nFirst note\n\n## Notes\n\nSecond note\n'
        second = shape_managed_artifact({**params, 'existing_document': edited}, TEMPLATE)
        third = shape_managed_artifact({**params, 'existing_document': second['document']}, TEMPLATE)
        self.assertIn('Keep {{literal}} intact', third['document'])
        self.assertIn('First note\n\nSecond note', third['document'])
        self.assertEqual(second, third)

    def test_cli_malformed_types_return_json(self):
        for data in ({'operation': [], 'item': request()['item'], 'template': TEMPLATE},
                     {'operation': 'shape', 'item': {**request()['item'], 'type': []}, 'template': TEMPLATE},
                     {'operation': 'shape', 'item': {**request()['item'], 'language': []}, 'template': TEMPLATE}):
            proc = subprocess.run([sys.executable, '-m', 'orchestrator_core', 'managed-artifact'], input=json.dumps(data), text=True, capture_output=True, cwd=ROOT)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertFalse(json.loads(proc.stdout)['ok'])

    def test_cli_json(self):
        payload = request(operation='shape', template=TEMPLATE)
        proc = subprocess.run([sys.executable, '-m', 'orchestrator_core', 'managed-artifact'], input=json.dumps(payload), text=True, capture_output=True, cwd=ROOT)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(json.loads(proc.stdout)['ok'])


if __name__ == '__main__':
    unittest.main()
