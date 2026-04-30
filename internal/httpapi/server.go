package httpapi

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"

	"github.com/cruiseidtk/dualai/internal/agent"
	"github.com/cruiseidtk/dualai/internal/browser"
	"github.com/cruiseidtk/dualai/internal/llm"
	"github.com/cruiseidtk/dualai/internal/protocol"
	"github.com/cruiseidtk/dualai/internal/tools"
)

type Server struct {
	Workdir         string
	PlannerBackend  string
	ExecutorBackend string
	Client          llm.Client
	PlannerClient   llm.Client
	ExecutorClient  llm.Client
}

func (s Server) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("/run", s.run)
	return mux
}

func (s Server) run(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	var task protocol.Task
	if err := json.NewDecoder(r.Body).Decode(&task); err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	task = task.WithDefaults()
	if err := task.Validate(); err != nil {
		http.Error(w, err.Error(), http.StatusUnprocessableEntity)
		return
	}
	plannerClient, executorClient, err := s.clients()
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}
	router := tools.NewRouterWithBrowser(s.Workdir, browser.New(task.StartURL))
	defer router.Close()

	if r.Header.Get("Accept") == "text/event-stream" {
		s.runSSE(w, r.Context(), task, plannerClient, executorClient, router)
		return
	}
	result := agent.LocalLoop{
		Task:        task,
		PlannerLLM:  plannerClient,
		ExecutorLLM: executorClient,
		Tools:       router,
	}.Run(r.Context())
	w.Header().Set("content-type", "application/json")
	status := http.StatusOK
	if result.Status != "done" {
		status = http.StatusInternalServerError
	}
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(result)
}

func (s Server) clients() (llm.Client, llm.Client, error) {
	if s.Client != nil {
		return s.Client, s.Client, nil
	}
	plannerClient := s.PlannerClient
	executorClient := s.ExecutorClient
	var err error
	if plannerClient == nil {
		plannerClient, err = llm.NewForRole("planner", s.PlannerBackend)
		if err != nil {
			return nil, nil, err
		}
	}
	if executorClient == nil {
		executorClient, err = llm.NewForRole("executor", s.ExecutorBackend)
		if err != nil {
			return nil, nil, err
		}
	}
	return plannerClient, executorClient, nil
}

func (s Server) runSSE(w http.ResponseWriter, ctx context.Context, task protocol.Task, plannerClient llm.Client, executorClient llm.Client, router tools.Router) {
	flusher, ok := w.(http.Flusher)
	if !ok {
		http.Error(w, "streaming unsupported", http.StatusInternalServerError)
		return
	}
	w.Header().Set("content-type", "text/event-stream")
	w.Header().Set("cache-control", "no-cache")
	sink := func(event map[string]any) {
		raw, _ := json.Marshal(event)
		fmt.Fprintf(w, "data: %s\n\n", raw)
		flusher.Flush()
	}
	result := agent.LocalLoop{
		Task:        task,
		PlannerLLM:  plannerClient,
		ExecutorLLM: executorClient,
		Tools:       router,
		Sink:        sink,
	}.Run(ctx)
	raw, _ := json.Marshal(map[string]any{"type": "final", "result": result})
	fmt.Fprintf(w, "data: %s\n\n", raw)
	flusher.Flush()
}
