import numpy as np
from work_common import geometry as g


def test_posx_roundtrip():
    for p in ([400, 100, 300, 30, 150, -60], [0, 0, 0, 90, 90, 90], [10, 20, 30, -120, 45, 170]):
        q = g.matrix_to_posx(g.posx_to_matrix(p))
        assert np.allclose(g.posx_to_matrix(p), g.posx_to_matrix(q), atol=1e-9)


def test_yaw_and_fold():
    assert abs(g.yaw_deg([0, 0, 0], [0, 10, 0]) - 90) < 1e-9
    assert abs(g.fold_axis(270) - (-90)) < 1e-9
    assert abs(g.fold_axis(135) - (-45)) < 1e-9


def test_deproject_center():
    K = [600, 0, 320, 0, 600, 240, 0, 0, 1]
    assert np.allclose(g.deproject(320, 240, 500, K), [0, 0, 500])
