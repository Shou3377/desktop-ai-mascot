from tools.list_speakers import build_markdown


def test_build_markdown_lists_talk_styles_and_marks_current():
    speakers = [
        {"name": "キャラA", "styles": [{"name": "ノーマル", "id": 1}, {"name": "あまあま", "id": 2}]},
        {"name": "キャラB", "styles": [{"name": "ハミング", "id": 9, "type": "frame_decode"},
                                     {"name": "ふつう", "id": 3, "type": "talk"}]},
        {"name": "キャラC", "styles": [{"name": "げんき", "id": 4, "type": "streaming_talk"},
                                     {"name": "うた", "id": 5, "type": "sing"}]},
    ]
    md = build_markdown(speakers, "0.0.1", current_id=2)
    assert "| 1 | キャラA | ノーマル |" in md
    assert "| 2 | キャラA | あまあま ← 現在の設定 |" in md
    assert "| 3 | キャラB | ふつう |" in md
    assert "| 4 | キャラC | げんき |" in md
    assert "ハミング" not in md and "うた" not in md  # 歌唱用は除外
    assert "0.0.1" in md
