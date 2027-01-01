import httpx
import pytest
from google.genai import errors

from app import config, llm


@pytest.fixture
def two_keys(monkeypatch, gemini):
    """Both keys set. `broken[key]` is the problem that key has."""
    broken, used = {}, []

    def client(key=llm.OWN):
        used.append(key)
        if key in broken:
            raise broken[key]
        return gemini
    monkeypatch.setattr(config, "HUNT_KEY", "a")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "b")
    monkeypatch.setattr(llm, "client", client)
    return broken, used


def test_talent_hunt_key_is_used_first(two_keys, chat):
    assert chat("What does it cost?").status_code == 200
    assert set(two_keys[1]) == {llm.HUNT}


@pytest.mark.parametrize("problem,tries", [
    (httpx.ReadTimeout("asleep"), 1), (errors.ClientError(401, {"error": {"message": "wrong key"}}), 1),
    (errors.ClientError(429, {"error": {"message": "Monthly budget used up"}}), 2),
    (errors.ServerError(502, {"error": {"message": "busy"}}), 2)])
def test_own_key_takes_over(two_keys, problem, tries):
    broken, used = two_keys
    broken[llm.HUNT] = problem
    assert llm.generate("answer", [], "hello", "system").text
    assert used == [llm.HUNT] * tries + [llm.OWN]


def test_used_up_budget_is_not_asked_again(two_keys):
    broken, used = two_keys
    broken[llm.HUNT] = errors.ClientError(429, {"error": {"message": "Monthly budget used up"}})
    llm.generate("answer", [], "hello", "system")
    used.clear()
    llm.generate("answer", [], "hello", "system")
    assert used == [llm.OWN]


def test_keys_go_to_the_right_server(monkeypatch):
    monkeypatch.setattr(config, "HUNT_KEY", "a")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "b")
    llm._new_client.cache_clear()
    hunt, own = llm._new_client(llm.HUNT)._api_client, llm._new_client(llm.OWN)._api_client
    llm._new_client.cache_clear()
    assert (hunt.api_key, own.api_key) == ("a", "b")
    assert "onrender.com" in hunt._http_options.base_url and "googleapis.com" in own._http_options.base_url
