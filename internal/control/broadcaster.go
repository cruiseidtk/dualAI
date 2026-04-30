package control

import (
	"encoding/json"
	"net"
	"sync"
)

type Broadcaster struct {
	listener net.Listener
	subs     map[net.Conn]bool
	mu       sync.Mutex
}

func StartBroadcaster(port int) (*Broadcaster, int, error) {
	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", fmtPort(port)))
	if err != nil {
		return nil, 0, err
	}
	b := &Broadcaster{listener: ln, subs: map[net.Conn]bool{}}
	go b.acceptLoop()
	return b, ln.Addr().(*net.TCPAddr).Port, nil
}

func (b *Broadcaster) acceptLoop() {
	for {
		conn, err := b.listener.Accept()
		if err != nil {
			return
		}
		b.mu.Lock()
		b.subs[conn] = true
		b.mu.Unlock()
		go func() {
			buf := make([]byte, 1)
			_, _ = conn.Read(buf)
			b.mu.Lock()
			delete(b.subs, conn)
			b.mu.Unlock()
			_ = conn.Close()
		}()
	}
}

func (b *Broadcaster) Publish(event map[string]any) {
	raw, err := json.Marshal(event)
	if err != nil {
		return
	}
	raw = append(raw, '\n')
	b.mu.Lock()
	defer b.mu.Unlock()
	for conn := range b.subs {
		if _, err := conn.Write(raw); err != nil {
			delete(b.subs, conn)
			_ = conn.Close()
		}
	}
}

func (b *Broadcaster) Close() error {
	b.mu.Lock()
	for conn := range b.subs {
		_ = conn.Close()
	}
	b.subs = map[net.Conn]bool{}
	b.mu.Unlock()
	if b.listener != nil {
		return b.listener.Close()
	}
	return nil
}
