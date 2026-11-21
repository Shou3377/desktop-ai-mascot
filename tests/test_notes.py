import random

from core.notes import NoteLibrary, clean_note, make_excerpt, split_sections

BODY = "本文です。" * 30  # MIN_NOTE_CHARS を超える長さ


def write(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def test_clean_note_removes_obsidian_syntax():
    raw = (
        "---\ntags: [暗号]\n---\n# PKI\n"
        "[[共通鍵暗号]] と [[公開鍵暗号|公開鍵]] の話。![[図.png]]\n"
        "%%自分用メモ%%<!-- comment -->\n"
        "```mermaid\nflowchart TB\n A-->B\n```\n"
        "```python\nprint('keep')\n```\n"
    )
    t = clean_note(raw)
    assert "tags" not in t and "mermaid" not in t and "flowchart" not in t
    assert "共通鍵暗号 と 公開鍵 の話。" in t
    assert "図.png" not in t and "自分用メモ" not in t and "comment" not in t
    assert "print('keep')" in t


def test_split_sections_ignores_hash_in_code():
    text = "# T\n導入\n## A\naaa\n```sh\n# コメント\n```\n## B\nbbb"
    secs = split_sections(text)
    assert len(secs) == 3
    assert "# コメント" in secs[1]


def test_make_excerpt_limits_size_and_varies():
    text = "\n\n".join(f"## 節{i}\n" + "あ" * 300 for i in range(20))
    excerpts = {make_excerpt(text, 1000, random.Random(seed)) for seed in range(10)}
    assert all(len(e) <= 1001 for e in excerpts)
    assert len(excerpts) > 1  # 毎回違う節が選ばれる
    assert make_excerpt("短い", 1000, random.Random(0)) == "短い"


def test_list_notes_excludes_hidden_and_configured_dirs(tmp_path):
    write(tmp_path, "02-暗号/PKI.md", BODY)
    write(tmp_path, "memo.txt", BODY)
    write(tmp_path, ".obsidian/workspace.md", BODY)
    write(tmp_path, "copilot/chat.md", BODY)
    write(tmp_path, "image.png", "x")
    lib = NoteLibrary(tmp_path, exclude=["copilot"])
    rels = [p.relative_to(tmp_path).as_posix() for p in lib.list_notes()]
    assert rels == ["02-暗号/PKI.md", "memo.txt"]


def test_pick_returns_excerpt_and_avoids_recent(tmp_path):
    write(tmp_path, "a.md", "# A\n" + BODY)
    write(tmp_path, "b.md", "# B\n" + BODY)
    lib = NoteLibrary(tmp_path, rng=random.Random(1))
    for _ in range(5):
        note = lib.pick(avoid=["a.md"])
        assert note.path == "b.md" and note.title == "b" and note.label == "b"
        assert "本文です。" in note.text
    # すべて避ける対象なら、避けずに選ぶ
    assert lib.pick(avoid=["a.md", "b.md"]) is not None


def test_pick_skips_tiny_and_unreadable_notes(tmp_path):
    write(tmp_path, "tiny.md", "# 空")
    (tmp_path / "bad.md").write_bytes(b"\xff\xfe\x00broken")
    write(tmp_path, "ok.md", BODY)
    lib = NoteLibrary(tmp_path, rng=random.Random(0))
    assert lib.pick().path == "ok.md"


def test_no_notes(tmp_path):
    assert NoteLibrary(tmp_path / "missing").pick() is None
    assert NoteLibrary(tmp_path).pick() is None


def test_multiple_roots_balance_and_ids(tmp_path):
    big, small = tmp_path / "secnotes", tmp_path / "vault2"
    for i in range(20):
        write(big, f"n{i}.md", BODY)
    write(small, "sub/only.md", BODY)
    lib = NoteLibrary([big, small], rng=random.Random(3))
    assert len(lib.list_notes()) == 21
    picks = [lib.pick().path for _ in range(200)]
    small_count = sum(p == "vault2/sub/only.md" for p in picks)
    # ノート数ではなくフォルダ単位で均等に選ぶ (1/21 ではなく約 1/2)
    assert 60 < small_count < 140
    assert all(p.startswith(("secnotes/", "vault2/")) for p in picks)
    assert lib.describe() == f"{big}; {small}"


def test_multiple_roots_prefer_folder_with_fresh_notes(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    write(a, "x.md", BODY)
    write(b, "y.md", BODY)
    lib = NoteLibrary([a, b], rng=random.Random(0))
    for _ in range(10):
        assert lib.pick(avoid=["a/x.md"]).path == "b/y.md"


def test_same_named_roots_get_distinct_ids(tmp_path):
    a, b = tmp_path / "one" / "notes", tmp_path / "two" / "notes"
    write(a, "x.md", BODY)
    write(b, "x.md", BODY)
    lib = NoteLibrary([a, b], rng=random.Random(0))
    assert {lib.pick().path for _ in range(30)} == {"one-notes/x.md", "two-notes/x.md"}


def test_single_root_keeps_plain_relative_ids(tmp_path):
    write(tmp_path, "02-暗号/PKI.md", BODY)
    assert NoteLibrary(tmp_path).pick().path == "02-暗号/PKI.md"
    assert NoteLibrary([tmp_path]).pick().path == "02-暗号/PKI.md"
