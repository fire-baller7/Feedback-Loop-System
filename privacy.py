import re
import unicodedata


DISCLOSURE_MARKERS = re.compile(
    r"[@<>\[\]\x60*%٪‰‱]|https?[:/]|www\.|\b(?:percent(?:age)?|per\s+cent|zero|one|two|three|four|five|six|seven|"
    r"eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|"
    r"thirty|forty|fifty|sixty|seventy|eighty|ninety|hundreds?|thousands?|millions?|billions?|"
    r"half|quarter|third|twice|double|mr|mrs|ms|dr)\b",
    re.IGNORECASE,
)


def has_disclosure_markers(text):
    # A conservative check for explicit figures and obvious identifying formats.
    normalized = unicodedata.normalize("NFKC", text)
    return bool(DISCLOSURE_MARKERS.search(normalized)) or any(
        char.isnumeric() or unicodedata.category(char).startswith("C") for char in normalized
    )
