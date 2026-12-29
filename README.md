# ModuShift

CLI phân tích tĩnh, chạy offline, giúp xác định module nào của một monolith nên xem xét tách trước và dòng code nào đang cản trở. M1 hỗ trợ FastAPI + SQLAlchemy.

**Trạng thái:** mới có khung dự án. `scan` và `plan` đã kiểm tra tham số nhưng chưa có logic, luôn trả `EXEC_ERROR` (exit 3).

## Tài liệu

- [PRD](docs/ModuShift-PRD.md): phạm vi và tiêu chí nghiệm thu
- [TDD](docs/ModuShift-TDD.md): kiến trúc và các quyết định thiết kế
- [TSD](docs/ModuShift-TSD.md): hợp đồng triển khai M1

## Bắt đầu

Cần Go ≥ 1.21 (tự tải đúng bản 1.25.14), [uv](https://docs.astral.sh/uv/) và `make`.

```sh
make setup      # tải dependency đã khóa
make check      # lint, build, test
make generate   # sinh lại code sau khi sửa contracts/analyzer.proto
./bin/modushift --help
```

## Cấu trúc

| Đường dẫn | Vai trò |
|---|---|
| `cmd/modushift` | CLI, tham số và exit code |
| `internal/{workspace,plugin,graph,rules,report,plan}` | Các thành phần core theo TDD mục 1, hiện chỉ có mô tả ranh giới |
| `internal/contract` | Code Go sinh từ Protobuf |
| `plugins/python` | Analyzer Python, chạy dạng subprocess |
| `contracts` | Schema Protobuf và mẫu dữ liệu nhị phân dùng chung cho Go và Python |
| `examples/pos` | Fixture POS |

## Phiên bản công cụ

| Công cụ | Phiên bản | Khóa tại |
|---|---|---|
| Go | 1.25.14 | `go.mod`, `Makefile` |
| protoc-gen-go, protobuf Go | 1.36.12 | `go.mod` |
| CPython | 3.12.13 | `plugins/python/.python-version` |
| protobuf Python | 7.37.1 | `plugins/python/uv.lock` |
| protoc | 35.1, đi kèm grpcio-tools 1.86.1 | `plugins/python/uv.lock` |

## Phần còn thiếu trong gói tài liệu

| File gốc | Hiện trạng |
|---|---|
| `contracts/analyzer.proto` | Bản tạm dựng lại từ TSD, số field chưa chính thức |
| `examples/pos` | Bản tạm dựng lại từ PRD mục 5 |
| `examples/expected/*.json` | Chưa có |
| `AGENTS.md`, `TEST-PLAN.md`, ticket MS01–MS08 | Chưa có |

## Điểm cần chốt trong đặc tả

1. PRD mục 4 dùng `--out out/scan`, nhưng TSD mục 1 yêu cầu thư mục cha phải tồn tại. Trên checkout mới, `out/` chưa có nên lệnh mẫu sẽ trả exit 2.
2. TSD mục 4 (P02, P06) nhận diện import nội bộ theo thư mục module đã cấu hình, nhưng phần mô tả request ở TDD mục 3 không nêu thư mục. Module rỗng cũng không có file nào để suy ra. Cần đối chiếu với `analyzer.proto` gốc.
