from bookgraph.s2_verify import match, normalize


def test_normalize_quotes_and_italics():
    assert normalize("“I _do_ believe,” said he—") == normalize('"I do believe," said he-')


def test_match_levels():
    para = "“Tinker Bell,” he called softly, after making sure that the children were asleep."
    assert match("he called softly, after making sure", para)[0] == "exact"
    assert match("he called softly after making sure that the children are asleep", para)[0] == "fuzzy"
    assert match("Hook bit him twice with his iron claw", para)[0] == "unverified"
    assert match("Tink", para)[0] == "exact"
    assert match("", para)[0] == "unverified"


def test_stitched_dialogue_tag():
    para = "“Would you tell me,” said Alice, a little timidly, “why you are painting those roses?”"
    assert match("Would you tell me, why you are painting those roses?", para)[0] == "stitched"
    far = "“Would you tell me,” said Alice. " + "x " * 60 + "“why you are painting those roses?”"
    assert match("Would you tell me, why you are painting those roses?", far)[0] == "unverified"


def test_normalize_pid():
    from bookgraph.s2_verify import normalize_pid
    assert normalize_pid("p0052") == "p00052" and normalize_pid("p00052") == "p00052"
