#!/usr/bin/env python3
"""Find added diff lines that carry base64-encoded data.

  base64_blobs.py <unified diff> [max findings]

Prints each such line as "N:<line>", N being its line number in the diff
(the grep -n format security-scan.sh annotates). A line counts when it has a
run of base64 characters (20+, optional = padding, not part of a URL) that
looks encoded rather than written:

  - upper case, lower case and digits all present;
  - it does not read as words: split into camelCase / number / acronym words,
    the average word is at most 2.6 characters (identifiers like
    EnableHTTP2AutoDetection average about 5; base64 shatters into 1-2
    character fragments);
  - its character entropy is at least 75% of the maximum for its length.

Identifiers, concatenations (a+b), key=value text and paths fall below this.
Measured on the KServe tree (~10M lines of Go, Python, YAML, shell, Markdown
and JSON as if all were added): 72 lines flagged, all random strings (example
ids, base64 test fixtures), against 1452 for the earlier regex; base64 of
short shell or Python payloads from 20 characters up is caught.

Checksums are not payloads, so two shapes are exempt: a go.sum / go.work.sum
line that is exactly a module entry ("<module> <version>[/go.mod]
h1:<base64 SHA-256>"), and Subresource Integrity values (sha256-/sha384-/
sha512-..., the integrity fields of package-lock.json and yarn.lock). Any
other line of those files, and the rest of a line around an integrity value,
is still scanned.
"""
import math
import re
import sys
from collections import Counter

TOKEN = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{20,}={0,2}(?![A-Za-z0-9+/=])")
URL = re.compile(r"[a-z][a-z0-9+.-]*://\S+")
WORD = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|[0-9]+")
GO_SUM_FILE = re.compile(r"(^|/)go(\.work)?\.sum$")
GO_SUM_LINE = re.compile(r"^\S+ v\S+ h1:[A-Za-z0-9+/]{43}=$")
SRI = re.compile(r"(?<![A-Za-z0-9])sha(256|384|512)-[A-Za-z0-9+/]+={0,2}")
MAX_AVG_WORD = 2.6
MIN_ENTROPY_RATIO = 0.75


def entropy(s):
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in Counter(s).values())


def avg_word(s):
    words = [w for seg in re.split(r"[+/]", s) for w in WORD.findall(seg)]
    return sum(map(len, words)) / len(words) if words else float("inf")


def encoded(token):
    body = token.rstrip("=")
    if not (re.search("[A-Z]", body) and re.search("[a-z]", body) and re.search("[0-9]", body)):
        return False
    if avg_word(body) > MAX_AVG_WORD:
        return False
    return entropy(body) / math.log2(min(len(body), 64)) >= MIN_ENTROPY_RATIO


def main():
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else 20
    found = 0
    path = ""
    with open(sys.argv[1], encoding="utf-8", errors="replace") as diff:
        for n, line in enumerate(diff, 1):
            if line.startswith("+++ "):
                path = line[4:].strip().removeprefix("b/")
                continue
            if not line.startswith("+"):
                continue
            text = line.rstrip("\n")
            if GO_SUM_FILE.search(path) and GO_SUM_LINE.match(text[1:]):
                continue
            if any(encoded(t) for t in TOKEN.findall(SRI.sub(" ", URL.sub(" ", text[1:])))):
                print(f"{n}:{text}")
                found += 1
                if found >= limit:
                    break


if __name__ == "__main__":
    main()
