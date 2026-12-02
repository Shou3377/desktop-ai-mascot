from core.text import split_sentences, to_speech_text


def test_markdown_symbols_and_code_removed():
    md = """# 動的計画法とは

**動的計画法**は、問題を*小さな部分問題*に分けて解く方法です。

- メモ化
- ボトムアップ

```python
def fib(n):
    return n
```

詳しくは [Wikipedia](https://example.com/dp) や https://example.com を見てね。`dp[i]` を使います。
"""
    t = to_speech_text(md)
    assert "#" not in t and "*" not in t and "`" not in t
    assert "def fib" not in t and "return" not in t
    assert "https" not in t and "example.com" not in t
    assert "動的計画法とは" in t
    assert "動的計画法は、問題を小さな部分問題に分けて解く方法です。" in t
    assert "メモ化" in t and "ボトムアップ" in t
    assert "詳しくは Wikipedia や" in t
    assert "dp[i] を使います。" in t


def test_table_is_readable():
    t = to_speech_text("| 方法 | 計算量 |\n| --- | --- |\n| 全探索 | 大 |")
    assert "---" not in t
    assert "全探索、大" in t


def test_plain_text_unchanged():
    assert to_speech_text("こんにちは！元気？") == "こんにちは！元気？"


def test_split_sentences_basic():
    assert split_sentences("今日は晴れ。明日は雨だよ！本当かな？") == ["今日は晴れ。", "明日は雨だよ！", "本当かな？"]


def test_split_merges_short_fragments_and_lines():
    assert split_sentences("はい。\nそうだね。それでね、続きの話をするよ。") == ["はい。そうだね。", "それでね、続きの話をするよ。"]


def test_split_long_sentence_at_comma():
    s = "あ" * 50 + "、" + "い" * 50 + "、" + "う" * 50 + "。"
    parts = split_sentences(s, max_len=60)
    assert all(len(p) <= 60 for p in parts)
    assert "".join(parts) == s


def test_split_empty():
    assert split_sentences("") == []
    assert split_sentences("\n\n") == []


def test_normalize_line_breaks():
    from core.text import LINE_SEPARATOR as LS, normalize_line_breaks

    # 1 回だけの改行は段落内の改行にする / 空行はそのまま段落区切り
    assert normalize_line_breaks("1行目\n2行目\n\n次の段落") == f"1行目{LS}2行目\n\n次の段落"
    # 万一 <br> が来ても文章が消えないように変換する (表のセル内でも)
    assert normalize_line_breaks("a<br>b<BR/>c<br />d") == f"a{LS}b{LS}c{LS}d"
    assert normalize_line_breaks("| x<br>y | z |") == f"| x{LS}y | z |"
    # 表・箇条書き・見出しの行の改行は変えない
    md = "## 見出し\n本文\n- a\n- b\n| h |\n|---|\n| c |"
    assert normalize_line_breaks(md) == md
    # コードブロック内は変えない (<br> だけ本物の改行に)
    assert normalize_line_breaks("```\nx = 1\ny = 2<br>z\n```") == "```\nx = 1\ny = 2\nz\n```"


def test_speech_ignores_br():
    assert split_sentences(to_speech_text("一行目です<br>二行目です")) == ["一行目です。", "二行目です。"]


def test_halfwidth_punctuation_after_japanese():
    from core.text import split_sentences, to_speech_text

    t = to_speech_text("ちょうどいい. 横になれるなら,そうするといい.")
    assert t == "ちょうどいい。横になれるなら、そうするといい。"
    assert split_sentences(t) == ["ちょうどいい。", "横になれるなら、そうするといい。"]
    # 数字・英字の . , は変えない
    assert to_speech_text("円周率は3.14で、1,000個。example.com も") == "円周率は3.14で、1,000個。example.com も"
