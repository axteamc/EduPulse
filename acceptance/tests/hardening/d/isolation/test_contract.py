import pytest


def test_g1_contract():
    from .contract import extract, load

    rows = extract(load())
    assert len(rows) == 35
    assert sum(row.protected for row in rows.values()) == 34
    assert sum(row.org for row in rows.values()) == 33


@pytest.mark.parametrize(
    "change",
    [
        "missing",
        "duplicate",
        "route",
        "role",
        "unknown",
        "repeat",
        "public",
        "extra",
        "removed",
        "prefix",
        "inherit",
        "method",
    ],
)
def test_g1_corruption(change):
    from .contract import extract, load

    spec = load()
    paths = spec["paths"]
    op = paths["/me"]["get"]
    if change == "missing":
        del op["operationId"]
    elif change == "duplicate":
        op["operationId"] = "login"
    elif change == "route":
        paths["/me"]["GET"] = dict(op, operationId="other")
    elif change == "role":
        del op["x-roles"]
    elif change == "unknown":
        op["x-roles"][0] = "OTHER"
    elif change == "repeat":
        op["x-roles"].append("ADMIN")
    elif change == "public":
        op["security"] = []
    elif change == "extra":
        paths["/new"] = {"put": dict(op, operationId="new")}
    elif change == "removed":
        del paths["/me"]
    elif change == "prefix":
        spec["servers"][0]["url"] = "/api"
    elif change == "inherit":
        spec["security"] = []
    else:
        paths["/me"] = {"delete": op}
    with pytest.raises(AssertionError):
        extract(spec)
