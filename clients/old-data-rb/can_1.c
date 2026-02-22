#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/mman.h>
#include <linux/can.h>
#include <linux/can/raw.h>

#define CAN_DEVICE "/dev/can0"

int main() {
    // Open CAN device
    int can_fd = open(CAN_DEVICE, O_RDWR);
    if (can_fd == -1) {
        perror("Failed to open CAN device");
        return EXIT_FAILURE;
    }

    // Set CAN filter (optional)
    struct can_filter filter;
    filter.can_id   = 0x123;  // CAN ID to filter
    filter.can_mask = CAN_SFF_MASK;  // Filter mask (allow all bits)
    setsockopt(can_fd, SOL_CAN_RAW, CAN_RAW_FILTER, &filter, sizeof(filter));

    // Configure CAN bus bitrate (optional)
    struct can_bittiming bt;
    bt.bitrate     = 500000;  // Set the desired bitrate
    bt.sample_point = 0.875;  // Set the sample point (optional)
    bt.prop_seg    = 3;       // Set propagation segment (optional)
    bt.phase_seg1  = 8;       // Set phase segment 1 (optional)
    bt.phase_seg2  = 4;       // Set phase segment 2 (optional)
    bt.sjw         = 1;       // Set synchronization jump width (optional)
    ioctl(can_fd, CAN_RAW_SET_BITTIMING, &bt);

    // Start receiving CAN messages
    struct can_frame frame;
    while (1) {
        int nbytes = read(can_fd, &frame, sizeof(frame));
        if (nbytes > 0) {
            // Process received CAN message
            printf("Received CAN message: ID=0x%X, DLC=%d, Data=", frame.can_id, frame.can_dlc);
            for (int i = 0; i < frame.can_dlc; i++) {
                printf("%02X ", frame.data[i]);
            }
            printf("\n");
        }
    }

    // Close CAN device
    close(can_fd);

    return EXIT_SUCCESS;
}
