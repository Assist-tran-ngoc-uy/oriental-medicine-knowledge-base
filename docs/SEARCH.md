# Tìm kiếm

Keyword search truy PostgreSQL content đã verified. Hybrid search gửi query embedding cho embedding worker, lấy dense/sparse Top 20 và RRF trong Qdrant, sau đó fetch/kiểm lại chunk verified từ PostgreSQL. Điểm là retrieval rank score, không phải xác suất đúng.

Filter hỗ trợ book, language và content type. Kết quả giữ page range; endpoint chunk sources trả line, polygon và offsets để highlight ảnh.

