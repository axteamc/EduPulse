const reports=[
  {id:'RP–0218',st:'PENDING',wk:'2025-02-17',kind:'ORG_SUMMARY',meta:'기관 요약 · 기관 메일',ttl:'2025.02.17 주 · 기관 전체 요약',v:2},
  {id:'RP–0217',st:'PENDING',wk:'2025-02-17',kind:'PERSONAL_COACHING',meta:'개인 코칭 · U-1043',ttl:'2025.02.17 주 · 복귀 지원 코칭',v:2},
  {id:'RP–0216',st:'DRAFT',wk:'2025-02-17',kind:'COURSE_IMPROVEMENT',meta:'강의 개선 · 기관 Slack',ttl:'2025.02.17 주 · 후보 강의 개선 리포트',v:1},
  {id:'RP–0215',st:'DRAFT',wk:'2025-02-17',kind:'LEARNING_CARD',meta:'학습 카드 · U-1012',ttl:'2025.02.17 주 · 개인 학습 진단 카드',v:1},
  {id:'RP–0211',st:'SENT',wk:'2025-02-10',kind:'ORG_SUMMARY',meta:'기관 요약 · 기관 메일',ttl:'2025.02.10 주 · 기관 전체 요약',v:5},
  {id:'RP–0209',st:'REJECTED',wk:'2025-02-10',kind:'PERSONAL_COACHING',meta:'개인 코칭 · U-0871',ttl:'2025.02.10 주 · 복귀 지원 코칭',v:3},
  {id:'RP–0204',st:'APPROVED',wk:'2025-02-03',kind:'ORG_SUMMARY',meta:'기관 요약 · 기관 Slack',ttl:'2025.02.03 주 · 기관 전체 요약',v:5}
];

const kinds={ORG_SUMMARY:'기관 요약',PERSONAL_COACHING:'개인 코칭',COURSE_IMPROVEMENT:'강의 개선',LEARNING_CARD:'학습 카드'};
function selectedReport(){
  const q=new URLSearchParams(location.search);
  const id=q.get('id')??'0218';
  if(id!=='0219')return reports.find(r=>r.id==='RP–'+id);
  const kind=q.get('kind');
  if(!Object.hasOwn(kinds,kind))return;
  const target=['PERSONAL_COACHING','LEARNING_CARD'].includes(kind)?'U-1012':q.get('rc')==='1'?'기관 Slack':'기관 메일';
  return {id:'RP–0219',st:'DRAFT',wk:'2025-02-17',v:1,kind,meta:kinds[kind]+' · '+target,ttl:'2025.02.17 주 · '+kinds[kind],scope:q.get('scope')==='c'?'C-103':'전체 강좌'};
}
