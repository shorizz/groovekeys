import sys

import numpy as np
import pytest

from groovekeys.audio import Rechunker


def test_rechunker_cuts_into_fixed_sizes_and_keeps_remainder():
    r = Rechunker(4)
    assert r.push(np.arange(3)) == []
    out = r.push(np.arange(3, 10))
    assert [list(c) for c in out] == [[0, 1, 2, 3], [4, 5, 6, 7]]
    assert [list(c) for c in r.push(np.arange(10, 12))] == [[8, 9, 10, 11]]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_endpoint_guid_parsing():
    from groovekeys.audio.windows import guid_from_endpoint_id
    assert guid_from_endpoint_id("{0.0.0.00000000}.{214df35d-04e8-4ad9-b9b3-4b6da1a944c5}") \
        == "{214df35d-04e8-4ad9-b9b3-4b6da1a944c5}"
    assert guid_from_endpoint_id(None) is None
