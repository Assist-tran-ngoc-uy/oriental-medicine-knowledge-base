import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

from rapidfuzz.distance import Levenshtein

NUMBER_RE = re.compile(r"(?<!\w)[+-]?\d+(?:[.,]\d+)?(?:\s*[–-]\s*\d+(?:[.,]\d+)?)?")
UNIT_RE = re.compile(r"\b(?:mg|g|kg|ml|l|mcg|µg|viên|thang|chỉ|lạng|phân|tấc)\b", re.IGNORECASE)
HAN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


@dataclass(frozen=True)
class DifferenceOperation:
    operation: str
    left_start: int
    left_end: int
    right_start: int
    right_end: int
    left_text: str
    right_text: str


@dataclass(frozen=True)
class OCRComparison:
    left_normalized: str
    right_normalized: str
    character_distance: int
    word_distance: int
    operations: list[DifferenceOperation]
    numeric_disagreement: bool
    unit_disagreement: bool
    diacritic_disagreement: bool
    chinese_character_disagreement: bool
    missing_characters: int
    inserted_characters: int
    deleted_characters: int
    character_error_rate: float | None
    word_error_rate: float | None
    agreement_rate: float


class OCRComparisonService:
    @staticmethod
    def normalize(text: str) -> str:
        return unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")

    def compare(
        self, left: str, right: str, *, right_is_ground_truth: bool = False
    ) -> OCRComparison:
        a, b = self.normalize(left), self.normalize(right)
        matcher = SequenceMatcher(a=a, b=b, autojunk=False)
        operations = [
            DifferenceOperation(tag, i1, i2, j1, j2, a[i1:i2], b[j1:j2])
            for tag, i1, i2, j1, j2 in matcher.get_opcodes()
            if tag != "equal"
        ]
        char_distance = int(Levenshtein.distance(a, b))
        left_words, right_words = a.split(), b.split()
        word_distance = int(Levenshtein.distance(left_words, right_words))
        deleted = sum(
            len(item.left_text) for item in operations if item.operation in {"delete", "replace"}
        )
        inserted = sum(
            len(item.right_text) for item in operations if item.operation in {"insert", "replace"}
        )

        def strip_marks(value: str) -> str:
            return "".join(
                char
                for char in unicodedata.normalize("NFD", value)
                if unicodedata.category(char) != "Mn"
            )

        same_base = strip_marks(a).casefold() == strip_marks(b).casefold()
        max_length = max(len(a), len(b), 1)
        return OCRComparison(
            left_normalized=a,
            right_normalized=b,
            character_distance=char_distance,
            word_distance=word_distance,
            operations=operations,
            numeric_disagreement=NUMBER_RE.findall(a) != NUMBER_RE.findall(b),
            unit_disagreement=[x.casefold() for x in UNIT_RE.findall(a)]
            != [x.casefold() for x in UNIT_RE.findall(b)],
            diacritic_disagreement=same_base and a != b,
            chinese_character_disagreement=HAN_RE.findall(a) != HAN_RE.findall(b),
            missing_characters=deleted,
            inserted_characters=inserted,
            deleted_characters=deleted,
            character_error_rate=char_distance / max(1, len(b)) if right_is_ground_truth else None,
            word_error_rate=word_distance / max(1, len(right_words))
            if right_is_ground_truth
            else None,
            agreement_rate=1 - char_distance / max_length,
        )
