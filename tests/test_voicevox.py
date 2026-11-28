import pytest
import requests

from core.voicevox import VoicevoxClient, VoicevoxError


class R:
    def __init__(self, status=200, body=None, content=b""):
        self.status_code = status
        self._body = body
        self.content = content

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}")

    def json(self):
        return self._body


class S:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, **kw):
        self.calls.append((url, kw))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_synthesize():
    s = S([R(body={"q": 1}), R(content=b"RIFFwav")])
    wav = VoicevoxClient("http://h:1/", 7, session=s).synthesize("こんにちは")
    assert wav == b"RIFFwav"
    assert s.calls[0][0] == "http://h:1/audio_query"
    assert s.calls[0][1]["params"] == {"text": "こんにちは", "speaker": 7}
    assert s.calls[1][0] == "http://h:1/synthesis"
    assert s.calls[1][1]["json"] == {"q": 1, "speedScale": 1.0, "pitchScale": 0.0}


def test_speed_is_applied_and_clamped():
    s = S([R(body={"speedScale": 1.0}), R(content=b"wav"), R(body={}), R(content=b"wav")])
    v = VoicevoxClient(session=s, speed=1.5)
    v.synthesize("a")
    assert s.calls[1][1]["json"]["speedScale"] == 1.5
    v.speed = 9  # 範囲外は 0.5〜2.0 に丸める
    assert v.speed == 2.0
    v.synthesize("b")
    assert s.calls[3][1]["json"]["speedScale"] == 2.0
    assert VoicevoxClient(speed=0.1).speed == 0.5
    assert VoicevoxClient(speed="x").speed == 1.0


def test_engine_not_running():
    with pytest.raises(VoicevoxError, match="起動"):
        VoicevoxClient(session=S([requests.ConnectionError()])).synthesize("a")


def test_http_error():
    with pytest.raises(VoicevoxError):
        VoicevoxClient(session=S([R(status=422)])).synthesize("a")


def test_empty_audio():
    with pytest.raises(VoicevoxError):
        VoicevoxClient(session=S([R(body={}), R(content=b"")])).synthesize("a")


def test_pitch_is_applied_and_clamped():
    s = S([R(body={}), R(content=b"wav"), R(body={}), R(content=b"wav")])
    v = VoicevoxClient(session=s, pitch=-0.06)
    v.synthesize("あ")
    assert s.calls[1][1]["json"]["pitchScale"] == -0.06
    v.pitch = -1  # 範囲外は -0.15〜0.15 に丸める
    assert v.pitch == -0.15
    v.synthesize("い")
    assert s.calls[3][1]["json"]["pitchScale"] == -0.15
    assert VoicevoxClient(pitch=0.5).pitch == 0.15
    assert VoicevoxClient(pitch="x").pitch == 0.0
