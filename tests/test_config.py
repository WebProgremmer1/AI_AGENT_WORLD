from civilization.config import load_dotenv, load_settings


def test_defaults():
    settings = load_settings({})
    assert settings.model == "claude-opus-5-5"
    assert settings.max_llm_calls == 500
    assert settings.use_fallbacks


def test_env_overrides():
    settings = load_settings({"CIV_MODEL": "m", "CIV_MAX_LLM_CALLS": "7", "CIV_FALLBACKS": "0"})
    assert (settings.model, settings.max_llm_calls, settings.use_fallbacks) == ("m", 7, False)


def test_dotenv_never_overrides_real_env(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("# comment\nCIV_MODEL=from-file\nCIV_EFFORT=high\nEMPTY=\n")
    monkeypatch.setenv("CIV_MODEL", "from-env")
    monkeypatch.delenv("CIV_EFFORT", raising=False)
    load_dotenv(env_file)
    settings = load_settings()
    assert settings.model == "from-env"
    assert settings.effort == "high"
