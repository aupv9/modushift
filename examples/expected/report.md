# Báo cáo ModuShift

- Số file: 5
- Số file lỗi: 0
- Số module: 3
- Số endpoint: 2
- Module rỗng: không có
- Phiên bản: core 0.1.0, luật 0.1.0, analyzer `python-fastapi` 0.1.0
- Fingerprint: `98b137938a728026fe2e48b01a01d3723820bb65d503fe92b97f01ff0e68f60e`

## Thứ tự khảo sát

1. `notify`

## Trạng thái module

| Module | Trạng thái |
|---|---|
| `inventory` | REVIEW |
| `notify` | CANDIDATE |
| `orders` | REVIEW |

## Phát hiện

### R04 · REVIEW · `orders->inventory`

- Module: `inventory`, `orders`
- Lý do: Session được truyền sang module khác bên trong khối transaction. Chưa xác minh hai bên có cùng commit hay không.
- Việc cần làm: Kiểm tra callee có dùng session đó và có commit riêng hay không, rồi xác định cách hoàn tác.
- Bằng chứng:
  - `orders/router.py:14` TX_PASS `orders` → `inventory` (`reserve`)

## Dữ kiện

- `inventory/service.py:7` WRITE `inventory` → `stock` (`update`)
- `notify/router.py:6` ENDPOINT `notify` → `POST` (`send_notification`)
- `orders/router.py:10` ENDPOINT `orders` → `POST` (`create_order`)
- `orders/router.py:13` WRITE `orders` → `orders` (`add`)
- `orders/router.py:14` CALL `orders` → `inventory` (`reserve`)
- `orders/router.py:14` TX_PASS `orders` → `inventory` (`reserve`)

## Giới hạn

Kết quả dựa trên phân tích tĩnh. Công cụ không theo dõi callback, re-export, quan hệ ORM, SQL thô, chuỗi `.where()`, session qua thuộc tính đối tượng, relative import và dependency injection lúc chạy. `CANDIDATE` chỉ có nghĩa là chưa phát hiện trở ngại trong phạm vi hỗ trợ.
