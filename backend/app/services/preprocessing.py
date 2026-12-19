from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class PreprocessingConfig:
    grayscale: bool = True
    deskew: bool = True
    denoise: bool = False
    clahe: bool = False
    adaptive_threshold: bool = False


def preprocess_image(
    source: Path, destination: Path, config: PreprocessingConfig
) -> dict[str, object]:
    import cv2
    import numpy as np

    image = cv2.imread(str(source), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Không đọc được ảnh đầu vào")
    result = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if config.grayscale else image
    angle = 0.0
    if config.deskew:
        gray = result if result.ndim == 2 else cv2.cvtColor(result, cv2.COLOR_BGR2GRAY)
        coordinates = np.column_stack(np.where(gray < 245))
        if coordinates.size:
            raw_angle = cv2.minAreaRect(coordinates[:, ::-1].astype(np.float32))[-1]
            angle = -(90 + raw_angle) if raw_angle < -45 else -raw_angle
            if abs(angle) <= 15:
                height, width = result.shape[:2]
                matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
                result = cv2.warpAffine(
                    result, matrix, (width, height), flags=cv2.INTER_CUBIC, borderValue=255
                )
            else:
                angle = 0.0
    if config.denoise:
        result = cv2.fastNlMeansDenoising(result, None, 7, 7, 21)
    if config.clahe:
        result = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(result)
    if config.adaptive_threshold:
        result = cv2.adaptiveThreshold(
            result, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(destination), result):
        raise OSError("Không ghi được ảnh đã tiền xử lý")
    return {"config": asdict(config), "deskew_angle": angle}
