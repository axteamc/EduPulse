"""받는 사람에게 가는 글. 승인한 근거를 사람이 검토한 본문 앞에 붙인다.

웹의 미리보기(web/features/reports/message.ts)와 글자까지 같아야 한다.
두 구현은 tests/steps/w3/message.json의 같은 사례로 시험한다.
"""

from collections.abc import Mapping
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

NO_DATA = "자료 없음"


def _plain(facts: Mapping[str, Any]) -> bool:
    """v3부터 쉬운 말로 쓴다. v2는 이미 승인한 글이 있어 처음 문구를 지킨다."""
    return facts["rendererVersion"] != "v2"


def _korean(value: date) -> str:
    return f"{value.year}년 {value.month}월 {value.day}일"


def _week(start: date) -> str:
    end = start + timedelta(days=6)
    if end.year != start.year:
        return f"{_korean(start)} ~ {_korean(end)}"
    last = f"{end.day}일" if end.month == start.month else f"{end.month}월 {end.day}일"
    return f"{_korean(start)} ~ {last}"


def _day(value: date) -> str:
    return value.strftime("%Y.%m.%d")


def _period(start: date) -> str:
    end = start + timedelta(days=6)
    return f"{_day(start)} – {_day(end) if end.year != start.year else end.strftime('%m.%d')}"


def _decimal(value: float) -> str:
    rounded = Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{rounded:,}"


def _evidence(facts: Mapping[str, Any]) -> list[str]:
    scope = _course(facts)
    personal = facts["personal"]
    if personal is None:
        scope = scope or ["기관 전체"]
        metrics = facts["metrics"]
        rate, minutes = metrics["activeRate"], metrics["meanMinutes"]
        active = (
            NO_DATA
            if rate is None
            else f"{_decimal(rate)}% ({metrics['active']:,} ÷ {metrics['observed']:,}명)"
        )
        if _plain(facts):
            return _block(facts, scope, _organization(metrics))
        lines = [
            f"관측자 활동률 {active}",
            f"평균 세션 {NO_DATA if minutes is None else _decimal(minutes) + '분'}",
            f"7~13일 공백 {metrics['watch']:,}명 · 14일 이상 {metrics['high']:,}명",
        ]
    else:
        lines = _idle(personal, _plain(facts))
    return _block(facts, scope, lines)


def _organization(metrics: Mapping[str, Any]) -> list[str]:
    rate, minutes = metrics["activeRate"], metrics["meanMinutes"]
    active = NO_DATA if rate is None else f"{_decimal(rate)}% {_people(metrics)}"
    return [
        f"이번 주 학습 참여율 {active}",
        f"한 번에 공부한 시간 {NO_DATA if minutes is None else f'평균 {_decimal(minutes)}분'}",
        f"학습을 쉬고 있는 사람: 7~13일 {metrics['watch']:,}명"
        f" · 14일 이상 {metrics['high']:,}명",
    ]


def _people(value: Mapping[str, Any]) -> str:
    return f"({value['observed']:,}명 중 {value['active']:,}명)"


def _course(facts: Mapping[str, Any]) -> list[str]:
    course = facts["courseId"]
    name = "강의" if _plain(facts) else "강좌"
    return [] if course is None else [f"{name} {course}"]


def _idle(value: Mapping[str, Any], plain: bool) -> list[str]:
    """본인에게 가는 글이라 기관 수치와 구간 이름을 넣지 않는다."""
    if plain:
        return [
            f"마지막 학습일 {_korean(date.fromisoformat(value['lastActive']))}",
            f"쉰 기간 {value['gapDays']:,}일",
        ]
    return [
        f"마지막 활동 {_day(date.fromisoformat(value['lastActive']))}",
        f"공백 {value['gapDays']:,}일",
    ]


def _block(facts: Mapping[str, Any], scope: list[str], lines: list[str]) -> list[str]:
    start = date.fromisoformat(facts["weekStart"])
    head = " · ".join([_week(start) if _plain(facts) else _period(start), *scope])
    return [f"[근거] {head}", *(f"- {line}" for line in lines)]


def _line(name: str) -> str:
    return " ".join(name.split())


def _ratio(value: Mapping[str, Any]) -> str:
    return f"{_decimal(value['rate'])}% ({value['denominator']:,}명 중 {value['numerator']:,}명)"


def _improvement(facts: Mapping[str, Any]) -> list[str]:
    """차시마다 넘어가지 않은 비율과 다른 차시의 비율, 질문한 사람 수를 붙인다."""
    lessons = facts["lessons"]
    lines = [
        f"[근거] {_week(date.fromisoformat(facts['weekStart']))}"
        f" · {_line(lessons[0]['courseTitle'])}"
    ]
    for x in lessons:
        others, askers = x["notAdvancedOthers"], x["askers"]
        rest = NO_DATA if others is None else f"{_decimal(others['rate'])}%"
        asked = NO_DATA if askers is None else f"{askers['numerator']:,}명"
        lines.append(
            f"- {x['position']}차시 {_line(x['title'])}: 다음 차시로 넘어가지 않은 비율"
            f" {_ratio(x['notAdvanced'])} · 다른 차시 {rest} · 질문한 사람 {asked}"
        )
    return lines


def _judged(facts: Mapping[str, Any]) -> list[str]:
    lines = []
    for judgment, label in (
        ("CHECK_FIRST", "먼저 확인할 차시"),
        ("PROGRESS_CHANGE", "진도가 달라진 차시"),
    ):
        lines += [
            f"- {label}: {_line(x['courseTitle'])} · {x['position']}차시"
            f" {_line(x['title'])} · 넘어가지 않은 비율 {_ratio(x['notAdvanced'])}"
            for x in facts["lessons"]
            if x["judgment"] == judgment
        ]
    return lines


def _change(now: float, before: float, unit: str, up: str, down: str) -> str:
    """저장된 두 반올림 값의 차이. 이번 주가 전주보다 어떤지 말한다."""
    gap = Decimal(str(now)) - Decimal(str(before))
    return (
        f"이번 주가 {abs(gap):,.2f}{unit} {up if gap > 0 else down}"
        if gap
        else "이번 주와 같음"
    )


def _compared(facts: Mapping[str, Any]) -> list[str]:
    """전주 지표와 지원 현황. 기관 요약에서 비교할 수 있을 때만 붙인다."""
    if facts["comparison"]["missing"] is not None:
        raise ValueError("not comparable")
    now, before = facts["metrics"], facts["comparison"]["metrics"]
    people = facts["supportCounts"]
    rate, minutes = before["activeRate"], before["meanMinutes"]
    session = f"- 지난주 한 번에 공부한 시간 {NO_DATA if minutes is None else f'평균 {_decimal(minutes)}분'}"
    if minutes is not None and now["meanMinutes"] is not None:
        session += f" · {_change(now['meanMinutes'], minutes, '분', '김', '짧음')}"
    return [
        f"- 지난주 학습 참여율 {_decimal(rate)}% {_people(before)}"
        f" · {_change(now['activeRate'], rate, '%p', '높음', '낮음')}",
        session,
        f"- 안내가 필요한 학습자: 계속 들을지 묻기 {people['coursePlan']:,}명"
        f" · 다시 시작 돕기 {people['return']:,}명"
        f" · 지금 안내할 수 있는 사람 {people['available']:,}명",
    ]


def _latest(facts: Mapping[str, Any]) -> list[str]:
    """v4. 안내문은 근거에 personal이 없어도 기관 지표를 붙이지 않는다."""
    if facts["kind"] == "PERSONAL_COACHING":
        value = facts["support"]
        never = value["lastActive"] is None
        lines = ["학습 기록 없음"] if never else _idle(value, True)
        return _block(facts, _course(facts), lines)
    if facts["kind"] != "ORG_SUMMARY":
        raise ValueError("unknown kind")
    return [*_evidence(facts), *_compared(facts), *_judged(facts)]


def render_message(facts: Mapping[str, Any], body: str) -> str:
    """rendererVersion에 맞게 보낼 글을 만든다. 모르는 버전이나 깨진 근거는 ValueError다."""
    version = facts.get("rendererVersion")
    if version == "v1":
        return body
    if version not in ("v2", "v3", "v4"):
        raise ValueError("unknown renderer version")
    try:
        if version == "v2":
            evidence = _evidence(facts)
        elif version == "v4":
            evidence = _latest(facts)
        elif facts["kind"] == "COURSE_IMPROVEMENT":
            evidence = _improvement(facts)
        else:
            evidence = [*_evidence(facts), *_judged(facts)]
    except (KeyError, IndexError, TypeError, ArithmeticError) as exc:
        raise ValueError("invalid facts") from exc
    return "\n".join([*evidence, "", body])
