import re
from functools import cache

from sudachipy import Dictionary, SplitMode, Tokenizer
from sudachipy.errors import SudachiError

from app.models.database import RubySpan
from app.schemas.jobs import ReadingToken

KANJI = re.compile(r"[々〆\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]")
HIRAGANA = re.compile(r"[ぁ-ゖゝゞー]+")
KATAKANA_TO_HIRAGANA = {code: code - 0x60 for code in range(0x30A1, 0x30F7)}
KATAKANA_TO_HIRAGANA.update({0x30FD: 0x309D, 0x30FE: 0x309E})


@cache
def load_dictionary() -> Dictionary:
    return Dictionary(dict="core")


def reading_tokenizer() -> Tokenizer:
    # The dictionary is shared. A tokenizer belongs to a single request.
    return load_dictionary().tokenizer(SplitMode.B, fields={"reading_form"})


def read_tokens(text: str, tokenizer: Tokenizer) -> list[ReadingToken]:
    if not text:
        return []
    try:
        morphemes = tokenizer.tokenize(text)
    except SudachiError:
        # Leave unusually long or malformed text readable alongside other segments.
        return [ReadingToken(text=text)]

    tokens: list[ReadingToken] = []
    cursor = 0
    for morpheme in morphemes:
        start, end = morpheme.begin(), morpheme.end()
        if end <= cursor:
            continue
        if start > cursor:
            tokens.append(ReadingToken(text=text[cursor:start]))
        surface = text[max(start, cursor):end]
        kana = None
        if start >= cursor and KANJI.search(surface) and not morpheme.is_oov():
            reading = morpheme.reading_form().translate(KATAKANA_TO_HIRAGANA)
            if HIRAGANA.fullmatch(reading):
                kana = reading
        tokens.append(ReadingToken(text=surface, kana=kana))
        cursor = end
    if cursor < len(text):
        tokens.append(ReadingToken(text=text[cursor:]))
    return tokens


def annotated_tokens(text: str, tokenizer: Tokenizer, ruby: list[RubySpan]) -> list[ReadingToken]:
    tokens = []
    cursor = 0
    for start, end, kana in ruby:
        tokens.extend(read_tokens(text[cursor:start], tokenizer))
        tokens.append(ReadingToken(text=text[start:end], kana=kana))
        cursor = end
    tokens.extend(read_tokens(text[cursor:], tokenizer))
    return tokens
