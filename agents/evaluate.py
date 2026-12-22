"""End-to-end workflow evaluation using the bundled documents and a new database."""

import json
import tempfile
import time
from pathlib import Path

from gateway.limits import Quotas
from gateway.providers import Provider
from gateway.service import Gateway
from rag.service import Library

from .workflow import Workflow


def await_run(flow, rid):
    for _ in range(500):
        job = flow.get(rid)
        if job["status"] not in ("queued", "running", "resuming"):
            return job
        time.sleep(0.01)
    raise TimeoutError("Run took more than five seconds")


def evaluate():
    tasks = json.loads(
        Path(__file__).with_name("tasks.json").read_text(encoding="utf8")
    )
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        gate = Gateway(
            backends=[Provider("swift-demo", "swift")], quotas=Quotas(path / "usage.db")
        )
        lib = Library(gate, False)
        flow = Workflow(path, lib, gate)
        try:
            for n, (task, need) in enumerate(tasks):
                rid = flow.start(task)
                job = await_run(flow, rid)
                proof = " ".join(h["quote"] for h in job.get("evidence", []))
                found = all(p.lower() in proof.lower() for p in need)
                passed = (
                    job["status"] == ("waiting" if need else "unsupported") and found
                )
                if job["status"] == "waiting":
                    decision = "approved" if n % 2 == 0 else "rejected"
                    flow.decide(rid, decision)
                    job = await_run(flow, rid)
                    passed = passed and job["status"] == decision
                rows.append(
                    dict(
                        task=task,
                        expected=need,
                        passed=passed,
                        status=job["status"],
                        memory_hits=len(job.get("memory", [])),
                        evidence=proof,
                    )
                )
        finally:
            flow.close()
    return dict(tasks=len(rows), passed=sum(r["passed"] for r in rows), rows=rows)


if __name__ == "__main__":
    result = evaluate()
    print(result["passed"], "of", result["tasks"], "passed")
    for row in result["rows"]:
        if not row["passed"]:
            print("Review", row["task"], row["evidence"][:120])
    Path("results").mkdir(exist_ok=True)
    Path("results/agents.json").write_text(
        json.dumps(result, indent=2), encoding="utf8"
    )
