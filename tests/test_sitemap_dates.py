from datetime import date
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import generate_pages as pages
from catalog_snapshot import _sitemap_fingerprint


class SitemapDates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.site = Path(tmp.name) / 'site'
        self.page = self.site / 'resource/a/index.html'
        self.page.parent.mkdir(parents=True)
        self.today = date(2026, 12, 30)
        self.html = ('<script src="theme.js?v=1"></script><title>A</title>'
                     '<script type="application/ld+json">{"name":"A"}</script>'
                     '<main><a href="/abc">Uses ABC</a></main>')
        self.page.write_text(self.html)
        self.xml = self.site / 'sitemap.xml'
        self.keys = [('resource', 'a'), ('software', 'b')]
        self.xml.write_text(pages.generate_sitemap(self.keys, {self.keys[0]: '2026-12-28'}))

    def stamp(self, body, previous=None):
        return pages.detail_lastmod(self.site, pages.sitemap_dates(self.site, self.today),
                                    'resource', 'a', body, self.today, previous)

    def test_stable_dates_and_significant_edits(self):
        for body in (self.html, self.html.replace('v=1', 'v=2'),
                     self.html.replace('<a ', '<a class="new" ')):
            self.assertEqual(self.stamp(body), '2026-12-28')
        for field in ('Uses ABC', '/abc', '"A"', 'title>A'):
            self.assertEqual(self.stamp(self.html.replace(field, field.replace('A','B').replace('abc','def'))),
                             '2026-12-30')
        self.assertEqual(pages.detail_lastmod(self.site, {}, 'software', 'b', self.html, self.today),
                         '2026-12-30')

    def test_first_publication_with_history(self):
        self.xml.write_text(pages.generate_sitemap(self.keys))
        self.assertIsNone(self.stamp(self.html))
        older = self.site.parent / 'older'
        path = older / 'site/resource/a/index.html'
        path.parent.mkdir(parents=True)
        path.write_text(self.html)
        self.assertIsNone(self.stamp(self.html, older))
        path.write_text(self.html.replace('Uses ABC', 'Uses XYZ'))
        data = self.site.parent / 'data'
        data.mkdir()
        (data / 'manifest.json').write_text('{"completedAt":"2026-12-29T03:00:00Z"}')
        self.assertEqual(self.stamp(self.html, older), '2026-12-29')

    def test_dates_affect_publication_and_ignore_invalid_history(self):
        before = _sitemap_fingerprint(self.xml)
        self.xml.write_text(pages.generate_sitemap(self.keys, {
            self.keys[0]: '2027-01-01', self.keys[1]: 'invalid'}))
        self.assertNotEqual(before, _sitemap_fingerprint(self.xml))
        self.assertEqual(pages.sitemap_dates(self.site, self.today), {})
