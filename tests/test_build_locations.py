from wsprsonde.build_locations import REPO_ROOT, display_path


def test_path_inside_repo_is_relative():
    assert display_path(REPO_ROOT / "products" / "x.csv") == "products/x.csv"


def test_path_outside_repo_is_absolute(tmp_path):
    path = tmp_path / "x.csv"
    assert display_path(path) == path.resolve().as_posix()