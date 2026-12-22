import asyncio
import json
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient

from agents.evaluate import await_run
from agents.workflow import Workflow
from app import create_app
from gateway.limits import Quotas
from gateway.providers import Provider, stream
from gateway.service import Chat, Gateway
from rag.index import chunks
from rag.service import Question

HEAD = {"Authorization": "Bearer student-demo"}
CHAT = "/v1/chat/completions"
BODY = {"messages": [{"role": "user", "content": "Explain fallback routing"}]}

def fixture(path):
    return Gateway(
        backends=[Provider("swift-demo", "swift"), Provider("atlas-demo", "atlas")],
        quotas=Quotas(path / "usage.db", burst=100, budget=25000),
    )

class LabTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name)
        cls.gate = fixture(cls.folder)
        cls.app = create_app(cls.folder, sample_only=True, gateway=cls.gate)
        cls.client = TestClient(cls.app)
        cls.client.__enter__()
        cls.flow = cls.app.state.flow
        cls.library = cls.app.state.library

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        cls.tmp.cleanup()

    def ask(self, q):
        r = self.client.post("/rag/ask", json={"question": q})
        self.assertEqual(r.status_code, 200)
        return r.json()

    def chat(self, **kwargs):
        return self.client.post(CHAT, headers=HEAD, json={**BODY, **kwargs})

    def test_interface(self):
        self.assertIn("Project Lab", self.client.get("/").text)
        self.assertEqual(self.client.get("/info").json()["documents"], 810)
        self.assertIn("/agents/runs", self.client.get("/static/lab.js").text)
        self.assertEqual(self.client.get("/openapi.json").status_code, 200)

    def test_blocked_before_approval_and_memory(self):
        i = self.flow.start("Compare abstract deadline and final report deadline")
        job = await_run(self.flow, i)
        self.assertEqual(job["status"], "waiting")
        self.assertEqual(len(job["evidence"]), 2)
        path = "/agents/runs/" + i
        self.assertEqual(self.client.get(path + "/download").status_code, 403)
        self.assertEqual(
            self.client.post(
                path + "/decision", json={"decision": "approved"}
            ).status_code,
            202,
        )
        self.assertEqual(await_run(self.flow, i)["status"], "approved")
        self.assertEqual(self.client.get(path + "/download").status_code, 200)
        self.assertEqual(
            self.client.post(
                path + "/decision", json={"decision": "rejected"}
            ).status_code,
            409,
        )
        other = self.flow.start("When is the project abstract due?")
        self.assertTrue(await_run(self.flow, other)["memory"])
        self.assertTrue(self.flow.decide(other, "rejected"))
        self.assertEqual(await_run(self.flow, other)["status"], "rejected")
        self.assertEqual(
            self.client.get(f"/agents/runs/{other}/download").status_code, 403
        )

    def test_restart_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            flow = Workflow(tmp, self.library, self.gate)
            i = flow.start("Explain project evaluation")
            self.assertEqual(await_run(flow, i)["status"], "waiting")
            flow.close()
            flow = Workflow(tmp, self.library, self.gate)
            try:
                flow.recover()
                self.assertTrue(flow.decide(i, "approved"))
                self.assertEqual(await_run(flow, i)["status"], "approved")
            finally:
                flow.close()

    def test_no_evidence_no_approval(self):
        rid = self.flow.start("Who won the cricket world cup?")
        self.assertEqual(await_run(self.flow, rid)["status"], "unsupported")
        self.assertFalse(self.flow.decide(rid, "approved"))

    def test_wikipedia_tool_retries_and_cleans_html(self):
        from agents.research import wikipedia

        r = httpx.Response(
            200,
            request=httpx.Request("GET", "https://example.org"),
            json={
                "query": {
                    "search": [
                        {
                            "title": "Example",
                            "snippet": "A <b>short</b> &amp; clear example.",
                        }
                    ]
                }
            },
        )
        with patch(
            "agents.research.httpx.get", side_effect=[httpx.ReadTimeout("fixture"), r]
        ) as get:
            result = wikipedia("test topic")
        self.assertEqual(get.call_count, 2)
        self.assertEqual(result[0]["quote"], "A short & clear example.")
