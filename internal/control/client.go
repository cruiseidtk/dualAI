package control

import (
	"bufio"
	"encoding/json"
	"fmt"
	"net"

	"github.com/cruiseidtk/dualai/internal/protocol"
)

type Client struct {
	conn   net.Conn
	reader *bufio.Reader
}

func Dial(host string, port int) (*Client, error) {
	conn, err := net.Dial("tcp", net.JoinHostPort(host, fmtPort(port)))
	if err != nil {
		return nil, err
	}
	return &Client{conn: conn, reader: bufio.NewReader(conn)}, nil
}

func (c *Client) Send(msg any) error {
	raw, err := json.Marshal(msg)
	if err != nil {
		return err
	}
	raw = append(raw, '\n')
	_, err = c.conn.Write(raw)
	return err
}

func (c *Client) Recv() (ExecutorMessage, error) {
	line, err := c.reader.ReadBytes('\n')
	if err != nil {
		return nil, err
	}
	return DecodeExecutorMessage(line)
}

func (c *Client) Close() error {
	if c.conn != nil {
		return c.conn.Close()
	}
	return nil
}

type ExecutorMessage interface {
	ExecutorType() string
}

type StepReportMessage protocol.StepReport

func (StepReportMessage) ExecutorType() string { return "step_report" }

type ApprovalRequestMessage protocol.ApprovalRequest

func (ApprovalRequestMessage) ExecutorType() string { return "approval_request" }

type ExecutorFaultMessage protocol.ExecutorFault

func (ExecutorFaultMessage) ExecutorType() string { return "executor_fault" }

func DecodeExecutorMessage(raw []byte) (ExecutorMessage, error) {
	var head struct {
		Type string `json:"type"`
	}
	if err := json.Unmarshal(raw, &head); err != nil {
		return nil, err
	}
	switch head.Type {
	case "step_report":
		var msg StepReportMessage
		return msg, json.Unmarshal(raw, &msg)
	case "approval_request":
		var msg ApprovalRequestMessage
		return msg, json.Unmarshal(raw, &msg)
	case "executor_fault":
		var msg ExecutorFaultMessage
		return msg, json.Unmarshal(raw, &msg)
	default:
		return nil, fmt.Errorf("unknown executor message type %q", head.Type)
	}
}
