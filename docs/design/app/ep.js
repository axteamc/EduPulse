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
window.renderNav=role=>{
document.body.dataset.role=role;
document.querySelector('nav.side')?.remove();
const nav=document.createElement('nav');nav.className='side';nav.setAttribute('aria-label','주 메뉴');
const orgBox=role==='M'
  ? `<div class="org"><label for="orgSel">관리자 M · 대상 기관</label><select id="orgSel" aria-label="기관 선택"><option value="O1" selected>기관 O1</option><option value="O2">기관 O2</option></select><span class="org-msg" id="orgMsg" role="status"></span></div>`
  : `<div class="org">기관 O1 · ${RN[role]}</div>`;
nav.innerHTML=`<div class="brand">EduPulse</div>${orgBox}`+items.filter(i=>i[3].includes(role)).map(i=>
  `<a href="${i[0]}.html"${i[0]===page||(page==='report'&&i[0]==='reports')?' aria-current="page"':''}>${i[1]} <small>// ${i[2]}</small></a>`
).join('')+`<div class="me">batch BT–0041 · 성공<br>2025.01.01–02.28 · 관측 412명<br><a href="login.html">로그아웃</a></div>`;
document.querySelector('.app').prepend(nav);
const sel=document.getElementById('orgSel');
if(sel){
  sel.addEventListener('change',()=>{
    if(sel.value==='O1'){location.reload();return}
    // Only O1 has fixtures. Remove its DOM, including expanded details and actions.
    const main=document.querySelector('main');
    main.replaceChildren();
    main.setAttribute('role','status');
    main.textContent='기관 O2 · 조회할 자료가 없어요. O1을 선택하면 시연을 다시 시작해요.';
    nav.querySelectorAll('a:not([href="login.html"])').forEach(a=>a.remove());
    nav.querySelector('.me').replaceChildren('기관 O2 ',nav.querySelector('.me a'));
    document.querySelector('#mbg')?.remove();
  });
}
};
renderNav(role);
window.periodFilter=()=>{
  const from=document.getElementById('fr').value,until=document.getElementById('ut').value;
  const days=(Date.parse(until)-Date.parse(from))/86400000;
  if(!(days>0&&days<=90))return null;
  return stamp=>{
    const day='2025-'+stamp.slice(0,5).replace('.','-');
    return from<=day&&day<until;
  };
};
window.$=id=>document.getElementById(id);
window.fmt=n=>n==null?'자료 없음':Number(n).toLocaleString('ko-KR',{minimumFractionDigits:2,maximumFractionDigits:2});
window.reduce=matchMedia('(prefers-reduced-motion: reduce)').matches;
window.chips=(el,fn)=>el.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;el.querySelectorAll('button').forEach(x=>x.setAttribute('aria-pressed',x===b));fn(b)});
})();

// The reference uses in-memory rows in place of a server cursor.
window.pageRows=(rows,render)=>{
  const more=document.querySelector('.foot button');
  const status=more.previousElementSibling;
  status.setAttribute('role','status');
  let count=0;
  function next(){
    count=Math.min(count+30,rows.length);
    render(rows.slice(0,count));
    more.disabled=count===rows.length;
    status.textContent=count+' / '+rows.length+'건'+(more.disabled?' · 마지막 페이지':' · 30건씩');
  }
  more.onclick=next;
  next();
};
