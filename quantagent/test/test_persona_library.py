from quantagent.services.openclaw_workspace import normalize_persona_config, normalize_persona_library, persona_presets_from_config


def test_persona_library_overrides_builtin_prompts_and_adds_custom_personas() -> None:
    config = {
        "persona_library": {
            "presets": [
                {
                    "id": "pragmatic",
                    "name": "务实修订版",
                    "description": "先说证据",
                    "prompt": "必须先列工具证据，再给推断。",
                },
                {
                    "id": "my-style",
                    "name": "自定义人格",
                    "description": "用户自己维护的人格",
                    "prompt": "回答要简洁，并指出缺失证据。",
                },
            ]
        }
    }

    manifest = persona_presets_from_config(config)
    presets = {item["id"]: item for item in manifest["presets"]}

    assert presets["pragmatic"]["name"] == "务实修订版"
    assert presets["pragmatic"]["prompt"] == "必须先列工具证据，再给推断。"
    assert presets["my-style"]["prompt"] == "回答要简洁，并指出缺失证据。"


def test_persona_library_normalization_keeps_valid_personas() -> None:
    library = normalize_persona_library(
        {
            "presets": [
                {"id": "custom", "name": "Custom", "description": "", "prompt": "Prompt"},
                {"id": "", "name": "bad", "prompt": "bad"},
            ]
        }
    )

    assert any(item["id"] == "custom" for item in library["presets"])
    assert all(item["id"] for item in library["presets"])


def test_bot_persona_selection_still_normalizes_unknown_ids_to_default() -> None:
    assert normalize_persona_config({"preset_id": "missing", "custom_text": "x"})["preset_id"] == "pragmatic"
