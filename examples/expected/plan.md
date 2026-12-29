# Kế hoạch cho module `inventory`

**Bắt buộc review thủ công trước khi extraction.** Kế hoạch này không tạo patch và không sửa mã nguồn.

- Trạng thái: REVIEW
- Module gọi tới: `orders`
- Module được gọi: không có
- Bảng đọc: không có
- Bảng ghi: `stock`
- Fingerprint chép từ báo cáo, chưa đối chiếu với mã nguồn: `98b137938a728026fe2e48b01a01d3723820bb65d503fe92b97f01ff0e68f60e`

## Các bước

1. **CONFIRM_BOUNDARY:** Xác nhận ranh giới module và mục đích tách.
2. **TRACE_TRANSACTION:** Kiểm tra callee, thời điểm commit và cách bù trừ.
3. **RESCAN:** Quét lại sau khi xử lý các mục trên.

## Kiểm thử

- **CHARACTERIZATION:** Ghi lại hành vi hiện tại ở happy path, khi lỗi và khi retry.
- **ROLLBACK:** Gây lỗi sau bước thứ hai rồi so trạng thái hai bảng.

## Phát hiện liên quan

### R04 · REVIEW · `orders->inventory`

- Module: `inventory`, `orders`
- Lý do: Session được truyền sang module khác bên trong khối transaction. Chưa xác minh hai bên có cùng commit hay không.
- Việc cần làm: Kiểm tra callee có dùng session đó và có commit riêng hay không, rồi xác định cách hoàn tác.
- Bằng chứng:
  - `orders/router.py:14` TX_PASS `orders` → `inventory` (`reserve`)

## Giới hạn

Kết quả dựa trên phân tích tĩnh. Công cụ không theo dõi callback, re-export, quan hệ ORM, SQL thô, chuỗi `.where()`, session qua thuộc tính đối tượng, relative import và dependency injection lúc chạy. `CANDIDATE` chỉ có nghĩa là chưa phát hiện trở ngại trong phạm vi hỗ trợ.
