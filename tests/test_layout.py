from gnome_dashboard.config import parse_config
from gnome_dashboard.layout import Rect, anchor_rect, place

AREA = Rect(0, 29, 1920, 988)          # a 1080p screen below a 29 px top bar


def default_size(node):
    return (260.0, 110.0)


def rects(item, area=AREA):
    node = parse_config({"widgets": [item]}).widgets[0]
    return {p.node.path: p.rect for p in place(node, area, default_size, default_padding=12)}


def test_anchor_offsets_move_inwards_from_the_anchored_edges():
    assert anchor_rect("top-left", (20, 10), 100, 50, AREA) == Rect(20, 39, 100, 50)
    assert anchor_rect("top-right", (20, 10), 100, 50, AREA) == Rect(1800, 39, 100, 50)
    assert anchor_rect("bottom-right", (20, 10), 100, 50, AREA) == Rect(1800, 957, 100, 50)
    assert anchor_rect("bottom-left", (20, 10), 100, 50, AREA) == Rect(20, 957, 100, 50)


def test_centred_axes_treat_the_offset_as_a_shift():
    assert anchor_rect("center", (0, 0), 100, 50, AREA) == Rect(910, 498, 100, 50)
    assert anchor_rect("top", (30, 10), 100, 50, AREA) == Rect(940, 39, 100, 50)
    assert anchor_rect("left", (20, -40), 100, 50, AREA) == Rect(20, 458, 100, 50)


def test_single_widget_uses_its_size_or_the_default():
    assert rects({"type": "clock", "size": [300, 80]})["widgets[0]"] == Rect(20, 49, 300, 80)
    assert rects({"type": "clock"})["widgets[0]"] == Rect(20, 49, 260, 110)
    assert rects({"type": "clock", "width": 400})["widgets[0]"].w == 400


def test_column_stacks_children_at_its_width():
    placed = rects({
        "type": "column", "anchor": "top-left", "offset": [10, 10], "width": 300, "gap": 8,
        "children": [{"type": "clock", "height": 50}, {"type": "clock", "height": 70}, {"type": "clock"}],
    })
    assert placed["widgets[0]"] == Rect(10, 39, 300, 50 + 8 + 70 + 8 + 110)
    assert placed["widgets[0].children[0]"] == Rect(10, 39, 300, 50)
    assert placed["widgets[0].children[1]"] == Rect(10, 97, 300, 70)
    assert placed["widgets[0].children[2]"] == Rect(10, 175, 300, 110)


def test_column_without_width_takes_its_widest_child():
    placed = rects({"type": "column", "gap": 0, "children": [
        {"type": "clock", "width": 180}, {"type": "clock", "width": 320}, {"type": "clock"},
    ]})
    assert placed["widgets[0]"].w == 320
    assert placed["widgets[0].children[0]"].w == 180       # an explicit width is kept
    assert placed["widgets[0].children[2]"].w == 320       # the rest fill the column


def test_panel_adds_padding_around_the_children():
    placed = rects({"type": "column", "width": 300, "panel": True, "gap": 10, "offset": [0, 0],
                    "children": [{"type": "clock", "height": 50}, {"type": "clock", "height": 50}]})
    assert placed["widgets[0]"] == Rect(0, 29, 300, 12 + 50 + 10 + 50 + 12)
    assert placed["widgets[0].children[0]"] == Rect(12, 41, 276, 50)


def test_row_shares_its_width_among_children_without_one():
    placed = rects({"type": "row", "width": 400, "height": 90, "gap": 10, "offset": [0, 0], "children": [
        {"type": "clock", "width": 100}, {"type": "clock"}, {"type": "clock"},
    ]})
    assert placed["widgets[0].children[0]"] == Rect(0, 29, 100, 90)
    assert placed["widgets[0].children[1]"] == Rect(110, 29, 140, 90)
    assert placed["widgets[0].children[2]"] == Rect(260, 29, 140, 90)


def test_row_inside_column_inherits_the_column_width():
    placed = rects({"type": "column", "width": 310, "offset": [0, 0], "children": [
        {"type": "row", "height": 60, "gap": 10, "children": [{"type": "clock"}, {"type": "clock"}]},
        {"type": "clock", "height": 40},
    ]})
    assert placed["widgets[0].children[0].children[0]"] == Rect(0, 29, 150, 60)
    assert placed["widgets[0].children[0].children[1]"] == Rect(160, 29, 150, 60)
    assert placed["widgets[0].children[1]"] == Rect(0, 99, 310, 40)


def test_bottom_right_group_is_measured_before_it_is_anchored():
    placed = rects({"type": "column", "anchor": "bottom-right", "offset": [24, 24], "width": 340, "gap": 10,
                    "children": [{"type": "clock", "height": 100}, {"type": "clock", "height": 100}]})
    assert placed["widgets[0]"] == Rect(1920 - 24 - 340, 29 + 988 - 24 - 210, 340, 210)


def test_containers_come_before_their_children_so_panels_draw_underneath():
    node = parse_config({"widgets": [{"type": "column", "panel": True, "children": [{"type": "clock"}]}]}).widgets[0]
    placements = place(node, AREA, default_size)
    assert [p.node.type for p in placements] == ["column", "clock"]
    assert [p.in_panel for p in placements] == [False, True]
