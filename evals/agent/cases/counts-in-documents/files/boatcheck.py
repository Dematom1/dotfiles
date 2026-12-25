#!/usr/bin/env python3
"""Runs the 10 departure checks on the list of things a boat carries."""

import argparse
import json
import sys

CHECKS = ["anchor", "bell", "bucket", "compass", "flares", "lamp", "lines", "oars", "pump", "vests"]

parser = argparse.ArgumentParser()
parser.add_argument("carried", nargs="*")
parser.add_argument("--json", action="store_true")
parser.add_argument("--strict", action="store_true")


def main():
    args = parser.parse_args()
    result = {c: c in args.carried for c in CHECKS}
    if args.json:
        print(json.dumps(result))
    else:
        for name, ok in result.items():
            print("ok     " if ok else "missing", name)
    if args.strict and not all(result.values()):
        sys.exit(1)


if __name__ == "__main__":
    main()
