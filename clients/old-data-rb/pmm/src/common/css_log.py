import logging
import smtplib
import threading
import email.utils
import logging.handlers as handlers
from logging.handlers import SMTPHandler


class Log:
    logger = None

    def __init__(self, module_name):
        Log.logger = logging.getLogger('CSS')
        Log.logger.setLevel(logging.DEBUG)
        formatter = logging.Formatter(
            '%(levelname)s: %(asctime)s: %(threadName)s:%(module)s,%(funcName)s,%(lineno)s:  %(message)s')

        # create console handler
        ch = logging.StreamHandler()
        ch.setLevel(logging.DEBUG)
        ch.setFormatter(formatter)
        Log.logger.addHandler(ch)

        # create file handler
        # Every 1 MB create a new log file
        # fh = handlers.RotatingFileHandler('../log/' + module_name + '-logfile.log', mode='a', maxBytes=1*1024*1024,
        #                                   backupCount=0)
        # Create log file every 4 hours
        fh = handlers.TimedRotatingFileHandler('css.log' + module_name + '-logfile.log', when='S', interval=60 * 60,
                                               backupCount=0)
        fh.setLevel(logging.WARNING)
        fh.setFormatter(formatter)
        Log.logger.addHandler(fh)

if __name__ == '__main__':
    my_log = Log("css_log")
    Log.logger.debug("debug Msg")
    Log.logger.info("Info Msg")
    Log.logger.warning("warning Msg")
    Log.logger.error("error Msg")
    Log.logger.critical("critical Msg")
