import logging
import time
import logging.handlers as handlers

class Log:
    logger = None

    def __init__(self):
        Log.logger = logging.getLogger('HABD')
        Log.logger.setLevel(logging.DEBUG)
        formatter = logging.Formatter('%(levelname)s: %(asctime)s: %(lineno)s:  %(message)s')

        # create console handler
        ch = logging.StreamHandler()
        ch.setLevel(logging.DEBUG)
        ch.setFormatter(formatter)
        Log.logger.addHandler(ch)

        # create file handler for habd_dam.log
        logname_dam = '/home/root/habd_prox_dam/log/prox.log'
        fh_dam = handlers.TimedRotatingFileHandler(logname_dam, when="midnight", interval=1, backupCount=3)
        fh_dam.setLevel(logging.DEBUG)
        fh_dam.setFormatter(formatter)
        Log.logger.addHandler(fh_dam)



if __name__ == '__main__':
    log = Log()
    i = 0
    Log.logger.critical('Test Critical message')
    while True:
        Log.logger.info('********************************** Test Print {i} ******************************************')
        time.sleep(1)
        i = i + 1

