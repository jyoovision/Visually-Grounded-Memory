from __future__ import annotations

import os

from vgm import config


def test_blank_env_values_are_unset_and_do_not_leak_into_environment(
    tmp_path, monkeypatch
):
    for name in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "VGM_LLM_MODEL", "VGM_DATA_DIR"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / ".env").write_text(
        "OPENAI_API_KEY=secret\nOPENAI_BASE_URL=\nVGM_LLM_MODEL=some-model\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)

    settings = config.get_settings()

    assert settings.llm_api_key == "secret"
    assert settings.llm_model == "some-model"
    assert settings.llm_base_url is None
    # 빈 OPENAI_BASE_URL이 환경변수로 남으면 OpenAI 클라이언트가 빈 주소로 접속한다.
    assert "OPENAI_BASE_URL" not in os.environ


def test_environment_variable_overrides_env_file(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("VGM_LLM_MODEL=from-file\n", encoding="utf-8")
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.setenv("VGM_LLM_MODEL", "from-env")

    assert config.get_settings().llm_model == "from-env"


def test_asr_device_is_validated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.delenv("VGM_ASR_DEVICE", raising=False)
    assert config.get_settings().asr_device == "auto"
    monkeypatch.setenv("VGM_ASR_DEVICE", "CPU")
    assert config.get_settings().asr_device == "cpu"
    monkeypatch.setenv("VGM_ASR_DEVICE", "gpu")
    import pytest
    with pytest.raises(ValueError, match="VGM_ASR_DEVICE"):
        config.get_settings()
