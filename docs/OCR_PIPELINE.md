# OCR pipeline và Quality Assurance

Pass 1 chạy PP-OCRv5 trên ảnh gốc/deskew. Vùng dưới ngưỡng medium được crop có padding; Pass 2 grayscale + contrast + median + threshold rồi chạy Paddle lại. Pass 3 dùng Tesseract độc lập nếu bật. Tối đa mặc định ba attempt/vùng.

Mọi attempt lưu provider/model/version, config, raw text, confidence nếu có, polygon, thời gian và image reference. Candidate không ghi đè nhau. `OCRComparisonService` giữ NFC, align ký tự, Levenshtein, số, đơn vị, dấu Việt và Hán tự; đồng thuận không được gọi là accuracy.

Coverage dùng adaptive threshold + connected components độc lập với OCR để gợi ý vùng mực chưa phủ. Đây chỉ là cảnh báo vì hình minh họa/đường kẻ có thể tạo false positive. Critical fields (liều, đơn vị, phủ định, huyệt, thuật ngữ) phải được người xem ảnh nguồn xác minh.

State machine: `RAW -> VALIDATING -> NEEDS_RETRY|NEEDS_REVIEW|UNCERTAIN`; lượt một đưa sang `NEEDS_SECOND_REVIEW`, người khác mới đưa `VERIFIED`. Ký tự không đọc được giữ candidate/ảnh/tọa độ và `UNCERTAIN`; không dùng LLM điền.

