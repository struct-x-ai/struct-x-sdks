package structx

import (
	"context"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
)

var testPDF = []byte("%PDF-1.7\n1 0 obj\n<<>>\nendobj\n")

const docOK = `{"id":"e1","data":{"total":12.5},"confidence":0.97,"field_confidences":[],
"confidence_source":"model","model_used":"fast","latency_ms":900,
"tokens":{"input":5600,"output":120},"credits_used":4,"credits_remaining":96}`

func TestExtractFileSendsBase64AndOptions(t *testing.T) {
	var got map[string]any
	var path string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		path = r.URL.Path
		b, _ := io.ReadAll(r.Body)
		_ = json.Unmarshal(b, &got)
		w.Header().Set("Content-Type", "application/json")
		_, _ = io.WriteString(w, docOK)
	}))
	defer srv.Close()
	c := mustClient(t, srv.URL, WithHTTPClient(srv.Client()), WithRetryPolicy(fastRetry(3)))

	out, err := c.ExtractFile(context.Background(), testPDF, ExtractFileRequest{
		Schema: json.RawMessage(`{"type":"object","properties":{"total":{"type":"number"}}}`),
		Model:  "balanced", MaxCredits: 40, Fields: []string{"total"},
		Options: map[string]any{"confidence_threshold": 0.8},
	})
	if err != nil {
		t.Fatal(err)
	}
	if path != "/v1/extract/document" {
		t.Fatalf("path = %q", path)
	}
	doc := got["document"].(map[string]any)
	if doc["type"] != "base64" || doc["media_type"] != "application/pdf" ||
		doc["data"] != base64.StdEncoding.EncodeToString(testPDF) {
		t.Fatalf("document = %#v", doc)
	}
	if got["model"] != "balanced" || got["max_credits"].(float64) != 40 {
		t.Fatalf("body = %#v", got)
	}
	if _, ok := got["template_slug"]; ok {
		t.Fatal("template_slug should be absent")
	}
	if out.ConfidenceSource != "model" || out.CreditsUsed != 4 || out.ExtractionID != "e1" {
		t.Fatalf("extraction = %#v", out)
	}
}

func TestExtractFileIsNeverRetried(t *testing.T) {
	var calls int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		atomic.AddInt32(&calls, 1)
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(503)
		_, _ = io.WriteString(w, `{"error":"busy","code":"document_provider_unavailable"}`)
	}))
	defer srv.Close()
	c := mustClient(t, srv.URL, WithHTTPClient(srv.Client()), WithRetryPolicy(fastRetry(3)))

	_, err := c.ExtractFile(context.Background(), testPDF, ExtractFileRequest{TemplateSlug: "finance.invoice"})
	if !errors.Is(err, ErrServer) {
		t.Fatalf("err = %v", err)
	}
	if n := atomic.LoadInt32(&calls); n != 1 {
		t.Fatalf("calls = %d, want 1", n)
	}
	if _, ok := writePaths["/v1/extract/document"]; !ok {
		t.Fatal("/v1/extract/document must be a write path")
	}
}

func TestExtractFileRejectsAnEmptyDocument(t *testing.T) {
	c := mustClient(t, "https://api.test.struct-x.ai")
	if _, err := c.ExtractFile(context.Background(), nil, ExtractFileRequest{}); !errors.Is(err, ErrStructX) {
		t.Fatalf("err = %v", err)
	}
}

// ── Images (PNG / JPEG): media type from the bytes, the API's image limits ──

func testPNG(width, height uint32, size int) []byte {
	if size < 24 {
		size = 24
	}
	b := make([]byte, size)
	copy(b, "\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR")
	binary.BigEndian.PutUint32(b[16:20], width)
	binary.BigEndian.PutUint32(b[20:24], height)
	return b
}

func testJPEG(size int) []byte {
	b := make([]byte, size)
	copy(b, "\xff\xd8\xff\xe0\x00\x10JFIF\x00")
	return b
}

// docServer records the document object of every request it gets.
func docServer(t *testing.T) (*Client, *[]map[string]any) {
	t.Helper()
	var docs []map[string]any
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var got map[string]any
		b, _ := io.ReadAll(r.Body)
		_ = json.Unmarshal(b, &got)
		docs = append(docs, got["document"].(map[string]any))
		w.Header().Set("Content-Type", "application/json")
		_, _ = io.WriteString(w, docOK)
	}))
	t.Cleanup(srv.Close)
	return mustClient(t, srv.URL, WithHTTPClient(srv.Client()), WithRetryPolicy(fastRetry(3))), &docs
}

func TestExtractFileReadsTheMediaTypeFromTheBytes(t *testing.T) {
	cases := []struct {
		name string
		data []byte
		want string
	}{
		{"pdf", testPDF, "application/pdf"},
		{"png", testPNG(640, 480, 64), "image/png"},
		{"jpeg", testJPEG(48), "image/jpeg"},
		{"unknown signature is sent as before", []byte("hello"), "application/pdf"},
		{"pdf with junk before the header", []byte("  %PDF-1.7"), "application/pdf"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			c, docs := docServer(t)
			if _, err := c.ExtractFile(context.Background(), tc.data, ExtractFileRequest{TemplateSlug: "finance.invoice"}); err != nil {
				t.Fatal(err)
			}
			doc := (*docs)[0]
			if doc["media_type"] != tc.want || doc["data"] != base64.StdEncoding.EncodeToString(tc.data) {
				t.Fatalf("document = %#v, want media_type %q", doc, tc.want)
			}
		})
	}
}

func TestExtractFileSendsAnExplicitMediaTypeAsGiven(t *testing.T) {
	c, docs := docServer(t)
	ctx := context.Background()
	if _, err := c.ExtractFile(ctx, testPNG(10, 10, 64), ExtractFileRequest{TemplateSlug: "x", MediaType: "application/pdf"}); err != nil {
		t.Fatal(err)
	}
	if _, err := c.ExtractFile(ctx, testJPEG(48), ExtractFileRequest{TemplateSlug: "x", MediaType: "image/jpeg"}); err != nil {
		t.Fatal(err)
	}
	if (*docs)[0]["media_type"] != "application/pdf" || (*docs)[1]["media_type"] != "image/jpeg" {
		t.Fatalf("docs = %#v", *docs)
	}
}

func TestExtractFileRefusesImagesOver7MB(t *testing.T) {
	c, docs := docServer(t)
	ctx := context.Background()
	for _, tc := range []struct {
		data      []byte
		mediaType string
	}{
		{testPNG(10, 10, 7<<20+1), ""},
		{testJPEG(7<<20 + 1), ""},
		// An explicit image type gets the image limit too (the API applies it by the declared type).
		{make([]byte, 7<<20+1), " Image/PNG "},
	} {
		_, err := c.ExtractFile(ctx, tc.data, ExtractFileRequest{TemplateSlug: "x", MediaType: tc.mediaType})
		if !errors.Is(err, ErrStructX) || !strings.Contains(err.Error(), "larger than 7 MB") {
			t.Fatalf("err = %v", err)
		}
	}
	if len(*docs) != 0 {
		t.Fatalf("%d requests sent, want 0", len(*docs))
	}
	// A 7 MB image and a larger PDF are sent.
	if _, err := c.ExtractFile(ctx, testPNG(10, 10, 7<<20), ExtractFileRequest{TemplateSlug: "x"}); err != nil {
		t.Fatal(err)
	}
	bigPDF := append(append([]byte{}, testPDF...), make([]byte, 8<<20)...)
	if _, err := c.ExtractFile(ctx, bigPDF, ExtractFileRequest{TemplateSlug: "x"}); err != nil {
		t.Fatal(err)
	}
	if len(*docs) != 2 || (*docs)[0]["media_type"] != "image/png" || (*docs)[1]["media_type"] != "application/pdf" {
		t.Fatalf("docs = %d", len(*docs))
	}
}

func TestExtractFileRefusesPNGsOver8000Px(t *testing.T) {
	c, docs := docServer(t)
	ctx := context.Background()
	_, err := c.ExtractFile(ctx, testPNG(8001, 600, 64), ExtractFileRequest{TemplateSlug: "x"})
	if !errors.Is(err, ErrStructX) || !strings.Contains(err.Error(), "8001 x 600 px") {
		t.Fatalf("err = %v", err)
	}
	if _, err := c.ExtractFile(ctx, testPNG(600, 9000, 64), ExtractFileRequest{TemplateSlug: "x"}); !errors.Is(err, ErrStructX) {
		t.Fatalf("err = %v", err)
	}
	if len(*docs) != 0 {
		t.Fatalf("%d requests sent, want 0", len(*docs))
	}
	// 8000 px, a PNG without IHDR where expected, and JPEG sizes are left to the API.
	noIHDR := testPNG(9000, 9000, 64)
	copy(noIHDR[12:16], "XXXX")
	for _, data := range [][]byte{testPNG(8000, 8000, 64), noIHDR, testJPEG(48)} {
		if _, err := c.ExtractFile(ctx, data, ExtractFileRequest{TemplateSlug: "x"}); err != nil {
			t.Fatal(err)
		}
	}
	if len(*docs) != 3 {
		t.Fatalf("%d requests sent, want 3", len(*docs))
	}
}
