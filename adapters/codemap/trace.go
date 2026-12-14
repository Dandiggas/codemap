// Package codemap records selected values in a trusted local app.
package codemap

import (
	"encoding/json"
	"os"
	"strings"
	"time"
)

func selectValue(v any, fields string, depth int) any {
	if depth >= 5 {
		return "[depth limit]"
	}
	switch x := v.(type) {
	case map[string]any:
		values := map[string]any{}
		for k, entry := range x {
			if !strings.Contains(k, ",") && strings.Contains(fields, ","+k+",") {
				values[k] = selectValue(entry, fields, depth+1)
			}
		}
		return values
	case []any:
		var values []any
		for i, entry := range x {
			if i >= 8 {
				break
			}
			values = append(values, selectValue(entry, fields, depth+1))
		}
		return values
	case bool, int, int8, int16, int32, int64, uint, uint8, uint16, uint32, uint64, float32, float64, string, nil:
		return x
	default:
		return "[hidden]"
	}
}

func Start(request, span, parent, file, name string, input map[string]any) func(any) {
	target := os.Getenv("CODEMAP_TRACE_FILE")
	fields := "," + os.Getenv("CODEMAP_FIELDS") + ","
	write := func(event map[string]any) {
		if target == "" {
			return
		}
		event["request"] = request
		event["span"] = span
		data, err := json.Marshal(event)
		if err != nil || len(data) >= 16384 {
			return
		}
		f, err := os.OpenFile(target, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0600)
		if err != nil {
			return
		}
		defer f.Close()
		_, _ = f.Write(append(data, '\n'))
	}
	selected := selectValue(input, fields, 0)
	write(map[string]any{"parent": parent, "file": file, "name": name, "input": selected})
	begin := time.Now()
	return func(result any) {
		if !strings.Contains(fields, ",return,") {
			result = nil
		}
		write(map[string]any{"ms": float64(time.Since(begin).Microseconds()) / 1000, "result": selectValue(result, fields, 0)})
	}
}
