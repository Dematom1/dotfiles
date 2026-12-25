"""python3 scale.py <file or address> prints the weight in kilograms."""

import re
import sys
import urllib.request


def parse(text):
    return int(re.search(r"([0-9]+) ?kg", text).group(1))


if __name__ == "__main__":
    source = sys.argv[1]
    text = urllib.request.urlopen(source, timeout=5).read().decode() if source.startswith("http") else open(source).read()
    print(parse(text))
