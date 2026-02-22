import socket
import mraa
import time
import sys

SERVER_IP = "192.168.3.12"  # Change this to your server's IP
SERVER_PORT = 5005       # Same port as the server

#data, addr = client_socket.recvfrom(1024)  # Receive response
#print("Received from server:",data.decode())

class pmm_gpio:
    def __init__(self):
        pass

    def pmm_read_gpio(self, client_socket, gpio_num_param):
        gpio_obj = mraa.Gpio(gpio_num_param)
        #gpio_obj.dir(mraa.DIR_OUT)
        message = str(gpio_obj.read())
        client_socket.sendto(message.encode(), (SERVER_IP, SERVER_PORT))  # Send data

if __name__ == '__main__':
    print("Proximity DAM started")
    # create class object
    pmm_gpio_obj = pmm_gpio()

    client_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)  # Create UDP socket
    while True:
        pmm_gpio_obj.pmm_read_gpio(client_socket,31)
        time.sleep(0.005)

    client_socket.close()
    sys.exit(0)

