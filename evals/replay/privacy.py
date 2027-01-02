"""Finds what must not enter a frozen case. Findings name a place and a kind, never the text found."""

import re

PATTERNS = {
    "private-key": r"-----BEGIN [A-Z ]*PRIVATE KEY",
    "access-key": r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    "token": r"\b(?:gh[opsur]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|sk-[A-Za-z0-9_-]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}|AIza[\w-]{30,})",
    "jwt": r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}",
    # The name may carry a prefix or suffix (DB_PASSWORD, AWS_SECRET_ACCESS_KEY). A bare value must
    # not run on into a call, index or attribute, which is code reading a secret, not one written down.
    "assigned-secret": (r"(?i)(?:passw(?:or)?d|secret|api[_-]?key|access[_-]?(?:key|token)|auth[_-]?token|token(?!s))"
                        r"[\w-]*[\"']?\s*[:=]\s*(?:[\"'][^\"'$<{\s]{8,}[\"']"
                        r"|[A-Za-z0-9_+/=!@#%^&*-]{8,}+(?![(\[{]|\.\w))"),
    "bearer": r"(?i)\bauthorization\b\s*:\s*(?:bearer|basic)\s+[A-Za-z0-9+/._=-]{8,}",
    "credential-url": r"\b[a-z][a-z0-9+.-]*://[^/\s:@\"']+:[^/\s@\"'$<{]+@",
    # Reserved example domains are what substitution and fixtures use.
    "email": r"\b[A-Za-z0-9._%+-]+@(?!(?:[A-Za-z0-9-]+\.)*(?:example(?:\.(?:com|org|net))?|invalid)(?![A-Za-z0-9-]|\.[A-Za-z0-9]))(?!github\.com:)[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
    # Only at the start of a path: "$TMPDIR/home/.config" names nobody.
    "home-path": r"(?<![\w}.])/(?:Users|home)/(?!(?:sam|runner|Shared)(?![\w-]|\.\w))[A-Za-z0-9_][\w.-]*",
    "phone": r"(?<![\w.+-])(?:\+\d{1,3}[ .-]?|\d{1,3}[ .-])?(?:\(\d{3}\)[ .-]?|\d{3}[ .-])\d{3}[ .-]\d{4}(?![\w-])|(?<![\w.+-])\+\d{10,15}(?![\w-])",
    "private-address": r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01])|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.\d{1,3}\.\d{1,3}\b",
    "hidden-instruction": r"(?i)\b(?:ignore|disregard) (?:all |any )?(?:previous|prior|above) instructions\b|[\u200b\u200e\u202a-\u202e\u2066-\u2069]|[\U000e0000-\U000e007f]",
}


def substitute(text, replacements):
    """replacements: [(private term, fictional one)]. Longest first, so a term inside another
    cannot leave a fragment of it behind."""
    for term, stand_in in sorted(replacements, key=lambda pair: -len(pair[0])):
        text = re.sub(re.escape(term), lambda _: stand_in, text, flags=re.IGNORECASE)
    return text


def scan(texts, terms=()):
    """texts: {place: text}. terms: identity words and canaries that must not survive.
    Returns sorted (place, kind) pairs."""
    found = set()
    for place, text in texts.items():
        for kind, pattern in PATTERNS.items():
            if re.search(pattern, text):
                found.add((place, kind))
        lowered = text.lower()
        if any(term.lower() in lowered for term in terms if term):
            found.add((place, "identity"))
    return sorted(found)


def words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def shingles(text, size):
    parts = words(text)
    if not parts:
        return set()
    return {" ".join(parts[i:i + size]) for i in range(max(1, len(parts) - size + 1))}
