# ModuShift

CLI phân tích tĩnh, chạy offline, giúp xác định module nào của một monolith nên xem xét tách trước và dòng code nào đang cản trở. M1 hỗ trợ FastAPI + SQLAlchemy.

**Trạng thái:** `scan` và `plan` đã chạy được theo TSD. Chưa đủ điều kiện phát hành theo PRD mục 6, xem [phần chưa đo](#chưa-đo).

## Tài liệu

- [PRD](docs/ModuShift-PRD.md): phạm vi và tiêu chí nghiệm thu
- [TDD](docs/ModuShift-TDD.md): kiến trúc và các quyết định thiết kế
- [TSD](docs/ModuShift-TSD.md): hợp đồng triển khai M1

## Bắt đầu

Cần Go ≥ 1.21 (tự tải đúng bản 1.25.14), [uv](https://docs.astral.sh/uv/) và `make`. Chạy trên Linux và macOS.

```sh
make setup      # tải dependency đã khóa
make build      # tạo bin/modushift và analyzer đi kèm ở bin/python-fastapi
mkdir -p out    # thư mục cha của --out phải có sẵn
./bin/modushift scan --root examples/pos --config examples/pos/modushift.json --out out/scan
./bin/modushift plan --report out/scan/report.json --module inventory --out out/plan
```

`--out` phải là thư mục chưa tồn tại. Có thể gọi `bin/modushift` qua symlink, nhưng không tách nó khỏi `bin/python-fastapi`. Lệnh `plan` chỉ cần binary và báo cáo.

| Exit | Mã | Ý nghĩa |
|---|---|---|
| 0 | | Thành công, kể cả khi có module BLOCKED |
| 1 | `POLICY_BLOCKER` | Có module BLOCKED và dùng `--fail-on blocker` |
| 2 | `INVALID_INPUT` | Tham số, cấu hình, mã nguồn hoặc báo cáo không hợp lệ |
| 3 | `EXEC_ERROR` | Analyzer lỗi, timeout, bị hủy hoặc không ghi được |
| 4 | `PARTIAL` | Có file không phân tích được hoặc module rỗng, vẫn xuất báo cáo |

## Phát triển

```sh
make check      # lint, build, toàn bộ test
make generate   # sinh lại code sau khi sửa contracts/analyzer.proto
make golden     # ghi lại examples/expected, phải xem diff trước khi commit
```

| Đường dẫn | Vai trò |
|---|---|
| `cmd/modushift` | CLI, exit code và test đầu-cuối |
| `internal/workspace` | Cấu hình, snapshot mã nguồn, fingerprint |
| `internal/plugin` | Chạy analyzer và kiểm tra phản hồi |
| `internal/graph`, `internal/rules` | Đồ thị module và luật R01–R07 |
| `internal/report`, `internal/plan` | JSON, Markdown và checklist |
| `internal/artifact` | Kiểm tra `--out` và ghi file nguyên tử |
| `internal/strictjson` | Đọc JSON theo ràng buộc của TSD |
| `internal/contract` | Code Go sinh từ Protobuf |
| `plugins/python` | Analyzer Python, chạy dạng subprocess |
| `contracts` | Schema Protobuf và mẫu nhị phân dùng chung cho Go và Python |
| `examples` | Fixture POS và kết quả mong đợi |

## Phiên bản công cụ

| Công cụ | Phiên bản | Khóa tại |
|---|---|---|
| Go | 1.25.14 | `go.mod`, `Makefile` |
| protoc-gen-go, protobuf Go | 1.36.12 | `go.mod` |
| CPython | 3.12.13 | `plugins/python/.python-version` |
| protobuf Python | 7.37.1 | `plugins/python/uv.lock` |
| protoc | 35.1, đi kèm grpcio-tools 1.86.1 | `plugins/python/uv.lock` |

## Chưa đo

- Precision và recall của R01–R04 trên bộ holdout độc lập.
- P95 và RSS theo quy trình chuẩn trong `TEST-PLAN.md`.
- Pilot với ba team.
- Chạy thực tế trên macOS arm64. CI mới chỉ biên dịch cho nền tảng này.

## Phần còn thiếu trong gói tài liệu

| File gốc | Hiện trạng |
|---|---|
| `contracts/analyzer.proto` | Bản tạm dựng lại từ TSD, số field chưa chính thức |
| `examples/pos` | Bản tạm dựng lại từ PRD mục 5 |
| `examples/expected` | Do chính công cụ sinh từ fixture tạm, đã đối chiếu bằng tay với TSD. Không phải mẫu độc lập |
| `AGENTS.md`, `TEST-PLAN.md`, ticket MS01–MS08 | Chưa có. 30 ca nghiệm thu chưa được đối chiếu |

## Quyết định khi đặc tả chưa rõ

1. **Thư mục cha của `--out`:** PRD mục 4 dùng `--out out/scan` trên checkout mới, còn TSD mục 1 yêu cầu thư mục cha có sẵn. Làm theo TSD.
2. **Request có thêm danh sách module và thư mục:** analyzer cần thông tin này để nhận ra import nội bộ, kể cả khi module rỗng. TDD mục 3 không nhắc tới.
3. **Class của module khác:** TSD chỉ định nghĩa CALL cho hàm top-level. Gọi class có phương thức, ví dụ `InventoryService(db)`, sinh `UNKNOWN DYNAMIC_CALL` để không bỏ sót phụ thuộc. Class không có phương thức (DTO, exception) và model ORM được bỏ qua.
4. **Truy cập DB ngoài mẫu P04:** `self.db.execute(...)`, `db.scalars(...)`, `db.add_all(...)`, `db.get(Model, ...)` và tương tự sinh `UNKNOWN` thay vì im lặng.
5. **`db.add(order)` với biến:** sinh `UNKNOWN_MODEL` theo đúng P04 và P06. Cách viết này rất phổ biến, nên nhiều repo thật sẽ có toàn bộ module ở mức REVIEW.
6. **Markdown viết bằng tiếng Việt**, theo ngôn ngữ của đặc tả.
