(()=>{
  'use strict';

  const lang=(document.documentElement.lang||'pl').toLowerCase().startsWith('en')?'en':'pl';
  const copy=lang==='pl'?{
    heading:'Najnowsze briefy',
    lab:'BriefRooms Lab — modele, testy i wyniki',
    shareTitle:'BriefRooms Ci się przydał? Podaj dalej.',
    shareText:'Krótkie briefy, konkretne źródła i mniej informacyjnego szumu.',
    engineWeekly:'BriefRooms Trading Engine · WEEKLY',
    engineStock:'BriefRooms Stock Trading · OPEN',
    thoughtLabel:'Myśl AXIOM-a'
  }:{
    heading:'Latest briefs',
    lab:'BriefRooms — Lab, models, tests and results',
    shareTitle:'Found BriefRooms useful? Share it.',
    shareText:'Concise briefs, concrete sources and less information noise.',
    engineWeekly:'BriefRooms Trading Engine · WEEKLY',
    engineStock:'BriefRooms Stock Trading · OPEN',
    thoughtLabel:'AXIOM thought'
  };

  // Transparent LAST-RESORT display only. This is a proven historical record,
  // never masquerading as today's newly generated thought. Daily publisher
  // should replace it immediately when the canonical current date is available.
  const archivalSeed={
    date:'2026-09-24',archived:true,author:'AXIOM',brand:'BriefRooms',
    pl:'„Najskuteczniejsza prognoza nie zawsze opisuje przyszłość; czasem zmienia zachowanie ludzi tak wcześnie, że przyszłość zaczyna przypominać samą prognozę.”',
    en:'“The most effective forecast does not always describe the future; sometimes it changes behavior early enough that the future begins to resemble the forecast itself.”'
  };
  let thought={...archivalSeed};

  function setText(node,value){
    if(node&&node.textContent!==value)node.textContent=value;
  }

  function ensureStyles(){
    if(document.getElementById('home-intelligence-layout-style'))return;
    const style=document.createElement('style');
    style.id='home-intelligence-layout-style';
    style.textContent=[
      '.main-head{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.18fr);column-gap:28px;row-gap:10px;padding:26px 0 18px;align-items:start}',
      '.main-head > *{min-width:0;grid-column:1/-1}',
      '.main-head > #updated-at{grid-column:1;grid-row:1;justify-self:start;align-self:end;margin:0;font-weight:650}',
      '.main-head > .section-head{grid-column:1;grid-row:2;margin:0;align-self:start}',
      '.main-head .section-head h1{font-size:clamp(26px,2.6vw,36px);font-weight:750;letter-spacing:-.035em;line-height:1.15}',
      '.main-head > .axiom-thought{grid-column:2;grid-row:1/span 2;position:static;min-width:0;margin:0;align-self:center;padding-left:18px;border-left:1px solid rgba(142,197,255,.22);text-align:left}',
      '.main-head > #home-market-signal{grid-column:1/-1;grid-row:auto;margin-top:4px}',
      '.axiom-thought blockquote{margin:0}',
      '.axiom-thought__quote{margin:0;color:#8EC5FF;font-size:14px;font-weight:550;line-height:1.55;font-style:italic;overflow-wrap:anywhere}',
      '.axiom-thought__signature{display:flex;justify-content:flex-start;align-items:baseline;gap:7px;margin-top:7px;font-style:normal}',
      '.axiom-thought__signature strong{color:#8ffff6;font-size:10px;font-weight:950;letter-spacing:.08em}',
      '.axiom-thought__signature small{color:#7f93a8;font-size:9px;letter-spacing:.02em}',
      '.br-share-strip.br-share-strip--footer{margin:30px 0 0}',
      '@media(max-width:1100px){.main-head{grid-template-columns:minmax(0,1fr);row-gap:14px}.main-head > #updated-at,.main-head > .section-head,.main-head > .axiom-thought{grid-column:1;grid-row:auto}.main-head > .axiom-thought{padding-left:14px}}',
      '@media(max-width:680px){.main-head{padding-top:20px;row-gap:12px}.main-head .section-head h1{font-size:26px}.axiom-thought__quote{font-size:13px}.br-share-strip.br-share-strip--footer{margin-top:22px}}'
    ].join('');
    document.head.appendChild(style);
  }

  function applyHeading(){
    const box=document.querySelector('.main-head .section-head > div');
    const heading=box&&box.querySelector('h1');
    if(!box||!heading)return;
    setText(heading,copy.heading);
    const eyebrow=box.querySelector('.home-intelligence-eyebrow');
    if(eyebrow)eyebrow.remove();
    const promise=box.querySelector('.home-intelligence-promise');
    if(promise)promise.remove();
  }

  function applyThought(){
    const head=document.querySelector('.main-head');
    if(!head)return;
    let card=head.querySelector('.axiom-thought');
    if(!thought){
      if(card)card.remove();
      return;
    }
    if(!card){
      card=document.createElement('aside');
      card.className='axiom-thought';
      card.setAttribute('aria-label',copy.thoughtLabel);
      const quote=document.createElement('blockquote');
      const text=document.createElement('p');
      text.className='axiom-thought__quote';
      const cite=document.createElement('cite');
      cite.className='axiom-thought__signature';
      const author=document.createElement('strong');
      const brand=document.createElement('small');
      cite.append(author,brand);
      quote.append(text,cite);
      card.appendChild(quote);
      head.appendChild(card);
    }
    setText(card.querySelector('.axiom-thought__quote'),thought[lang]);
    setText(card.querySelector('.axiom-thought__signature strong'),thought.author||'AXIOM');
    const archiveNote=lang==='pl'?'Archiwum':'Archive';
    const label=thought.archived
      ? `${thought.brand||'BriefRooms'} · ${archiveNote} ${thought.date}`
      : (thought.brand||'BriefRooms');
    setText(card.querySelector('.axiom-thought__signature small'),label);
    card.setAttribute('data-axiom-status',thought.archived?'archive':'today');
  }

  function applyLabTitle(){
    setText(document.getElementById('home-lab-title'),copy.lab);
  }

  function moveShareToFooter(){
    const share=document.querySelector('.br-share-strip');
    const page=document.querySelector('.page');
    const footer=page&&page.querySelector(':scope > footer');
    if(!share||!page||!footer)return;
    setText(share.querySelector('.br-share-copy strong'),copy.shareTitle);
    setText(share.querySelector('.br-share-copy span'),copy.shareText);
    share.classList.add('br-share-strip--footer');
    if(share.parentNode!==page||share.nextElementSibling!==footer){
      page.insertBefore(share,footer);
    }
  }

  function normalizeTradingSignal(){
    const signal=document.getElementById('home-market-signal');
    const head=document.querySelector('.main-head');
    if(!signal||!head)return;

    const name=String(signal.querySelector('.home-market-signal__name')?.textContent||'').toUpperCase();
    const kind=String(signal.getAttribute('data-signal-kind')||'').toLowerCase();
    const href=String(signal.getAttribute('href')||'').toLowerCase();

    const canonicalWeekly=
      kind==='weekly' ||
      href.includes('pozycje-tygodniowe') ||
      href.includes('open-weekly-positions') ||
      name.includes('EUR/USD') ||
      name.includes('EURUSD') ||
      name.includes('S&P 500') ||
      name.includes('SP500') ||
      name.includes('BTC/USD') ||
      name.includes('BTCUSD') ||
      name.includes('BTC-USD');

    setText(
      signal.querySelector('.home-market-signal__kicker'),
      canonicalWeekly?copy.engineWeekly:copy.engineStock
    );

    if(signal.parentNode!==head)head.appendChild(signal);
  }

  function apply(){
    ensureStyles();
    applyHeading();
    applyThought();
    applyLabTitle();
    moveShareToFooter();
    normalizeTradingSignal();
  }

  function warsawDate(){
    try{
      return new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Warsaw',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
    }catch(_){
      return new Date().toISOString().slice(0,10);
    }
  }

  async function loadThought(){
    try{
      const stamp=warsawDate();
      const response=await fetch(`/data/home/axiom-thought.json?v=${Date.now()}`,{cache:'no-store'});
      if(!response.ok)throw new Error('current thought unavailable');
      const data=await response.json();
      // A dated canonical thought may serve as a visible archive backstop, but
      // it never counts as proof that today's fresh issue was published.
      if(!data||!/^\d{4}-\d{2}-\d{2}$/.test(data.date)
          ||data.date>stamp
          ||data.author!=='AXIOM'||data.brand!=='BriefRooms'
          ||typeof data.pl!=='string'||!data.pl.trim()
          ||typeof data.en!=='string'||!data.en.trim()){
        throw new Error('invalid AXIOM thought');
      }
      thought={pl:data.pl.trim(),en:data.en.trim(),date:data.date,
               archived:data.date!==stamp,author:'AXIOM',brand:'BriefRooms'};
    }catch(_){
      // Explicit archival date; this is NOT a new daily publication.
      thought={...archivalSeed};
    }
    applyThought();
  }

  apply();
  loadThought();
  if(typeof MutationObserver==='function'){
    const observer=new MutationObserver(()=>apply());
    observer.observe(document.body,{childList:true,subtree:true});
    window.addEventListener('pagehide',()=>observer.disconnect(),{once:true});
  }
})();
