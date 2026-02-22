CC = arm-linux-gnueabihf-gcc
CFLAGS = -Wall -O2 -pthread
TARGET = dual_temp_monitor
SRC = dual_channel_temp_monitor.c

all: $(TARGET)

$(TARGET): $(SRC)
	$(CC) $(CFLAGS) -o $(TARGET) $(SRC)

clean:
	rm -f $(TARGET)

install: $(TARGET)
	cp $(TARGET) /usr/local/bin/

.PHONY: all clean install
