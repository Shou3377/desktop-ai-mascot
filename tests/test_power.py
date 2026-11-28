from core.power import ES_CONTINUOUS, ES_SYSTEM_REQUIRED, KeepAwake


def test_keep_awake_on_off():
    calls = []
    k = KeepAwake(set_state=lambda flags: calls.append(flags) or 1)
    k.on()
    k.on()  # 二重に呼んでも 1 回だけ
    assert k.active and calls == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED]
    k.off()
    k.off()
    assert not k.active and calls[-1] == ES_CONTINUOUS and len(calls) == 2


def test_keep_awake_failure_is_not_active():
    k = KeepAwake(set_state=lambda flags: 0)
    k.on()
    assert not k.active
