from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from backend.main import app

client = TestClient(app)

def test_get_trace_graph_endpoint():
    response = client.get("/api/metrics/traces/graph?session_id=test-session")
    assert response.status_code == 200
    data = response.json()
    assert "status" in data
    assert data["status"] == "success"
    assert "data" in data
    assert "nodes" in data["data"]
    assert "edges" in data["data"]
