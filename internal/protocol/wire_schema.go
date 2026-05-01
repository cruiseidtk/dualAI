package protocol

import (
	_ "embed"
)

// WireSchema is the authoritative JSON Schema for every dualAI wire
// message. It is hand-authored to match the historical Pydantic
// schemas in src/dualai/schemas (deleted during the Python removal
// phase). The cross-runtime tests under wire_schema_test.go validate
// every emitted byte against this spec.
//
// Update this file in lockstep with internal/protocol/types.go: a
// breaking wire change MUST land in both. The drift test
// (TestRegenerateGoGoldens) provides the trip-wire.
//
//go:embed schemas/wire.json
var WireSchema []byte
