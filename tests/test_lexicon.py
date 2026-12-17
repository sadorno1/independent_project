"""
Checks the --use-lexicon prompt block.

Run from the project root:
    python -m unittest tests.test_lexicon
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from guarani.lexicon import lookup_sentence, format_hint_block, HINT_HEADER, _SPACY_MODEL
from guarani.loop import build_translation_prompt

try:
    import spacy
    spacy.load(_SPACY_MODEL)
    _HAVE_SPACY = True
except (ImportError, OSError):
    _HAVE_SPACY = False

# Small in-memory lexicon so the test doesn't depend on data/lexicon_flat.json.
LEXICON = {
    "mamá": ["sy"],
    "trabajar": ["mba'apo"],
    "perro": ["jagua"],
    "cantar": ["purahéi", "ñe'ẽ"],
}
FUNCTION_WORDS = {"mi": ["che"]}


@unittest.skipUnless(_HAVE_SPACY, f"spacy / {_SPACY_MODEL} not installed")
class TestLexiconHint(unittest.TestCase):

    def test_mi_mama_trabaja(self):
        lk = lookup_sentence("mi mamá trabaja", LEXICON, FUNCTION_WORDS)
        self.assertEqual(lk.found, ["mamá", "trabajar"])
        self.assertEqual(lk.missing, [])
        self.assertEqual(
            format_hint_block(lk),
            HINT_HEADER + "\n"
            "mi = che\n"
            "mamá = sy\n"
            "trabajar = mba'apo\n",
        )

    def test_el_perro_canta_lists_all_glosses(self):
        lk = lookup_sentence("el perro canta", LEXICON, FUNCTION_WORDS)
        self.assertEqual(
            format_hint_block(lk),
            HINT_HEADER + "\n"
            "perro = jagua\n"
            "cantar = purahéi, ñe'ẽ\n",
        )

    def test_missing_lemmas_are_logged_and_skipped(self):
        lk = lookup_sentence("el gato canta", LEXICON, FUNCTION_WORDS)
        self.assertEqual(lk.found, ["cantar"])
        self.assertEqual(lk.missing, ["gato"])
        self.assertNotIn("gato", format_hint_block(lk))

    def test_no_hits_leaves_prompt_unchanged(self):
        lk = lookup_sentence("el gato duerme", LEXICON, FUNCTION_WORDS)
        self.assertEqual(format_hint_block(lk), "")
        self.assertEqual(
            build_translation_prompt("el gato duerme", lexicon_lookup=lk),
            build_translation_prompt("el gato duerme"),
        )

    def test_block_goes_into_prompt(self):
        lk = lookup_sentence("el perro canta", LEXICON, FUNCTION_WORDS)
        prompt = build_translation_prompt("el perro canta", lexicon_lookup=lk)
        self.assertTrue(prompt.endswith("\n" + HINT_HEADER + "\nperro = jagua\ncantar = purahéi, ñe'ẽ\n"))
        self.assertNotIn(HINT_HEADER, build_translation_prompt("el perro canta"))


if __name__ == "__main__":
    unittest.main()
