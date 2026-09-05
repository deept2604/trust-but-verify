"""PRISM-traced agent loop wrapper.

Every step of the interview loop (search, ask, record, conflict-check) goes
through RegoditTracer.step(). Steps are:
  1. always appended to a local JSONL file first (so we have proof of the run
     even if the network/PRISM account isn't reachable at demo time), then
  2. submitted to PRISM as a trajectory, best-effort, once the run ends.

If PRISMTRACE_API_KEY / PRISMTRACE_PROJECT_ID aren't set, PRISM submission is
skipped but local tracing still happens — the demo never hard-depends on
network access.
"""
import json
import os
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

TRACE_LOG_PATH = Path(__file__).resolve().parent.parent / "state" / "trace_log.jsonl"


def _load_dotenv() -> None:
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


_load_dotenv()


class RegoditTracer:
    def __init__(self, agent_name: str = "regodit-security-interview"):
        self.agent_name = agent_name
        self.conversation_id = str(uuid.uuid4())
        self.steps: list[dict] = []
        self._client = None

        api_key = os.environ.get("PRISMTRACE_API_KEY")
        project_id = os.environ.get("PRISMTRACE_PROJECT_ID")
        host = os.environ.get("PRISMTRACE_HOST")
        if api_key and project_id:
            try:
                from prismtrace import PRISMtrace
                from prismtrace._config import resolve_host

                self._client = PRISMtrace(
                    api_key=api_key, project_id=project_id, host=resolve_host(host)
                )
            except Exception as e:  # SDK missing, import error, bad host, ...
                self._client = None
                print(f"[tracer] PRISM init failed ({type(e).__name__}: {e}); "
                      f"local tracing only.")
        else:
            print(
                "[tracer] PRISMTRACE_API_KEY / PRISMTRACE_PROJECT_ID not set — "
                "tracing locally only (state/trace_log.jsonl), not pushing to PRISM.",
            )

    @contextmanager
    def step(self, step_type: str, label: str, tool_name: Optional[str] = None, input_summary: Optional[str] = None):
        """Time a step and record it. Yields a dict you can fill with output_summary/status."""
        record = {"step_type": step_type, "label": label, "tool_name": tool_name, "input_summary": input_summary}
        start = time.perf_counter()
        try:
            yield record
            record.setdefault("status", "success")
        except Exception as e:
            record["status"] = "error"
            record["output_summary"] = f"error: {e}"
            raise
        finally:
            try:
                record["duration_ms"] = int((time.perf_counter() - start) * 1000)
                self.steps.append(record)
            except Exception as e:
                print(f"[tracer] step bookkeeping failed ({type(e).__name__}: {e}); continuing.")
            self._append_local(record)

    def _append_local(self, record: dict) -> None:
        try:
            TRACE_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            with TRACE_LOG_PATH.open("a") as f:
                f.write(json.dumps(
                    {"conversation_id": self.conversation_id, **record}, default=str
                ) + "\n")
        except Exception as e:
            print(f"[tracer] local trace write failed ({type(e).__name__}: {e}); continuing.")

    def submit(self, final_status: str = "success") -> None:
        """Best-effort. A tracing failure must never take down the demo."""
        if not self._client:
            return
        try:
            result = self._client.submit_trajectory(
                steps=self.steps,
                agent_name=self.agent_name,
                conversation_id=self.conversation_id,
                final_status=final_status,
            )
            if result:
                print(f"[tracer] trajectory submitted to PRISM: {result.get('id', result)}")
        except Exception as e:
            print(f"[tracer] PRISM submit failed ({type(e).__name__}: {e}); "
                  f"local trace at {TRACE_LOG_PATH} is intact.")
