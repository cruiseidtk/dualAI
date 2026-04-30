package control

import (
	"bufio"
	"encoding/json"
	"errors"
	"net"
	"strconv"
	"sync"

	"github.com/cruiseidtk/dualai/internal/protocol"
)

type Server struct {
	listener net.Listener
	conn     net.Conn
	reader   *bufio.Reader
	mu       sync.Mutex
}

func Listen(port int) (*Server, int, error) {
	ln, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", fmtPort(port)))
	if err != nil {
		return nil, 0, err
	}
	actual := ln.Addr().(*net.TCPAddr).Port
	return &Server{listener: ln}, actual, nil
}

func (s *Server) Accept() error {
	conn, err := s.listener.Accept()
	if err != nil {
		return err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.conn != nil {
		_ = conn.Close()
		return errors.New("extra planner connection refused")
	}
	s.conn = conn
	s.reader = bufio.NewReader(conn)
	return nil
}

func (s *Server) Send(msg any) error {
	s.mu.Lock()
	conn := s.conn
	s.mu.Unlock()
	if conn == nil {
		return errors.New("planner not connected")
	}
	raw, err := json.Marshal(msg)
	if err != nil {
		return err
	}
	raw = append(raw, '\n')
	_, err = conn.Write(raw)
	return err
}

func (s *Server) Recv() (protocol.PlannerMessage, error) {
	s.mu.Lock()
	reader := s.reader
	s.mu.Unlock()
	if reader == nil {
		return nil, errors.New("planner not connected")
	}
	line, err := reader.ReadBytes('\n')
	if err != nil {
		return nil, err
	}
	return protocol.DecodePlannerMessage(line)
}

func (s *Server) Close() error {
	s.mu.Lock()
	conn := s.conn
	s.conn = nil
	s.reader = nil
	s.mu.Unlock()
	if conn != nil {
		_ = conn.Close()
	}
	if s.listener != nil {
		return s.listener.Close()
	}
	return nil
}

func fmtPort(port int) string {
	if port == 0 {
		return "0"
	}
	return strconv.Itoa(port)
}
