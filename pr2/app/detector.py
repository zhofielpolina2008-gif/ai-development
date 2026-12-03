from functools import lru_cache
from io import BytesIO
from time import perf_counter
from threading import Lock

from PIL import Image
from ultralytics import YOLO

WEIGHTS = "yolov8n.pt"
DEFAULT_CONFIDENCE = 0.25

model_lock = Lock()

class DetectionError(Exception):
    def __init__(self, message, status_code=500):
        super().init(message)
        self.status_code = status_code

@lru_cache(maxsize=1)
def load_model():
    try:
        return YOLO(WEIGHTS)
    except Exception as error:
        raise DetectionError(
            "Не вдалося завантажити модель", 503
        ) from error

def detect(image_bytes: bytes, confidence: float = DEFAULT_CONFIDENCE):
    if not image_bytes:
        raise DetectionError("Файл порожній", 400)

    if not 0 <= confidence <= 1:
        raise DetectionError(
            "Некоректний поріг упевненості", 400
        )

    try:
        with Image.open(BytesIO(image_bytes)) as source:
            image = source.convert("RGB")
    except Exception as error:
        raise DetectionError(
            "Файл не є коректним зображенням", 400
        ) from error

    try:
        with model_lock:
            model = load_model()

            start = perf_counter()

            results = model.predict(
                source=image,
                conf=confidence,
                device="cpu",
                verbose=False
            )

            elapsed = (perf_counter() - start) * 1000

        objects = []

        for result in results:
            for box in result.boxes:
                class_id = int(box.cls.item())
                score = float(box.conf.item())

                if score < confidence:
                    continue

                coordinates = box.xyxy[0].tolist()

                objects.append({
                    "class": result.names[class_id],
                    "confidence": round(score, 4),
                    "bbox": [
                        round(value, 2)
                        for value in coordinates
                    ]
                })

        return {
            "count": len(objects),
            "inference_ms": round(elapsed, 2),
            "confidence_threshold": confidence,
            "objects": objects
        }

    except DetectionError:
        raise

    except Exception as error:
        raise DetectionError(
            "Помилка виконання детекції", 500
        ) from error