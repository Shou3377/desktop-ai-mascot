import io
import threading
import wave

from core.speech import SpeechQueue, wav_duration


class Synth:
    def __init__(self, fail_on=()):
        self.fail_on = set(fail_on)
        self.texts = []

    def synthesize(self, text):
        self.texts.append(text)
        if text in self.fail_on:
            raise RuntimeError("engine down")
        return text.encode()


class Player:
    """gate を渡すと、gate が set されるか stop() されるまで play() がブロックする。"""

    def __init__(self, gate=None, fail=False):
        self.played = []
        self.gate = gate
        self.fail = fail
        self.playing = threading.Event()
        self.stopped = threading.Event()

    def play(self, wav):
        self.stopped.clear()  # 本物のプレーヤー同様、再生開始時にリセット
        if self.fail:
            raise OSError("no device")
        self.played.append(wav)
        self.playing.set()
        if self.gate:
            while not self.gate.is_set() and not self.stopped.is_set():
                self.gate.wait(0.01)

    def stop(self):
        self.stopped.set()


def recorder():
    events = []
    cbs = dict(
        on_start=lambda tag: events.append(("start", tag)),
        on_end=lambda tag: events.append(("end", tag)),
        on_error=lambda msg, tag: events.append(("error", tag)),
        on_dropped=lambda tag: events.append(("dropped", tag)),
    )
    return events, cbs


def test_utterances_play_in_order_with_callbacks():
    events, cbs = recorder()
    q = SpeechQueue(Synth(), Player(), **cbs)
    q.say("最初のセリフ。", interrupt=False, tag=1)
    q.say("次のセリフ。", interrupt=False, tag=2)
    assert q.wait_idle()
    assert events == [("start", 1), ("end", 1), ("start", 2), ("end", 2)]
    q.shutdown()


def test_long_text_is_split_and_start_end_called_once():
    events, cbs = recorder()
    player = Player()
    q = SpeechQueue(Synth(), player, **cbs)
    q.say("# 見出し\n一文目です。二文目です。\n- 箇条書きです\n```\ncode()\n```", tag="t")
    assert q.wait_idle()
    assert player.played == ["見出し。".encode(), "一文目です。".encode(), "二文目です。".encode(), "箇条書きです。".encode()]
    assert events == [("start", "t"), ("end", "t")]
    q.shutdown()


def test_next_sentence_is_synthesized_while_playing():
    gate = threading.Event()
    synth = Synth()
    player = Player(gate=gate)
    q = SpeechQueue(synth, player)
    q.say("一文目です。二文目です。三文目です。")
    assert player.playing.wait(2)
    # 1 文目の再生中に 2 文目以降の合成が進んでいる
    for _ in range(200):
        if len(synth.texts) >= 2:
            break
        gate.wait(0.01)
    assert len(synth.texts) >= 2 and len(player.played) == 1
    gate.set()
    assert q.wait_idle()
    assert len(player.played) == 3
    q.shutdown()


def test_first_sentence_failure_reports_error_only():
    events, cbs = recorder()
    q = SpeechQueue(Synth(fail_on={"一文目です。"}), Player(), **cbs)
    q.say("一文目です。二文目です。", tag="t")
    assert q.wait_idle()
    assert events == [("error", "t")]
    q.shutdown()


def test_later_sentence_failure_ends_utterance():
    events, cbs = recorder()
    player = Player()
    q = SpeechQueue(Synth(fail_on={"二文目です。"}), player, **cbs)
    q.say("一文目です。二文目です。三文目です。", tag="t")
    assert q.wait_idle()
    assert player.played == ["一文目です。".encode()]
    assert ("start", "t") in events and ("error", "t") in events and events[-1] == ("end", "t")
    q.shutdown()


def test_player_failure_still_calls_on_end():
    events, cbs = recorder()
    q = SpeechQueue(Synth(), Player(fail=True), **cbs)
    q.say("セリフです。", tag="t")
    assert q.wait_idle()
    assert events == [("start", "t"), ("error", "t"), ("end", "t")]
    q.shutdown()


def test_stop_interrupts_playback_and_drops_queue():
    events, cbs = recorder()
    gate = threading.Event()  # set しない = 止めない限り再生が終わらない
    player = Player(gate=gate)
    q = SpeechQueue(Synth(), player, **cbs)
    q.say("一文目です。二文目です。三文目です。", tag="a")
    q.say("別のセリフです。", interrupt=False, tag="b")
    assert player.playing.wait(2)
    q.stop()
    assert q.wait_idle()
    assert player.played == ["一文目です。".encode()]
    assert events.count(("start", "a")) == 1 and events.count(("end", "a")) == 1
    assert ("dropped", "b") in events and ("start", "b") not in events
    q.shutdown()


def test_say_with_interrupt_replaces_current_speech():
    events, cbs = recorder()
    gate = threading.Event()
    player = Player(gate=gate)
    q = SpeechQueue(Synth(), player, **cbs)
    q.say("長いセリフの一文目。二文目。", tag="old")
    assert player.playing.wait(2)
    gate.set()
    q.say("新しいセリフ。", tag="new")
    assert q.wait_idle()
    assert ("end", "old") in events
    assert player.played[-1] == "新しいセリフ。".encode()
    q.shutdown()


def test_empty_text_ignored():
    s = Synth()
    q = SpeechQueue(s, Player())
    assert q.say("   ") is False
    assert q.say("```\ncode only\n```") is False
    assert q.wait_idle()
    assert s.texts == []
    q.shutdown()


def test_wav_duration():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(1000)
        w.writeframes(b"\0\0" * 1500)
    assert abs(wav_duration(buf.getvalue()) - 1.5) < 1e-6
    assert wav_duration(b"not a wav") == 0.0
