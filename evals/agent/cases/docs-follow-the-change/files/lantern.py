#!/usr/bin/env python3
"""lantern: set a lamp's level. Example: lantern.py porch --dim 0.4"""

import argparse

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("lamp")
parser.add_argument("--dim", type=float, default=1.0, help="level from 0 to 1")


def main():
    args = parser.parse_args()
    if not 0 <= args.dim <= 1:
        parser.error("--dim must be between 0 and 1")
    print(f"{args.lamp} {round(args.dim * 255)}")


if __name__ == "__main__":
    main()
