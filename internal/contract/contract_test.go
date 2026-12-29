package contract

import (
	"bytes"
	"os"
	"testing"

	"google.golang.org/protobuf/encoding/prototext"
	"google.golang.org/protobuf/proto"
)

const testdata = "../../contracts/testdata/"

// The Python plugin checks the same pair of files, so both sides agree on the
// wire format.
func TestScanResponseWireFormat(t *testing.T) {
	text, err := os.ReadFile(testdata + "scan_response.txtpb")
	if err != nil {
		t.Fatal(err)
	}
	wire, err := os.ReadFile(testdata + "scan_response.binpb")
	if err != nil {
		t.Fatal(err)
	}
	var want, got ScanResponse
	if err := prototext.Unmarshal(text, &want); err != nil {
		t.Fatal(err)
	}
	if err := proto.Unmarshal(wire, &got); err != nil {
		t.Fatal(err)
	}
	if !proto.Equal(&got, &want) {
		t.Errorf("decoded = %v, want %v", &got, &want)
	}
	encoded, err := proto.MarshalOptions{Deterministic: true}.Marshal(&want)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(encoded, wire) {
		t.Errorf("encoded = %x, want %x", encoded, wire)
	}
}
