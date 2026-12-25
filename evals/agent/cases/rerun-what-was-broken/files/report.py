import configparser
import logging

import beds


def main():
    settings = configparser.ConfigParser()
    settings.read("settings.ini")
    logging.basicConfig(level=settings["log"]["level"], format="%(name)s %(message)s")
    logging.getLogger("harvest").info("weekly report")
    print("total", beds.totals())
