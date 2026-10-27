"""Campaign-wide find & replace (whole words)."""
import re


def _pattern(find: str, case_sensitive: bool) -> re.Pattern:
    flags = 0 if case_sensitive else re.IGNORECASE
    return re.compile(rf"(?<!\w){re.escape(find)}(?!\w)", flags)


def count(text: str, find: str, case_sensitive: bool = False) -> int:
    return len(_pattern(find, case_sensitive).findall(text or ""))


def apply(text: str, find: str, replace: str, case_sensitive: bool = False) -> str:
    return _pattern(find, case_sensitive).sub(lambda _: replace, text or "")


def apply_all(text: str, rules) -> str:
    for r in rules:
        text = apply(text, r.find, r.replace, r.case_sensitive)
    return text
