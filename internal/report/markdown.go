package report

import (
	"bytes"
	"fmt"
	"maps"
	"slices"
	"strings"

	"github.com/aupv9/modushift/internal/graph"
)

// Limitations is repeated in every Markdown artifact.
const Limitations = "Kết quả dựa trên phân tích tĩnh. Công cụ không theo dõi callback, re-export, " +
	"quan hệ ORM, SQL thô, chuỗi `.where()`, session qua thuộc tính đối tượng, relative import và " +
	"dependency injection lúc chạy. `CANDIDATE` chỉ có nghĩa là chưa phát hiện trở ngại trong phạm vi hỗ trợ."

type explanation struct{ reason, action string }

var explanations = map[string]explanation{
	"R01": {"Các module gọi lẫn nhau thành vòng nên không thể triển khai độc lập.",
		"Thay một phụ thuộc trong vòng bằng port hoặc event đã review."},
	"R02": {"Bảng bị ghi bởi module không phải owner đã khai báo.",
		"Chuyển lệnh ghi qua module owner."},
	"R03": {"Nhiều module cùng ghi một bảng.",
		"Thống nhất một module duy nhất ghi bảng này."},
	"R04": {"Session được truyền sang module khác bên trong khối transaction. Chưa xác minh hai bên có cùng commit hay không.",
		"Kiểm tra callee có dùng session đó và có commit riêng hay không, rồi xác định cách hoàn tác."},
	"R05": {"Bảng chưa khai báo owner, hoặc bị đọc bởi module không phải owner.",
		"Xác nhận owner của bảng và API đọc dữ liệu."},
	"R06": {"Có lời gọi, model, import hoặc SQL không xác định được đích. Phần này có thể che một phụ thuộc tới bất kỳ module nào.",
		"Làm rõ các vị trí bên dưới rồi quét lại."},
	"R07": {"Có file không phân tích được hoặc module không có file Python. Phần thiếu có thể chứa lời gọi tới bất kỳ module nào.",
		"Sửa file lỗi, kiểm tra thư mục module trong cấu hình rồi quét lại."},
}

// Markdown renders the report. Every dynamic value has a restricted alphabet
// (see graph.ValidID and graph.ValidPath) and is put in a code span, so none of
// them can produce markup.
func (r *Report) Markdown() []byte {
	var b bytes.Buffer
	counts := make(map[graph.Kind]int)
	for _, f := range r.Facts {
		counts[f.Kind]++
	}
	modules := slices.Sorted(maps.Keys(r.Statuses))

	b.WriteString("# Báo cáo ModuShift\n\n")
	if r.Partial {
		b.WriteString("**Báo cáo một phần:** phạm vi quét bị thiếu, không dùng để kết luận module nào an toàn.\n\n")
	}
	fmt.Fprintf(&b, "- Số file: %d\n", len(r.Files))
	fmt.Fprintf(&b, "- Số file lỗi: %d\n", counts[graph.ParseError])
	fmt.Fprintf(&b, "- Số module: %d\n", len(modules))
	fmt.Fprintf(&b, "- Số endpoint: %d\n", counts[graph.Endpoint])
	fmt.Fprintf(&b, "- Module rỗng: %s\n", CodeList(r.Empty))
	fmt.Fprintf(&b, "- Phiên bản: core %s, luật %s, analyzer `%s` %s\n", r.Core, r.Rules, r.Analyzer.Name, r.Analyzer.Version)
	fmt.Fprintf(&b, "- Fingerprint: `%s`\n", r.Fingerprint)

	b.WriteString("\n## Thứ tự khảo sát\n\n")
	if len(r.Candidates) == 0 {
		b.WriteString("Không có ứng viên.\n")
	}
	for i, m := range r.Candidates {
		fmt.Fprintf(&b, "%d. `%s`\n", i+1, m)
	}

	b.WriteString("\n## Trạng thái module\n\n| Module | Trạng thái |\n|---|---|\n")
	for _, m := range modules {
		fmt.Fprintf(&b, "| `%s` | %s |\n", m, r.Statuses[m])
	}

	b.WriteString("\n## Phát hiện\n")
	if len(r.Findings) == 0 {
		b.WriteString("\nKhông có phát hiện.\n")
	}
	for i := range r.Findings {
		b.WriteString("\n")
		r.WriteFinding(&b, i)
	}

	b.WriteString("\n## Dữ kiện\n\n")
	if len(r.Facts) == 0 {
		b.WriteString("Không có dữ kiện.\n")
	}
	for _, f := range r.Facts {
		writeFact(&b, f)
	}

	b.WriteString("\n## Giới hạn\n\n" + Limitations + "\n")
	return b.Bytes()
}

// WriteFinding renders one finding with its reason, action and evidence.
func (r *Report) WriteFinding(b *bytes.Buffer, index int) {
	f := r.Findings[index]
	fmt.Fprintf(b, "### %s · %s", f.Rule, f.Level)
	if f.Resource != "" {
		fmt.Fprintf(b, " · `%s`", f.Resource)
	}
	fmt.Fprintf(b, "\n\n- Module: %s\n- Lý do: %s\n- Việc cần làm: %s\n",
		CodeList(f.Modules), explanations[f.Rule].reason, explanations[f.Rule].action)
	if len(f.Evidence) == 0 {
		return
	}
	b.WriteString("- Bằng chứng:\n")
	for _, i := range f.Evidence {
		b.WriteString("  ")
		writeFact(b, r.Facts[i])
	}
}

func writeFact(b *bytes.Buffer, f graph.Fact) {
	fmt.Fprintf(b, "- `%s:%d` %s `%s`", f.Path, f.Line, f.Kind, f.Source)
	if f.Target != "" {
		fmt.Fprintf(b, " → `%s`", f.Target)
	}
	fmt.Fprintf(b, " (`%s`)\n", f.Symbol)
}

// CodeList joins values as code spans.
func CodeList(values []string) string {
	if len(values) == 0 {
		return "không có"
	}
	return "`" + strings.Join(values, "`, `") + "`"
}
