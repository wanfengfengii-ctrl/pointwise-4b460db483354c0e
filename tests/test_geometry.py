import unittest

from layout.grid import Grid, normalize_points
from layout.orientation import Direction, to_front_coordinates
from layout.placements import BackPlacementSpec, normalize_offsets, select_placement


class GeometryTests(unittest.TestCase):
    def test_negative_two_axis_offset_and_reverse_sorting(self):
        grid = Grid(5, 4)
        spec = BackPlacementSpec(grid, ((1, 2), (2, 3), (3, 1)), ((-1, -1), (0, 0)))
        answer = select_placement(spec, Direction.REVERSE, [(0, 0)])
        self.assertEqual(answer.position, (-1, -1))
        self.assertEqual(answer.points, ((2, 0), (3, 2), (4, 1)))
        self.assertEqual(to_front_coordinates(answer.points, grid, Direction.REVERSE), ((0, 1), (1, 2), (2, 0)))

    def test_points_are_sets_but_offsets_are_ordered(self):
        self.assertEqual(normalize_points([[2, 1], [0, 0], [2, 1]], Grid(5, 2)), ((0, 0), (2, 1)))
        self.assertEqual(normalize_offsets([[2, -1], [1, 0], [2, -1]]), ((2, -1), (1, 0), (2, -1)))

    def test_grid_checks_both_axes_and_integer_types(self):
        for invalid in ([[-1, 0]], [[0, -1]], [[5, 0]], [[0, 2]], [[0, False]], [[0, 0.0]], None):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                normalize_points(invalid, Grid(5, 2))

    def test_empty_permission_is_distinct_from_empty_art(self):
        grid = Grid(2, 2)
        self.assertIsNone(select_placement(BackPlacementSpec(grid, (), ()), Direction.SAME, []))
        empty = select_placement(BackPlacementSpec(grid, (), ((0, 0),)), Direction.SAME, [(0, 0)])
        self.assertEqual((empty.position, empty.points), ((0, 0), ()))
