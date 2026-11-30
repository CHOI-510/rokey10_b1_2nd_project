from work_common.types import ToolLocation
from work_control.world import World


def test_board_update_and_search_order():
    w = World(['hammer', 'cutter'], ['H01', 'H02'])
    w.update_board([('H01', True, 'hammer'), ('H02', False, '')])
    assert w.location('hammer') == ToolLocation.SLOT
    assert w.empty_hooks() == ['H02']
    w.set_tool('hammer', ToolLocation.FLOOR)
    assert w.search_order('hammer') == ['table', 'board']
    assert w.empty_hooks() == ['H01', 'H02']
