from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from envcompass.doctor import Report
from envcompass.html_report import html_text

ROOT = Path(__file__).resolve().parents[1]


class HtmlTests(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run([sys.executable, '-B', '-m', 'envcompass', *map(str, args)],
                              cwd=ROOT, capture_output=True, text=True, check=False)

    def test_demo_html_matches_cli(self):
        result = self.cli('examples/drift', '--format', 'html')
        self.assertEqual(result.returncode, self.cli('examples/drift', '--format', 'json').returncode)
        self.assertEqual(result.returncode, 1)
        self.assertIn('Environment diagnosis', result.stdout)
        self.assertIn('MANAGER_LOCK_MISMATCH', result.stdout)
        self.assertIn('package-lock.json', result.stdout)
        self.assertIn('Metadata-only entries', result.stdout)

    def test_empty_clean_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.cli(tmp, '--format', 'html')
        self.assertEqual(result.returncode, 0)
        self.assertIn('NO_INPUTS', result.stdout)
        self.assertIn('Notes found', result.stdout)
        self.assertIn('No matching files', result.stdout)
        self.assertIn('No findings', html_text(Report(), 0))

    def test_html_escapes_findings_and_paths(self):
        r = Report()
        r.add('error', '<script>alert(1)</script>', '<img src=x onerror=alert(1)>\x05', 'é <svg>')
        r.read_files.append('"<script>')
        html = html_text(r, 1)
        self.assertNotIn('<script>', html)
        self.assertNotIn('<img src=x', html)
        self.assertNotIn('\x05', html)
        self.assertIn('&lt;script&gt;', html)
        self.assertIn('&#233;', html)
        self.assertTrue(html.isascii())
        self.assertIn('Content-Security-Policy', html)


if __name__ == '__main__':
    unittest.main()
