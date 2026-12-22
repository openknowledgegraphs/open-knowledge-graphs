import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import generate_pages as pages

class ResourceColorsTest(unittest.TestCase):
    def test_first_category_overrides_legacy_scalar(self):
        item = {'categories': ['Library & Cultural Heritage', 'Life sciences'], 'category': 'Life sciences'}
        self.assertEqual(pages.resource_color_family(item, 'resource'), 'blue')
        self.assertEqual(pages.first_display_category(item), 'Library & Cultural Heritage')

    def test_software_overrides_subject(self):
        self.assertEqual(pages.resource_color_family({'categories': ['Environment & Agriculture']}, 'software'), 'artifact')

    def test_missing_empty_and_unknown_categories_are_neutral(self):
        for item in [{}, {'categories': [], 'category': 'Healthcare'}, {'categories': ['Unknown']}]:
            self.assertEqual(pages.resource_color_family(item, 'resource'), 'neutral')

    def test_generated_page_uses_family_and_theme_control(self):
        item = {'title': 'Example', 'description': 'Example resource',
                'canonicalUrl': 'https://openknowledgegraphs.com/resource/example/',
                'homepage': 'https://example.org',
                'wikidataId': 'https://www.wikidata.org/wiki/Q123',
                'categories': ['Environment & Agriculture']}
        html = pages.make_page(item, 'resource', 'example')
        self.assertIn('data-color-family="green"', html)
        self.assertIn('detail-theme.js?v=', html)
        self.assertIn('aria-label="Resource navigation"', html)
        self.assertIn('class="theme-toggle"', html)

    def test_legacy_records_remain_supported(self):
        self.assertEqual(pages.resource_color_family({'category': 'Healthcare'}, 'resource'), 'cream')

if __name__ == '__main__':
    unittest.main()
