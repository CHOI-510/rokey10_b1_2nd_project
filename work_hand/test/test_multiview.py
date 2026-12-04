import unittest

from work_hand.multiview import Observation, fuse
from work_hand.palm import Palm


def palm(side='Left', gesture='open', u=100):
    return Palm(u, 200, .9, gesture == 'open', side, gesture)


def sample(view, hand=None, captured_at=10., status='ok'):
    return Observation(view, captured_at, hand, status)


class FusionTests(unittest.TestCase):
    def test_two_views_use_only_top_pixel(self):
        top = palm(u=100)
        result = fuse([sample('top_view', top), sample('side_view', palm(u=500))], 10.1)
        self.assertTrue(result.approved)
        self.assertIs(result.palm, top)
        self.assertEqual(result.supporting_views, ('top_view', 'side_view'))

    def test_wrist_can_confirm_when_side_cannot_see(self):
        result = fuse([sample('top_view', palm()), sample('side_view'), sample('robot_view', palm())], 10.1)
        self.assertTrue(result.approved)

    def test_no_top_cannot_use_auxiliary_pixel(self):
        result = fuse([sample('top_view'), sample('side_view', palm()), sample('robot_view', palm())], 10.1)
        self.assertFalse(result.approved)
        self.assertIsNone(result.palm)

    def test_one_open_view_is_not_enough(self):
        self.assertFalse(fuse([sample('top_view', palm())], 10.1).approved)

    def test_closed_view_blocks_even_two_open_views(self):
        result = fuse([sample('top_view', palm()), sample('side_view', palm()),
                       sample('robot_view', palm(gesture='closed'))], 10.1)
        self.assertFalse(result.approved)

    def test_unknown_does_not_count_as_open_or_closed(self):
        result = fuse([sample('top_view', palm()), sample('side_view', palm()),
                       sample('robot_view', palm(gesture='unknown'))], 10.1)
        self.assertTrue(result.approved)

    def test_top_unknown_blocks_auxiliary_open_votes(self):
        result = fuse([sample('top_view', palm(gesture='unknown')), sample('side_view', palm()),
                       sample('robot_view', palm())], 10.1)
        self.assertFalse(result.approved)

    def test_opposite_hand_does_not_confirm(self):
        result = fuse([sample('top_view', palm()), sample('side_view', palm('Right'))], 10.1)
        self.assertFalse(result.approved)

    def test_multiple_hands_block_other_open_views(self):
        result = fuse([sample('top_view', palm()), sample('side_view', palm()),
                       sample('robot_view', status='ambiguous')], 10.1)
        self.assertFalse(result.approved)

    def test_stale_and_unsynced_votes_are_excluded(self):
        for captured_at in (8., 9.4, 11., float('nan')):
            with self.subTest(captured_at=captured_at):
                self.assertFalse(fuse([sample('top_view', palm()),
                                       sample('side_view', palm(), captured_at)], 10.1).approved)

    def test_three_view_requirement(self):
        samples = [sample('top_view', palm()), sample('side_view', palm())]
        self.assertFalse(fuse(samples, 10.1, min_views=3).approved)
        self.assertTrue(fuse(samples+[sample('robot_view', palm())], 10.1, min_views=3).approved)

    def test_transport_error_is_not_no_hand(self):
        result = fuse([sample('top_view', palm()), sample('side_view', status='unavailable')], 10.1)
        self.assertFalse(result.approved)
        self.assertIn('side_view=unavailable', result.reason)

    def test_expired_top_is_rejected_after_processing(self):
        result = fuse([sample('top_view', palm()), sample('side_view', palm())], 12.)
        self.assertIsNone(result.palm)


if __name__ == '__main__':
    unittest.main()
