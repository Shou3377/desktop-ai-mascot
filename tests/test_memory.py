from core.memory import Memory


def test_history_roundtrip_and_limit(tmp_path):
    m = Memory(tmp_path / "sub" / "m.db")
    for i in range(5):
        m.add_message("user", f"u{i}")
        m.add_message("model", f"m{i}", "happy")
    turns = m.recent_turns(4)
    assert [(t.role, t.text) for t in turns] == [
        ("user", "u3"), ("model", "m3"), ("user", "u4"), ("model", "m4"),
    ]
    assert m.recent_turns(0) == []
    m.clear_history()
    assert m.count_messages() == 0
    m.close()


def test_persistence_and_settings(tmp_path):
    path = tmp_path / "m.db"
    m = Memory(path)
    m.add_message("user", "hello")
    m.set_setting("k", "1")
    m.set_setting("k", "2")
    m.close()
    m2 = Memory(path)
    assert m2.count_messages() == 1
    assert m2.get_setting("k") == "2"
    assert m2.get_setting("none", "d") == "d"
    m2.close()
