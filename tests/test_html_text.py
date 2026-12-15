from anki_tray.core.html_text import answer_text, strip_for_display


def test_strip_basic_markup_and_play_placeholder():
    html = (
        "<style>.card { color: red; }</style>"
        "<div>apple <span style='color:red'>[anki:play:q:0]</span></div>"
        "<script>alert(1)</script>"
    )
    assert strip_for_display(html) == "apple"


def test_breaks_entities_and_blank_lines():
    html = "one<br>two<br/>three&amp;four&nbsp;five<p>para</p><div>tail</div>"
    text = strip_for_display(html)
    assert text.splitlines()[0] == "one"
    assert "two" in text.splitlines()
    assert "three&four five" in text.splitlines()
    assert "para" in text.splitlines()
    assert "tail" in text.splitlines()
    # compact: no blank lines kept
    assert "" not in text.splitlines()


def test_lists_and_comment():
    html = "<!-- hidden --><ul><li>first</li><li>second</li></ul>"
    text = strip_for_display(html)
    assert "first" in text and "second" in text
    assert "hidden" not in text


def test_answer_text_splits_at_answer_hr():
    html = (
        "<style>.card{}</style><div>front side [anki:play:q:0]</div>"
        "<hr id=answer>"
        "<div>back side</div>"
    )
    assert answer_text(html) == "back side"


def test_answer_text_without_hr_falls_back_to_full():
    html = "<div>only answer</div>"
    assert answer_text(html) == "only answer"


def test_empty_inputs():
    assert strip_for_display("") == ""
    assert strip_for_display(None) == ""
    assert answer_text("") == ""
    assert answer_text(None) == ""


def test_ruby_furigana_inline_parentheses():
    html = "<ruby><rb>私</rb><rt>わたし</rt></ruby>"
    assert strip_for_display(html) == "私（わたし）"


def test_ruby_multiple_and_plain_form():
    html = (
        "<ruby><rb>学</rb><rt>がく</rt></ruby>"
        "<ruby><rb>生</rb><rt>せい</rt></ruby>"
        " <ruby>漢字<rt>かんじ</rt></ruby>"
    )
    text = strip_for_display(html)
    assert "学（がく）生（せい）" in text
    assert "漢字（かんじ）" in text


def test_ruby_with_rp_and_identical_reading():
    assert strip_for_display("<ruby>漢<rp>(</rp><rt>かん</rt><rp>)</rp></ruby>") == "漢（かん）"
    assert strip_for_display("<ruby>あ<rt>あ</rt></ruby>") == "あ"


def test_ruby_inside_answer_split():
    html = (
        "<div>front</div><hr id=answer>"
        "<ruby><rb>貴方</rb><rt>あなた</rt></ruby>"
    )
    assert answer_text(html) == "貴方（あなた）"


def test_answer_text_and_marker():
    from anki_tray.core.html_text import answer_text_and_marker

    text, has = answer_text_and_marker("<div>front</div><hr id=answer><div>back</div>")
    assert has is True and text == "back"

    text, has = answer_text_and_marker("<div>whole back</div>")
    assert has is False and text == "whole back"


def test_styled_roles_word_and_aux():
    from anki_tray.core.html_text import StyledLine, render_styled_lines

    html = (
        '<table><tr><td><div class="word-list">Word List 12</div></td>'
        '<td><div class="eudic"><img src="0-books.png">Eudic</div></td></tr></table>'
        '<div class="word">joint</div><div class="pos">[dʒɔɪnt]</div>'
        '<div class="section-1"><div class="example_en">I hurt my joint.</div></div>'
    )
    lines = render_styled_lines(html)
    assert StyledLine("Word List 12", "aux") in lines
    assert StyledLine("Eudic", "aux") in lines
    assert StyledLine("joint", "word") in lines
    assert StyledLine("[dʒɔɪnt]", "normal") in lines
    assert StyledLine("I hurt my joint.", "normal") in lines


def test_styled_roles_japanese_deck():
    from anki_tray.core.html_text import StyledLine, render_styled_lines

    html = (
        '<div class="Top"><span class="Level">JLPT N1</span>'
        '<a class="Feedback">反馈</a></div>'
        '<h1 class="VocabKanji"><span lang="ja">思い知る</span></h1>'
        '<h3 class="SentKanji">無力を<b>思い知る</b></h3>'
        '<div class="border furigana">日文</div>'
        '<div class="basic_background section_info jp"><ruby><rb>私</rb><rt>わたし</rt></ruby>'
        '<span class="word_type">〈名〉</span></div>'
    )
    lines = render_styled_lines(html)
    assert StyledLine("JLPT N1", "aux") in lines
    assert StyledLine("思い知る", "word") in lines
    assert StyledLine("無力を思い知る", "normal") in lines
    assert StyledLine("日文", "aux") in lines
    assert any("私（わたし）" in line.text and line.role == "normal" for line in lines)
    assert all("反馈" not in line.text for line in lines)


def test_styled_inline_font_size_detected_as_word():
    from anki_tray.core.html_text import StyledLine, render_styled_lines

    html = "<div style='font-size: 70px; color: red;'>apple</div>"
    assert StyledLine("apple", "word") in render_styled_lines(html)


def test_classify_line_blocks_for_toefl_and_japanese_cards():
    from anki_tray.ui.review_popup import classify_line_block

    assert classify_line_block("aux", "Word List 3") == "aux"
    assert classify_line_block("word", "mortality") == "word"
    assert classify_line_block("normal", "[mɔːˈtæləti]") == "phonetic"
    assert classify_line_block("normal", "n. 死亡率") == "chinese"
    assert classify_line_block("normal", "Mortality from lung cancer is still increasing.") == "english"
    assert classify_line_block("normal", "死于肺癌的人数仍在增长。") == "chinese"
    assert classify_line_block("normal", "记：词根记忆：mort（死亡）+ al + ity") == "memory"
    assert classify_line_block("normal", "自分の無力を思い知る") == "japanese"
    assert classify_line_block("normal", "深深认识到，领会到") == "chinese"
    assert classify_line_block("normal", "n. death rate") == "meaning"


def test_ruby_segments_preserved_for_popup_rendering():
    from anki_tray.core.html_text import Segment, render_styled_lines

    lines = render_styled_lines(
        '<div class="basic_background section_info jp">'
        '<ruby><rb>私</rb><rt>わたし</rt></ruby>'
        '<span class="word_type">〈名〉</span></div>'
    )
    assert len(lines) == 1
    assert lines[0].text == "私（わたし）〈名〉"
    assert lines[0].segments == (Segment("私", "わたし"), Segment("〈名〉", ""))

    lines = render_styled_lines(
        '<div>自分<ruby>無力<rt>むりょく</rt></ruby>を<ruby>思<rt>おも</rt></ruby>い知る</div>'
    )
    assert lines[0].text == "自分無力（むりょく）を思（おも）い知る"
    assert lines[0].segments == (
        Segment("自分", ""),
        Segment("無力", "むりょく"),
        Segment("を", ""),
        Segment("思", "おも"),
        Segment("い知る", ""),
    )
