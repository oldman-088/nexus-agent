from app.runtimes.textproto import parse


def test_plain_prose_is_invalid_by_default():
    assert parse("just chatting").kind == "invalid"


def test_plain_prose_is_the_final_answer_for_chat_pages():
    p = parse("باريس هي عاصمة فرنسا.", plain_is_final=True)
    assert p.kind == "final" and p.text == "باريس هي عاصمة فرنسا."


def test_markers_unchanged_in_plain_mode():
    assert parse("FINAL: ok", plain_is_final=True).text == "ok"
    assert parse('ACTION: {"tool": "x", "input": {}}', plain_is_final=True).kind == "action"
    assert parse("ACTION: not json", plain_is_final=True).kind == "invalid"
    assert parse("I will do ACTION: later", plain_is_final=True).kind == "invalid"
    assert parse("   ", plain_is_final=True).kind == "invalid"
