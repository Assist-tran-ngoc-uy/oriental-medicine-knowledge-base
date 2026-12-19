# Chiến lược chunking

Strategy được chọn theo `BookType`: kinh điển, từ điển, dược liệu, bài thuốc, châm cứu, y án hoặc semantic fallback. Ranh giới trang không phải ranh giới chunk. Hỏi/đáp và dòng thành phần-liều lượng được giữ cùng ngữ cảnh khi rule nhận diện được.

Mỗi chunk lưu content hash, version, page range, liên kết trước/sau và `chunk_sources` tới line/offset/polygon. Chỉ dòng OCR current + verified được lấy. Nếu source/critical field không qua gate, chunk chuyển `NEEDS_REVIEW` và không xuất bản/index.

