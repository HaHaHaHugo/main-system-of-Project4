import socket
import struct
import threading
import time
import numpy as np
import cv2
from pubsub import pub
from event_bus import (
    TOPIC_RAW_FRAME,
    TOPIC_CAM2_RAW_FRAME,
    TOPIC_RPM_DATA,
    TOPIC_RAW_RPM_DATA,
    TOPIC_CMD_SEND,
    TOPIC_PID_OUTPUT,
    TOPIC_SERVO_CMD,
)

PI_IP = '192.168.137.209'
CMD_PORT = 5000
CAM1_PORT = 5001
CAM2_PORT = 5002


class MainNode:
    def __init__(self):
        self.running = True
        self.cmd_socket = None
        self.socket_lock = threading.Lock()

        pub.subscribe(self.send_command, TOPIC_CMD_SEND)
        pub.subscribe(self.send_pid_to_hardware, TOPIC_PID_OUTPUT)
        pub.subscribe(self.send_servo_to_hardware, TOPIC_SERVO_CMD)

        self.t_cmd = threading.Thread(target=self.cmd_and_rpm_thread, daemon=True)
        self.t_cam1 = threading.Thread(
            target=self._video_receive_loop,
            args=(CAM1_PORT, TOPIC_RAW_FRAME, "Cam1"),
            daemon=True,
        )
        self.t_cam2 = threading.Thread(
            target=self._video_receive_loop,
            args=(CAM2_PORT, TOPIC_CAM2_RAW_FRAME, "Cam2"),
            daemon=True,
        )

        self.connect_sockets()
        self.t_cmd.start()
        self.t_cam1.start()
        self.t_cam2.start()
        print("[Node 1 Main] Network Sockets Connected & Threading Started")

    def connect_sockets(self):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(3.0)
            sock.connect((PI_IP, CMD_PORT))
            sock.settimeout(None)
            with self.socket_lock:
                self.cmd_socket = sock
            print(f"[Node 1 Main] Control System connected (Port {CMD_PORT})")
        except Exception as e:
            with self.socket_lock:
                self.cmd_socket = None
            print(f"[Node 1 Main Warning] Control System not ready (Port {CMD_PORT}): {e}")

    def _raw_send(self, payload_str):
        with self.socket_lock:
            sock = self.cmd_socket
        if not sock:
            return False
        try:
            sock.sendall(payload_str.encode('utf-8'))
            return True
        except Exception as e:
            print(f"[Node 1 Main Send Error] {e}")
            return False

    def cmd_and_rpm_thread(self):
        buffer = ""
        while self.running:
            with self.socket_lock:
                sock = self.cmd_socket

            if sock:
                try:
                    data = sock.recv(1024).decode('utf-8', errors='ignore')
                    if not data:
                        break
                    buffer += data
                    while '\n' in buffer:
                        line, buffer = buffer.split('\n', 1)
                        line = line.strip()
                        parts = line.split(',')

                        if len(parts) == 5:
                            try:
                                raw_m1 = float(parts[0])
                                raw_m2 = float(parts[1])
                                raw_m3 = float(parts[2])
                                raw_m4 = float(parts[3])

                                rpm_dirs = [1, -1, 1, -1]
                                m1 = raw_m1 * rpm_dirs[0]
                                m2 = raw_m2 * rpm_dirs[1]
                                m3 = raw_m3 * rpm_dirs[2]
                                m4 = raw_m4 * rpm_dirs[3]

                                pub.sendMessage(TOPIC_RPM_DATA, rpm_list=[m1, m2, m3, m4])
                                pub.sendMessage(TOPIC_RAW_RPM_DATA, raw_rpm_list=[raw_m1, raw_m2, raw_m3, raw_m4])
                            except ValueError:
                                pass
                except Exception:
                    break
            time.sleep(0.005)

    def _video_receive_loop(self, port, topic_name, label):
        cam_socket = None
        try:
            cam_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            cam_socket.connect((PI_IP, port))
            print(f"[Node 1 Main] Connected to {label} Stream (Port {port})")

            data = b""
            payload_size = struct.calcsize(">L")

            while self.running:
                while len(data) < payload_size:
                    packet = cam_socket.recv(4096)
                    if not packet:
                        return
                    data += packet

                packed_msg_size = data[:payload_size]
                data = data[payload_size:]
                msg_size = struct.unpack(">L", packed_msg_size)[0]

                while len(data) < msg_size:
                    data += cam_socket.recv(4096)

                frame_data = data[:msg_size]
                data = data[msg_size:]

                frame = cv2.imdecode(np.frombuffer(frame_data, dtype=np.uint8), cv2.IMREAD_COLOR)
                if frame is not None:
                    pub.sendMessage(topic_name, frame=frame)

        except Exception as e:
            print(f"[Node 1 Main {label} Error] {e}")
        finally:
            if cam_socket is not None:
                cam_socket.close()

    def send_command(self, cmd):
        cmd_str = cmd if cmd.endswith('\n') else f"{cmd}\n"
        self._raw_send(cmd_str)

    def send_pid_to_hardware(self, pwm):
        cmd_str = f"PWM,{pwm[0]},{pwm[1]},{pwm[2]},{pwm[3]}\n"
        self._raw_send(cmd_str)

    def send_servo_to_hardware(self, cmd):
        cmd_str = f"SRV,{cmd}\n"
        self._raw_send(cmd_str)

    def stop(self):
        self.running = False
        with self.socket_lock:
            if self.cmd_socket:
                try:
                    self.cmd_socket.close()
                except Exception:
                    pass
                self.cmd_socket = None