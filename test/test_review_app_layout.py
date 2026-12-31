"""Measure the bundled MCP App in a real Chromium layout engine, when installed."""
from pathlib import Path
from tempfile import TemporaryDirectory
import html
import json
import re
import shutil
import subprocess
import unittest


CHROME = shutil.which("google-chrome") or shutil.which("chromium")
RESOURCE = Path(__file__).resolve().parents[1] / "orchestrator_core" / "review_app.html"


@unittest.skipUnless(CHROME, "Chromium-family browser unavailable")
class ReviewLayoutTest(unittest.TestCase):
    def test_long_document_does_not_overlap_footer_at_wide_or_stacked_width(self):
        body = "# A long Story\n\n" + ("## Expected behavior\n\nA long paragraph describing the actual requirements.\n\n" * 32)
        root = {"path": "feature.md", "title": "Feature", "type": "Feature",
                "parent": None, "proposed": True, "body": body, "content": body}
        story = {**root, "path": "story.md", "title": "A long Story", "type": "User Story", "parent": "feature.md"}
        payload = {"status": "review_required", "stage": "hierarchy", "documents": [root, story],
                   "schema": {"properties": {"decision": {}}}}
        script = """
<script>
show(PAYLOAD);
const measure=()=>{
  const panel=$("document"),tree=$("tree"),footer=$("actions"),state=$("status");
  const rect=e=>e.getBoundingClientRect();
  return {panelBottom:rect(panel).bottom,treeBottom:rect(tree).bottom,footerTop:rect(footer).top,
          footerBottom:rect(footer).bottom,statusTop:rect(state).top,
          overflow:panel.scrollHeight>panel.clientHeight,
          pageOverflow:document.documentElement.scrollWidth>innerWidth};
};
const rendered=measure();
$("raw-toggle").click();
const rawGeometry=measure();
document.body.setAttribute("data-layout-check",JSON.stringify({rendered,raw:rawGeometry}));
</script>
""".replace("PAYLOAD", json.dumps(payload))
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            fixture = base / "layout.html"
            fixture.write_text(RESOURCE.read_text().replace("</body>", script + "</body>"))
            for width in (810, 530):
                with self.subTest(width=width):
                    completed = subprocess.run(
                        [CHROME, "--headless", "--disable-gpu", "--no-sandbox", "--disable-dev-shm-usage",
                         "--no-first-run", f"--user-data-dir={base / str(width)}",
                         f"--window-size={width},900", "--virtual-time-budget=700", "--dump-dom", fixture.as_uri()],
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30, check=True)
                    match = re.search(r'data-layout-check="([^"]+)"', completed.stdout)
                    self.assertIsNotNone(match, completed.stderr[-2000:])
                    measures = json.loads(html.unescape(match.group(1)))
                    for mode, geometry in measures.items():
                        with self.subTest(mode=mode):
                            self.assertLessEqual(geometry["panelBottom"], geometry["footerTop"] + .5)
                            self.assertLessEqual(geometry["treeBottom"], geometry["footerTop"] + .5)
                            self.assertLessEqual(geometry["footerBottom"], geometry["statusTop"] + .5)
                            self.assertTrue(geometry["overflow"], geometry)
                            self.assertFalse(geometry["pageOverflow"], geometry)
