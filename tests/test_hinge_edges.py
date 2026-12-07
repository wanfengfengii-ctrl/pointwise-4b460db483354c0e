import unittest

from hinge.edges import (
    LEFT,
    RIGHT,
    choose_edge,
    clear_edges,
    edge_placement,
    edge_column,
    edge_is_clear,
    neutral_placement,
    opposite,
    standard_placement,
)
from layout.grid import Grid
from layout.orientation import Direction
from layout.placements import BackPlacementSpec


def spec(points, offsets, width=3, height=1):
    return BackPlacementSpec(Grid(width, height), tuple(tuple(p) for p in points),
                             tuple(tuple(p) for p in offsets))


class EdgeTests(unittest.TestCase):
    def test_edge_columns_and_opposites(self):
        grid = Grid(4, 2)
        self.assertEqual(edge_column(LEFT, grid), 0)
        self.assertEqual(edge_column(RIGHT, grid), 3)
        self.assertEqual(opposite(LEFT), RIGHT)
        self.assertEqual(opposite(RIGHT), LEFT)

    def test_clear_edges_require_both_faces_clear(self):
        grid = Grid(3, 1)
        self.assertTrue(edge_is_clear([], [(1, 0)], RIGHT, grid))
        self.assertFalse(edge_is_clear([(2, 0)], [], RIGHT, grid))
        self.assertFalse(edge_is_clear([], [(0, 0)], LEFT, grid))
        self.assertEqual(clear_edges([(2, 0)], [(0, 0)], grid), frozenset())
        self.assertEqual(clear_edges([], [(1, 0)], grid), frozenset({LEFT, RIGHT}))
        self.assertEqual(clear_edges([(0, 0)], [(1, 0)], grid), frozenset({RIGHT}))

    def test_choose_edge_prefers_right(self):
        self.assertEqual(choose_edge([LEFT, RIGHT]), RIGHT)
        self.assertEqual(choose_edge([LEFT]), LEFT)
        self.assertIsNone(choose_edge([]))

    def test_edge_placement_skips_offsets_that_touch_the_column(self):
        # permit order [0, 2, 1]; keeping the left (column 0) edge clear skips
        # offset 0 (column 0) and takes offset 2 (column 2)
        placed = edge_placement(spec([(0, 0)], [(0, 0), (2, 0), (1, 0)]),
                                Direction.SAME, (), LEFT)
        self.assertEqual((placed.position, placed.points), ((2, 0), ((2, 0),)))
        # keeping the right (column 2) clear takes the very first permit, offset 0
        placed_right = edge_placement(spec([(0, 0)], [(0, 0), (2, 0), (1, 0)]),
                                      Direction.SAME, (), RIGHT)
        self.assertEqual((placed_right.position, placed_right.points), ((0, 0), ((0, 0),)))

    def test_reverse_direction_maps_points(self):
        # reverse flips x -> width-1-x; offset 0 at the back projects to column 2,
        # which keeps the left edge clear but occupies the right column
        placed = edge_placement(spec([(0, 0)], [(0, 0)]),
                                Direction.REVERSE, (), LEFT)
        self.assertEqual(placed.points, ((2, 0),))
        # it touches the right column, so keeping the right edge clear is impossible
        self.assertIsNone(edge_placement(spec([(0, 0)], [(0, 0)]),
                                         Direction.REVERSE, (), RIGHT))

    def test_neutral_placement_keeps_both_side_columns_clear(self):
        placed = neutral_placement(
            spec([(0, 0)], [(0, 0), (2, 0), (1, 0)]), Direction.SAME, (),
        )
        self.assertEqual(placed.position, (1, 0))
        # removing the middle permit leaves no neutral placement
        self.assertIsNone(neutral_placement(
            spec([(0, 0)], [(0, 0), (2, 0)]), Direction.SAME, (),
        ))

    def test_front_points_on_edge_block_the_edge(self):
        self.assertIsNone(edge_placement(
            spec([(0, 0)], [(1, 0)]), Direction.SAME, [(0, 0)], LEFT,
        ))
        self.assertIsNone(neutral_placement(
            spec([(0, 0)], [(1, 0)]), Direction.SAME, [(2, 0)],
        ))

    def test_standard_placement_matches_original_selection(self):
        s = spec([(0, 0)], [(0, 0), (2, 0), (1, 0)])
        self.assertEqual(standard_placement(s, Direction.SAME, ()),
                         edge_placement(s, Direction.SAME, (), RIGHT))


if __name__ == '__main__':
    unittest.main()
