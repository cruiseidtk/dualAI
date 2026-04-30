package control

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"net"
)

func Watch(ctx context.Context, host string, port int, role string, render func(map[string]any) string) error {
	conn, err := net.Dial("tcp", net.JoinHostPort(host, fmtPort(port)))
	if err != nil {
		return err
	}
	defer conn.Close()
	fmt.Printf("\033[2mwatching %s:%d role=%s — ctrl-C to detach\033[0m\n", host, port, roleOrAll(role))
	done := make(chan error, 1)
	go func() {
		scanner := bufio.NewScanner(conn)
		for scanner.Scan() {
			var event map[string]any
			if err := json.Unmarshal(scanner.Bytes(), &event); err != nil {
				continue
			}
			if !allowedRole(role, valueString(event["type"])) {
				continue
			}
			if line := render(event); line != "" {
				fmt.Println(line)
			}
		}
		done <- scanner.Err()
	}()
	select {
	case <-ctx.Done():
		return nil
	case err := <-done:
		return err
	}
}

func valueString(value any) string {
	if s, ok := value.(string); ok {
		return s
	}
	return ""
}

func allowedRole(role, typ string) bool {
	if role == "" {
		return true
	}
	planner := map[string]bool{
		"planner": true, "approval_request": true, "approval_decision": true,
		"done": true, "aborted": true,
	}
	executor := map[string]bool{
		"executor": true, "executor_recv_start": true, "executor_recv_goal": true,
		"executor_recv_end": true, "executor_fault": true, "approval_request": true,
		"approval_decision": true, "action_result": true, "done": true, "aborted": true,
	}
	if role == "planner" {
		return planner[typ]
	}
	if role == "executor" {
		return executor[typ]
	}
	return true
}

func roleOrAll(role string) string {
	if role == "" {
		return "all"
	}
	return role
}
