import os
from datetime import datetime
import zipfile
import cv2
from pubsub import pub
from event_bus import (
    TOPIC_RAW_FRAME,
    TOPIC_CAM1_DETECTED_FRAME,
    TOPIC_VISION_MODE,
    TOPIC_SAVE_IMAGE,
    TOPIC_IMAGE_COUNT,
    TOPIC_EXPORT_ZIP,
    TOPIC_EXPORT_DONE,
    TOPIC_TOGGLE_DETECT,
    TOPIC_DETECT_STATE,
)

# ตั้งค่าโมเดล YOLO11 และพารามิเตอร์การตรวจจับ
YOLO_MODEL_PATH = "best.pt"
CONF_THRESHOLD = 0.60         # ค่าความมั่นใจขั้นต่ำ (0.0 - 1.0)
IMG_SIZE = 640                # ขนาดภาพตอนทำ inference


class VisionNode:
    def __init__(self, save_dir="dataset_cam1", model_path=YOLO_MODEL_PATH):
        self.mode = "collect"          # "collect" | "detect"
        self.detecting = False         # สถานะปุ่ม Detecting ในโหมดตรวจจับก๊าซ
        self.save_dir = save_dir
        self.model_path = model_path
        self.latest_cam1_frame = None
        self.saved_files = []
        self.yolo_model = None

        os.makedirs(self.save_dir, exist_ok=True)
        self._load_existing_images()
        self._init_yolo_model()

        pub.subscribe(self.on_cam1_frame, TOPIC_RAW_FRAME)
        pub.subscribe(self.on_set_mode, TOPIC_VISION_MODE)
        pub.subscribe(self.on_save_image, TOPIC_SAVE_IMAGE)
        pub.subscribe(self.on_export_zip, TOPIC_EXPORT_ZIP)
        pub.subscribe(self.on_toggle_detect, TOPIC_TOGGLE_DETECT)

        print(f"[Vision Node] Initialized in '{self.mode}' mode (Cam1 Pan/Tilt T F G H). Saved count: {len(self.saved_files)}")

    def _load_existing_images(self):
        valid_exts = (".jpg", ".jpeg", ".png")
        files = [
            os.path.join(self.save_dir, f)
            for f in sorted(os.listdir(self.save_dir))
            if f.lower().endswith(valid_exts)
        ]
        self.saved_files = files

    def _init_yolo_model(self):
        if os.path.exists(self.model_path):
            try:
                from ultralytics import YOLO
                self.yolo_model = YOLO(self.model_path)
                print(f"[Vision Node] Loaded YOLO11 model from '{self.model_path}'")
            except Exception as e:
                self.yolo_model = None
                print(f"[Vision Node Warning] Cannot load YOLO11 model: {e}")
        else:
            self.yolo_model = None
            print(f"[Vision Node] YOLO11 model file '{self.model_path}' not found yet (Data collection ready).")

    def on_set_mode(self, mode):
        if mode in ("collect", "detect"):
            self.mode = mode
            if self.mode == "collect":
                self.detecting = False
                pub.sendMessage(TOPIC_DETECT_STATE, active=False)
                pub.sendMessage(TOPIC_IMAGE_COUNT, count=len(self.saved_files))
            print(f"[Vision Node] Switched mode to: {self.mode}")

    def on_toggle_detect(self, active=None):
        if self.mode != "detect":
            return
        if active is None:
            self.detecting = not self.detecting
        else:
            self.detecting = bool(active)
        pub.sendMessage(TOPIC_DETECT_STATE, active=self.detecting)
        print(f"[Vision Node] Detecting active: {self.detecting}")

    def on_cam1_frame(self, frame):
        if frame is None:
            return

        self.latest_cam1_frame = frame.copy()

        if self.mode == "detect" and self.detecting:
            annotated = self._run_yolo11_inference(frame.copy())
            pub.sendMessage(TOPIC_CAM1_DETECTED_FRAME, frame=annotated)
        else:
            display_frame = frame.copy()
            if self.mode == "detect":
                cv2.putText(
                    display_frame,
                    "CAM1 (T F G H) - GAS DETECTION READY",
                    (12, 28),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.62,
                    (0, 255, 255),
                    2,
                )
            pub.sendMessage(TOPIC_CAM1_DETECTED_FRAME, frame=display_frame)

    def _run_yolo11_inference(self, frame):
        """
        รันโมเดล YOLO11 บน Camera 1 เพื่อตรวจจับก๊าซ พร้อมวาดกรอบ (Bounding Box) และค่าความมั่นใจ (Confidence)
        """
        if self.yolo_model is not None:
            results = self.yolo_model(
                frame,
                imgsz=IMG_SIZE,
                conf=CONF_THRESHOLD,
                verbose=False,
            )
            for r in results:
                boxes = r.boxes
                if boxes is None:
                    continue
                for box in boxes:
                    x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
                    conf = float(box.conf[0].item())
                    cls_id = int(box.cls[0].item())
                    cls_name = r.names.get(cls_id, "gas")

                    label = f"{cls_name} {conf * 100:.1f}%"
                    cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 0, 255), 2)

                    (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
                    cv2.rectangle(frame, (x1, max(0, y1 - th - 10)), (x1 + tw + 6, y1), (0, 0, 255), -1)
                    cv2.putText(
                        frame,
                        label,
                        (x1 + 3, max(14, y1 - 5)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.6,
                        (255, 255, 255),
                        2,
                    )
        else:
            cv2.rectangle(frame, (10, 10), (500, 62), (25, 25, 25), -1)
            cv2.putText(
                frame,
                "CAM1 DETECTING (Waiting for YOLO11 model file)",
                (18, 34),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.62,
                (0, 165, 255),
                2,
            )
            cv2.putText(
                frame,
                f"Model path: {self.model_path}",
                (18, 54),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (200, 200, 200),
                1,
            )

        return frame

    def on_save_image(self):
        if self.mode != "collect":
            return
        if self.latest_cam1_frame is None:
            print("[Vision Node Warning] No Camera 1 frame available to save.")
            return

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        filename = f"cam1_{timestamp}.jpg"
        filepath = os.path.join(self.save_dir, filename)

        success = cv2.imwrite(filepath, self.latest_cam1_frame)
        if success:
            self.saved_files.append(filepath)
            pub.sendMessage(TOPIC_IMAGE_COUNT, count=len(self.saved_files))
            print(f"[Vision Node] Saved Cam1 image #{len(self.saved_files)}: {filepath}")
        else:
            print(f"[Vision Node Error] Failed to save image: {filepath}")

    def on_export_zip(self, zip_path=None):
        if not self.saved_files:
            pub.sendMessage(TOPIC_EXPORT_DONE, success=False, message="ยังไม่มีรูปที่เซฟไว้สำหรับ Export")
            return

        if not zip_path:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            zip_path = os.path.join(os.getcwd(), f"cam1_dataset_{stamp}.zip")

        try:
            valid_count = 0
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for path in self.saved_files:
                    if os.path.exists(path):
                        zf.write(path, arcname=os.path.basename(path))
                        valid_count += 1

            if valid_count == 0:
                pub.sendMessage(TOPIC_EXPORT_DONE, success=False, message="ไม่พบไฟล์รูปภาพบนดิสก์")
                return

            pub.sendMessage(
                TOPIC_EXPORT_DONE,
                success=True,
                message=f"Export สำเร็จ ({valid_count} รูป) -> {zip_path}",
            )
            print(f"[Vision Node] Exported {valid_count} images to {zip_path}")
        except Exception as e:
            pub.sendMessage(TOPIC_EXPORT_DONE, success=False, message=f"Export ล้มเหลว: {e}")
            print(f"[Vision Node Export Error] {e}")