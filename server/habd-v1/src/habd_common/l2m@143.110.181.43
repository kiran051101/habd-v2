'''
*****************************************************************************
* File        : habd_log.py
* Module      : habd_common
* Version     : 1.2
* Date        : 28/04/2025
* Description : HABD Logger Class
* Author      : Kiran K
* Copyright   : Copyright 2025, Lab to Market Innovations Private Limited
*               Bangalore
* Change Log  :
*   Version   Date        Author     Description
*   -------   ----------  ---------  ------------------------------------------
*   1.0       28/04/2025  Kiran K    Initial version
*   1.1       15/07/2025  Kiran K    Added Logging for DAM, PM
*   1.2       10/10/2025  Kiran K    Added Logging for DLM, CM
*****************************************************************************
'''

import logging
import logging.handlers as handlers
import os
import time


class Log:
    """
    HABD modular logger.

    Creates a separate logger instance per module/submodule.
    Examples:
        Log("cm")              → /habd_cm_log/habd_cm.log
        Log("dlm")             → /habd_dlm_log/habd_dlm.log
        Log("dam", "rht")      → /habd_dam_log/right_temp_log/habd_dam_rht.log
        Log("pm", "pr")        → /habd_pm_log/pressure_temp_log/habd_pm_pr.log
    """

    logger = None
    _loggers = {}

    # Map for submodule directory naming
    SUBMODULE_DIR_MAP = {
        "rht": "right_temp_log",
        "lht": "left_temp_log",
        "pr": "proxi_log"
    }

    def __init__(self, module_name: str, sub_module: str = None):
        """
        Initialize and configure a logger for the specified module/submodule.
        """

        # Unique key for caching
        key = f"{module_name}_{sub_module}" if sub_module else module_name
        if key in Log._loggers:
            Log.logger = Log._loggers[key]
            return

        # Create logger
        logger = logging.getLogger(f'HABD.{key}')
        logger.setLevel(logging.DEBUG)

        # Prevent duplicate handlers
        if logger.handlers:
            Log.logger = logger
            return

        formatter = logging.Formatter(
            '%(levelname)s : %(asctime)s : %(lineno)d : %(message)s'
        )

        # Console handler
        ch = logging.StreamHandler()
        ch.setLevel(logging.INFO)
        ch.setFormatter(formatter)
        logger.addHandler(ch)

        # Base log path
        base_dir = f'/home/l2m/habd-v1/log/habd_{module_name}_log'

        # Map submodule name to proper directory
        if sub_module:
            sub_dir = Log.SUBMODULE_DIR_MAP.get(sub_module.lower(), sub_module.lower())
            log_dir = os.path.join(base_dir, sub_dir)
        else:
            log_dir = base_dir

        os.makedirs(log_dir, exist_ok=True)

        # Construct log filename
        if sub_module:
            log_file = f'habd_{module_name}_{sub_module.lower()}.log'
        else:
            log_file = f'habd_{module_name}.log'

        log_path = os.path.join(log_dir, log_file)

        # File handler with daily rotation (3 backups)
        fh = handlers.TimedRotatingFileHandler(
            log_path, when="midnight", interval=1, backupCount=3
        )
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(formatter)
        logger.addHandler(fh)

        logger.propagate = False

        # Save logger reference
        Log._loggers[key] = logger
        Log.logger = logger


if __name__ == '__main__':
    # Example usage for testing
    log = Log("dam", "rht")  # Will log under right_temp_log
    i = 0
    log.logger.critical('Test Critical message - DAM RHT')
    while True:
        log.logger.info(f'Test print {i}')
        time.sleep(1)
        i += 1
