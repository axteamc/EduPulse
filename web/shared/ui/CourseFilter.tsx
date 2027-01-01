import type { Pages } from "../http/usePages.ts";
import { type Choice, Chips } from "./Chips.tsx";
import { FilterText } from "./FilterText.tsx";
import { ScrollX } from "./ScrollX.tsx";

/** 분석 API의 강의 가운데 고르기에 필요한 것만 본다. */
interface Course {
  courseId: string;
}

interface CourseFilterProps {
  courses: Pages<Course>;
  value: string | null;
  onSelect: (courseId: string | null) => void;
}

function courseChoices(courses: Pages<Course>, value: string | null): Choice<string | null>[] {
  const ids = courses.items.map((course) => course.courseId);
  // 주소로 받은 강좌가 아직 받은 목록에 없어도 지금 조건으로 보인다.
  if (value !== null && !ids.includes(value)) ids.unshift(value);
  return [{ value: null, label: "전체" }, ...ids.map((id) => ({ value: id, label: id }))];
}

/** 강의 목록을 받지 못했을 때의 안내. */
export function CourseFailure({ courses }: { courses: Pages<Course> }) {
  if (courses.error === null) return null;
  return (
    <p className="mt-1 flex items-center gap-2 text-meta">
      강의 목록을 불러오지 못했어요.
      <button type="button" className="btn" onClick={courses.hasMore ? courses.more : courses.reload}>
        강의 다시 불러오기
      </button>
    </p>
  );
}

/** 표 머리의 ‘강의’ 글자가 곧 필터다. */
export function CourseHeading({ courses, value, onSelect }: CourseFilterProps) {
  return (
    <FilterText label="강의" idle="강의" choices={courseChoices(courses, value)} value={value} onSelect={onSelect}>
      {courses.hasMore && (
        <button type="button" role="menuitem" className="filter-item" disabled={courses.loadingMore} onClick={courses.more}>
          강의 더 보기
        </button>
      )}
    </FilterText>
  );
}

/** 새 초안에 담을 강의. 입력 양식이라 선택지를 펼쳐 둔다. */
export function CourseFilter({ courses, value, onSelect }: CourseFilterProps) {
  return (
    <>
      <ScrollX>
        <Chips label="강의" choices={courseChoices(courses, value)} value={value} onSelect={onSelect}>
          {courses.hasMore && (
            <button type="button" className="chip" disabled={courses.loadingMore} onClick={courses.more}>
              강의 더 보기
            </button>
          )}
        </Chips>
      </ScrollX>
      <CourseFailure courses={courses} />
    </>
  );
}
