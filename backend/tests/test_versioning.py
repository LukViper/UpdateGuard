import pytest

from app.services.versioning import (
    branch,
    compare_versions,
    in_range,
    is_newer,
    kernel_upstream,
    max_version,
    same_branch,
    strip_arch,
    windows_build_tuple,
)


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("7.3.5-200.fc44", "7.3.4-200.fc44", 1),
        ("7.3.10-200.fc44", "7.3.9-200.fc44", 1),
        ("7.3.3-200.fc44.x86_64", "7.3.3-200.fc44", 0),
        ("620.73.04", "620.70.06", 1),
        ("580.95.05", "620.70.06", -1),
        ("20261019-1.fc44", "20261102-1.fc44", -1),
        ("6.8.0-151.151", "6.8.0-48.48", 1),
        ("1:2.0", "3.0", 1),
        ("1.0~rc1", "1.0", -1),
        ("1.0", "1.0a", -1),
        ("10.0.26100.2314", "10.0.26100.9974", -1),
        ("2.0", "2.0", 0),
    ],
)
def test_compare_versions(a, b, expected):
    assert compare_versions(a, b) == expected
    assert compare_versions(b, a) == -expected


def test_helpers():
    assert strip_arch("7.3.3-200.fc44.x86_64") == "7.3.3-200.fc44"
    assert kernel_upstream("7.3.5-200.fc44.x86_64") == "7.3.5"
    assert kernel_upstream("6.8.0-48-generic") == "6.8.0"
    assert branch("7.3.5-200.fc44") == "7.3"
    assert branch("620.73.04", 1) == "620"
    assert same_branch("7.3.1", "7.3.9-200.fc44")
    assert not same_branch("7.2.11", "7.3.1")
    assert is_newer("7.3.5-200.fc44", "7.3.4-200.fc44")
    assert is_newer("1.0", None)
    assert max_version(["7.2.11-200.fc44", "7.3.4-200.fc44", "7.3.3-200.fc44"]) == "7.3.4-200.fc44"
    assert max_version([]) is None
    assert in_range("7.3.4", "7.3.0", "7.3.5")
    assert not in_range("7.3.5", "7.3.0", "7.3.5")
    assert windows_build_tuple("10.0.26100.2314") == (10, 0, 26100, 2314)
