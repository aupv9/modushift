# ModuShift · Technical Design Document

**Bản 0.1 · 30/12/2026 · Thiết kế M1 và hướng mở rộng**  
TDD ở đây là tài liệu thiết kế kỹ thuật. TSD quy định hợp đồng có thể kiểm thử. Mọi sơ đồ mô tả hệ thống dự kiến.

## 1. Ranh giới thành phần

~~~mermaid
flowchart TD
    CLI[Go CLI] --> Input[Config và kiểm kê]
    Input --> Host[Plugin host]
    Host <-->|Protobuf qua pipe| Py[Python AST analyzer]
    Host --> Valid[Kiểm tra dữ kiện]
    Valid --> G[Đồ thị trong RAM]
    G --> Rules[Luật và trạng thái]
    Rules --> Report[JSON và Markdown]
    Report --> Plan[Planner offline]
    Plan --> Files[Kế hoạch và test]
~~~

| Thành phần | Sở hữu | Điều bị cấm |
|---|---|---|
| cmd/modushift | Parse lệnh, context, exit code | Logic riêng của framework |
| internal/workspace | Đọc config và snapshot nguồn, gán module | Import hoặc chạy dự án |
| internal/plugin | Vòng đời tiến trình, frame, timeout | Tin dữ liệu plugin khi chưa validate |
| plugins/python | Nhận diện cú pháp và phát facts | Tự tính mức rủi ro hay owner |
| internal/graph | Chỉ mục module, cạnh, bằng chứng | Phụ thuộc Python AST |
| internal/rules | SCC, nhóm writer, đánh giá transaction | Thay đổi source hoặc gọi mạng |
| internal/report và internal/plan | Serialize, đọc lại, tạo checklist | Quét lại repo trong lệnh plan |
| contracts | Schema và mẫu tương thích | Thêm nghĩa mới cho field cũ |

Core là một binary Go. Analyzer Python là subprocess cài cùng công cụ. CLI plan chạy được nếu máy chỉ còn binary và báo cáo. Build plugin cần Python và protobuf runtime riêng. Cài plugin từ bên thứ ba nằm ngoài M1.

## 2. Quyết định kiến trúc

| ADR | Quyết định | Lý do và hệ quả |
|---|---|---|
| 01 | Go core, analyzer viết bằng ngôn ngữ phù hợp | Dễ phát hành CLI, dùng được công cụ ngôn ngữ gốc. Phải kiểm thử tương thích binary và plugin |
| 02 | Protobuf qua stdin/stdout cho một lần scan | Không mở port, dễ chạy CI. Giao thức gRPC dự kiến cho worker từ xa có thể bọc cùng message sau M1 |
| 03 | Module và bảng do chủ dự án khai báo | Có kết quả kiểm chứng được. M1 chưa hỗ trợ tự tìm bounded context |
| 04 | Graph trong RAM, artifact JSON có version | Không yêu cầu database hoặc server. Giới hạn kích thước snapshot rõ ràng |
| 05 | Phân loại bằng luật và bằng chứng | Không cần bộ trọng số thiếu dữ liệu hiệu chỉnh. Không hạ blocker khi có nhiều tín hiệu thuận lợi |
| 06 | Snapshot một lần, chỉ chuyển bytes cần phân tích | Analyzer không cần đường dẫn repo. Tăng RAM nhưng tránh đọc lại file đã đổi giữa hai lượt |
| 07 | Không chạy introspection trong M1 | Giữ quá trình quét tĩnh. Mất một số route và dependency động, phải hiển thị giới hạn |

## 3. Đường đi của dữ liệu

1. Chuẩn hóa đường dẫn và kiểm tra schema cấu hình trước khi khởi động plugin. Từ chối output trong source và cấu hình có khóa trùng.
2. Đi từng thư mục module đã khai báo. Sắp xếp theo đường dẫn tương đối. Đọc file thường bằng handle giới hạn trong root, bỏ qua thư mục cache. Snapshot không phải một transaction filesystem. CI nên chạy từ checkout bất biến.
3. Tạo ScanRequest chứa phiên bản giao thức, ID module, đường dẫn tương đối và bytes. Chỉ gửi nội dung đến plugin đã đóng gói. Tính fingerprint trong core.
4. Plugin lập bảng symbol trước khi duyệt lời gọi. Lượt hai phát cạnh và unresolved. Tên alias phải được phân giải trong đúng scope. Khi gặp shadowing chưa xử lý được, phát chẩn đoán.
5. Host kiểm tra phản hồi, đối chiếu file, module và số dòng với snapshot. Dữ kiện vô hiệu làm hỏng toàn bộ phản hồi. Lỗi parse riêng từng tệp là dữ liệu hợp lệ với trạng thái partial.
6. Gộp cạnh trùng chính xác. Tạo hai chỉ mục theo nguồn và đích, cùng chỉ mục writer theo bảng. Tính SCC trên cạnh CALL giữa các module bằng Tarjan, độ phức tạp O(V+E). Sắp xếp đầu ra tốn O(n log n) với n bản ghi.
7. Chạy luật, tính trạng thái, sinh Markdown từ cùng model JSON. Ghi đủ hai file vào thư mục tạm cùng filesystem rồi đổi tên sang đích mới. Dọn thư mục tạm khi thất bại. Không đè đích tồn tại.
8. Planner đọc báo cáo, kiểm lại schema và tái tính kết luận từ facts. Từ chối báo cáo có kết luận không khớp. Đây là kiểm tra nhất quán nội bộ. Không chứng minh báo cáo đến từ repo đáng tin cậy.

## 4. Luồng lỗi

~~~mermaid
flowchart TD
    A[Kiểm tra đầu vào] -->|Sai| B[Exit 2]
    A -->|Đúng| C[Chạy plugin]
    C -->|Lỗi tiến trình hoặc protocol| D[Exit 3]
    C -->|Facts hợp lệ| E[Ghi báo cáo]
    E -->|Lỗi ghi| D
    E -->|Thiếu file phân tích| F[Exit 4]
    E -->|Đủ file| G{Chặn theo policy?}
    G -->|Có| H[Exit 1]
    G -->|Không| I[Exit 0]
~~~

Partial giữ facts từ file đọc thành công. Một file thiếu có thể chứa caller đến bất kỳ module nào. Vì vậy mọi module chưa bị chặn phải chuyển sang REVIEW. Lỗi hết RAM, timeout hay frame thiếu không có bằng chứng về điểm kết thúc hợp lệ và không được tạo báo cáo thành công.

## 5. Mô hình dữ kiện

Một node module đại diện cho ranh giới deploy đang được khảo sát. Table là tài nguyên dữ liệu. Endpoint là điểm vào nội bộ tại decorator, chưa cộng prefix do ứng dụng cấu hình động. CALL nối hai module. READ và WRITE nối module với bảng. TX_PASS lưu dấu việc truyền cùng biến session trong khối giao dịch cho lời gọi đã xác định. Không dùng cạnh IMPORT để suy ra CALL.

Mỗi fact mang file/dòng và tên symbol đã chuẩn hóa. Phân biệt ba cấp độ trong UI tương lai.

- **Đã quan sát tĩnh** khi cú pháp trực tiếp khớp mẫu, ví dụ một lệnh update.
- **Suy luận cần review** khi truyền session qua module. Cần kiểm tra callee có dùng session đó và commit độc lập hay không.
- **Chưa rõ** khi không định danh được bảng hoặc đích gọi. Không tạo cạnh giả để làm đẹp graph.

Ví dụ POS có một CALL và một TX_PASS tại cùng vị trí. Không cộng hai lần vào fan-out. Khoảng cách giữa hai module dựa trên CALL. Trạng thái phụ thuộc tập luật, không suy ra từ fan-out.

## 6. Thiết kế plugin cho các mốc sau

| Stack | Phương pháp dự kiến | Phản ví dụ phải kiểm thử |
|---|---|---|
| FastAPI + SQLAlchemy | AST, symbol table, session variable, mapping model | Hai session khác nhau trong cùng khối |
| Spring Boot + JPA | Bytecode và source, resolve bean, repository entity, propagation | Self-invocation hoặc REQUIRES_NEW làm sai suy luận cùng transaction |
| Go + database/sql | go/packages, go/types, SSA và truy vết *sql.Tx | Hàm nhận tx nhưng gọi db.Exec thay vì tx.Exec |
| Rails + ActiveRecord | Prism, mapping model và callback theo pha | after_commit không nằm trong giao dịch vừa hoàn tất |
| Nhiều repo | Ghép contract bằng danh tính service và version, bổ sung trace | Trùng path giữa hai host, trace bị sampling |

Khi bổ sung pha giao dịch hay bằng chứng runtime, mở rộng schema có phiên bản. Giữ riêng dữ kiện quan sát và dự đoán. Trace không xuất hiện chưa đủ để loại một cạnh. Mỗi analyzer mới phải chạy qua cùng bộ fixture miền nghiệp vụ.

## 7. Riêng tư, tài nguyên và vận hành

- Xem source và input report là dữ liệu không tin cậy. Tránh mở symlink, render HTML thô và link do repo cung cấp. Hạn chế kích thước trước khi cấp phát. Không chạy shell với tham số từ repo.
- Plugin đóng gói cùng bản phát hành thuộc vùng tin cậy. Pipe và isolated mode của Python không cô lập được plugin độc hại. CI chạy bằng user giới hạn quyền, source mount read-only, network vô hiệu hóa và output riêng. Không hỗ trợ tải plugin theo cấu hình repo.
- Log chỉ chứa mã lỗi, đường dẫn tương đối đã kiểm tra và bộ đếm. Không in source, môi trường, câu SQL, stack trace có literal hoặc stderr thô từ plugin. Xem tên module/bảng và báo cáo là thông tin nội bộ.
- Khi hủy, ngừng ghi, dừng và thu hồi subprocess, dọn staging. Lần chạy sau tạo snapshot mới. Không retry lỗi parse với cùng dữ liệu.
- M1 không có backend lưu trữ. Chính sách lưu artifact do CI của tổ chức quản lý. Đề xuất mặc định giữ báo cáo CI 14 ngày khi xây template ở mốc sau.

## 8. Thiết kế đích cho extraction và data migration

Đây là thiết kế định hướng, không cấp quyền thao tác hạ tầng. Ví dụ tách Inventory.

| Giai đoạn | Chủ ghi | Bằng chứng để đi tiếp | Quay lại |
|---|---|---|---|
| Bọc lời gọi sau InventoryPort | Monolith | Characterization test đặt, hủy, hết hàng | Khôi phục adapter cũ |
| Snapshot và CDC | Monolith | Checkpoint nhất quán, xử lý trùng, lag về ngưỡng đã duyệt | Dừng đồng bộ, cô lập đích |
| Shadow read | Monolith | Đối chiếu sau cùng watermark, không nhân đôi side effect | Tắt shadow |
| Chuyển đọc | Monolith | Theo dõi stale read và read-your-writes | Trả đọc về nguồn |
| Chuyển ghi | Service sau khi khóa writer cũ | Drain request, đối soát cuối, fence writer cũ, xác minh chỉ một writer | Dừng ghi, đối soát và đồng bộ ngược trước khi trả quyền |
| Ổn định | Service | Đủ cửa sổ theo dõi, kiểm tra restore | Forward fix nếu chưa có đường đồng bộ ngược |

Điều kiện bất biến cho POS cần chủ domain xác nhận gồm tồn khả dụng không âm, retry cùng khóa không giữ hàng hai lần, hủy đơn giải phóng đúng reservation. Nếu mất phản hồi sau commit, truy vấn trạng thái theo khóa nghiệp vụ trước khi retry. Không replay thanh toán thực trong shadow traffic. Chưa có quy tắc bù trừ thì dừng ở local adapter.

## 9. Tài liệu kỹ thuật đối chiếu

- [FastAPI, tổ chức router và dependency](https://fastapi.tiangolo.com/tutorial/bigger-applications/)
- [SQLAlchemy, session và transaction](https://docs.sqlalchemy.org/en/20/orm/session_transaction.html)
- [Spring Modulith, kiểm tra dependency](https://docs.spring.io/spring-modulith/reference/verification.html)
- [Go, phân tích package](https://pkg.go.dev/golang.org/x/tools/go/packages) và [SQL transaction](https://go.dev/doc/database/execute-transactions)
- [Rails, vòng đời callback](https://guides.rubyonrails.org/active_record_callbacks.html)
