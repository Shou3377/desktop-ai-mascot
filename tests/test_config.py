from pathlib import Path

import pytest

from core.config import ConfigError, load_config, load_persona

ROOT = Path(__file__).resolve().parent.parent


def test_bundled_persona_loads():
    p = load_persona(ROOT / "config" / "persona.toml")
    assert p.default_expression in p.expressions
    assert "talking" not in p.expressions
    assert p.system_prompt


def test_load_config_from_env(tmp_path):
    cfg = load_config({
        "GEMINI_API_KEY": " key ",
        "GEMINI_MODEL": "some-model",
        "VOICEVOX_BASE_URL": "http://localhost:1234/",
        "VOICEVOX_SPEAKER_ID": "3",
        "VOICEVOX_ENABLED": "0",
        "DATABASE_PATH": str(tmp_path / "x.db"),
    })
    assert cfg.gemini_api_key == "key"
    assert cfg.gemini_model == "some-model"
    assert cfg.voicevox_base_url == "http://localhost:1234"
    assert cfg.voicevox_speaker_id == 3
    assert cfg.voicevox_enabled is False
    assert cfg.database_path == tmp_path / "x.db"


def test_defaults_and_bad_numbers():
    cfg = load_config({"VOICEVOX_SPEAKER_ID": "abc", "GEMINI_TIMEOUT": "x"})
    assert cfg.gemini_api_key == "" and cfg.gemini_model == ""
    assert cfg.voicevox_speaker_id == 1
    assert cfg.gemini_timeout == 30.0
    assert cfg.voicevox_enabled is True
    assert cfg.send_delay_ms == 2000
    assert cfg.read_delay_ms == 1000
    assert load_config({"SEND_DELAY_MS": "-5"}).send_delay_ms == 0


def test_missing_persona_file(tmp_path):
    with pytest.raises(ConfigError):
        load_config({"PERSONA_FILE": str(tmp_path / "none.toml")})


def test_broken_persona_file(tmp_path):
    f = tmp_path / "p.toml"
    f.write_text("[persona\nname=", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_persona(f)


def test_default_expression_added_if_missing(tmp_path):
    f = tmp_path / "p.toml"
    f.write_text('[persona]\nexpressions=["happy"]\ndefault_expression="normal"\n', encoding="utf-8")
    p = load_persona(f)
    assert p.expressions[0] == "normal"


def test_notes_settings(tmp_path):
    cfg = load_config({"NOTES_DIR": str(tmp_path), "NOTES_EXCLUDE": "copilot, testslog ,", "NOTES_MAX_CHARS": "2000"})
    assert cfg.notes_dirs == (tmp_path,)
    assert cfg.notes_exclude == ("copilot", "testslog")
    assert cfg.notes_max_chars == 2000
    assert load_config({}).notes_dirs == ()
    assert load_config({"NOTES_DIR": "  "}).notes_dirs == ()


def test_multiple_notes_dirs(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b b"
    cfg = load_config({"NOTES_DIR": f'{a} ; "{b}";'})
    assert cfg.notes_dirs == (a, b)


def test_name_placeholder_in_prompts(tmp_path):
    f = tmp_path / "p.toml"
    f.write_text('[persona]\nname="宵"\nsystem_prompt="私は{name}。"\ntrivia_prompt="{name}の雑学"\n', encoding="utf-8")
    p = load_persona(f)
    assert p.system_prompt == "私は宵。" and p.trivia_prompt == "宵の雑学"


def test_speed_and_height_settings():
    cfg = load_config({"VOICEVOX_SPEED": "1.3", "AVATAR_HEIGHT": "350"})
    assert cfg.voicevox_speed == 1.3 and cfg.avatar_height == 350
    d = load_config({})
    assert d.voicevox_speed == 1.0 and d.avatar_height == 400
    assert d.voicevox_pitch == 0.0
    assert load_config({"VOICEVOX_PITCH": "-0.06"}).voicevox_pitch == -0.06
    assert load_config({"AVATAR_HEIGHT": "0"}).avatar_height == 0  # 原寸
    assert load_config({"AVATAR_HEIGHT": "-5"}).avatar_height == 0


def test_web_lookup_setting():
    assert load_config({}).web_lookup_enabled is True
    assert load_config({"WEB_LOOKUP_ENABLED": "0"}).web_lookup_enabled is False
    assert load_persona(ROOT / "config" / "persona.toml").lookup_prompt


def test_trivia_source_setting():
    assert load_config({}).trivia_source == "auto"
    assert load_config({"TRIVIA_SOURCE": "Wikipedia"}).trivia_source == "wikipedia"
    assert load_config({"TRIVIA_SOURCE": "random"}).trivia_source == "auto"


def test_llm_provider_settings():
    d = load_config({})
    assert d.llm_provider == "strata"
    assert d.strata_base_url == "http://127.0.0.1:8080/v1"
    assert d.strata_model == "" and d.strata_api_key == ""
    assert d.strata_timeout == 180.0
    assert load_config({"LLM_PROVIDER": "Gemini"}).llm_provider == "gemini"
    assert load_config({"LLM_PROVIDER": "sync-strata"}).llm_provider == "strata"
    assert load_config({"LLM_PROVIDER": "unknown"}).llm_provider == "strata"
    cfg = load_config({"STRATA_BASE_URL": "http://127.0.0.1:9000/v1/", "STRATA_MODEL": " m ", "STRATA_TIMEOUT": "60"})
    assert cfg.strata_base_url == "http://127.0.0.1:9000/v1"
    assert cfg.strata_model == "m" and cfg.strata_timeout == 60.0


def test_strata_reasoning_settings():
    d = load_config({})
    assert d.strata_reasoning_effort == "low" and d.strata_reasoning_budget == 1024
    cfg = load_config({"STRATA_REASONING_EFFORT": "", "STRATA_REASONING_BUDGET": "0"})
    assert cfg.strata_reasoning_effort == "" and cfg.strata_reasoning_budget == 0
    assert load_config({"STRATA_REASONING_EFFORT": "High"}).strata_reasoning_effort == "high"
