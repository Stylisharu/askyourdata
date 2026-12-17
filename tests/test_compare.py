from common import lenient_match, norm, strict_match


def test_norm():
    assert norm(3) == norm(3.0) == 3.0
    assert norm(1.234) == 1.23
    assert norm("2018-01-01T00:00:00") == norm("2018-01-01") == "2018-01-01"
    assert norm("2018-01-01T10:30:00") == "2018-01-01 10:30:00"
    assert norm(-0.0) == 0.0


def test_strict_ignores_row_and_column_order():
    ref = [["SP", 10], ["RJ", 5]]
    assert strict_match(ref, [["RJ", 5], ["SP", 10]])
    assert strict_match(ref, [[10, "SP"], [5, "RJ"]])
    assert not strict_match(ref, [["SP", 10]])
    assert not strict_match(ref, [["SP", 10], ["RJ", 6]])


def test_rounding_tolerance():
    assert strict_match([[3.14]], [[3.14159]])
    assert not strict_match([[3.14]], [[3.2]])


def test_lenient_allows_extra_columns_but_keeps_alignment():
    ref = [["a", 1], ["b", 2]]
    assert not strict_match(ref, [["a", "x", 1], ["b", "y", 2]])
    assert lenient_match(ref, [["a", "x", 1], ["b", "y", 2]])
    assert not lenient_match(ref, [["a", "x", 2], ["b", "y", 1]])


def test_duplicates_matter():
    assert not strict_match([[1], [1]], [[1], [2]])
    assert strict_match([[1], [1]], [[1], [1]])


def test_empty():
    assert strict_match([], [])
    assert not strict_match([], [[1]])
