# ModuShift · Technical Specification Document

**Bản 0.1 · 30/12/2026 · Hợp đồng triển khai M1**  
Từ “phải” thể hiện điều kiện nghiệm thu. Mẫu JSON trong examples là dữ liệu đối chiếu. Khi mẫu và đặc tả khác nhau, ghi nhận sai khác và sửa đồng bộ trước khi thay hành vi. Không dùng scaffold hay pseudo-code như bằng chứng đã chạy.

## 1. Môi trường và CLI

Mục tiêu chạy Linux amd64 và macOS arm64. Chọn Go 1.25.x, CPython 3.12.x, proto3 làm baseline đề xuất. Khi khởi tạo, ghi bản patch cụ thể cùng phiên bản protoc, protoc-gen-go và protobuf runtime vào lock hoặc manifest công cụ. Đóng gói analyzer trong môi trường Python riêng có protobuf, gọi interpreter bằng đường dẫn do bộ cài kiểm soát với -I -m modushift_python. Không dùng PYTHONPATH, virtualenv, executable hay plugin từ repo được scan. Không yêu cầu cài FastAPI và SQLAlchemy để phân tích.

~~~text
modushift version
modushift scan --root DIR --config FILE --out NEW_DIR [--fail-on blocker] [--timeout 120]
modushift plan --report FILE --module ID --out NEW_DIR
~~~

- Đường dẫn tương đối tính từ cwd. Cờ bắt buộc xuất hiện đúng một lần. Timeout tính bằng giây nguyên 1–600 cho subprocess, mặc định 120. Cờ lạ, đối số thừa, thiếu hoặc lặp trả 2. Hỗ trợ --help ở root và từng lệnh, exit 0.
- version in một dòng gồm phiên bản CLI, protocol và schema. scan tạo report.json và report.md. plan tạo plan.json và plan.md. Mỗi lệnh thành công in tên hai file trên stdout, mỗi tên một dòng theo thứ tự JSON rồi Markdown. Không in đường dẫn tuyệt đối. Lỗi ghi mã ổn định trên stderr.
- Thư mục cha của out phải tồn tại và ghi được. Từ chối out đã có, out bên trong root khi scan, symlink trong đường dẫn output và đích trỏ lại input. Ghi staging cạnh đích, publish bằng rename không ghi đè. Nếu mất quyền hay có xung đột lúc publish, trả 3 và giữ nguyên dữ liệu đối phương.

| Exit | Mã | Điều kiện |
|---|---|---|
| 0 | OK | Scan hoàn chỉnh theo phạm vi, hoặc plan hợp lệ kể cả khi module BLOCKED |
| 1 | POLICY_BLOCKER | Scan đầy đủ, có BLOCKED và bật --fail-on blocker |
| 2 | INVALID_INPUT | CLI, config, root, report, ID, schema, stack hoặc giới hạn input không hợp lệ |
| 3 | EXEC_ERROR | Plugin lỗi, protocol hỏng, timeout, hủy có kiểm soát hoặc I/O lúc xuất |
| 4 | PARTIAL | Scan có PARSE_ERROR hoặc module rỗng. Vẫn xuất báo cáo |

Exit 3 khi không xuất được artifact có ưu tiên hơn 4, rồi 1. Exit 2 dừng trước chạy plugin nếu lỗi thuộc input ban đầu. Exit 1 và 4 vẫn in tên artifact và mã trên stderr. Plan đọc partial được, luôn giữ cảnh báo thiếu phạm vi. CI muốn chặn REVIEW có thể đọc JSON, M1 không thêm cờ khác.

## 2. Config và snapshot

Xem examples/pos/modushift.json. JSON UTF-8, cấm khóa trùng, field lạ, null và số thực. Bốn field bắt buộc.

| Field | Kiểu | Ràng buộc |
|---|---|---|
| schema | integer | 1 |
| stack | string | fastapi-sqlalchemy |
| modules | object ID → dir | 1–256 ID, mỗi dir tồn tại, tương đối root, không trùng/lồng nhau |
| owners | object table → ID | Có thể rỗng, ID đã khai báo, tối đa 4096 bảng |

ID và bảng khớp ^[a-z][a-z0-9_]{0,62}$. Đường dẫn nguồn dạng POSIX, segment khớp ^[A-Za-z0-9_][A-Za-z0-9_.-]*$, tối đa 512 byte toàn path, không segment chấm, không phân biệt hai đường chỉ khác hoa thường khi kiểm tra trùng. Từ chối symlink trong cây được duyệt, socket, FIFO, device và file có nhiều hard link. Bỏ qua các thư mục .git, .venv, __pycache__, node_modules trước khi vào cây con. Chỉ lấy .py, không đi ngoài thư mục module. Bảng khai báo có nghĩa trong một logical database, chưa hỗ trợ nhiều schema cùng tên.

Config ≤ 64 KiB. Mỗi file ≤ 1 MiB, tổng ≤ 32 MiB, tối đa 10.000 file. Đếm theo bytes gốc, vượt giới hạn hoặc không đọc được trả 2, không cắt ngầm. File rỗng giải mã được tính là đã quét. Không có .py ở một module thì đánh dấu empty, không tạo file giả. Source UTF-8 sai hoặc Python SyntaxError sinh PARSE_ERROR. Trường hợp mọi module rỗng vẫn gửi request danh sách rỗng.

**Fingerprint** là SHA-256 dạng hex thường trên chuỗi bytes sau. Dùng bytes config gốc, sau đó với mỗi file theo path tăng dần thêm path UTF-8 rồi content gốc. Trước từng khối, kể cả config và path, ghi độ dài uint64 big-endian. Không đưa cwd, thời gian, output và phiên bản plugin vào hash. So sánh kết quả giữa hai lần cần so sánh thêm phiên bản analyzer, core và rule set.

## 3. Hợp đồng analyzer

Schema chuẩn ở contracts/analyzer.proto. Host gửi đúng một frame ScanRequest rồi đóng stdin. Subprocess trả đúng một frame ScanResponse trên stdout, đóng stream và exit 0. Mỗi frame gồm 4 byte unsigned big-endian chỉ độ dài payload, sau đó là protobuf nhị phân. Từ chối frame rỗng, request > 40 MiB, response > 16 MiB, thiếu byte, thừa byte, nhiều frame hoặc enum lạ. Đọc song song stdout và stderr, hủy khi timeout. Drain stderr nhưng không chuyển tiếp nội dung. Thu hồi tiến trình con trước khi trả lỗi.

- protocol = 1 hai chiều. Analyzer sản xuất dùng tên python-fastapi, version 0.1.0 cho fixture. Host so tên và version với manifest đóng gói. Chỉ test harness mới được tiêm plugin giả.
- processed_paths chứa đúng một lần từng path của request, kể cả lỗi parse. Tối đa 100.000 facts. Mọi source phải khớp module của path, line 1-based trong file. PARSE_ERROR cho phép line 1 khi không xác định được. Không phát fact khác cho file lỗi.
- Symbol thường là identifier ASCII Python dài 1–128. Với ENDPOINT chỉ dùng tên hàm, target là HTTP verb. Không lưu URL có thể chứa secret. Với CALL và TX_PASS, target là ID module khác, symbol là tên hàm gốc. TX_PASS phải có CALL cùng source, target, symbol, path và line.
- READ và WRITE có target là tên bảng, symbol thuộc select, insert, update, delete, add. UNKNOWN và PARSE_ERROR luôn có target chuỗi rỗng. Symbol dùng mã cố định tại mục 4. Vi phạm cấu trúc trả 3.
- Khi thay đổi wire format không tương thích, tăng protocol. Không tái sử dụng số field đã xóa, đưa vào reserved. Không tự fallback khi khác phiên bản.

## 4. Quy tắc phân tích Python tối thiểu

| Mã | Mẫu bắt buộc | Kết quả |
|---|---|---|
| P01 | Biến module gán APIRouter() hoặc FastAPI(), decorator .get/.post/.put/.patch/.delete với literal | ENDPOINT ở dòng decorator, target viết hoa |
| P02 | from inventory.service import reserve as hold rồi hold(db), hoặc import inventory.service as inv rồi inv.reserve(db) | CALL tại dòng biểu thức gọi nếu hàm top-level tồn tại ở module khác |
| P03 | Class khai báo __tablename__ literal, dùng cùng file hoặc import tường minh | Map symbol class tới table, chưa sinh cạnh khi chỉ khai báo |
| P04 | db.execute(select(Model)) hoặc scalar, scalars, stream, stream_scalars thay cho execute, insert/update/delete tương ứng, có thể nối mệnh đề theo điều kiện mệnh đề ở dưới, hoặc đặt câu lệnh trong biến theo điều kiện biến câu lệnh ở dưới, hoặc db.add(Model(...)), hoặc db.add(x) khi x thỏa điều kiện biến ở dưới | READ cho select, còn lại WRITE. Dòng của lời gọi ngoài, symbol là thao tác SQL hoặc add |
| P05 | with db.begin() hoặc async with db.begin(), truyền db trực tiếp vào lời gọi P02 theo positional hay keyword | Thêm TX_PASS tại dòng CALL |
| P06 | db.execute(text(...)), db.execute(expr) chưa giải, model chưa rõ, getattr(...)(...), alias bị gán lại trước lời gọi hoặc import nội bộ không resolve được | UNKNOWN với symbol DYNAMIC_SQL, UNKNOWN_MODEL, DYNAMIC_CALL, SHADOWED hoặc UNRESOLVED_IMPORT tương ứng |
| P07 | Parse lỗi | PARSE_ERROR với symbol SYNTAX hoặc ENCODING, không đưa đoạn code vào message |

Hỗ trợ def và async def, await, session là tên bất kỳ hoặc chuỗi thuộc tính như self.db, import alias trực tiếp của FastAPI và SQLAlchemy. Module Python suy từ path bỏ .py, nối bằng dấu chấm, bỏ hậu tố .__init__. Với P02, import nội bộ là import nằm dưới dir một module đã cấu hình. Import ngoài phạm vi như infra trong fixture không sinh CALL. Không truy vết xuyên callback, star import, ORM relationship được nạp ngầm, SQL thô, subquery hoặc DI runtime. Với P04 chưa resolve được expression phát DYNAMIC_SQL. Relative import được đổi sang tên tuyệt đối tính từ thư mục chứa file, rồi xử lý như import tuyệt đối. Relative import vượt lên trên root phát UNRESOLVED_IMPORT. **Re-export:** tên được import lại ở file khác được truy về nơi định nghĩa, qua nhiều lớp. CALL và TX_PASS trỏ tới module định nghĩa hàm, symbol là tên gốc. Tên có nhiều nguồn import, như trong try/except, phát UNRESOLVED_IMPORT tại lời gọi nếu một nguồn thuộc module khác. Khi __init__.py gán một tên trùng với module con, chỉ dạng from .ten import ten là chắc chắn. Các dạng khác phụ thuộc thứ tự import nên phát UNKNOWN. Chỉ nhận diện P05 trong lexical scope trực tiếp, không đi vào hàm/lambda lồng. **Điều kiện biến của P04:** x được gán đúng một lần trong cùng hàm, trực tiếp từ Model(...), và phép gán đứng trước lời gọi. Tham số và gán qua nonlocal đều tính là một lần gán. Trường hợp khác phát UNKNOWN_MODEL. Bỏ qua add trên biến, hoặc thuộc tính self.x của class, xác định được là set. add nhận session dạng tên hoặc chuỗi thuộc tính. Với dạng khác như groups[k].add(Model(...)) phát UNKNOWN_MODEL. execute, scalar, scalars, stream, stream_scalars nhận session là biểu thức bất kỳ, vì câu lệnh đã xác định bảng. **Điều kiện session của P05:** db có thể là chuỗi thuộc tính như self.db, và phải được truyền bằng đúng chuỗi đó. Gán lại bất kỳ phần nào của chuỗi giữa begin và lời gọi được coi là gán lại session. **Điều kiện mệnh đề của P04:** chấp nhận chuỗi where, filter, having, order_by, group_by, distinct, returning, filter_by, limit, offset, values, with_for_update nối sau select/insert/update/delete, và select_from sau select. select nhận Model, cột của Model và biểu thức dựng từ cột, phát READ cho mọi Model xuất hiện. Cột không rõ thuộc bảng nào phát UNKNOWN_MODEL. Câu lệnh chỉ gồm hằng số như select(1) không phát fact, còn hàm database không kèm bảng nào phát UNKNOWN_MODEL. Luôn phát fact cho Model gốc. Cột của Model khác trong mệnh đề phát thêm READ với symbol select tại cùng dòng. Phát thêm DYNAMIC_SQL khi mệnh đề có thể che bảng khác: subquery, alias, text, điều kiện dựng ở nơi khác, any/has trên relationship, class không rõ bảng. Biến chỉ dùng làm giá trị so sánh, như tham số, được coi là giá trị thường. Phương thức ngoài danh sách, như options và union, phát DYNAMIC_SQL cho cả câu lệnh. **Join của P04:** nhận join, outerjoin, join_from, outerjoin_from với đích là Model hoặc relationship, phát READ cho từng bảng. Relationship chỉ được nhận khi khai báo bằng relationship(...) trong thân class, với đích là class, tên class hoặc annotation Mapped[...]. Tên class dạng chuỗi được tìm trong các Model đã quét và phải là duy nhất. Relationship có secondary, đích không rõ, alias và subquery phát thêm DYNAMIC_SQL. Relationship dùng như cột, ví dụ Order.items == None, phát DYNAMIC_SQL, hoặc UNKNOWN_MODEL khi nằm trong select. **db.get của P04:** db.get(Model, id) và get_one phát READ với symbol select. Tham số options phát thêm DYNAMIC_SQL. Model không rõ phát UNKNOWN_MODEL nếu đối số là class, hoặc nếu cùng file có lời gọi như commit hay execute trên chính đối tượng đó. merge và delete với đối tượng không rõ cũng dùng điều kiện này. **Điều kiện biến câu lệnh của P04:** biến được gán trong cùng hàm với lời gọi. Xét mọi phép gán có thể còn hiệu lực tại lời gọi, kể cả trong nhánh, vòng lặp, try, with và gán nối tiếp kiểu stmt = stmt.where(...). Phép gán chắc chắn chạy thay thế các phép gán trước nó. Phát fact cho từng Model tìm được, tại dòng của lời gọi. Giá trị None bị bỏ qua. Tham số, biến của hàm ngoài hoặc cấp file, và giá trị không nhận diện được phát thêm DYNAMIC_SQL. Lời gọi scalar, scalars, stream, stream_scalars với hằng số không phải truy vấn. Lời gọi toán tử cột như Model.cot.in_(...) không phải lời gọi sang module khác. Khi biến session bị gán lại phát SHADOWED và bỏ TX_PASS. Không suy ra transaction từ Depends hay tên db.

## 5. Chuẩn hóa và luật

Xóa bản sao giống toàn bộ sáu trường fact. Duy trì cạnh có cùng hai đầu nhưng khác dòng. Đánh giá theo thứ tự sau trên toàn graph. Một finding có dạng {rule, level, modules, resource, evidence}. evidence là mảng index bắt đầu từ 0 trong facts đã sắp. modules là các ID bị ảnh hưởng, không lặp. resource luôn là chuỗi, dùng chuỗi rỗng khi không có tài nguyên.

| Luật | Điều kiện và đơn vị gộp | Level và modules | Evidence |
|---|---|---|---|
| R01 | SCC ≥ 2 module trên CALL, một finding mỗi SCC | BLOCKED cả SCC | Mọi CALL nội bộ SCC |
| R02 | WRITE tới bảng đã khai báo owner khác source, gộp mỗi bảng | BLOCKED owner và writer sai | Mọi WRITE sai của bảng |
| R03 | ≥ 2 source WRITE cùng bảng, gộp mỗi bảng kể cả khi chưa có owner | BLOCKED mọi writer | Tất cả WRITE của bảng |
| R04 | Có TX_PASS, gộp theo cặp có hướng, resource là source->target | REVIEW hai đầu | Các TX_PASS của cặp |
| R05 | Bảng chưa khai báo owner hoặc READ bảng module khác, gộp theo bảng | REVIEW module truy cập liên quan và owner nếu có | Mọi fact truy cập thỏa điều kiện |
| R06 | Có UNKNOWN, gộp theo source, resource là source | REVIEW toàn repo vì có thể thiếu caller | Các UNKNOWN của source |
| R07 | Có lỗi parse hoặc module rỗng, một finding toàn cục | REVIEW toàn repo | Các PARSE_ERROR, có thể rỗng |

R02, R03, R05 dùng resource bằng tên bảng. R01 và R07 dùng resource rỗng. Luật độc lập, có thể đồng thời R02 và R03. Trạng thái module lấy mức cao nhất BLOCKED > REVIEW > CANDIDATE. CANDIDATE có nghĩa chưa phát hiện trở ngại trong phạm vi hỗ trợ. UNKNOWN không tự gây PARTIAL vì file đã parse xong. R07 tương đương partial=true. Thứ tự khảo sát ứng viên theo số hàng xóm CALL phân biệt hai chiều tăng dần rồi đến ID. Module REVIEW và BLOCKED hiển thị riêng, không tham gia xếp hạng.

## 6. Dữ liệu đầu ra

Xem examples/expected/report.json và plan.json để biết hình dạng đầy đủ. Mọi trường của mẫu đều bắt buộc, cấm trường ngoài mẫu. Mảng rỗng dùng [], map rỗng dùng {}, không dùng null. JSON UTF-8 không BOM, không escape HTML, key object sắp theo byte UTF-8, indent 2 spaces, LF cuối file. Không có timestamp hay đường dẫn máy. Mỗi artifact JSON ≤ 64 MiB. Vượt giới hạn xuất trả 3. Input report vượt giới hạn trả 2.

- report.schema, protocol là 1. core, rules là version 0.1.0. analyzer có name, version. fingerprint theo mục 2. files là map path → module. owners là map như config. empty là danh sách ID rỗng. statuses là map ID → trạng thái, candidates là thứ tự khảo sát. partial là boolean.
- facts sắp theo (path, line dạng số, kind dạng chữ, source, target, symbol). findings sắp theo (rule, resource, danh sách modules). Các tập chuỗi còn lại sắp tăng dần theo byte, evidence và finding_indexes sắp số tăng dần. Không sắp lại mảng steps, tests hoặc candidates.
- Markdown report gồm tổng số file, số lỗi, số module, số endpoint, phần partial/empty, thứ tự ứng viên, bảng trạng thái, danh sách facts và findings có file:dòng, lý do và hành động bên dưới. Escape Markdown, không nhúng HTML. Luôn ghi chú giới hạn phân tích tĩnh ở mục 4. Đóng băng format bằng golden test khi thực hiện ticket MS06.
- plan nhận đúng schema 1, phiên bản M1 ở trên, ID tồn tại. Kiểm tra mọi reference, ownership, enum, index, thứ tự, trạng thái và recompute luật. Không mở path trong report. Fingerprint chỉ sao chép, không được tuyên bố đã xác minh bytes source.
- plan.json giữ schema, fingerprint, module, status, partial, incoming và outgoing là tập ID qua CALL trực tiếp, read_tables và write_tables theo source, finding_indexes là index 0-based của findings có chứa module. steps và tests là danh sách mã bên dưới. Markdown plan giải thích từng mã, liệt kê evidence, buộc review thủ công trước khi extraction. Plan không tạo patch.

## 7. Thuật toán tạo checklist

Khởi đầu steps = [CONFIRM_BOUNDARY], tests = [CHARACTERIZATION]. Với mỗi rule liên quan theo số tăng dần thêm cặp mã tương ứng một lần. Nếu BLOCKED hoặc REVIEW kết thúc steps bằng RESCAN. Nếu CANDIDATE kết thúc bằng DESIGN_PORT và thêm CONTRACT vào tests. Các mô tả trong bảng là yêu cầu nội dung cho Markdown, được phép diễn đạt lại.

| Rule | Step và việc cần làm | Test và kỳ vọng |
|---|---|---|
| R01 | BREAK_CYCLE · thay một phụ thuộc bằng port hoặc event đã review | NO_CYCLE · SCC biến mất |
| R02 | ROUTE_TO_OWNER · chuyển lệnh ghi qua owner | OWNER_WRITE · không còn writer sai |
| R03 | SINGLE_WRITER · thống nhất một nơi ghi | CONCURRENT_WRITE · không ghi lặp khi retry |
| R04 | TRACE_TRANSACTION · kiểm tra callee, commit và bù trừ | ROLLBACK · gây lỗi sau bước thứ hai, so trạng thái hai bảng |
| R05 | CONFIRM_DATA_ACCESS · xác nhận chủ bảng và API đọc | DATA_CONTRACT · kết quả đọc tương đương |
| R06 | RESOLVE_DYNAMIC · làm rõ symbol hay SQL động | RESOLUTION · fixture mới giải được đích |
| R07 | RESTORE_COVERAGE · sửa file lỗi và phạm vi | FULL_SCAN · không thiếu file |

CONFIRM_BOUNDARY yêu cầu xác nhận ranh giới và mục đích tách. CHARACTERIZATION ghi hành vi cũ ở happy path, lỗi và retry. RESCAN chạy lại sau khi xử lý. DESIGN_PORT chỉ đề xuất chữ ký và chiến lược quay lại. CONTRACT kiểm tra API đúng cả khi timeout và gửi trùng. Mọi thao tác nghiệp vụ trên đây là nội dung kế hoạch do công cụ xuất ra.

## 8. Sửa đổi so với bản gốc 0.1

| Ngày | Mục | Thay đổi | Lý do |
|---|---|---|---|
| 30/12/2026 | 4, P04 | Nhận diện db.add(x) với x được gán đúng một lần từ Model(...). Không coi add trên set là ghi bảng | Đây là cách viết phổ biến. Nếu phát UNKNOWN, R06 đưa mọi module chưa bị chặn sang REVIEW |
| 30/12/2026 | 4, P04 | Phân tích mệnh đề nối sau câu lệnh, gồm where, order_by, limit và values | Gần như mọi truy vấn thật đều có mệnh đề. Kiểm tra cả biểu thức bên trong để không bỏ sót bảng |
| 30/12/2026 | 4, P04 | Nhận diện câu lệnh đặt trong biến, và scalar, scalars, stream, stream_scalars | Đây là cách viết SQLAlchemy 2.0 phổ biến nhất. Xét mọi nhánh để không bỏ sót bảng |
| 30/12/2026 | 4, P02, P04, P05 | Nhận diện session đặt trong thuộc tính như self.db, và relative import | Class repository và import trong cùng package đều rất phổ biến. Trước đó self.db.add(x) với x chưa rõ và TX_PASS qua self.db bị bỏ sót hoàn toàn |
| 30/12/2026 | 4, P02, P04 | Truy vết re-export | Import qua __init__.py là cách công khai API phổ biến. Trước đó lời gọi qua một file trung gian trong cùng module bị bỏ sót hoàn toàn |
| 30/12/2026 | 4, P04 | Nhận diện select theo cột và select_from | Truy vấn lấy vài cột và đếm số dòng rất phổ biến |
| 30/12/2026 | 4, P04 | Nhận diện db.get, get_one, join và relationship khai báo tường minh | Đây là các cách truy vấn phổ biến còn lại. Khai báo relationship cho biết bảng đích mà không cần chạy code |
