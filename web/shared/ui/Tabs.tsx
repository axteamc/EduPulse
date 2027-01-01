import { Link } from "react-router";

interface Tab {
  path: string;
  label: string;
}

/** 한 메뉴 안의 화면 이동. 주소가 있는 링크라 새 창과 뒤로가기가 된다(S-07). */
export function Tabs({ tabs, current }: { tabs: readonly Tab[]; current: string }) {
  return (
    <nav aria-label="화면 안 이동" className="mb-4 flex gap-4 border-b border-line">
      {tabs.map(({ path, label }) => (
        <Link key={path} to={path} className="tab-link" aria-current={path === current ? "page" : undefined}>
          {label}
        </Link>
      ))}
    </nav>
  );
}
