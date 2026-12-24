"""The model check behind GET /api/projects/{pid}/setup."""

import httpx
import pytest

from tokenwise.config import Settings
from tokenwise.services.messages import turkish_error
from tokenwise.services.setup import check_setup


def ollama(monkeypatch, handler):
    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: client(
        transport=httpx.MockTransport(handler), base_url=kw["base_url"]))  # fmt: skip


def refuse(request):
    raise httpx.ConnectError("refused")


def test_missing_key_offers_a_free_and_a_paid_way(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    state = check_setup(Settings(root=tmp_path))
    assert not state["ready"] and len(state["options"]) == 2
    assert any("init --local" in c for c in state["options"][0]["commands"])
    (tmp_path / "tokenwise.toml").write_text("[tokenwise]\n")  # init --local would keep it
    state = check_setup(Settings(root=tmp_path))
    assert not any("init --local" in c for c in state["options"][0]["commands"])
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert check_setup(Settings(root=tmp_path))["ready"]


@pytest.mark.parametrize(
    ("handler", "ready", "command"),
    [
        (lambda r: httpx.Response(200, json={"models": [{"name": "small:3b"}]}), True, ""),
        (lambda r: httpx.Response(200, json={"models": []}), False, "ollama pull small:3b"),
        (refuse, False, "ollama serve"),
    ],
)
def test_ollama_states(tmp_path, monkeypatch, handler, ready, command):
    ollama(monkeypatch, handler)
    state = check_setup(Settings(root=tmp_path, provider="ollama", models=["small:3b"]))
    assert state["ready"] is ready
    if command:
        assert state["options"][0]["commands"] == [command]


def test_model_errors_are_turkish():
    assert "tanımlı değil" in turkish_error("ANTHROPIC_API_KEY is not set. Run `x` first.")
    down = "cannot reach http://localhost:11434. Is the model server running? (for Ollama: x)"
    assert "http://localhost:11434" in turkish_error(down)
    assert "403 Forbidden" in turkish_error("cannot reach http://x: 403 Forbidden")
    assert "zamanında" in turkish_error("http://x did not answer in time (model 'm')")


def test_a_model_too_small_to_edit_works_with_a_warning(tmp_path, monkeypatch):
    small = {"models": [{"name": "small:1.5b"}, {"name": "big:7b"}]}
    ollama(monkeypatch, lambda r: httpx.Response(200, json=small))
    state = check_setup(Settings(root=tmp_path, provider="ollama", models=["small:1.5b"]))
    assert state["ready"] and "small:1.5b" in state["message"]
    assert state["options"][0]["commands"] == ["ollama pull qwen2.5-coder:7b"]
    both = Settings(root=tmp_path, provider="ollama", models=["small:1.5b", "big:7b"])
    assert check_setup(both)["message"] == ""
