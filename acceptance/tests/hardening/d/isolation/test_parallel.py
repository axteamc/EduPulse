def test_g3_same_identifiers_and_workers(caplog, capfd):
    from .parallel import exercise

    assert exercise(caplog, capfd) == {"EMAIL": 1, "SLACK": 1}


def test_g3_resource_replacement():
    from .parallel import replacements

    assert replacements() == {"path", "query", "body", "filter"}
