import logging

log = logging.getLogger("harvest.beds")


def totals():
    log.info("reading beds")
    return sum([12, 9, 14])
