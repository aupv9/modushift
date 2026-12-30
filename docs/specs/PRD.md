# ModuShift · Product Requirements Document

**Bản 0.1 · 30/12/2026 · Đề xuất để triển khai M1**  
Đối tượng đọc gồm chủ sản phẩm, kiến trúc sư, kỹ sư backend và người nghiệm thu. ModuShift là tên làm việc. Đây là yêu cầu cho sản phẩm tương lai. Các số đo là mục tiêu cần kiểm chứng.

## 1. Quyết định sản phẩm

Một nhóm POS muốn tách Inventory để triển khai độc lập. Order đang gọi hàm giữ hàng trong cùng transaction tạo đơn. Nếu đổi lời gọi thành HTTP, hoàn tác đơn hàng có thể để lại lượng tồn đã bị giữ. Nhóm cần tìm được đường gọi, điểm ghi dữ liệu và bài kiểm thử phải bổ sung trước khi sửa code.

**Giá trị đầu tiên** là trả lời được ba câu hỏi trên một repository cục bộ. Module nào đáng xem xét trước? Dòng code nào buộc hai module phải thay đổi cùng nhau? Cần xác minh điều gì trước khi tách?

Sản phẩm dài hạn hỗ trợ monolith → modular monolith → microservices theo từng bước. Mỗi bước có thể dừng ở một modular monolith hoạt động tốt. Một đề xuất tách cần có lý do kinh doanh như tải độc lập hoặc lịch phát hành riêng. Số service tạo được không phải chỉ tiêu thành công.

## 2. Người dùng và tình huống

| Người dùng | Việc cần làm | Dấu hiệu thành công |
|---|---|---|
| Backend developer | Kiểm tra thay đổi của một pull request | Truy ra file và dòng vi phạm, biết sửa gì |
| Tech lead | Chọn giữa Inventory và Notification | Phân biệt blocker với điểm chưa rõ, có thứ tự xử lý |
| Platform engineer | Chạy kiểm tra trong CI cô lập | Exit code ổn định, artifact có thể đọc bằng máy, không cần server |
| Chủ domain | Xác nhận ai ghi dữ liệu và quy tắc hoàn tác | Nhìn thấy giả định và phản ví dụ cần kiểm thử |

Giả thuyết cần thử với ba team pilot có quyền dùng mã nguồn. Yêu cầu mỗi team chọn một module trước khi xem báo cáo, đối chiếu phát hiện với maintainer và ghi nhận quyết định nào thay đổi. Chỉ thu số liệu tổng hợp tự nguyện.

## 3. Phạm vi theo mốc

| Mốc | Người dùng nhận được | Điều kiện chuyển mốc |
|---|---|---|
| M1 · v0.1 | CLI offline, FastAPI + SQLAlchemy, JSON và Markdown, kế hoạch theo module | Đạt các tiêu chí bắt buộc ở mục 6 |
| M2 | Spring Boot + JPA và Go + database/sql dùng cùng IR, so sánh hai lần quét | Cùng tình huống POS tạo cùng loại rủi ro trên ba stack |
| M3 | Rails + ActiveRecord, nhiều repo, dashboard, bổ sung trace do người dùng nhập | Phân biệt callback trước/sau commit và độ phủ trace |
| M4 | Tạo patch cùng ngôn ngữ cho module ít phụ thuộc, test contract, local/remote adapter | Patch review được, build và kiểm thử tương đương, có cách quay lại |
| M5 | Di chuyển dữ liệu, canary, chuyển quyền ghi và phục hồi có phê duyệt | Diễn tập reconciliation, failover và rollback từng giai đoạn |
| Nghiên cứu | Chuyển ngôn ngữ, MCP và AI hỗ trợ đề xuất | Chỉ thử sau khi có bộ kiểm thử hành vi độc lập |

M1 chỉ phân tích tĩnh một repo có ranh giới module khai báo. Không tự suy diễn toàn bộ domain, chạy ứng dụng, kết nối DB, cài dependency dự án, tạo PR, thay đổi traffic, gọi LLM hay ghi vào source. Không cần tài khoản, Docker, Kubernetes, Kafka hoặc SaaS. Các lệnh apply, extract, rollback trong tầm nhìn chưa được cung cấp.

## 4. Hành trình chuẩn và yêu cầu bắt buộc

Tại thư mục chứa bộ ví dụ, developer chạy hai lệnh sau khi agent đã xây CLI.

~~~sh
modushift scan --root examples/pos --config examples/pos/modushift.json --out out/scan
modushift plan --report out/scan/report.json --module inventory --out out/plan
~~~

| ID | Chức năng | Tiêu chí nghiệm thu từ góc nhìn người dùng |
|---|---|---|
| FR01 | Khai báo phạm vi | Một file cấu hình ánh xạ thư mục và bảng vào module. Từ chối trùng quyền sở hữu, đường dẫn thoát root và stack chưa hỗ trợ |
| FR02 | Kiểm kê | Hiển thị số file, module, endpoint và tệp không đọc được. Không bỏ qua lỗi cú pháp trong im lặng |
| FR03 | Đồ thị | Liệt kê lời gọi, truy cập bảng và vị trí nguồn. Import đơn thuần không trở thành lời gọi |
| FR04 | Rủi ro | Phát hiện vòng gọi, ghi trái quyền sở hữu, nhiều module ghi cùng bảng, truyền session xuyên module trong transaction |
| FR05 | Giới hạn | Mỗi nhận định có bằng chứng hoặc đánh dấu chưa rõ. Module bị thiếu dữ kiện không được xếp vào nhóm ứng viên thuận lợi |
| FR06 | Báo cáo | JSON ổn định cho CI và Markdown cùng nội dung chính. Mỗi cảnh báo có mức độ, nguyên nhân và việc cần làm |
| FR07 | Kế hoạch | Đọc lại JSON khi không còn source. Xuất phụ thuộc hai chiều, blocker, bước xử lý và test cần chạy cho module được chọn |
| FR08 | CI | Mặc định phát hiện nghiệp vụ không làm CLI lỗi. Có thể bật chặn khi có blocker, vẫn giữ báo cáo |
| FR09 | Riêng tư | Không gửi mã nguồn, không thực thi mã repo, không đưa literal nhạy cảm hoặc đường dẫn tuyệt đối vào artifact |
| FR10 | Khả năng mở rộng | Một plugin thử nghiệm khác ngôn ngữ có thể phát cùng dữ kiện và tái tạo kết luận của core |

## 5. Ví dụ nghiệm thu nghiệp vụ

Với fixture POS trong gói tài liệu, Order tạo đơn và truyền db cho Inventory trong khối db.begin(). Inventory cập nhật bảng stock. Hai bảng đều được ghi bởi đúng module. Notification độc lập.

- **Inventory và Orders** cần review do cùng xuất hiện trên đường truyền session. Đây là bằng chứng về truyền đối tượng. Việc cùng commit vẫn cần xác minh.
- **Notify** là ứng viên khảo sát trước vì chưa thấy đường phụ thuộc trong phạm vi đã quét. Người dùng vẫn phải rà soát job, retry và side effect bên ngoài.
- Nếu Orders trực tiếp ghi stock, hai module liên quan phải bị chặn. Nếu chỉ thay bằng một import chưa dùng, kết luận này phải biến mất.
- Nếu thiếu file vì lỗi parse, kết quả phải cho biết phạm vi bị thiếu. CI phải phân biệt được báo cáo một phần với báo cáo hoàn chỉnh.

## 6. Tiêu chí phát hành

| Chỉ tiêu | Ngưỡng đề xuất | Phương pháp |
|---|---|---|
| Chức năng | Đạt toàn bộ FR01–FR10 và ca bắt buộc | Ma trận trong TEST-PLAN.md |
| Đúng trên dữ liệu có nhãn | Precision ≥ 90%, recall ≥ 85% cho mỗi luật rủi ro R01–R04 | Bộ holdout độc lập, ít nhất 20 trường hợp dương và 20 âm mỗi luật |
| Tái lập | JSON và Markdown giống từng byte qua 3 lần chạy cùng bộ công cụ | So sánh trên hai thư mục tuyệt đối khác nhau |
| Hiệu năng | P95 ≤ 60 giây, RSS đỉnh tổng ≤ 1 GiB | Bộ 100k dòng, quy trình cố định trong test plan |
| Trải nghiệm | Ít nhất 2/3 team xác định một việc cần làm có file/dòng trong 15 phút | Pilot có biên bản, tính từ lúc mở hướng dẫn |
| Riêng tư | Không thực thi fixture, không kết nối ra ngoài, không rò secret mẫu | Chạy cô lập và kiểm tra artifact cùng log |

Tách trạng thái **hoàn thành kỹ thuật** và **đủ điều kiện phát hành**. Khi thiếu pilot, dữ liệu holdout hoặc benchmark, ghi rõ “chưa đo”. Có thể demo nội bộ sau kiểm thử chức năng. Không công bố đạt ngưỡng khi chưa có bằng chứng.

## 7. Rủi ro và quyết định còn mở

1. Chưa có khai báo owner đáng tin cậy. Cho phép bảng chưa gán và yêu cầu review. Người ghi nhiều nhất không mặc nhiên là owner.
2. Dynamic dispatch và SQL ghép chuỗi có thể che giấu truy cập. Hiển thị phần chưa giải được và tình huống cần trace ở M3.
3. Chưa quyết định giấy phép và tên phát hành. Đề xuất Apache-2.0, chủ dự án xác nhận trước khi public. Không tự tạo LICENSE hay publish package trong M1.
4. M1 ưu tiên FastAPI vì có bài toán POS cụ thể. Trước M2, chọn thứ tự Spring hay Go theo repo pilot sẵn có. Thay đổi roadmap không được làm biến dạng dữ liệu M1 đã lưu.
