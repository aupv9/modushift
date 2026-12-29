package plan

import (
	"bytes"
	"errors"
	"fmt"
	"maps"
	"slices"

	"github.com/aupv9/modushift/internal/graph"
	"github.com/aupv9/modushift/internal/report"
	"github.com/aupv9/modushift/internal/rules"
)

// Plan is the checklist for one module. Fields are declared in JSON key order.
type Plan struct {
	FindingIndexes []int    `json:"finding_indexes"`
	Fingerprint    string   `json:"fingerprint"`
	Incoming       []string `json:"incoming"`
	Module         string   `json:"module"`
	Outgoing       []string `json:"outgoing"`
	Partial        bool     `json:"partial"`
	ReadTables     []string `json:"read_tables"`
	Schema         int      `json:"schema"`
	Status         string   `json:"status"`
	Steps          []string `json:"steps"`
	Tests          []string `json:"tests"`
	WriteTables    []string `json:"write_tables"`
}

type item struct{ code, text string }

// checklist holds the step and test added by each rule (TSD section 7).
var checklist = map[string]struct{ step, test item }{
	"R01": {item{"BREAK_CYCLE", "Thay một phụ thuộc trong vòng bằng port hoặc event đã review."},
		item{"NO_CYCLE", "Vòng gọi giữa các module biến mất."}},
	"R02": {item{"ROUTE_TO_OWNER", "Chuyển lệnh ghi qua module owner của bảng."},
		item{"OWNER_WRITE", "Không còn module nào ngoài owner ghi bảng."}},
	"R03": {item{"SINGLE_WRITER", "Thống nhất một nơi duy nhất ghi bảng."},
		item{"CONCURRENT_WRITE", "Retry không gây ghi lặp."}},
	"R04": {item{"TRACE_TRANSACTION", "Kiểm tra callee, thời điểm commit và cách bù trừ."},
		item{"ROLLBACK", "Gây lỗi sau bước thứ hai rồi so trạng thái hai bảng."}},
	"R05": {item{"CONFIRM_DATA_ACCESS", "Xác nhận chủ bảng và API đọc dữ liệu."},
		item{"DATA_CONTRACT", "Kết quả đọc qua API tương đương kết quả cũ."}},
	"R06": {item{"RESOLVE_DYNAMIC", "Làm rõ symbol hoặc SQL động."},
		item{"RESOLUTION", "Fixture mới xác định được đích."}},
	"R07": {item{"RESTORE_COVERAGE", "Sửa file lỗi và phạm vi module."},
		item{"FULL_SCAN", "Quét lại không thiếu file."}},
}

var (
	confirmBoundary  = item{"CONFIRM_BOUNDARY", "Xác nhận ranh giới module và mục đích tách."}
	rescan           = item{"RESCAN", "Quét lại sau khi xử lý các mục trên."}
	designPort       = item{"DESIGN_PORT", "Đề xuất chữ ký port và chiến lược quay lại. Chưa sửa code."}
	characterization = item{"CHARACTERIZATION", "Ghi lại hành vi hiện tại ở happy path, khi lỗi và khi retry."}
	contractTest     = item{"CONTRACT", "API đúng cả khi timeout và khi request bị gửi trùng."}
)

// descriptions maps every step and test code to its explanation.
var descriptions = func() map[string]string {
	m := make(map[string]string)
	for _, i := range []item{confirmBoundary, rescan, designPort, characterization, contractTest} {
		m[i.code] = i.text
	}
	for _, c := range checklist {
		m[c.step.code], m[c.test.code] = c.step.text, c.test.text
	}
	return m
}()

// Build derives the plan for module from a validated report.
func Build(r *report.Report, module string) (*Plan, error) {
	status, ok := r.Statuses[module]
	if !ok {
		return nil, errors.New("--module is not in the report")
	}
	g := graph.New(slices.Collect(maps.Keys(r.Statuses)), r.Facts)
	p := &Plan{
		FindingIndexes: []int{},
		Fingerprint:    r.Fingerprint,
		Incoming:       g.Incoming(module),
		Module:         module,
		Outgoing:       g.Outgoing(module),
		Partial:        r.Partial,
		ReadTables:     tables(r, module, graph.Read),
		Schema:         report.Schema,
		Status:         status,
		Steps:          []string{confirmBoundary.code},
		Tests:          []string{characterization.code},
		WriteTables:    tables(r, module, graph.Write),
	}
	for i, f := range r.Findings { // sorted by rule
		if !slices.Contains(f.Modules, module) {
			continue
		}
		p.FindingIndexes = append(p.FindingIndexes, i)
		if c := checklist[f.Rule]; !slices.Contains(p.Steps, c.step.code) {
			p.Steps = append(p.Steps, c.step.code)
			p.Tests = append(p.Tests, c.test.code)
		}
	}
	if status == rules.Candidate {
		p.Steps = append(p.Steps, designPort.code)
		p.Tests = append(p.Tests, contractTest.code)
	} else {
		p.Steps = append(p.Steps, rescan.code)
	}
	return p, nil
}

func tables(r *report.Report, module string, kind graph.Kind) []string {
	result := []string{}
	for _, f := range r.Facts {
		if f.Kind == kind && f.Source == module {
			result = append(result, f.Target)
		}
	}
	slices.Sort(result)
	return slices.Compact(result)
}

// Markdown renders the plan with the evidence from its report.
func (p *Plan) Markdown(r *report.Report) []byte {
	var b bytes.Buffer
	fmt.Fprintf(&b, "# Kế hoạch cho module `%s`\n\n", p.Module)
	b.WriteString("**Bắt buộc review thủ công trước khi extraction.** Kế hoạch này không tạo patch và không sửa mã nguồn.\n\n")
	if p.Partial {
		b.WriteString("**Báo cáo nguồn chỉ là một phần:** phạm vi quét bị thiếu, các phụ thuộc dưới đây có thể chưa đủ.\n\n")
	}
	fmt.Fprintf(&b, "- Trạng thái: %s\n", p.Status)
	fmt.Fprintf(&b, "- Module gọi tới: %s\n", report.CodeList(p.Incoming))
	fmt.Fprintf(&b, "- Module được gọi: %s\n", report.CodeList(p.Outgoing))
	fmt.Fprintf(&b, "- Bảng đọc: %s\n", report.CodeList(p.ReadTables))
	fmt.Fprintf(&b, "- Bảng ghi: %s\n", report.CodeList(p.WriteTables))
	fmt.Fprintf(&b, "- Fingerprint chép từ báo cáo, chưa đối chiếu với mã nguồn: `%s`\n", p.Fingerprint)

	b.WriteString("\n## Các bước\n\n")
	for i, code := range p.Steps {
		fmt.Fprintf(&b, "%d. **%s:** %s\n", i+1, code, descriptions[code])
	}
	b.WriteString("\n## Kiểm thử\n\n")
	for _, code := range p.Tests {
		fmt.Fprintf(&b, "- **%s:** %s\n", code, descriptions[code])
	}

	b.WriteString("\n## Phát hiện liên quan\n")
	if len(p.FindingIndexes) == 0 {
		b.WriteString("\nKhông có phát hiện.\n")
	}
	for _, i := range p.FindingIndexes {
		b.WriteString("\n")
		r.WriteFinding(&b, i)
	}
	b.WriteString("\n## Giới hạn\n\n" + report.Limitations + "\n")
	return b.Bytes()
}
