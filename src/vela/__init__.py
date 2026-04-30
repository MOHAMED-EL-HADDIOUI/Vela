__version__ = "0.2.0"

import logging

from vela.logger import get_logger, logger, set_log_level


logging.getLogger("scrapy").propagate = False

__all__ = ["logger", "get_logger", "set_log_level"]
