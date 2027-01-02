from __future__ import annotations

import json

from astrakeys_platform.hotkeys import HotkeyStore

DEFAULTS = {
    "toggle_play": "f1",
    "restart": "f2",
    "next_song": "f8",
}


def test_missing_hotkey_file_returns_a_fresh_copy_of_defaults(tmp_path):
    store = HotkeyStore(tmp_path / "hotkeys.json", DEFAULTS)

    first = store.load()
    first["toggle_play"] = "ctrl+p"

    assert store.load() == DEFAULTS
    assert first is not store.load()


def test_load_overrides_supported_keys_and_ignores_unknown_names(tmp_path):
    path = tmp_path / "hotkeys.json"
    path.write_text(
        json.dumps(
            {
                "toggle_play": "ctrl+p",
                "restart": "ctrl+r",
                "unknown_action": "f12",
            }
        ),
        encoding="utf-8",
    )
    store = HotkeyStore(path, DEFAULTS)

    assert store.load() == {
        "toggle_play": "ctrl+p",
        "restart": "ctrl+r",
        "next_song": "f8",
    }


def test_invalid_or_non_object_json_falls_back_to_defaults(tmp_path):
    path = tmp_path / "hotkeys.json"
    store = HotkeyStore(path, DEFAULTS)

    path.write_text("{ broken", encoding="utf-8")
    assert store.load() == DEFAULTS

    path.write_text('["not", "an", "object"]', encoding="utf-8")
    assert store.load() == DEFAULTS


def test_save_round_trips_the_existing_shortcut_mapping_schema(tmp_path):
    path = tmp_path / "hotkeys.json"
    store = HotkeyStore(path, DEFAULTS)
    shortcuts = {"toggle_play": "ctrl+p", "restart": "ctrl+r"}

    assert store.save(shortcuts)
    assert json.loads(path.read_text(encoding="utf-8")) == shortcuts
    assert not list(tmp_path.glob("*.tmp"))


def test_save_rejects_non_mapping_values(tmp_path):
    store = HotkeyStore(tmp_path / "hotkeys.json", DEFAULTS)

    try:
        store.save([("toggle_play", "ctrl+p")])
    except TypeError:
        pass
    else:
        raise AssertionError("non-mapping hotkey settings must be rejected")


def test_load_falls_back_to_defaults_when_shortcuts_collide_case_insensitively(tmp_path):
    path = tmp_path / "hotkeys.json"
    path.write_text(
        json.dumps(
            {
                "toggle_play": "CTRL+F2",
                "restart": "ctrl+f2",
                "next_song": "f8",
            }
        ),
        encoding="utf-8",
    )
    store = HotkeyStore(path, DEFAULTS)

    assert store.load() == DEFAULTS


def test_save_rejects_duplicate_shortcuts_with_different_modifier_order(tmp_path):
    path = tmp_path / "hotkeys.json"
    store = HotkeyStore(path, DEFAULTS)
    shortcuts = {
        "toggle_play": "ctrl+shift+f2",
        "restart": "shift+CTRL+F2",
        "next_song": "f8",
    }

    assert store.save(shortcuts) is False
    assert not path.exists()



def test_conflict_detection_normalizes_whitespace_and_repeated_separators(tmp_path):
    store = HotkeyStore(tmp_path / "hotkeys.json", DEFAULTS)
    shortcuts = {
        "toggle_play": "Ctrl + + Shift + F2",
        "restart": "shift+ctrl+f2",
        "next_song": "f8",
    }

    assert store.save(shortcuts) is False
    assert not (tmp_path / "hotkeys.json").exists()


def test_blank_shortcut_remains_available_as_a_disabled_binding(tmp_path):
    path = tmp_path / "hotkeys.json"
    path.write_text(
        json.dumps({"toggle_play": "", "restart": "f2"}),
        encoding="utf-8",
    )
    store = HotkeyStore(path, DEFAULTS)

    assert store.load()["toggle_play"] == ""



def test_conflict_detection_ignores_unknown_tokens_the_runtime_ignores(tmp_path):
    store = HotkeyStore(tmp_path / "hotkeys.json", DEFAULTS)
    shortcuts = {
        "toggle_play": "ctrl+f2",
        "restart": "ctrl+unsupported+f2",
        "next_song": "f8",
    }

    assert store.save(shortcuts) is False
    assert not (tmp_path / "hotkeys.json").exists()



def test_load_ignores_non_string_binding_and_keeps_its_default(tmp_path):
    path = tmp_path / "hotkeys.json"
    path.write_text(
        json.dumps(
            {
                "toggle_play": 123,
                "restart": None,
                "next_song": "ctrl+n",
            }
        ),
        encoding="utf-8",
    )
    store = HotkeyStore(path, DEFAULTS)

    assert store.load() == {
        "toggle_play": "f1",
        "restart": "f2",
        "next_song": "ctrl+n",
    }


def test_save_rejects_non_string_bindings(tmp_path):
    store = HotkeyStore(tmp_path / "hotkeys.json", DEFAULTS)

    try:
        store.save({"toggle_play": None})
    except TypeError:
        pass
    else:
        raise AssertionError("non-string hotkey bindings must be rejected")
