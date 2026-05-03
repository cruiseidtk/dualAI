package main

import (
	"bufio"
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"

	"github.com/cruiseidtk/dualai/internal/agent"
	"github.com/cruiseidtk/dualai/internal/browser"
	"github.com/cruiseidtk/dualai/internal/control"
	"github.com/cruiseidtk/dualai/internal/httpapi"
	"github.com/cruiseidtk/dualai/internal/llm"
	"github.com/cruiseidtk/dualai/internal/observe"
	"github.com/cruiseidtk/dualai/internal/protocol"
	"github.com/cruiseidtk/dualai/internal/tools"
)

const controlPortFile = "var/dualai-control.port"
const watchPortFile = "var/dualai.port"

func main() {
	loadDotEnv(".env")
	if len(os.Args) < 2 {
		usage()
		os.Exit(2)
	}
	var err error
	switch os.Args[1] {
	case "executor":
		err = runExecutor(os.Args[2:])
	case "watch":
		err = runWatch(os.Args[2:])
	case "planner":
		err = runPlanner(os.Args[2:])
	case "run":
		err = runSingle(os.Args[2:])
	case "doctor":
		err = runDoctor()
	case "serve":
		err = runServe(os.Args[2:])
	default:
		usage()
		os.Exit(2)
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "error:", err)
		os.Exit(1)
	}
}

func usage() {
	fmt.Fprintln(os.Stderr, "usage: dualai <run|planner|executor|watch|doctor|serve> [options]")
}

func runSingle(args []string) error {
	fs := flag.NewFlagSet("run", flag.ContinueOnError)
	noWatch := fs.Bool("no-watch", false, "disable watch broadcaster")
	quiet := fs.Bool("quiet", false, "suppress live event rendering")
	noURL := fs.Bool("no-url", false, "skip git-remote URL derivation")
	workdirFlag := fs.String("workdir", "", "cwd-jail root")
	plannerBackend := fs.String("planner", "", "planner backend")
	executorBackend := fs.String("executor", "", "executor backend")
	skipPreflight := fs.Bool("skip-preflight", false, "skip startup backend availability check")
	if err := fs.Parse(args); err != nil {
		return err
	}
	goal, err := resolveGoal("dualai run", fs.Args())
	if err != nil {
		return err
	}
	startURL, err := resolveURL(*noURL)
	if err != nil {
		return err
	}
	workdir, err := resolveWorkdir(*workdirFlag)
	if err != nil {
		return err
	}
	if err := ensureDotEnv(workdir); err != nil {
		return err
	}
	plannerClient, err := llm.NewForRole("planner", *plannerBackend)
	if err != nil {
		return err
	}
	executorClient, err := llm.NewForRole("executor", *executorBackend)
	if err != nil {
		return err
	}
	if !*skipPreflight {
		if err := llm.PreflightRoles(context.Background(), plannerClient, executorClient); err != nil {
			return err
		}
	}
	sink, cleanup, err := makeSink(!*quiet, !*noWatch)
	if err != nil {
		return err
	}
	defer cleanup()
	task := protocol.Task{Goal: goal, StartURL: startURL, Constraints: protocol.DefaultConstraints()}
	router := tools.NewRouterWithBrowser(workdir, browser.New(startURL))
	defer router.Close()
	result := agent.LocalLoop{
		Task:        task,
		PlannerLLM:  plannerClient,
		ExecutorLLM: executorClient,
		Tools:       router,
		Sink:        sink,
	}.Run(context.Background())
	return printResult(result)
}

func runExecutor(args []string) error {
	fs := flag.NewFlagSet("executor", flag.ContinueOnError)
	backend := fs.String("executor", "", "executor LLM backend: api, claude, codex, gemini")
	workdirFlag := fs.String("workdir", "", "cwd-jail root for shell + filesystem tools")
	portFlag := fs.Int("port", 0, "executor control port")
	quiet := fs.Bool("quiet", false, "suppress live event rendering")
	skipPreflight := fs.Bool("skip-preflight", false, "skip startup backend availability check")
	if err := fs.Parse(args); err != nil {
		return err
	}
	absWorkdir, err := resolveWorkdir(*workdirFlag)
	if err != nil {
		return err
	}
	if err := ensureDotEnv(absWorkdir); err != nil {
		return err
	}
	client, err := llm.New(*backend)
	if err != nil {
		return err
	}
	if !*skipPreflight {
		if err := client.Preflight(context.Background()); err != nil {
			return fmt.Errorf("executor unavailable: %w", err)
		}
	}
	server, port, err := control.Listen(*portFlag)
	if err != nil {
		return err
	}
	defer server.Close()
	if err := writePortFile(controlPortFile, port); err != nil {
		return err
	}
	defer os.Remove(controlPortFile)

	fmt.Fprintf(os.Stderr, "[executor] listening on 127.0.0.1:%d — run `dualai planner` in another terminal\n", port)
	fmt.Fprintf(os.Stderr, "[workdir] %s\n", absWorkdir)
	if err := server.Accept(); err != nil {
		return err
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt)
	defer stop()
	var sink agent.EventSink
	if !*quiet {
		sink = agent.LocalSink
	}
	router := tools.NewRouterWithBrowser(absWorkdir, browser.New(nil))
	defer router.Close()
	loop := agent.ExecutorLoop{
		Server: server,
		LLM:    client,
		Tools:  router,
		Sink:   sink,
	}
	return loop.Run(ctx)
}

func runPlanner(args []string) error {
	fs := flag.NewFlagSet("planner", flag.ContinueOnError)
	noWatch := fs.Bool("no-watch", false, "disable watch broadcaster")
	quiet := fs.Bool("quiet", false, "suppress live event rendering")
	noURL := fs.Bool("no-url", false, "skip git-remote URL derivation")
	backendFlag := fs.String("planner", "", "planner backend")
	controlPort := fs.Int("control-port", 0, "executor control port")
	workdirFlag := fs.String("workdir", "", "directory containing .env (planner does no FS work; this only locates config)")
	skipPreflight := fs.Bool("skip-preflight", false, "skip startup backend availability check")
	if err := fs.Parse(args); err != nil {
		return err
	}
	goal, err := resolveGoal("dualai planner", fs.Args())
	if err != nil {
		return err
	}
	startURL, err := resolveURL(*noURL)
	if err != nil {
		return err
	}
	workdir, err := resolveWorkdir(*workdirFlag)
	if err != nil {
		return err
	}
	if err := ensureDotEnv(workdir); err != nil {
		return err
	}
	port := *controlPort
	if port == 0 {
		port, err = readPortFile(controlPortFile)
		if err != nil {
			return fmt.Errorf("no executor port (looked in %s)", controlPortFile)
		}
	}
	client, err := llm.NewForRole("planner", *backendFlag)
	if err != nil {
		return err
	}
	if !*skipPreflight {
		if err := client.Preflight(context.Background()); err != nil {
			return fmt.Errorf("planner unavailable: %w", err)
		}
	}
	conn, err := control.Dial("127.0.0.1", port)
	if err != nil {
		return err
	}
	defer conn.Close()
	sink, cleanup, err := makeSink(!*quiet, !*noWatch)
	if err != nil {
		return err
	}
	defer cleanup()
	task := protocol.Task{Goal: goal, StartURL: startURL, Constraints: protocol.DefaultConstraints()}
	result := agent.PlannerLoop{Task: task, Client: conn, LLM: client, Sink: sink}.Run(context.Background())
	return printResult(result)
}

func runWatch(args []string) error {
	fs := flag.NewFlagSet("watch", flag.ContinueOnError)
	role := fs.String("role", "", "filter events to planner or executor")
	portFlag := fs.Int("port", 0, "watch port")
	if err := fs.Parse(args); err != nil {
		return err
	}
	port := *portFlag
	if port == 0 {
		var err error
		port, err = readPortFile(watchPortFile)
		if err != nil {
			return fmt.Errorf("no active planner (looked for port in %s)", watchPortFile)
		}
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt)
	defer stop()
	return control.Watch(ctx, "127.0.0.1", port, *role, observe.Render)
}

func runDoctor() error {
	fmt.Println("dualai doctor")
	ctx := context.Background()
	for _, name := range llm.KnownCLIBackends {
		client := llm.CLIClient{Cmd: []string{name}}
		if err := client.Preflight(ctx); err != nil {
			fmt.Printf("  missing %-8s\n", name)
			continue
		}
		path, _ := exec.LookPath(name)
		fmt.Printf("  ok %-8s %s\n", name, path)
	}
	if err := (llm.AnthropicClient{APIKey: os.Getenv("ANTHROPIC_API_KEY")}).Preflight(ctx); err != nil {
		fmt.Println("  missing ANTHROPIC_API_KEY")
	} else {
		fmt.Println("  ok ANTHROPIC_API_KEY")
	}
	return nil
}

func runServe(args []string) error {
	fs := flag.NewFlagSet("serve", flag.ContinueOnError)
	host := fs.String("host", "127.0.0.1", "listen host")
	port := fs.Int("port", 8000, "listen port")
	workdirFlag := fs.String("workdir", "", "cwd-jail root")
	plannerBackend := fs.String("planner", "", "planner backend")
	executorBackend := fs.String("executor", "", "executor backend")
	skipPreflight := fs.Bool("skip-preflight", false, "skip startup backend availability check")
	if err := fs.Parse(args); err != nil {
		return err
	}
	workdir, err := resolveWorkdir(*workdirFlag)
	if err != nil {
		return err
	}
	if err := ensureDotEnv(workdir); err != nil {
		return err
	}
	if !*skipPreflight {
		plannerClient, err := llm.NewForRole("planner", *plannerBackend)
		if err != nil {
			return err
		}
		executorClient, err := llm.NewForRole("executor", *executorBackend)
		if err != nil {
			return err
		}
		if err := llm.PreflightRoles(context.Background(), plannerClient, executorClient); err != nil {
			return err
		}
	}
	addr := fmt.Sprintf("%s:%d", *host, *port)
	listener, err := net.Listen("tcp", addr)
	if err != nil {
		return err
	}
	// Print the actually-bound port so callers passing --port 0 (random)
	// can read it from stderr; tests and smoke scripts rely on this.
	fmt.Fprintf(os.Stderr, "[http] listening on http://%s\n", listener.Addr())
	server := httpapi.Server{
		Workdir:         workdir,
		PlannerBackend:  *plannerBackend,
		ExecutorBackend: *executorBackend,
	}
	return http.Serve(listener, server.Handler())
}

func makeSink(local, publish bool) (agent.EventSink, func(), error) {
	var b *control.Broadcaster
	cleanup := func() {}
	if publish {
		var port int
		var err error
		b, port, err = control.StartBroadcaster(0)
		if err != nil {
			return nil, cleanup, err
		}
		if err := writePortFile(watchPortFile, port); err != nil {
			_ = b.Close()
			return nil, cleanup, err
		}
		fmt.Fprintf(os.Stderr, "[watch] listening on 127.0.0.1:%d — `dualai watch` in another terminal\n", port)
		cleanup = func() {
			_ = b.Close()
			_ = os.Remove(watchPortFile)
		}
	}
	return func(event map[string]any) {
		if local {
			agent.LocalSink(event)
		}
		if b != nil {
			b.Publish(event)
		}
	}, cleanup, nil
}

func printResult(result protocol.RunResult) error {
	raw, err := json.MarshalIndent(result, "", "  ")
	if err != nil {
		return err
	}
	fmt.Println(string(raw))
	if result.Status != "done" {
		return fmt.Errorf("%s", result.Reason)
	}
	return nil
}

func writePortFile(path string, port int) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	return os.WriteFile(path, []byte(strconv.Itoa(port)), 0o644)
}

func readPortFile(path string) (int, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return 0, err
	}
	return strconv.Atoi(strings.TrimSpace(string(raw)))
}

func resolveGoal(promptLabel string, args []string) (string, error) {
	goal := strings.TrimSpace(strings.Join(args, " "))
	if goal != "" {
		return goal, nil
	}
	fmt.Fprintf(os.Stderr, "%s — type your goal and press Enter.\n", promptLabel)
	fmt.Fprint(os.Stderr, "goal> ")
	reader := bufio.NewReader(os.Stdin)
	line, err := reader.ReadString('\n')
	if err != nil && strings.TrimSpace(line) == "" {
		return "", err
	}
	goal = strings.TrimSpace(line)
	if goal == "" {
		return "", fmt.Errorf("empty goal")
	}
	return goal, nil
}

func resolveWorkdir(value string) (string, error) {
	workdir := value
	if workdir == "" {
		cwd, err := os.Getwd()
		if err != nil {
			return "", err
		}
		workdir = cwd
	}
	abs, err := filepath.Abs(workdir)
	if err != nil {
		return "", err
	}
	info, err := os.Stat(abs)
	if err != nil || !info.IsDir() {
		return "", fmt.Errorf("workdir is not a directory: %s", abs)
	}
	return abs, nil
}

func resolveURL(noURL bool) (*string, error) {
	if noURL {
		fmt.Fprintln(os.Stderr, "[url] (none — pure code/shell task)")
		return nil, nil
	}
	out, err := exec.Command("git", "remote", "get-url", "origin").Output()
	if err != nil {
		return nil, fmt.Errorf("current directory is not a git repo or has no origin remote (pass --no-url for code/shell tasks)")
	}
	url := normalizeRemote(strings.TrimSpace(string(out)))
	fmt.Fprintf(os.Stderr, "[url] %s  (from git remote)\n", url)
	return &url, nil
}

func normalizeRemote(remote string) string {
	if strings.HasPrefix(remote, "git@") {
		rest := strings.TrimPrefix(remote, "git@")
		host, path, ok := strings.Cut(rest, ":")
		if ok {
			remote = "https://" + resolveSSHAlias(host) + "/" + path
		}
	} else if strings.HasPrefix(remote, "ssh://") {
		rest := strings.TrimPrefix(remote, "ssh://")
		if _, after, ok := strings.Cut(rest, "@"); ok {
			rest = after
		}
		host, path, ok := strings.Cut(rest, "/")
		if ok {
			remote = "https://" + resolveSSHAlias(host) + "/" + path
		}
	}
	return strings.TrimSuffix(remote, ".git")
}

func resolveSSHAlias(host string) string {
	raw, err := os.ReadFile(filepath.Join(os.Getenv("HOME"), ".ssh", "config"))
	if err != nil {
		return host
	}
	current := false
	for _, line := range strings.Split(string(raw), "\n") {
		line = strings.TrimSpace(line)
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		fields := strings.Fields(line)
		if len(fields) < 2 {
			continue
		}
		switch strings.ToLower(fields[0]) {
		case "host":
			current = false
			for _, pattern := range fields[1:] {
				if pattern == host {
					current = true
				}
			}
		case "hostname":
			if current {
				return fields[1]
			}
		}
	}
	return host
}

// ensureDotEnv loads <workdir>/.env if present. When missing and stdin is
// a TTY it prompts the operator interactively, writes the file, and loads
// it. When missing on a non-TTY (CI / pipe) it writes a commented template
// and returns an error so the caller can stop with a clear message.
func ensureDotEnv(workdir string) error {
	return ensureDotEnvWith(workdir, os.Stdin, os.Stderr, stdinIsTTY())
}

func ensureDotEnvWith(workdir string, in io.Reader, out io.Writer, interactive bool) error {
	path := filepath.Join(workdir, ".env")
	if _, err := os.Stat(path); err == nil {
		loadDotEnv(path)
		return nil
	}
	if !interactive {
		if err := os.WriteFile(path, []byte(dotEnvTemplate), 0o644); err != nil {
			return err
		}
		return fmt.Errorf("no .env in %s; wrote template — edit it and re-run", workdir)
	}
	fmt.Fprintf(out, "dualai: no .env in %s — let's create one.\n", workdir)
	values, err := promptDotEnvValues(in, out)
	if err != nil {
		return err
	}
	if err := os.WriteFile(path, []byte(renderDotEnv(values)), 0o644); err != nil {
		return err
	}
	fmt.Fprintf(out, "[env] wrote %s, continuing...\n", path)
	loadDotEnv(path)
	return nil
}

type dotEnvValues struct {
	Planner  string
	Executor string
	APIKey   string
}

func promptDotEnvValues(in io.Reader, out io.Writer) (dotEnvValues, error) {
	reader := bufio.NewReader(in)
	valid := map[string]bool{"api": true, "claude": true, "codex": true, "gemini": true}
	planner, err := promptChoice(reader, out, "planner backend [api/claude/codex/gemini]", "claude", valid)
	if err != nil {
		return dotEnvValues{}, err
	}
	executor, err := promptChoice(reader, out, "executor backend [api/claude/codex/gemini]", "claude", valid)
	if err != nil {
		return dotEnvValues{}, err
	}
	apiKey := ""
	if planner == "api" || executor == "api" {
		apiKey, err = promptLine(reader, out, "ANTHROPIC_API_KEY (paste your key)")
		if err != nil {
			return dotEnvValues{}, err
		}
	}
	return dotEnvValues{Planner: planner, Executor: executor, APIKey: apiKey}, nil
}

func promptChoice(r *bufio.Reader, w io.Writer, label, def string, valid map[string]bool) (string, error) {
	for {
		fmt.Fprintf(w, "%s (default: %s): ", label, def)
		line, err := r.ReadString('\n')
		if err != nil && line == "" {
			return "", err
		}
		v := strings.TrimSpace(line)
		if v == "" {
			return def, nil
		}
		if valid[v] {
			return v, nil
		}
		fmt.Fprintf(w, "  invalid value %q — pick one of api/claude/codex/gemini\n", v)
	}
}

func promptLine(r *bufio.Reader, w io.Writer, label string) (string, error) {
	fmt.Fprintf(w, "%s: ", label)
	line, err := r.ReadString('\n')
	if err != nil && line == "" {
		return "", err
	}
	return strings.TrimSpace(line), nil
}

func renderDotEnv(v dotEnvValues) string {
	var b strings.Builder
	b.WriteString("# dualai backend selection — pick one of: api, claude, codex, gemini\n")
	fmt.Fprintf(&b, "DUALAI_PLANNER_CLI=%s\n", v.Planner)
	fmt.Fprintf(&b, "DUALAI_EXECUTOR_CLI=%s\n", v.Executor)
	b.WriteString("\n# Required only if any backend above is set to \"api\"\n")
	if v.APIKey != "" {
		fmt.Fprintf(&b, "ANTHROPIC_API_KEY=%s\n", v.APIKey)
	} else {
		b.WriteString("# ANTHROPIC_API_KEY=sk-...\n")
	}
	return b.String()
}

const dotEnvTemplate = `# dualai backend selection — pick one of: api, claude, codex, gemini
DUALAI_PLANNER_CLI=claude
DUALAI_EXECUTOR_CLI=claude

# Required only if any backend above is set to "api"
# ANTHROPIC_API_KEY=sk-...
`

func stdinIsTTY() bool {
	fi, err := os.Stdin.Stat()
	if err != nil {
		return false
	}
	return (fi.Mode() & os.ModeCharDevice) != 0
}

func loadDotEnv(path string) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return
	}
	for _, line := range strings.Split(string(raw), "\n") {
		line = strings.TrimSpace(line)
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		key, val, ok := strings.Cut(line, "=")
		if !ok {
			continue
		}
		key = strings.TrimSpace(key)
		val = strings.Trim(strings.TrimSpace(val), `"'`)
		if key != "" && os.Getenv(key) == "" {
			_ = os.Setenv(key, val)
		}
	}
}
