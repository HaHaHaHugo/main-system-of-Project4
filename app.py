import sys
from PyQt6.QtWidgets import QApplication

from n1_main import MainNode
from n2_vision import VisionNode
from n3_PID import PIDNode
from n4_UI import RobotDashboard


def main():
    app = QApplication(sys.argv)

    vision_node = VisionNode()
    pid_node = PIDNode()
    ui_node = RobotDashboard()
    main_node = MainNode()

    ui_node.show()
    sys.exit(app.exec())


if __name__ == '__main__':
    main()