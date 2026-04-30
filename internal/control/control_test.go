package control

import (
	"net"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/cruiseidtk/dualai/internal/protocol"
)

func TestServerClientRoundTrip(t *testing.T) {
	server, port, err := Listen(0)
	if err != nil {
		t.Fatalf("Listen: %v", err)
	}
	t.Cleanup(func() { _ = server.Close() })

	type accepted struct {
		err error
	}
	acceptCh := make(chan accepted, 1)
	go func() {
		acceptCh <- accepted{server.Accept()}
	}()

	client, err := Dial("127.0.0.1", port)
	if err != nil {
		t.Fatalf("Dial: %v", err)
	}
	t.Cleanup(func() { _ = client.Close() })

	select {
	case a := <-acceptCh:
		if a.err != nil {
			t.Fatalf("Accept: %v", a.err)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("Accept timeout")
	}

	// Server (executor) → client (planner) direction: planner reads via Recv.
	go func() {
		_ = server.Send(protocol.NewStepReport(1, protocol.EmptyObservation(1)))
	}()
	msg, err := client.Recv()
	if err != nil {
		t.Fatalf("client.Recv: %v", err)
	}
	if msg.ExecutorType() != "step_report" {
		t.Fatalf("got %s, want step_report", msg.ExecutorType())
	}

	// Client (planner) → server (executor) direction.
	go func() {
		_ = client.Send(protocol.Start{Type: "start", Goal: "hi"})
	}()
	plannerMsg, err := server.Recv()
	if err != nil {
		t.Fatalf("server.Recv: %v", err)
	}
	if plannerMsg.PlannerType() != "start" {
		t.Fatalf("got %s, want start", plannerMsg.PlannerType())
	}
}

func TestServerRejectsSecondConnection(t *testing.T) {
	server, port, err := Listen(0)
	if err != nil {
		t.Fatalf("Listen: %v", err)
	}
	t.Cleanup(func() { _ = server.Close() })

	go func() { _ = server.Accept() }()
	first, err := Dial("127.0.0.1", port)
	if err != nil {
		t.Fatalf("first Dial: %v", err)
	}
	t.Cleanup(func() { _ = first.Close() })
	// Give the server time to bind first conn.
	time.Sleep(50 * time.Millisecond)

	// Second accept should reject the second connection.
	rejectCh := make(chan error, 1)
	go func() { rejectCh <- server.Accept() }()
	second, err := Dial("127.0.0.1", port)
	if err != nil {
		t.Fatalf("second Dial: %v", err)
	}
	t.Cleanup(func() { _ = second.Close() })

	select {
	case err := <-rejectCh:
		if err == nil {
			t.Fatal("expected second Accept to error")
		}
	case <-time.After(2 * time.Second):
		t.Fatal("second Accept did not return")
	}
}

func TestServerSendBeforeConnectFails(t *testing.T) {
	server, _, err := Listen(0)
	if err != nil {
		t.Fatalf("Listen: %v", err)
	}
	t.Cleanup(func() { _ = server.Close() })
	if err := server.Send(map[string]any{"x": 1}); err == nil {
		t.Fatal("expected Send before Accept to error")
	}
	if _, err := server.Recv(); err == nil {
		t.Fatal("expected Recv before Accept to error")
	}
}

func TestDecodeExecutorMessage(t *testing.T) {
	cases := []struct {
		raw  string
		want string
	}{
		{`{"type":"step_report","step":1,"observation":{"step":1,"url":"","title":"","aria_snapshot":"","interactables":[],"errors":[],"tool_outputs":[]}}`, "step_report"},
		{`{"type":"approval_request","step":1,"action":{"action":"bash","command":"ls"},"reason":"x"}`, "approval_request"},
		{`{"type":"executor_fault","step":1,"error":"boom"}`, "executor_fault"},
	}
	for _, tc := range cases {
		msg, err := DecodeExecutorMessage([]byte(tc.raw))
		if err != nil {
			t.Fatalf("DecodeExecutorMessage(%s): %v", tc.raw, err)
		}
		if msg.ExecutorType() != tc.want {
			t.Fatalf("got %s, want %s", msg.ExecutorType(), tc.want)
		}
	}
	if _, err := DecodeExecutorMessage([]byte(`{"type":"???"}`)); err == nil {
		t.Fatal("expected error for unknown executor message type")
	}
	if _, err := DecodeExecutorMessage([]byte(`not json`)); err == nil {
		t.Fatal("expected error for malformed JSON")
	}
}

func TestBroadcasterPublishToSubscriber(t *testing.T) {
	b, port, err := StartBroadcaster(0)
	if err != nil {
		t.Fatalf("StartBroadcaster: %v", err)
	}
	t.Cleanup(func() { _ = b.Close() })

	conn, err := net.Dial("tcp", net.JoinHostPort("127.0.0.1", strconv.Itoa(port)))
	if err != nil {
		t.Fatalf("Dial subscriber: %v", err)
	}
	t.Cleanup(func() { _ = conn.Close() })

	// Wait for accept loop to register the subscriber.
	deadline := time.Now().Add(2 * time.Second)
	for {
		b.mu.Lock()
		n := len(b.subs)
		b.mu.Unlock()
		if n == 1 {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("subscriber not registered")
		}
		time.Sleep(10 * time.Millisecond)
	}

	b.Publish(map[string]any{"type": "planner", "step": 1, "next_goal": "list"})

	_ = conn.SetReadDeadline(time.Now().Add(2 * time.Second))
	buf := make([]byte, 256)
	n, err := conn.Read(buf)
	if err != nil {
		t.Fatalf("subscriber Read: %v", err)
	}
	got := string(buf[:n])
	if !strings.Contains(got, `"type":"planner"`) || !strings.Contains(got, `"next_goal":"list"`) {
		t.Fatalf("payload missing fields: %s", got)
	}
	if got[len(got)-1] != '\n' {
		t.Fatalf("payload not newline-terminated: %q", got)
	}
}

func TestBroadcasterCloseDropsSubscribers(t *testing.T) {
	b, port, err := StartBroadcaster(0)
	if err != nil {
		t.Fatalf("StartBroadcaster: %v", err)
	}
	conn, err := net.Dial("tcp", net.JoinHostPort("127.0.0.1", strconv.Itoa(port)))
	if err != nil {
		t.Fatalf("Dial subscriber: %v", err)
	}
	t.Cleanup(func() { _ = conn.Close() })

	deadline := time.Now().Add(2 * time.Second)
	for {
		b.mu.Lock()
		n := len(b.subs)
		b.mu.Unlock()
		if n == 1 {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("subscriber not registered")
		}
		time.Sleep(10 * time.Millisecond)
	}

	if err := b.Close(); err != nil {
		t.Fatalf("Close: %v", err)
	}
	// After close, subscribers map is cleared.
	b.mu.Lock()
	defer b.mu.Unlock()
	if len(b.subs) != 0 {
		t.Fatalf("expected empty subs, got %d", len(b.subs))
	}
}

func TestAllowedRole(t *testing.T) {
	cases := []struct {
		role string
		typ  string
		want bool
	}{
		{"", "anything", true},
		{"planner", "planner", true},
		{"planner", "executor", false},
		{"planner", "approval_request", true},
		{"executor", "executor", true},
		{"executor", "executor_fault", true},
		{"executor", "planner", false},
		{"unknown", "anything", true}, // unknown role acts as wildcard
	}
	for _, tc := range cases {
		if got := allowedRole(tc.role, tc.typ); got != tc.want {
			t.Errorf("allowedRole(%q, %q)=%v, want %v", tc.role, tc.typ, got, tc.want)
		}
	}
}

func TestRoleOrAll(t *testing.T) {
	if roleOrAll("") != "all" {
		t.Fatal("empty role should display as 'all'")
	}
	if roleOrAll("planner") != "planner" {
		t.Fatal("non-empty role should pass through")
	}
}

func TestFmtPort(t *testing.T) {
	if fmtPort(0) != "0" {
		t.Fatal("zero port should format as '0'")
	}
	if fmtPort(12345) != "12345" {
		t.Fatal("non-zero port should format as decimal")
	}
}

