"""Turn recognised speech into sentences, and translated sentences into timed subtitles.

Whisper cuts its output every few seconds, often in the middle of a sentence. Translating
those pieces one by one gives broken translations, so words are first put back together
into sentences. Each translated sentence is then divided at the best possible places.
"""

import math
import re
import unicodedata

import budoux

_PHRASE_PARSERS = {
    "zh": budoux.load_default_simplified_chinese_parser(),
    "ja": budoux.load_default_japanese_parser(),
}

# Widths count a Latin letter as 1 and a Chinese, Japanese or Korean character as 2.
CUE_WIDTH = {"zh": 40, "ja": 44, "ko": 44}
DEFAULT_CUE_WIDTH = 46
MAX_SENTENCE_WIDTH = 170
MAX_SENTENCE_SECONDS = 15.0
LONG_PAUSE = 1.2
MIN_CUE_SECONDS = 1.2
FULL_LINE_SECONDS = 2.4

_CLOSING = "”’\"')）]】」』》〉"
_OPENING = "“‘(（[【「『《〈"
_CJK = r"[\u3040-\u30ff\u3400-\u9fff]"
_SENTENCE_END = "。！？!?…"
_CLAUSE_END = "，、；：,;:"
_HALF_WIDTH = {",": "，", "?": "？", "!": "！", ";": "；", ":": "：", ".": "。"}
_ABBREVIATION = re.compile(r"(?:[A-Za-z]\.)+|(?:Mr|Mrs|Ms|Dr|Prof|St|Jr|Sr|vs|No|Inc|Ltd|Co|Gen|Gov|Sen|Rep)\.")

# A line should not end with these words, as they belong to what follows.
_WEAK_ENGLISH_ENDS = frozenset(
    "a an the to of in on at for by with from into as and or but nor so that which who if when while "
    "because than is are was were be been has have had will would can could should may might must do does did "
    "i we you he she it they his her its their our my your this these those not very no".split()
)
_WEAK_CHINESE_ENDS = re.compile(
    r"(?:^(?:并|且|或|与|和|但|而|及|还|在|于|从|向|往|对|为|以|被|把|将|让|使|如|若|当|虽|因|是|就|也|都|又|很|更|最|不|没).?"
    r"|[这那此该某每各][次个种些项场位条家段]?|(?<![统唯第])[一二两三四五六七八九十几]|[到的越])$"
)
# A line should not start with these, as they complete the word before them.
_WEAK_CHINESE_STARTS = re.compile(r"的|们|里(?!面|程)|吗|呢|吧|了(?!解|不起)|着(?!急|重|手)|过(?!去|程|度|来|渡|年)|个(?!人|体|性|别)")

_WEAK_KOREAN_ENDS = frozenset("이 그 저 한 두 세 네 몇 안 못 더 잘 및".split())


def text_width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in text)


def guess_language(text: str) -> str:
    """Tell apart the scripts that need different line breaking."""
    if re.search(r"[\u3040-\u30ff]", text):
        return "ja"
    if re.search(r"[\uac00-\ud7af]", text):
        return "ko"
    return "zh" if re.search(r"[\u4e00-\u9fff]", text) else "en"


def _ends_sentence(word: str, following: str = "") -> bool:
    word, following = word.strip().rstrip(_CLOSING), following.strip()
    if word.endswith("."):
        return not (_ABBREVIATION.fullmatch(word) or following[:1].islower() or following[:1].isdigit())
    return bool(word) and word[-1] in _SENTENCE_END


def _ends_clause(word: str) -> bool:
    if word.endswith(" "):  # see _tidy_words: unpunctuated Chinese and Japanese mark clauses with spaces
        return True
    word = word.rstrip(_CLOSING)
    return bool(word) and word[-1] in _CLAUSE_END


# ── Speech to sentences ───────────────────────────────────────────────────

def join_words(words: list[dict]) -> str:
    """Whisper's words carry their own leading spaces, which suits every language."""
    return " ".join("".join(word["word"] for word in words).split())


def _tidy_words(segments: list[dict], language: str | None) -> list[list[dict]]:
    """Return the words of each segment, with the marks that show where clauses end made uniform."""
    tidied = []
    for segment in segments:
        words = [dict(word) for word in segment.get("words") or [] if word["word"].strip()]
        if language in _PHRASE_PARSERS:
            for word, following in zip(words, [*words[1:], None]):
                text = word["word"].strip()
                if text[-1] in _HALF_WIDTH and (len(text) == 1 or re.match(_CJK, text[-2])):
                    text = text[:-1] + _HALF_WIDTH[text[-1]]
                # Without punctuation, Whisper leaves a space or starts a new segment at a clause.
                clause_ends = following is None or following["word"].startswith(" ")
                if clause_ends and re.match(_CJK, text[-1]) and (
                    following is None or re.match(_CJK, following["word"].strip())
                ):
                    text += " "
                elif word["word"].startswith(" ") and not re.match(_CJK, text):
                    text = " " + text  # keeps English words inside the text apart
                word["word"] = text
        if words:
            words[-1]["segment_end"] = True
        tidied.append(words)
    return tidied


def _sentence(words: list[dict]) -> dict:
    return {"start": words[0]["start"], "end": words[-1]["end"], "text": join_words(words), "words": words}


def _split_long_sentence(words: list[dict]) -> list[list[dict]]:
    """Divide speech that has no usable punctuation at its clearest pause."""
    width = text_width(join_words(words))
    seconds = words[-1]["end"] - words[0]["start"]
    if len(words) < 8 or (width <= MAX_SENTENCE_WIDTH and seconds <= MAX_SENTENCE_SECONDS):
        return [words]

    def score(index: int) -> float:
        before, after = words[index - 1], words[index]
        return (
            3.0 * _ends_clause(before["word"])
            + 2.0 * before.get("segment_end", False)
            + 4.0 * min(max(after["start"] - before["end"], 0.0), 1.0)
            - 6.0 * abs(index / len(words) - 0.5)
        )

    middle = max(range(3, len(words) - 2), key=score)
    return _split_long_sentence(words[:middle]) + _split_long_sentence(words[middle:])


def merge_into_sentences(segments: list[dict], language: str | None = None) -> list[dict]:
    """Regroup Whisper segments into sentences, using punctuation and pauses."""
    sentences: list[dict] = []
    run: list[dict] = []

    def finish_run() -> None:
        if run:
            sentences.extend(_sentence(words) for words in _split_long_sentence(run.copy()))
            run.clear()

    for segment, words in zip(segments, _tidy_words(segments, language)):
        if not words:  # without word times the segment has to stay as it is
            finish_run()
            if segment["text"].strip():
                sentences.append({**segment, "words": []})
            continue
        for word in words:
            if run and (
                word["start"] - run[-1]["end"] >= LONG_PAUSE or _ends_sentence(run[-1]["word"], word["word"])
            ):
                finish_run()
            run.append(word)
    finish_run()

    # "Yes." on its own would flash by, so join it to the sentence after it.
    merged: list[dict] = []
    for sentence in sentences:
        previous = merged[-1] if merged else None
        if (
            previous and previous["words"] and sentence["words"]
            and previous["end"] - previous["start"] < 1.0
            and sentence["start"] - previous["end"] < 0.5
            and text_width(previous["text"] + sentence["text"]) <= MAX_SENTENCE_WIDTH / 2
        ):
            merged[-1] = _sentence(previous["words"] + sentence["words"])
        else:
            merged.append(sentence)
    return merged


# ── Dividing text ─────────────────────────────────────────────────────────

def _phrases(text: str, language: str) -> tuple[list[str], str]:
    """Return the pieces a line may be broken between, and what joins them."""
    if language not in _PHRASE_PARSERS:
        return text.split(), " "
    phrases: list[str] = []
    for clause in re.split(rf"(?<={_CJK})\s+(?={_CJK})", text.strip()):
        if phrases:
            phrases[-1] += " "
        clause_start = len(phrases)
        for phrase in _PHRASE_PARSERS[language].parse(clause):
            # Punctuation must not start a line, and an opening bracket must not end one.
            if len(phrases) > clause_start and (
                phrase[0] in _SENTENCE_END + _CLAUSE_END + _CLOSING or phrases[-1][-1] in _OPENING
            ):
                phrases[-1] += phrase
            else:
                phrases.append(phrase)
    return phrases, ""


def _break_cost(before: str, after: str, language: str) -> float:
    if _ends_sentence(before, after):
        return 0.0
    if _ends_clause(before):
        return 0.4
    cost = 3.0
    if language == "en" and before.lower().strip(_CLOSING + _OPENING) in _WEAK_ENGLISH_ENDS:
        cost += 2.0
    if language == "zh" and (_WEAK_CHINESE_ENDS.search(before) or _WEAK_CHINESE_STARTS.match(after)):
        cost += 2.0
    if language == "ko" and before in _WEAK_KOREAN_ENDS:
        cost += 2.0
    if before[-1].isdigit():  # "1,000 / yuan"
        cost += 2.0
    return cost


def divide_text(text: str, language: str, width: int, seconds: float | None = None) -> list[str]:
    """Divide text into lines of at most `width` where possible, choosing the best set of breaks.

    The lines become separate subtitles sharing the given `seconds`, so none should flash by.
    Without `seconds` they are shown together: then few lines of similar length look best.
    """
    phrases, joiner = _phrases(text, language)
    if not phrases:
        return []
    widths = [text_width(phrase) for phrase in phrases]
    total = max(sum(widths) + len(joiner) * (len(phrases) - 1), 1)

    even_width = total / math.ceil(total / width)

    def line_cost(line_width: int) -> float:
        cost = 4.0 + 0.5 * (line_width - width) if line_width > width else 0.0
        if seconds is None:
            return cost + 4.0 + 6.0 * (line_width / even_width - 1) ** 2
        cost += 1.0 + (line_width / width - 0.75) ** 2
        if line_width < 0.35 * width:
            cost += 3.0 * (1 - line_width / (0.35 * width))
        shown = seconds * line_width / total
        if shown < MIN_CUE_SECONDS:
            cost += 5.0 * (1 - shown / MIN_CUE_SECONDS)
        return cost

    # best[i] is the lowest cost of dividing the first i phrases, and where its last line starts.
    best: list[tuple[float, int]] = [(0.0, 0)]
    for end in range(1, len(phrases) + 1):
        options = []
        line_width = -len(joiner)
        for start in range(end - 1, -1, -1):
            line_width += widths[start] + len(joiner)
            cost = best[start][0] + line_cost(line_width)
            if start:
                cost += _break_cost(phrases[start - 1], phrases[start], language)
            options.append((cost, start))
            if line_width > 3 * width:
                break
        best.append(min(options))

    lines: list[str] = []
    end = len(phrases)
    while end:
        start = best[end][1]
        lines.append(joiner.join(phrases[start:end]).strip())
        end = start
    return [line for line in reversed(lines) if line]


# ── Sentences to subtitles ────────────────────────────────────────────────

def _phrase_starts(words: list[dict]) -> set[int]:
    """Return the indexes of words that start a phrase; Whisper's Chinese words are single characters."""
    text = "".join(word["word"] for word in words)
    language = guess_language(text)
    if language not in _PHRASE_PARSERS:
        return set(range(len(words)))
    offsets, position = set(), 0
    for phrase in _PHRASE_PARSERS[language].parse(text):
        offsets.add(position)
        position += len(phrase)
    starts, position = set(), 0
    for index, word in enumerate(words):
        if position in offsets:
            starts.add(index)
        position += len(word["word"])
    return starts


def _align_words(words: list[dict], lines: list[str], same_text: bool) -> list[list[dict]]:
    """Give each line its share of the spoken words, moving borders to nearby natural breaks."""
    phrase_starts = _phrase_starts(words)
    lengths = [text_width(word["word"]) for word in words]
    total, line_total = sum(lengths), sum(map(text_width, lines))
    spoken = [0]
    for length in lengths:
        spoken.append(spoken[-1] + length)

    borders = [0]
    shown = 0
    for number, line in enumerate(lines[:-1], start=1):
        shown += text_width(line)
        target = shown / line_total

        def cost(index: int) -> float:
            distance = abs(spoken[index] / total - target) * len(lines)  # 1 = the length of a line
            if same_text:
                return distance
            before, after = words[index - 1], words[index]
            return (
                distance
                - 0.25 * (_ends_clause(before["word"]) or _ends_sentence(before["word"], after["word"]))
                - 0.25 * min(max(after["start"] - before["end"], 0.0), 0.6) / 0.6
                + 0.2 * (before["word"].strip().lower() in _WEAK_ENGLISH_ENDS)
                + 0.8 * (index not in phrase_starts)
                + 0.5 * max(0.0, 1.0 - (before["end"] - words[borders[-1]]["start"]))  # flashes by
            )

        last = len(words) - (len(lines) - number)
        borders.append(min(range(borders[-1] + 1, last + 1), key=cost))
    borders.append(len(words))
    return [words[start:end] for start, end in zip(borders, borders[1:])]


def split_sentence(sentence: dict, text: str, language: str, same_text: bool = False) -> list[dict]:
    """Divide a translated sentence into subtitles with times and the matching source words."""
    start, end = sentence["start"], sentence["end"]
    words = sentence.get("words") or []
    width = CUE_WIDTH.get(language, DEFAULT_CUE_WIDTH)
    # In fast speech a single line would be gone too soon; fewer, longer subtitles are easier to read.
    seconds_per_line = (end - start) * width / max(text_width(text), 1)
    width = round(width * min(max(FULL_LINE_SECONDS / max(seconds_per_line, 0.1), 1.0), 1.8))
    lines = divide_text(text, language, width, end - start) or [text]

    if len(words) >= len(lines):
        return [
            {"start": group[0]["start"], "end": group[-1]["end"], "text": line, "source_text": join_words(group)}
            for group, line in zip(_align_words(words, lines, same_text), lines)
        ]
    # Too few word times: share the time by length and show the whole source with each line.
    cues = []
    total = sum(map(text_width, lines)) or 1
    for line in lines:
        finish = start + (end - sentence["start"]) * text_width(line) / total
        cues.append({"start": start, "end": finish, "text": line, "source_text": sentence["source_text"]})
        start = finish
    cues[-1]["end"] = end
    return cues


def smooth_timing(cues: list[dict]) -> list[dict]:
    """Keep subtitles up long enough to read and close gaps too short to notice."""
    result = []
    for index, cue in enumerate(cues):
        limit = cues[index + 1]["start"] if index + 1 < len(cues) else float("inf")
        reading_time = text_width(cue["text"]) / 20
        end = max(cue["end"] + 0.2, cue["start"] + max(MIN_CUE_SECONDS, reading_time))
        if limit - end < 0.3:
            end = limit
        result.append({**cue, "end": max(min(end, limit), cue["start"] + 0.05)})
    return result
