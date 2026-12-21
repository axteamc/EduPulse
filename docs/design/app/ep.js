(()=>{
const page=document.body.dataset.page,role=document.body.dataset.role||'P';
const RN={R:'요청자 R',P:'승인자 P',M:'관리자 M'};
const items=[
  ['dashboard','대시보드','01','RPM'],
  ['risk','위험 후보','02','RPM'],
  ['diagnostics','비효율 진단','03','RPM'],
  ['imports','적재','04','R'],
  ['quality','품질·진단','05','RPM'],
  ['reports','리포트','06','RPM'],
  ['history','이력','07','RPM'],
  ['llm','모델 호출','08','M']
];
const nav=document.createElement('nav');nav.className='side';nav.setAttribute('aria-label','주 메뉴');
const orgBox=role==='M'
  ? `<div class="org"><label for="orgSel">관리자 M · 대상 기관</label><select id="orgSel" aria-label="기관 선택"><option value="O1" selected>기관 O1</option><option value="O2">기관 O2</option></select><span class="org-msg" id="orgMsg" role="status"></span></div>`
  : `<div class="org">기관 O1 · ${RN[role]}</div>`;
nav.innerHTML=`<div class="brand">EduPulse</div>${orgBox}`+items.map(i=>`<a href="${i[0]}.html"${i[0]==page||(page=='report'&&i[0]=='reports')?' aria-current="page"':''}${i[3].includes(role)?'':' class="m" title="이 역할에서는 숨겨지는 메뉴예요"'}>${i[1]} <small>${i[3].includes(role)?'// '+i[2]:RN[i[3][0]].slice(-1)+' 전용'}</small></a>`).join('')+`<div class="me">batch BT–0041 · 성공<br>2025.01.01–02.28 · 관측 412명<br><a href="login.html">로그아웃</a></div>`;
document.querySelector('.app').prepend(nav);
const sel=document.getElementById('orgSel');
if(sel){
  sel.addEventListener('change',()=>{
    const msg=document.getElementById('orgMsg');
    if(msg)msg.textContent=`${sel.value} 전환 · 이전 캐시 폐기됨`;
    window.dispatchEvent(new CustomEvent('ep:orgchange',{detail:{orgId:sel.value}}));
  });
}
window.$=id=>document.getElementById(id);
window.fmt=n=>n==null?'자료 없음':Number(n).toLocaleString('ko-KR',{minimumFractionDigits:2,maximumFractionDigits:2});
window.reduce=matchMedia('(prefers-reduced-motion: reduce)').matches;
window.chips=(el,fn)=>el.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;el.querySelectorAll('button').forEach(x=>x.setAttribute('aria-pressed',x===b));fn(b)});
})();
