from pubsub import pub

# Topic กล้องและระบบขับเคลื่อน
TOPIC_RAW_FRAME = "camera.raw_frame"             # กล้อง 1 (Save Data, ตรวจจับก๊าซ, Pan/Tilt ด้วย T F G H)
TOPIC_CAM1_DETECTED_FRAME = "camera1.detected"   # ภาพ Camera 1 ที่ผ่านโหมดตรวจจับ/สถานะ
TOPIC_CAM2_RAW_FRAME = "camera2.raw_frame"       # กล้อง 2 (กล้องหน้าหุ่น ดูทางตอนเดินด้วย W A S D)
TOPIC_RPM_DATA = "robot.rpm"
TOPIC_RAW_RPM_DATA = "robot.raw_rpm"
TOPIC_PID_OUTPUT = "pid.output"
TOPIC_CMD_SEND = "robot.cmd"
TOPIC_SERVO_CMD = "robot.servo"

# Topic สำหรับโหมดเก็บ Data และโหมดตรวจจับก๊าซ (YOLO11)
TOPIC_VISION_MODE = "vision.mode"                # "collect" หรือ "detect"
TOPIC_SAVE_IMAGE = "vision.save_image"           # สั่งเซฟภาพปัจจุบันจาก Camera 1
TOPIC_IMAGE_COUNT = "vision.image_count"         # ส่งจำนวนรูปที่เซฟแล้วกลับไปให้ UI
TOPIC_EXPORT_ZIP = "vision.export_zip"           # สั่งบีบอัดรูปทั้งหมดเป็นไฟล์ .zip
TOPIC_EXPORT_DONE = "vision.export_done"         # แจ้งผลหลัง Export .zip
TOPIC_TOGGLE_DETECT = "vision.toggle_detect"     # เปิด/ปิดการทำงานของปุ่ม Detecting
TOPIC_DETECT_STATE = "vision.detect_state"       # แจ้งสถานะว่ากำลัง Detecting อยู่หรือไม่