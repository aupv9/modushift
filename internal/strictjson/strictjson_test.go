package strictjson

import (
	"strings"
	"testing"
)

func TestParse(t *testing.T) {
	if _, err := Parse([]byte(` {"a": [1, -2, "x", true, {}], "b": {"a": []}} `)); err != nil {
		t.Errorf("valid document rejected: %v", err)
	}
	for name, doc := range map[string]string{
		"empty": "", "null": "null", "nested null": `{"a":[null]}`, "float": `{"a":1.0}`, "exponent": `[1e3]`,
		"duplicate key": `{"a":1,"a":1}`, "escaped duplicate": `{"a":1,"\u0061":1}`, "nested duplicate": `[{"a":1,"a":2}]`,
		"trailing data": `{} {}`, "trailing comma": `[1,]`, "missing comma": `[1 2]`, "truncated": `{"a":`,
		"BOM": "\ufeff{}", "invalid UTF-8": "\"\xff\"", "too deep": strings.Repeat("[", 40) + strings.Repeat("]", 40),
	} {
		if _, err := Parse([]byte(doc)); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}
