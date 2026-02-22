
Ruggedboard Installation:
------------------------------------------------------
Copy supervisord.conf file inside /etc of ruggedboard.

cp supervisord.conf /etc
-------------------------------------------------------
Copy supervisord.sh file inside /etc/init.d/

cp supervisord.sh /etc/init.d/
-------------------------------------------------------
Copy entire pmm directory inside /home/root directory.

cp -r pmm /home/root
-------------------------------------------------------
Set pythonpath in the ruggedboard using following steps.

copy following text in the /etc/profile file.

PYTHONPATH="/home/root/pmm:/home/root/pmm/src:/home/root/pmm/src/common"
export PATH PS1 OPIEDIR QPEDIR QTDIR EDITOR TERM PYTHONPATH
-------------------------------------------------------
Install python3 packages using following command:

python3 setup.py install

python3 packages list is in requirements.txt
--------------------------------------------------------
setup rc.local service:
--------------------------------------------------------
Copy rc-local.service file inside /etc/systemd/system

cp rc-local.service /etc/systemd/system
--------------------------------------------------------
change permission of rc-local.service file

chmod +x /etc/rc.local
-------------------------------------------------------
Enable rc.local service

systemctl enable rc-local

systemctl start rc-local.service
systemctl status rc-local.service
