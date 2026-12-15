from anki_tray.ui.review_popup import border_hit_test
from anki_tray.win32 import api


def test_border_hit_test_corners_and_edges():
    e = 10
    w = h = 200
    assert border_hit_test(0, 0, w, h, e) == api.HTTOPLEFT
    assert border_hit_test(w - 1, 0, w, h, e) == api.HTTOPRIGHT
    assert border_hit_test(0, h - 1, w, h, e) == api.HTBOTTOMLEFT
    assert border_hit_test(w - 1, h - 1, w, h, e) == api.HTBOTTOMRIGHT
    assert border_hit_test(2, 100, w, h, e) == api.HTLEFT
    assert border_hit_test(w - 2, 100, w, h, e) == api.HTRIGHT
    assert border_hit_test(100, 2, w, h, e) == api.HTTOP
    assert border_hit_test(100, h - 2, w, h, e) == api.HTBOTTOM


def test_border_hit_test_interior_is_none():
    assert border_hit_test(100, 100, 200, 200, 10) is None
    assert border_hit_test(10, 10, 200, 200, 10) is None
    assert border_hit_test(0, 0, 200, 200, 0) is None
    assert border_hit_test(-5, 100, 200, 200, 10) is None


def test_bottom_anchored_position_touches_bottom_right_corner():
    from anki_tray.ui.review_popup import bottom_anchored_position

    assert bottom_anchored_position(0, 0, 3840, 2080, 900, 780) == (2940, 1300)
    assert bottom_anchored_position(0, 0, 3840, 2080, 680, 600) == (3160, 1480)
    assert bottom_anchored_position(0, 0, 1920, 1040, 680, 600) == (1240, 440)


def test_bottom_anchored_position_multi_monitor_offsets():
    from anki_tray.ui.review_popup import bottom_anchored_position

    # secondary monitor to the left/top: offsets respected, flush bottom-right
    assert bottom_anchored_position(835, 2160, 3075, 3500, 680, 600) == (2395, 2900)
