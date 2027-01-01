"""적재 화면에서 고르는 가장 작은 차시 자료. 값은 모두 새로 지은 합성 자료다."""

import json

from tests.support.events import row, to_csv

START, UNTIL = "2026-11-02", "2026-11-16"
CONTEXT = (
    "courses.json",
    "event_lessons.csv",
    "quiz_results.csv",
    "questions.csv",
    "enrollments.csv",
)
COURSES = {
    "courses": [
        {
            "id": "C1",
            "version": 1,
            "title": "표 다루기",
            "lessons": [
                {
                    "id": "C1-L1",
                    "order": 1,
                    "title": "첫 표",
                    "type": "이론",
                    "objective": "표를 읽는다.",
                    "concepts": [{"id": "C1-L1-K1", "name": "열"}],
                }
            ],
        }
    ],
}


def events(org) -> bytes:
    """차시가 있으면 사전 v2, 없으면 v1로 읽는다. 어느 쪽이든 한 행이 채택된다."""
    same = {"user_id": "U-1", "course_id": "C1", "event_time": "2026-11-03 10:00:00"}
    names = {"E-1": "video_progress", "E-2": "lesson_progress"}
    return to_csv(
        [
            row(org, event_id=key, event_name=name, session_id=f"S-{key}", **same)
            for key, name in names.items()
        ]
    )


def context(org) -> dict[str, bytes]:
    """이름이 정해진 여섯 파일."""
    lines = {
        "event_lessons.csv": "event_id,lesson_id\nE-1,C1-L1\n",
        "quiz_results.csv": "event_id,item_id,concept_id,correct\n",
        "questions.csv": "question_id,org_id,user_id,course_id,lesson_id,asked_at,text\n",
        "enrollments.csv": "org_id,user_id,course_id,enrolled_on,ended_on,status\n"
        f"{org},U-1,C1,2026-11-02,,ACTIVE\n",
        "roster.csv": "user_id,name\nU-1,가온\n",
    }
    made = {name: text.encode() for name, text in lines.items()}
    return {"courses.json": json.dumps(COURSES, ensure_ascii=False).encode()} | made
