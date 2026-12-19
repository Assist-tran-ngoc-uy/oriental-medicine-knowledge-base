# Kiểm thử

Test core dùng provider giả và SQLite; test `model` dùng model/binary thật; test `integration` cần PostgreSQL/Redis/Qdrant. Các regression QA bao phủ confidence cao nhưng sai, mất dòng/số thập phân/đơn vị/phủ định, model đồng thuận sai, disagreement, mixed Hán-Việt, state transition, stale vector, gate và rebuild từ PostgreSQL.

Metric thật: CER, WER, numeric/terminology accuracy chỉ tính với Ground Truth. Tập khóa yêu cầu tối thiểu 8 calibration + 12 evaluation; evaluation không dùng chọn preprocessing/model.

