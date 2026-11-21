import threading

from core.speech import SpeechQueue


class Synth:
    def __init__(self, fail=False):
        self.fail = fail
        self.texts = []

    def synthesize(self, text):
        self.texts.append(text)
        if self.fail:
            raise RuntimeError("engine down")
        return text.encode()


class Player:
    def __init__(self, gate=None):
        self.played = []
        self.gate = gate
        self.playing = threading.Event()

    def play(self, wav):
        self.playing.set()
        if self.gate:
            self.gate.wait(2)
        self.played.append(wav)

    def stop(self):
        pass


def test_plays_in_order_with_callbacks():
    events = []
    q = SpeechQueue(Synth(), Player(), on_start=lambda: events.append("start"),
                    on_end=lambda: events.append("end"))
    q.say("a", interrupt=False)
    q.say("b", interrupt=False)
    assert q.wait_idle()
    assert events == ["start", "end", "start", "end"]
    q.shutdown()


def test_synthesis_failure_reports_error_without_start():
    events, errors = [], []
    q = SpeechQueue(Synth(fail=True), Player(), on_start=lambda: events.append("start"),
                    on_error=errors.append)
    q.say("a")
    assert q.wait_idle()
    assert errors == ["engine down"] and events == []
    q.shutdown()


def test_player_failure_still_calls_on_end():
    class BadPlayer(Player):
        def play(self, wav):
            raise OSError("no device")

    events, errors = [], []
    q = SpeechQueue(Synth(), BadPlayer(), on_start=lambda: events.append("start"),
                    on_end=lambda: events.append("end"), on_error=errors.append)
    q.say("a")
    assert q.wait_idle()
    assert events == ["start", "end"] and len(errors) == 1
    q.shutdown()


def test_interrupt_drops_pending_items():
    gate = threading.Event()
    player = Player(gate=gate)
    q = SpeechQueue(Synth(), player)
    q.say("first")
    assert player.playing.wait(2)  # first が再生中 (ブロック中)
    q.say("second", interrupt=False)
    q.say("third")  # 未再生の second を破棄
    gate.set()
    assert q.wait_idle()
    assert player.played == [b"first", b"third"]
    q.shutdown()


def test_empty_text_ignored():
    s = Synth()
    q = SpeechQueue(s, Player())
    q.say("   ")
    assert q.wait_idle()
    assert s.texts == []
    q.shutdown()
