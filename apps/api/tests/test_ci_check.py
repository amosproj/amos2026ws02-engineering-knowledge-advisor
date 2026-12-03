def test_fails_on_purpose_to_check_required_ci():
    total: int = sum([1, 1])
    assert total == 3, "fails on purpose: checks whether a failing CI blocks merging"
