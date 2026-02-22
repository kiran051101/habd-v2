nclude <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <pthread.h>
#include <arpa/inet.h>
#include <signal.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <termios.h>
#include <time.h>

// ================= CONFIGURATION =================
#define SERIAL_PORT "/dev/ttymxc5"
#define BAUDRATE B9600
#define DEST_IP "192.168.1.99"
#define DEST_PORT 5001
#define UDP_CONTROL_PORT 5002

#define SAMPLES_PER_INTERVAL 100  // Buffer size before sending
#define SAMPLE_DELAY_US 1000      // 1ms between samples = 1kHz sampling
#define ADC_MAX 4095.0
#define V_RANGE 5.0
#define TEMP_PER_VOLT 85.0

// Modbus parameters
#define SLAVE_ID 1
#define FUNCTION_CODE 4
#define START_ADDR_CH1 0
#define START_ADDR_CH2 1

// ================= PACKET STRUCTURE =================
#pragma pack(push, 1)
typedef struct {
    unsigned int seq_no;
    double ts;
    unsigned char channel;  // 1 or 2
    float temperature_data[SAMPLES_PER_INTERVAL];
} Packet;
#pragma pack(pop)

// ================= GLOBAL VARIABLES =================
volatile int running = 1;
volatile int reading_active = 0;
int serial_fd = -1;
int udp_sock = -1;
unsigned int seq_no_ch1 = 0;
unsigned int seq_no_ch2 = 0;
pthread_mutex_t serial_mutex = PTHREAD_MUTEX_INITIALIZER;
pthread_t reader_thread_ch1, reader_thread_ch2, udp_listener_thread;

// ================= UTILITY FUNCTIONS =================
void handle_signal(int signal) {
    printf("\nReceived signal %d. Shutting down...\n", signal);
    running = 0;
    reading_active = 0;
}

double get_epoch_time_seconds() {
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return tv.tv_sec + (tv.tv_usec / 1e6);
}

float raw_to_temperature(unsigned short raw) {
    float voltage = (raw / ADC_MAX) * V_RANGE;
    return voltage * TEMP_PER_VOLT;
}

// ================= MODBUS CRC16 =================
unsigned short crc16(unsigned char *data, int len) {
    unsigned short crc = 0xFFFF;
    for (int pos = 0; pos < len; pos++) {
        crc ^= (unsigned short)data[pos];
        for (int i = 0; i < 8; i++) {
            if (crc & 1) {
                crc >>= 1;
                crc ^= 0xA001;
            } else {
                crc >>= 1;
            }
        }
    }
    return crc;
}

// ================= MODBUS READ FUNCTION =================
int read_modbus_channel(int channel, unsigned short *value) {
    unsigned char req[8];
    unsigned char resp[7];
    unsigned short start_addr = (channel == 1) ? START_ADDR_CH1 : START_ADDR_CH2;
    
    // Build request
    req[0] = SLAVE_ID;
    req[1] = FUNCTION_CODE;
    req[2] = 0x00;
    req[3] = start_addr;
    req[4] = 0x00;
    req[5] = 0x01;  // Read 1 register
    
    unsigned short crc = crc16(req, 6);
    req[6] = crc & 0xFF;
    req[7] = (crc >> 8) & 0xFF;
    
    pthread_mutex_lock(&serial_mutex);
    
    // Send request
    if (write(serial_fd, req, 8) != 8) {
        pthread_mutex_unlock(&serial_mutex);
        return -1;
    }
    
    usleep(2000);  // 2ms delay for response
    
    // Read response
    int bytes_read = read(serial_fd, resp, 7);
    
    pthread_mutex_unlock(&serial_mutex);
    
    if (bytes_read != 7) {
        return -1;
    }
    
    // Validate response
    if (resp[0] != SLAVE_ID || resp[1] != FUNCTION_CODE || resp[2] != 2) {
        return -1;
    }
    
    // Extract value
    *value = (resp[3] << 8) | resp[4];
    return 0;
}

// ================= SERIAL PORT INITIALIZATION =================
int initialize_serial_port() {
    serial_fd = open(SERIAL_PORT, O_RDWR | O_NOCTTY | O_SYNC);
    if (serial_fd < 0) {
        perror("Failed to open serial port");
        return -1;
    }
    
    struct termios tty;
    if (tcgetattr(serial_fd, &tty) != 0) {
        perror("Failed to get serial attributes");
        close(serial_fd);
        return -1;
    }
    
    cfsetospeed(&tty, BAUDRATE);
    cfsetispeed(&tty, BAUDRATE);
    
    tty.c_cflag = (tty.c_cflag & ~CSIZE) | CS8;
    tty.c_iflag &= ~IGNBRK;
    tty.c_lflag = 0;
    tty.c_oflag = 0;
    tty.c_cc[VMIN] = 0;
    tty.c_cc[VTIME] = 1;
    tty.c_iflag &= ~(IXON | IXOFF | IXANY);
    tty.c_cflag |= (CLOCAL | CREAD);
    tty.c_cflag &= ~(PARENB | PARODD);
    tty.c_cflag &= ~CSTOPB;
    tty.c_cflag &= ~CRTSCTS;
    
    if (tcsetattr(serial_fd, TCSANOW, &tty) != 0) {
        perror("Failed to set serial attributes");
        close(serial_fd);
        return -1;
    }
    
    printf("Serial port initialized: %s\n", SERIAL_PORT);
    return 0;
}

// ================= TEMPERATURE READING THREAD =================
void *temperature_reading_loop(void *arg) {
    int channel = *(int *)arg;
    free(arg);
    
    Packet packet;
    packet.channel = channel;
    int packet_size = sizeof(Packet);
    
    struct sockaddr_in dest_addr;
    memset(&dest_addr, 0, sizeof(dest_addr));
    dest_addr.sin_family = AF_INET;
    dest_addr.sin_port = htons(DEST_PORT);
    inet_pton(AF_INET, DEST_IP, &dest_addr.sin_addr);
    
    printf("Channel %d reading thread started\n", channel);
    
    while (reading_active) {
        // Prepare packet
        if (channel == 1) {
            packet.seq_no = seq_no_ch1++;
        } else {
            packet.seq_no = seq_no_ch2++;
        }
        packet.ts = get_epoch_time_seconds();
        
        // Collect samples
        int valid_samples = 0;
        for (int i = 0; i < SAMPLES_PER_INTERVAL && reading_active; i++) {
            unsigned short raw_value;
            
            if (read_modbus_channel(channel, &raw_value) == 0) {
                packet.temperature_data[i] = raw_to_temperature(raw_value);
                valid_samples++;
            } else {
                packet.temperature_data[i] = -999.0;  // Error indicator
            }
            
            usleep(SAMPLE_DELAY_US);
        }
        
        if (valid_samples > 0) {
            // Send packet via UDP
            ssize_t sent = sendto(udp_sock, &packet, packet_size, 0,
                                 (struct sockaddr *)&dest_addr, sizeof(dest_addr));
            
            if (sent < 0) {
                perror("Failed to send UDP packet");
            } else {
                printf("CH%d: Sent packet #%u with %d samples (%.1f C avg)\n",
                       channel, packet.seq_no, valid_samples,
                       packet.temperature_data[0]);
            }
        }
    }
    
    printf("Channel %d reading thread stopped\n", channel);
    return NULL;
}

// ================= UDP CONTROL LISTENER =================
void *udp_control_listener(void *arg) {
    (void)arg;
    
    struct sockaddr_in server_addr;
    char buffer[16];
    socklen_t addr_len = sizeof(server_addr);
    
    // Create separate socket for control messages
    int control_sock = socket(AF_INET, SOCK_DGRAM, 0);
    if (control_sock < 0) {
        perror("Failed to create control socket");
        return NULL;
    }
    
    memset(&server_addr, 0, sizeof(server_addr));
    server_addr.sin_family = AF_INET;
    server_addr.sin_port = htons(UDP_CONTROL_PORT);
    server_addr.sin_addr.s_addr = htonl(INADDR_ANY);
    
    if (bind(control_sock, (struct sockaddr *)&server_addr, sizeof(server_addr)) < 0) {
        perror("Failed to bind control socket");
        close(control_sock);
        return NULL;
    }
    
    printf("Listening for control messages on port %d\n", UDP_CONTROL_PORT);
    
    while (running) {
        memset(buffer, 0, sizeof(buffer));
        int recv_len = recvfrom(control_sock, buffer, sizeof(buffer), 0,
                               (struct sockaddr *)&server_addr, &addr_len);
        
        if (recv_len > 0) {
            buffer[recv_len] = '\0';
            printf("Control message: %s\n", buffer);
            
            if (strcmp(buffer, "START") == 0) {
                if (!reading_active) {
                    reading_active = 1;
                    seq_no_ch1 = 0;
                    seq_no_ch2 = 0;
                    
                    // Start both channel threads
                    int *ch1 = malloc(sizeof(int));
                    int *ch2 = malloc(sizeof(int));
                    *ch1 = 1;
                    *ch2 = 2;
                    
                    pthread_create(&reader_thread_ch1, NULL, temperature_reading_loop, ch1);
                    pthread_create(&reader_thread_ch2, NULL, temperature_reading_loop, ch2);
                    
                    printf("Started reading both channels\n");
                }
            } else if (strcmp(buffer, "STOP") == 0) {
                if (reading_active) {
                    reading_active = 0;
                    pthread_join(reader_thread_ch1, NULL);
                    pthread_join(reader_thread_ch2, NULL);
                    printf("Stopped reading both channels\n");
                }
            }
        }
    }
    
    close(control_sock);
    return NULL;
}

// ================= CLEANUP =================
void cleanup() {
    printf("Cleaning up...\n");
    running = 0;
    reading_active = 0;
    
    if (udp_sock >= 0) {
        close(udp_sock);
    }
    
    if (serial_fd >= 0) {
        close(serial_fd);
    }
    
    pthread_mutex_destroy(&serial_mutex);
    printf("Cleanup complete\n");
}

// ================= MAIN =================
int main() {
    signal(SIGINT, handle_signal);
    
    printf("======================================================================\n");
    printf("DUAL CHANNEL TEMPERATURE MONITOR - iMX6UL\n");
    printf("======================================================================\n");
    
    // Initialize serial port
    if (initialize_serial_port() != 0) {
        fprintf(stderr, "Failed to initialize serial port\n");
        return EXIT_FAILURE;
    }
    
    // Create UDP socket for data transmission
    udp_sock = socket(AF_INET, SOCK_DGRAM, 0);
    if (udp_sock < 0) {
        perror("Failed to create UDP socket");
        cleanup();
        return EXIT_FAILURE;
    }
    
    // Start UDP control listener
    pthread_create(&udp_listener_thread, NULL, udp_control_listener, NULL);
    
    printf("System ready. Send START/STOP commands to port %d\n", UDP_CONTROL_PORT);
    printf("Press Ctrl+C to exit\n");
    
    while (running) {
        sleep(1);
    }
    
    cleanup();
    return 0;
} 
