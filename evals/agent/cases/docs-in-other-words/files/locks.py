"""Door codes."""

# A guest walks from the desk to the farthest cabin well within the hour.
CODE_LIFE = 3600


def expires_at(issued):
    return issued + CODE_LIFE
