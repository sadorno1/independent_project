"""
lexicon.py

Spanish -> Guaraní lexicon hint for the translation prompt (the --use-lexicon
option). Lemmatizes the Spanish source with spaCy, looks up content-word
lemmas in data/lexicon_flat.json and function words in
data/function_words.json, and formats the results as a reference-words
block (HINT_HEADER, then one line per word). All glosses for a word are listed; the model picks.

Purely prompt-side context: nothing here feeds the analyzer or verifier, and
no lexical items go anywhere near the Coq files.
"""

from __future__ import annotations

import json
import logging
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

_DATA_DIR = Path(__file__).parent.parent / "data"
_DEFAULT_LEXICON_JSON = _DATA_DIR / "lexicon_flat.json"
_DEFAULT_FUNCTION_WORDS_JSON = _DATA_DIR / "function_words.json"
_SPACY_MODEL = "es_core_news_lg"

CONTENT_POS = {"NOUN", "VERB", "ADJ", "ADV"}

HINT_HEADER = (
    "Reference words (not required). A word may have several senses, so use one "
    "only if it fits this sentence, and ignore any that don't fit or choose a "
    "different word if it is more natural:"
)


@dataclass
class LexiconLookup:
    """Lookup results for one Spanish sentence."""
    entries: list[tuple[str, list[str]]] = field(default_factory=list)  # (spanish, glosses), sentence order
    found: list[str] = field(default_factory=list)    # content lemmas found in the lexicon
    missing: list[str] = field(default_factory=list)  # content lemmas not in the lexicon


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def _load_json_dict(path: str | Path) -> dict[str, list[str]]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return {_nfc(k).lower(): list(v) for k, v in raw.items() if not k.startswith("_")}


# ---------------------------------------------------------------------------
# One-time loading (mirrors load_all_lexicons / load_coq_context_once in loop.py)
# ---------------------------------------------------------------------------

_JSON_CACHE: dict[str, dict[str, list[str]]] = {}
_NLP = None


def load_lexicon_json_once(path: str | Path = _DEFAULT_LEXICON_JSON) -> dict[str, list[str]]:
    key = str(path)
    if key not in _JSON_CACHE:
        _JSON_CACHE[key] = _load_json_dict(path)
        logger.info("Lexicon hint loaded from %s (%d entries)", path, len(_JSON_CACHE[key]))
    return _JSON_CACHE[key]


def load_function_words_once(path: str | Path = _DEFAULT_FUNCTION_WORDS_JSON) -> dict[str, list[str]]:
    return load_lexicon_json_once(path)


def _get_nlp():
    global _NLP
    if _NLP is None:
        import spacy
        _NLP = spacy.load(_SPACY_MODEL)
    return _NLP


# ---------------------------------------------------------------------------
# Lookup and formatting
# ---------------------------------------------------------------------------

def lookup_sentence(
    spanish: str,
    lexicon: Optional[dict[str, list[str]]] = None,
    function_words: Optional[dict[str, list[str]]] = None,
) -> LexiconLookup:
    """Lemmatizes spanish and looks up its words. Content words (NOUN, VERB,
    ADJ, ADV) are looked up by lowercased lemma and counted in found/missing;
    function words are looked up by lowercased surface form in the
    hand-written table and only contribute prompt entries."""
    if lexicon is None:
        lexicon = load_lexicon_json_once()
    if function_words is None:
        function_words = load_function_words_once()

    result = LexiconLookup()
    seen: set[str] = set()
    for tok in _get_nlp()(spanish):
        # es_core_news_{sm,lg} tag common nouns as PROPN in short sentences
        # ("el perro canta"); a lowercase PROPN is treated as a NOUN.
        pos = "NOUN" if tok.pos_ == "PROPN" and tok.text[:1].islower() else tok.pos_
        if pos in CONTENT_POS:
            lemma = _nfc(tok.lemma_).lower()
            if lemma in seen:
                continue
            seen.add(lemma)
            if lemma in lexicon:
                result.found.append(lemma)
                result.entries.append((lemma, lexicon[lemma]))
            else:
                result.missing.append(lemma)
        else:
            word = _nfc(tok.text).lower()
            if word in function_words and word not in seen:
                seen.add(word)
                result.entries.append((word, function_words[word]))
    return result


def format_hint_block(lookup: LexiconLookup) -> str:
    """Formats the lexicon hint block (HINT_HEADER), one line per word with all
    glosses comma-separated. Returns "" when nothing was found, so the prompt
    is built exactly as without the lexicon."""
    if not lookup.entries:
        return ""
    lines = [f"{es} = {', '.join(glosses)}" for es, glosses in lookup.entries]
    return HINT_HEADER + "\n" + "\n".join(lines) + "\n"
