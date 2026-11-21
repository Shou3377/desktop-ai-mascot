from core.response import MAX_MESSAGE_LENGTH, parse_response

EXPR = ("normal", "happy", "sad")
MOT = ("idle", "nod")


def test_valid_json():
    r = parse_response('{"message": "やあ", "expression": "happy", "motion": "nod"}', EXPR, "normal", MOT)
    assert (r.message, r.expression, r.motion) == ("やあ", "happy", "nod")


def test_code_fence_is_stripped():
    r = parse_response('```json\n{"message": "hi", "expression": "sad"}\n```', EXPR)
    assert r.message == "hi" and r.expression == "sad"


def test_unknown_expression_and_motion_fall_back():
    r = parse_response('{"message": "x", "expression": "evil", "motion": "explode"}', EXPR, "normal", MOT)
    assert r.expression == "normal" and r.motion is None


def test_plain_text_falls_back_to_message():
    r = parse_response("ただのテキスト", EXPR, "normal")
    assert r.message == "ただのテキスト" and r.expression == "normal"


def test_non_object_json():
    r = parse_response('["a", "b"]', EXPR)
    assert r.expression == "normal" and r.message == '["a", "b"]'


def test_missing_or_bad_message():
    assert parse_response('{"expression": "happy"}', EXPR).message == "……"
    assert parse_response('{"message": 123, "expression": "happy"}', EXPR).message == "……"


def test_empty_input():
    assert parse_response("", EXPR).message == "……"


def test_long_message_is_clipped():
    r = parse_response('{"message": "%s", "expression": "happy"}' % ("あ" * 5000), EXPR)
    assert len(r.message) == MAX_MESSAGE_LENGTH + 1
