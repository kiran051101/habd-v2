import socket
import struct

# CAN bus interface name
can_interface = 'can0'

# Open the CAN socket
sock = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
sock.setsockopt(socket.SOL_CAN_RAW, socket.CAN_RAW_FD_FRAMES, 1)
sock.bind((can_interface,))

# Define a CAN message structure
can_frame_fmt = "=IB3x8s"
can_frame_size = struct.calcsize(can_frame_fmt)

def send_can_message(can_id, data):
    # Pack the CAN message
    can_frame = struct.pack(can_frame_fmt, can_id, len(data), data)

    # Send the CAN message
    sock.send(can_frame)

def receive_can_message():
    # Receive the CAN message
    can_frame = sock.recv(can_frame_size)
# Unpack the CAN message
    can_id, length, data = struct.unpack(can_frame_fmt, can_frame)

    return can_id, data[:length]

# Receiving CAN messages in a loop
while True:
    can_id, data = receive_can_message()
    print(type(can_id))
    print(type(data))
    print(can_id)
    print(data)
