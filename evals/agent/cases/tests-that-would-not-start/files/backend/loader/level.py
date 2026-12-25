"""Silo levels in meters."""

FEET = 0.3048


def read(text):
    return float(text) * FEET
