def test_g2_auth_and_missing():
    from .boundary import check_boundary

    assert len(check_boundary()) == 33


def test_g3_live_routes():
    from .matrix import check_matrix

    assert len(check_matrix()) == 102


def test_g3_omissions():
    import pytest
    from .matrix import verify_routes, verify_calls, routes, calls

    for verify, original, key in [
        (verify_routes, routes(), "approve"),
        (verify_calls, calls(), ("edit", "P")),
    ]:
        with pytest.raises(
            AssertionError, match=key if isinstance(key, str) else "edit.*P"
        ):
            verify(
                original - {key}
                if isinstance(original, set)
                else {k: v for k, v in original.items() if k != key}
            )
        assert verify(original)
