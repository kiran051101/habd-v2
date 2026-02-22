from datetime import datetime
import pytz
import ntplib
import os

class Ntp:
	def __init__(self, ntp_server_ip):
		NTP_SERVER = ntp_server_ip 
		ist = pytz.timezone("Asia/Kolkata")

		c = ntplib.NTPClient()
		response = c.request(NTP_SERVER,version = 3)

		data = datetime.fromtimestamp(response.tx_time, ist)

		t = data.time()
		d = data.date()

		time1 =t.strftime("%H:%M:%S")
		dt = str(d) + " " + str(time1) 

		os.system('date -s \'%s\'' % dt)

