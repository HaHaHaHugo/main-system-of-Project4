import os
from datetime import datetime
import cv2
import pyqtgraph as pg
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QLabel,
    QVBoxLayout, QHBoxLayout, QPushButton, QGridLayout,
    QFileDialog, QMessageBox
)
from PyQt6.QtGui import QImage, QPixmap, QFont
from PyQt6.QtCore import pyqtSignal, QObject, Qt, QTimer
from pubsub import pub
from event_bus import (
    TOPIC_CAM1_DETECTED_FRAME,
    TOPIC_CAM2_RAW_FRAME,
    TOPIC_RPM_DATA,
    TOPIC_RAW_RPM_DATA,
    TOPIC_CMD_SEND,
    TOPIC_SERVO_CMD,
    TOPIC_VISION_MODE,
    TOPIC_SAVE_IMAGE,
    TOPIC_IMAGE_COUNT,
    TOPIC_EXPORT_ZIP,
    TOPIC_EXPORT_DONE,
    TOPIC_TOGGLE_DETECT,
    TOPIC_DETECT_STATE,
)


class Communicate(QObject):
    cam1_signal = pyqtSignal(object)
    cam2_signal = pyqtSignal(object)
    rpm_signal = pyqtSignal(list)
    raw_rpm_signal = pyqtSignal(list)
    image_count_signal = pyqtSignal(int)
    export_done_signal = pyqtSignal(bool, str)
    detect_state_signal = pyqtSignal(bool)


class RobotDashboard(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Robot Control Center & Gas Data / Detection")
        self.resize(1220, 800)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.current_mode = "collect"  # "collect" | "detect"
        self.is_detecting = False

        self.comm = Communicate()
        self.comm.cam1_signal.connect(self.update_cam1)
        self.comm.cam2_signal.connect(self.update_cam2)
        self.comm.rpm_signal.connect(self.update_graph_adj)
        self.comm.image_count_signal.connect(self.update_image_count)
        self.comm.export_done_signal.connect(self.on_export_done)
        self.comm.detect_state_signal.connect(self.update_detect_button_style)

        pub.subscribe(self.on_cam1_frame, TOPIC_CAM1_DETECTED_FRAME)
        pub.subscribe(self.on_cam2_frame, TOPIC_CAM2_RAW_FRAME)
        pub.subscribe(self.on_rpm, TOPIC_RPM_DATA)
        pub.subscribe(self.on_raw_rpm, TOPIC_RAW_RPM_DATA)
        pub.subscribe(self.on_image_count, TOPIC_IMAGE_COUNT)
        pub.subscribe(self.on_export_done_pub, TOPIC_EXPORT_DONE)
        pub.subscribe(self.on_detect_state_pub, TOPIC_DETECT_STATE)

        # ตัวแปรและ Timer สำหรับการกดค้างปุ่ม Servo (T, F, G, H) ของกล้อง 1
        self.active_servo_char = None
        self.servo_hold_timer = QTimer(self)
        self.servo_hold_timer.setInterval(80)
        self.servo_hold_timer.timeout.connect(self._on_servo_hold_tick)

        self.init_ui()
        pub.sendMessage(TOPIC_VISION_MODE, mode=self.current_mode)

    def init_ui(self):
        main_layout = QGridLayout()
        main_layout.setSpacing(10)

        # ---------------------------------------------------------
        # Row 0: Camera 2 (กล้องหน้าหุ่น W A S D) | Camera 1 (Pan/Tilt T F G H, Save/Detect)
        # ---------------------------------------------------------
        cam2_layout = QVBoxLayout()
        self.cam2_label = QLabel("camera2 (front - W A S D)")
        self.cam2_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cam2_label.setStyleSheet("background-color: #111; color: white; border: 2px solid black;")
        self.cam2_label.setFixedSize(520, 350)
        cam2_layout.addWidget(self.cam2_label)
        main_layout.addLayout(cam2_layout, 0, 0)

        cam1_layout = QVBoxLayout()
        self.cam1_label = QLabel("camera1 (Pan/Tilt T F G H - Save/Detect)")
        self.cam1_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cam1_label.setStyleSheet("background-color: #111; color: white; border: 2px solid black;")
        self.cam1_label.setFixedSize(520, 350)
        cam1_layout.addWidget(self.cam1_label)
        main_layout.addLayout(cam1_layout, 0, 1)

        # ---------------------------------------------------------
        # Row 1: W A S D (move robot) | T F G H (move cam1)
        # ---------------------------------------------------------
        self.status_label = QLabel("W A S D (move robot)")
        self.status_label.setFont(QFont("Arial", 14, QFont.Weight.Bold))
        main_layout.addWidget(self.status_label, 1, 0, Qt.AlignmentFlag.AlignLeft)

        self.servo_hint_label = QLabel("T F G H  (move cam1)")
        self.servo_hint_label.setFont(QFont("Arial", 14, QFont.Weight.Bold))
        main_layout.addWidget(self.servo_hint_label, 1, 1, Qt.AlignmentFlag.AlignLeft)

        # ---------------------------------------------------------
        # Row 2 & 3 Left: PID graph + RPM Text
        # ---------------------------------------------------------
        left_bottom_layout = QVBoxLayout()
        self.graph_widget = pg.PlotWidget(title="PID graph")
        self.graph_widget.addLegend(offset=(10, 10))
        self.graph_widget.showGrid(x=True, y=True)
        self.graph_widget.setFixedSize(520, 290)

        self.curve_m1_adj = self.graph_widget.plot(pen=pg.mkPen((255, 0, 0, 255), width=2), name="M1 (Adj)")
        self.curve_m2_adj = self.graph_widget.plot(pen=pg.mkPen((255, 255, 0, 255), width=2), name="M2 (Adj)")
        self.curve_m3_adj = self.graph_widget.plot(pen=pg.mkPen((0, 255, 0, 255), width=2), name="M3 (Adj)")
        self.curve_m4_adj = self.graph_widget.plot(pen=pg.mkPen((0, 255, 255, 255), width=2), name="M4 (Adj)")

        self.m1_adj, self.m2_adj, self.m3_adj, self.m4_adj = [], [], [], []
        left_bottom_layout.addWidget(self.graph_widget)

        self.rpm_text_label = QLabel("RPM: M1=0.0  M2=0.0  M3=0.0  M4=0.0")
        self.rpm_text_label.setFont(QFont("Arial", 11))
        left_bottom_layout.addWidget(self.rpm_text_label)
        main_layout.addLayout(left_bottom_layout, 2, 0)

        # ---------------------------------------------------------
        # Row 2 Right: ช่องจำนวนรูป + ปุ่ม SAVE / EXPORT / สลับโหมด / Detecting
        # ---------------------------------------------------------
        right_panel_layout = QHBoxLayout()
        right_panel_layout.setSpacing(20)

        self.count_label = QLabel("จำนวนรูป\n0")
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.count_label.setFont(QFont("Arial", 16, QFont.Weight.Bold))
        self.count_label.setStyleSheet(
            "background-color: white; color: black; border: 3px solid black; border-radius: 6px;"
        )
        self.count_label.setFixedSize(160, 110)
        right_panel_layout.addWidget(self.count_label, alignment=Qt.AlignmentFlag.AlignTop)

        buttons_layout = QVBoxLayout()
        buttons_layout.setSpacing(12)

        btn_style = (
            "QPushButton {"
            "  background-color: white; color: black;"
            "  border: 3px solid black; border-radius: 14px;"
            "  font-size: 16px; font-weight: bold; padding: 10px 24px;"
            "}"
            "QPushButton:hover { background-color: #efefef; }"
            "QPushButton:pressed { background-color: #dcdcdc; }"
        )

        self.btn_save = QPushButton("SAVE")
        self.btn_save.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_save.setStyleSheet(btn_style)
        self.btn_save.setFixedSize(170, 52)
        self.btn_save.clicked.connect(self.on_click_save)

        self.btn_export = QPushButton("EXPORT")
        self.btn_export.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_export.setStyleSheet(btn_style)
        self.btn_export.setFixedSize(170, 52)
        self.btn_export.clicked.connect(self.on_click_export)

        self.btn_detecting = QPushButton("Detecting")
        self.btn_detecting.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_detecting.setStyleSheet(btn_style)
        self.btn_detecting.setFixedSize(170, 64)
        self.btn_detecting.clicked.connect(self.on_click_detecting)
        self.btn_detecting.hide()

        self.btn_mode = QPushButton("โหมด: เก็บ Data")
        self.btn_mode.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_mode.setStyleSheet(
            "QPushButton {"
            "  background-color: #e8f4ff; color: #003366;"
            "  border: 2px solid #003366; border-radius: 10px;"
            "  font-size: 14px; font-weight: bold; padding: 8px 14px;"
            "}"
            "QPushButton:hover { background-color: #d0e8ff; }"
        )
        self.btn_mode.setFixedSize(170, 44)
        self.btn_mode.clicked.connect(self.on_click_switch_mode)

        buttons_layout.addWidget(self.btn_save)
        buttons_layout.addWidget(self.btn_export)
        buttons_layout.addWidget(self.btn_detecting)
        buttons_layout.addWidget(self.btn_mode)
        buttons_layout.addStretch()

        right_panel_layout.addLayout(buttons_layout)
        right_panel_layout.addStretch()

        right_container = QWidget()
        right_container.setLayout(right_panel_layout)
        main_layout.addWidget(right_container, 2, 1)

        container = QWidget()
        container.setLayout(main_layout)
        self.setCentralWidget(container)

    def on_click_switch_mode(self):
        if self.current_mode == "collect":
            self.current_mode = "detect"
            self.btn_mode.setText("โหมด: ตรวจจับก๊าซ")
            self.count_label.hide()
            self.btn_save.hide()
            self.btn_export.hide()
            self.btn_detecting.show()
            self.update_detect_button_style(False)
        else:
            self.current_mode = "collect"
            self.is_detecting = False
            self.btn_mode.setText("โหมด: เก็บ Data")
            self.btn_detecting.hide()
            self.count_label.show()
            self.btn_save.show()
            self.btn_export.show()

        pub.sendMessage(TOPIC_VISION_MODE, mode=self.current_mode)
        self.setFocus()

    def on_click_save(self):
        pub.sendMessage(TOPIC_SAVE_IMAGE)
        self.setFocus()

    def on_click_export(self):
        default_name = f"cam1_dataset_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
        zip_path, _ = QFileDialog.getSaveFileName(
            self,
            "บันทึกไฟล์ ZIP สำหรับ Dataset (Camera 1)",
            os.path.join(os.getcwd(), default_name),
            "ZIP Archive (*.zip)",
        )
        if zip_path:
            pub.sendMessage(TOPIC_EXPORT_ZIP, zip_path=zip_path)
        self.setFocus()

    def on_click_detecting(self):
        pub.sendMessage(TOPIC_TOGGLE_DETECT, active=not self.is_detecting)
        self.setFocus()

    def update_detect_button_style(self, active):
        self.is_detecting = bool(active)
        if self.is_detecting:
            self.btn_detecting.setText("Detecting: ON")
            self.btn_detecting.setStyleSheet(
                "QPushButton {"
                "  background-color: #ffdddd; color: #990000;"
                "  border: 3px solid #990000; border-radius: 14px;"
                "  font-size: 16px; font-weight: bold; padding: 10px 20px;"
                "}"
            )
        else:
            self.btn_detecting.setText("Detecting")
            self.btn_detecting.setStyleSheet(
                "QPushButton {"
                "  background-color: white; color: black;"
                "  border: 3px solid black; border-radius: 14px;"
                "  font-size: 16px; font-weight: bold; padding: 10px 24px;"
                "}"
            )

    # --- Servo Hold Helpers (T, F, G, H) สำหรับกล้อง 1 ---
    def _start_servo_hold(self, servo_char):
        if self.active_servo_char != servo_char:
            self.active_servo_char = servo_char
            self.send_servo_cmd(servo_char)
            self.servo_hold_timer.start()

    def _stop_servo_hold(self, servo_char=None):
        if servo_char is None or self.active_servo_char == servo_char:
            self.servo_hold_timer.stop()
            self.active_servo_char = None

    def _on_servo_hold_tick(self):
        if self.active_servo_char is not None:
            self.send_servo_cmd(self.active_servo_char)

    def focusOutEvent(self, event):
        self._stop_servo_hold()
        super().focusOutEvent(event)

    def mousePressEvent(self, event):
        self.setFocus()
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.isAutoRepeat():
            return
        key = event.key()

        if key == Qt.Key.Key_W:
            self.send_cmd('W')
        elif key == Qt.Key.Key_A:
            self.send_cmd('A')
        elif key == Qt.Key.Key_S:
            self.send_cmd('S')
        elif key == Qt.Key.Key_D:
            self.send_cmd('D')
        elif key == Qt.Key.Key_Space:
            self.send_cmd('X')
        elif key == Qt.Key.Key_F:
            self._start_servo_hold('L')
        elif key == Qt.Key.Key_H:
            self._start_servo_hold('R')
        elif key == Qt.Key.Key_T:
            self._start_servo_hold('U')
        elif key == Qt.Key.Key_G:
            self._start_servo_hold('D')

    def keyReleaseEvent(self, event):
        if event.isAutoRepeat():
            return
        key = event.key()

        if key in (Qt.Key.Key_W, Qt.Key.Key_A, Qt.Key.Key_S, Qt.Key.Key_D):
            self.send_cmd('X')
        elif key == Qt.Key.Key_F:
            self._stop_servo_hold('L')
        elif key == Qt.Key.Key_H:
            self._stop_servo_hold('R')
        elif key == Qt.Key.Key_T:
            self._stop_servo_hold('U')
        elif key == Qt.Key.Key_G:
            self._stop_servo_hold('D')

    def send_cmd(self, cmd_char):
        pub.sendMessage(TOPIC_CMD_SEND, cmd=cmd_char)

    def send_servo_cmd(self, servo_char):
        pub.sendMessage(TOPIC_SERVO_CMD, cmd=servo_char)

    # --- PubSub Handlers ---
    def on_cam1_frame(self, frame):
        self.comm.cam1_signal.emit(frame)

    def on_cam2_frame(self, frame):
        self.comm.cam2_signal.emit(frame)

    def on_rpm(self, rpm_list):
        self.comm.rpm_signal.emit(rpm_list)

    def on_raw_rpm(self, raw_rpm_list):
        self.comm.raw_rpm_signal.emit(raw_rpm_list)

    def on_image_count(self, count):
        self.comm.image_count_signal.emit(count)

    def on_export_done_pub(self, success, message):
        self.comm.export_done_signal.emit(success, message)

    def on_detect_state_pub(self, active):
        self.comm.detect_state_signal.emit(active)

    # --- UI Updaters ---
    def _frame_to_pixmap(self, frame, w_box=520, h_box=350):
        rgb_image = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb_image.shape
        qt_img = QImage(rgb_image.data, w, h, ch * w, QImage.Format.Format_RGB888)
        return QPixmap.fromImage(qt_img).scaled(
            w_box, h_box, Qt.AspectRatioMode.KeepAspectRatio
        )

    def update_cam1(self, frame):
        if frame is not None:
            self.cam1_label.setPixmap(self._frame_to_pixmap(frame))

    def update_cam2(self, frame):
        if frame is not None:
            self.cam2_label.setPixmap(self._frame_to_pixmap(frame))

    def update_image_count(self, count):
        self.count_label.setText(f"จำนวนรูป\n{count}")

    def on_export_done(self, success, message):
        if success:
            QMessageBox.information(self, "Export สำเร็จ", message)
        else:
            QMessageBox.warning(self, "Export ไม่สำเร็จ", message)

    def update_graph_adj(self, lst):
        if len(lst) >= 4:
            self.m1_adj.append(lst[0])
            self.m2_adj.append(lst[1])
            self.m3_adj.append(lst[2])
            self.m4_adj.append(lst[3])
            if len(self.m1_adj) > 100:
                self.m1_adj.pop(0)
                self.m2_adj.pop(0)
                self.m3_adj.pop(0)
                self.m4_adj.pop(0)
            self.curve_m1_adj.setData(self.m1_adj)
            self.curve_m2_adj.setData(self.m2_adj)
            self.curve_m3_adj.setData(self.m3_adj)
            self.curve_m4_adj.setData(self.m4_adj)
            self.rpm_text_label.setText(
                f"RPM: M1={lst[0]:.1f}  M2={lst[1]:.1f}  M3={lst[2]:.1f}  M4={lst[3]:.1f}"
            )