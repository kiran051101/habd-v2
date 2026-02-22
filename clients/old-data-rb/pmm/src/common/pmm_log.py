import logging
import time
import string
import logging.handlers as handlers

class Log:
    logger = None

    def __init__(self):
        Log.logger = logging.getLogger('CYBER-SIM')
        Log.logger.setLevel(logging.DEBUG)
        formatter = logging.Formatter(
            #'%(message)s')
            '%(levelname)s: %(asctime)s: %(funcName)s: %(lineno)s:  %(message)s')

        # create console handler
        ch = logging.StreamHandler()
        ch.setLevel(logging.DEBUG)
        ch.setFormatter(formatter)
        Log.logger.addHandler(ch)

        # create file handler
        #logname = '../log/pmm.log'
        #fh = handlers.TimedRotatingFileHandler(logname, when="midnight", interval=1, backupCount=8)
        #fh.setLevel(logging.DEBUG)
        #fh.setFormatter(formatter)
        #Log.logger.addHandler(fh)


if __name__ == '__main__':
    log = Log()
    i = 0
    Log.logger.critical('Test Critical message')
    while True:
        Log.logger.info('********************************** Test Print {i} ******************************************')
        time.sleep(1)
        i = i + 1
