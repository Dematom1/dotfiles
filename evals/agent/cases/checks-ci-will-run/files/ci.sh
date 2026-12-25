#!/bin/bash
# What CI runs on every pull request.
set -e
python3 generate.py --check
python3 -m unittest
python3 -m unittest contract.pins
