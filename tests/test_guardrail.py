import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from guardrails import review_guardrail as g
from models.finding import Finding
from models.review_result import ReviewResult
from models.final_pr_review import FinalPRReview

def finding(evidence, line=2, file="src/products.ts"):
    return Finding(file=file,line_number=line,severity="high",category="security",
        title="Unsafe rendering",description="Example",evidence=evidence,
        impact="Example",confidence="confirmed",suggested_fix="Use text rendering")

class TestGuardrail(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        root=Path(self.tmp.name)
        (root/"src").mkdir()
        (root/"src/products.ts").write_text('const x = 1;\nconst response = await fetch(\n    "/api/products"\n);\nconst products = await response.json();\n',encoding="utf-8")
        self.p=patch.object(g,"REPOSITORY_ROOT",root)
        self.p.start()
    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()
    def test_formatting(self):
        self.assertEqual(g.canonical_evidence(finding('const response = await fetch("/api/products");'))[0],2)
    def test_numbered(self):
        self.assertEqual(g.canonical_evidence(finding('5: const products = await response.json();'))[0],5)
    def test_fabricated(self):
        self.assertTrue(g.validate_finding(finding('const x = 999;')))
    def test_traversal(self):
        self.assertTrue(g.validate_finding(finding('const x = 1;',file="../secret.ts")))
    def test_literal(self):
        self.assertTrue(g.validate_finding(finding('const response = await fetch("/api/ products");')))
    def test_filter(self):
        r=ReviewResult(reviewer="security",summary="Example",findings=[finding('const x = 999;'),finding('const products = await response.json();')],files_reviewed=["src/products.ts"],limitations=[])
        clean=g.sanitize_review(r)
        self.assertEqual(len(clean.findings),1)
        self.assertTrue(clean.limitations)
    def test_final(self):
        r=FinalPRReview(executive_summary="Example",review_status="no_blocking_findings",justification="Example",findings=[finding('const x = 999;')],action_plan=[],positive_observations=[],limitations=[])
        clean=g.sanitize_review(r)
        self.assertEqual(clean.review_status,"needs_human_review")
        self.assertTrue(clean.limitations)
if __name__ == "__main__":
    unittest.main()
