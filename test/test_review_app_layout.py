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
const idleHidden=$("loading").hidden;
$("raw-toggle").click();
const rawGeometry=measure();
// Only this standalone browser fixture simulates a decision; no live
// server is connected. Inspect immediately while the request is pending.
decide({decision:"approve"});
const loadingVisible=!$("loading").hidden && $("loading").getBoundingClientRect().height>0;
const reviewBusy=$("layout").getAttribute("aria-busy")==="true";
const controlsDisabled=["approve","cancel","revise"].every(id=>$(id).disabled);
const busyGeometry=measure();
show({status:"complete",work_items:[],plans:[]});
const doneHidden=$("loading").hidden && $("layout").getAttribute("aria-busy")==="false";
document.body.setAttribute("data-layout-check",JSON.stringify({rendered,raw:rawGeometry,busy:busyGeometry}));
document.body.setAttribute("data-loading-check",JSON.stringify({idleHidden,loadingVisible,reviewBusy,controlsDisabled,doneHidden}));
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
                    loading = re.search(r'data-loading-check="([^"]+)"', completed.stdout)
                    self.assertIsNotNone(loading)
                    self.assertEqual(json.loads(html.unescape(loading.group(1))), {
                        "idleHidden": True, "loadingVisible": True, "reviewBusy": True,
                        "controlsDisabled": True, "doneHidden": True})
                    for mode, geometry in measures.items():
                        with self.subTest(mode=mode):
                            self.assertLessEqual(geometry["panelBottom"], geometry["footerTop"] + .5)
                            self.assertLessEqual(geometry["treeBottom"], geometry["footerTop"] + .5)
                            self.assertLessEqual(geometry["footerBottom"], geometry["statusTop"] + .5)
                            self.assertTrue(geometry["overflow"], geometry)
                            self.assertFalse(geometry["pageOverflow"], geometry)
