import re


TEMPLATES = ("chat-v1", "support-v1", "weekly-v1")


def unique_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate field")
    return obj


def reconcile(rows, events):
    """격리한 단일 워커 실행의 호출 순서를 보존한다. 불명확한 짝은 거절한다."""
    from hashlib import sha256

    if (
        not rows
        or len(rows) != len(events)
        or len({r["id"] for r in rows}) != len(rows)
    ):
        raise ValueError("count")
    results = []
    for row, event in zip(rows, events, strict=True):
        template = event.get("template")
        digest = sha256(f"{template}\n{row['safe_input']}".encode()).hexdigest()
        if not (
            event.get("allowed") is True
            and type(event.get("inferred")) is bool
            and row["provider"] == "localllm"
            and type(event.get("ms")) is int
            and event["ms"] >= 0
            and type(row["latency_ms"]) is int
            and row["latency_ms"] >= 0
            and event.get("temperature") == 0.2
            and event.get("think") == "low"
            and event.get("limit") == 700
            and row["model"] == event["model"] == "muse-glimmer-1.5"
            and template in TEMPLATES
            and row["template_version"] == template
            and row["prompt_digest"] == event["prompt_digest"] == digest
        ):
            raise ValueError("input")
        result = row["result"]
        if result not in ("OK", "INVALID", "TIMEOUT", "ERROR") or row["error_code"] != (
            None if result == "OK" else "MODEL_" + result
        ):
            raise ValueError("result")
        if result != "OK" and (
            row["safe_output"] is not None or row["response_digest"] is not None
        ):
            raise ValueError("unexpected output")
        reason = event["reason"]
        if reason == "OK":
            runtime = event.get("runtime")
            if (
                not runtime
                or runtime.get("model") != row["model"]
                or not runtime.get("digest")
            ):
                raise ValueError("runtime")
            if event["inferred"] is not True or result not in (
                "OK",
                "INVALID",
                "TIMEOUT",
            ):
                raise ValueError("response")
            if result == "OK" and (
                not row["safe_output"]
                or event.get("response_digest") != row["response_digest"]
                or sha256(row["safe_output"].encode()).hexdigest()
                != row["response_digest"]
            ):
                raise ValueError("digest")
            if (
                result == "OK"
                or row["tokens_in"] is not None
                or row["tokens_out"] is not None
            ):
                if any(row[k] != event[k] for k in ("tokens_in", "tokens_out")):
                    raise ValueError("usage")
        elif (
            reason not in ("UNAVAILABLE", "BUSY")
            or result not in ("ERROR", "TIMEOUT")
            or (reason == "BUSY" and event["inferred"])
        ):
            raise ValueError("rejection")
        results.append(result)
    return results


def verify_call(log, row):
    from decimal import Decimal, ROUND_HALF_UP
    from modules.generation.facts import build_safe_facts, serialize_safe_input

    safe = serialize_safe_input(build_safe_facts(row["facts"]))
    if safe != row["safe_input"]:
        raise ValueError("facts")
    for key in (
        "id",
        "generationId",
        "requestId",
        "provider",
        "model",
        "templateVersion",
        "safeInput",
        "safeOutput",
        "tokensIn",
        "tokensOut",
        "priceIn",
        "priceOut",
        "costUsd",
        "latencyMs",
        "result",
        "errorCode",
    ):
        field = re.sub(r"([A-Z])", r"_\1", key).lower()
        value = row[field]
        if key in ("id", "generationId", "requestId"):
            value = str(value)
        if value != log[key]:
            raise ValueError(key)
    values = [row[k] for k in ("tokens_in", "tokens_out", "price_in", "price_out")]
    cost = None
    if None not in values:
        ti, to, pi, po = values
        cost = ((ti * pi + to * po) / Decimal(1000000)).quantize(
            Decimal("0.00000001"), rounding=ROUND_HALF_UP
        )
    if cost != row["cost_usd"]:
        raise ValueError("cost")
    return cost
