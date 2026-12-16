'use strict';
const $ = id => document.getElementById(id);
const W = 1080, H = 1350;
const canvas = $('card'), ctx = canvas.getContext('2d');
const images = new Map();
const history = [];
let deck, page = 0, selected = -1, paintVersion = 0, drag;
const card = () => deck.cards[page];
const layer = () => card().layers[selected];
const status = message => { $('status').textContent = message; };
const clamp = (n, min, max) => Math.max(min, Math.min(max, n));
const clone = value => structuredClone(value);
const remember = () => {
  history.push({deck:clone(deck), page, selected});
  if (history.length > 60) history.shift();
  $('undo').disabled = false;
};

async function api(path, options) {
  const response = await fetch('/admin/' + path, options);
  if (response.status === 401) { location.assign('/admin/login'); throw Error('로그인이 필요합니다.'); }
  if (!response.ok) throw Error(`저장소 요청 실패 (${response.status})`);
  return response;
}
function text(kind, value, x, y, w, size) {
  return {kind:'text', name:kind, value, x, y, w, size, font:'MaruBuri', weight:kind === '제목' ? '700' : '400', color:'#ffffff', align:'left'};
}
function newDeck() {
  return {title:'',url:'',cards:Array.from({length:4}, () => ({
    background:'#142721',layers:[text('제목','제목을 입력하세요',80,140,920,86),text('본문','본문을 입력하세요',80,410,920,52)]
  }))};
}
function articleDeck(source) {
  const project = newDeck();
  project.title = source.title;
  project.url = source.url;
  const credit = [source.publisher, source.date].filter(Boolean).join(' · ');
  project.cards[0].layers = [text('제목', source.title, 74, 140, 930, 80),
    text('출처', credit, 74, 1150, 930, 38)];
  ['핵심 내용', '배경과 맥락', '출처'].forEach((heading, index) => {
    const paragraph = source.paragraphs[index];
    project.cards[index+1].layers = [
      text('제목', heading, 74, 108, 930, 77),
      text('본문', paragraph ? paragraph.slice(0, 800) : index === 2 ?
        [credit, source.url].filter(Boolean).join('\n') : '', 74, 298, 930, 53)
    ];
    if (index === 2 && paragraph) project.cards[3].layers.push(
      text('출처', [credit, source.url].filter(Boolean).join('\n'), 74, 1135, 930, 25));
  });
  return project;
}
async function starterDeck() {
  const result = await fetch('/card-editor/starter.json');
  if (!result.ok) throw Error('카드 원본을 읽지 못했습니다.');
  const source = await result.json();
  const project = newDeck();
  project.title = source.title;
  project.url = source.url;
  source.cards.forEach((item,index) => {
    project.cards[index].layers = [
      {kind:'image',name:'AI 배경',src:`/card-editor/topic-${index+1}.jpg`,x:0,y:0,w:W,h:H},
      text('제목',item.heading,80,130,925,index===0 ? 99 : 85),
      text('본문',item.body,80,440,940,48),
      text('표시','AI 삽화',80,index===3 ? 1120 : 1250,920,30)
    ];
    if (index === 3) project.cards[index].layers.push(text('출처',source.title + '\n' + source.url,80,1170,920,27));
  });
  return project;
}

function use(project) {
  deck = project;
  page = 0;
  selected = -1;
  sync();
}
function font(l,size=l.size) { return `${l.weight} ${size}px ${l.font}`; }

function layout(l) {
  for (let size = clamp(l.size,16,160); size >= 12; size--) {
    ctx.font = font(l,size);
    const lines = [];
    for (const paragraph of l.value.split('\n')) {
      let line = '';
      for (const word of paragraph.match(/\S+\s*|\s+/gu) || []) {
        if (line && ctx.measureText(line + word).width > l.w - 6) { lines.push(line.trimEnd()); line = ''; }
        for (const letter of word.trimStart() === word || line ? word : word.trimStart()) {
          if (line && ctx.measureText(line + letter).width > l.w - 6) { lines.push(line.trimEnd()); line = ''; }
          line += letter;
        }
      }
      lines.push(line.trimEnd());
    }
    const step = Math.ceil(size * 1.34), height = step * lines.length + 4;
    if (height <= H - l.y || size === 12) return {lines,step,height,size,overflow:height>H-l.y};
  }
}

function loadImage(src) {
  if (!images.has(src)) images.set(src, new Promise((resolve,reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => { images.delete(src); reject(Error('이미지를 불러오지 못했습니다.')); };
    image.src = src;
  }));
  return images.get(src);
}

async function paint() {
  const version = ++paintVersion;
  const current = card();
  let overflow = false;
  await document.fonts.ready;
  const assets = await Promise.all(current.layers.map(l => l.kind === 'image' ? loadImage(l.src).catch(() => null) : null));
  if (version !== paintVersion) return false;
  ctx.fillStyle = current.background;
  ctx.fillRect(0,0,W,H);
  current.layers.forEach((l,index) => {
    if (l.kind === 'image') {
      const image = assets[index];
      if (!image) { overflow = true; return; }
      const scale = Math.min(l.w/image.width,l.h/image.height);
      const w = image.width*scale, h = image.height*scale;
      ctx.drawImage(image,l.x+(l.w-w)/2,l.y+(l.h-h)/2,w,h);
    } else {
      const arranged = layout(l);
      overflow ||= arranged.overflow;
      ctx.textBaseline = 'top';
      ctx.textAlign = l.align;
      ctx.font = font(l,arranged.size);
      ctx.fillStyle = l.color;
      const x = l.x + (l.align === 'center' ? l.w/2 : l.align === 'right' ? l.w-3 : 3);
      arranged.lines.forEach((line,n) => ctx.fillText(line,x,l.y+2+n*arranged.step));
    }
  });
  $('fit').textContent = overflow ? '카드 안에 들어가지 않는 문구나 누락된 이미지가 있습니다. 배치를 확인해 주세요.' : '인스타그램 피드 · 1080 × 1350';
  const l = layer();
  const box = $('selection');
  box.hidden = !l;
  if (l) {
    box.style.left = l.x/W*100 + '%';
    box.style.top = l.y/H*100 + '%';
    box.style.width = l.w/W*100 + '%';
    box.style.height = Math.min(H-l.y,l.kind==='image' ? l.h : layout(l).height)/H*100 + '%';
  }
  $('png').disabled = overflow;
  return !overflow;
}

function sync() {
  $('article-title').value = deck.title;
  $('article-url').value = deck.url;
  $('pages').replaceChildren(...deck.cards.map((c,index) => {
    const button = document.createElement('button');
    button.textContent = `카드 ${index+1}`;
    button.setAttribute('aria-current',String(index===page));
    button.onclick = () => { page=index; selected=-1; sync(); };
    return button;
  }));
  $('undo').disabled = !history.length;
  $('prev').disabled = page===0;
  $('next').disabled = page===3;
  $('background').value = card().background;
  const select = $('layers');
  select.replaceChildren(new Option('레이어 선택','-1'), ...card().layers.map((l,index) => new Option(`${index+1}. ${l.name}`,index)));
  select.value = String(selected);
  const l = layer();
  $('properties').disabled = !l;
  $('text-properties').hidden = l?.kind !== 'text';
  $('h-label').hidden = l?.kind !== 'image';
  if (l) for (const key of ['x','y','w','h','value','font','weight','size','color','align']) $(key).value = l[key] ?? '';
  void paint();
}

function constrain(l) {
  l.w=clamp(l.w,90,W);
  l.x=clamp(l.x,0,W-l.w);
  if (l.kind==='image') {
    l.h=clamp(l.h,60,H);
    l.y=clamp(l.y,0,H-l.h);
  } else {
    const original = l.y;
    l.y=0;
    const height=layout(l).height;
    l.y=clamp(original,0,Math.max(0,H-height));
  }
}
function move(delta) {
  remember();
  [deck.cards[page],deck.cards[page+delta]]=[deck.cards[page+delta],deck.cards[page]];
  page+=delta;
  sync();
}

$('prev').onclick = () => move(-1);
$('next').onclick = () => move(1);
$('undo').onclick = () => { const prior=history.pop(); ({deck,page,selected}=prior); sync(); };
$('layers').onchange = e => { selected=Number(e.target.value); sync(); };
$('background').onchange = e => { remember(); card().background=e.target.value; sync(); };
$('text').onclick = () => {
  if (card().layers.length>=30) return status('한 카드에 레이어를 30개까지 추가할 수 있습니다.');
  remember(); selected=card().layers.push(text('텍스트','문구를 입력하세요',80,600,800,56))-1; sync(); $('value').focus();
};
$('remove').onclick = () => { remember(); card().layers.splice(selected,1); selected=-1; sync(); };
for (const key of ['x','y','w','h','value','font','weight','size','color','align']) $(key).onchange = e => {
  if (!layer()) return;
  remember();
  layer()[key] = ['x','y','w','h','size'].includes(key) ? Math.round(Number(e.target.value)) : e.target.value;
  if (key==='size') layer().size=clamp(layer().size,16,160);
  constrain(layer());
  sync();
};
for (const key of ['title','url']) $('article-'+key).onchange = e => { remember(); deck[key]=e.target.value.trim(); };

const stage = canvas.parentElement;
stage.addEventListener('pointerdown',e => {
  if (e.button !== 0) return;
  const bounds=canvas.getBoundingClientRect();
  const x=(e.clientX-bounds.left)/bounds.width*W,y=(e.clientY-bounds.top)/bounds.height*H;
  if (e.target===canvas) {
    selected=card().layers.findLastIndex(l => x>=l.x && x<=l.x+l.w && y>=l.y &&
      y<=l.y+(l.kind==='image'?l.h:layout(l).height));
    sync();
  }
  if (!layer()) return;
  e.preventDefault();
  stage.setPointerCapture(e.pointerId);
  drag={x:e.clientX,y:e.clientY,k:W/bounds.width,original:clone(layer()),resize:e.target===$('resize'),changed:false};
});
stage.addEventListener('pointermove',e => {
  if (!drag) return;
  const dx=Math.round((e.clientX-drag.x)*drag.k),dy=Math.round((e.clientY-drag.y)*drag.k);
  if (!drag.changed && Math.abs(dx)+Math.abs(dy)<5) return;
  if (!drag.changed) remember();
  drag.changed=true;
  const l=layer(),a=drag.original;
  if (drag.resize) {
    l.w=clamp(a.w+dx,90,W-a.x);
    if (l.kind==='image') l.h=clamp(a.h+dy,60,H-a.y);
  } else { l.x=a.x+dx; l.y=a.y+dy; }
  constrain(l);
  void paint();
});
stage.addEventListener('lostpointercapture',() => { if (drag) { drag=null; sync(); } });

function action(id, handler) {
  $(id).onclick = async () => {
    try { await handler(); }
    catch (error) { status(error.message); }
  };
}
action('starter',async() => { const project=await starterDeck(); remember(); use(project); status('편집 가능한 카드 4장을 불러왔습니다.'); });
action('blank',() => { remember(); use(newDeck()); status('빈 카드 4장을 만들었습니다.'); });
action('load',async() => {
  const project=await (await api('deck')).json();
  if (!project) return status('저장된 프로젝트가 없습니다.');
  remember();use(project);status('저장한 카드를 불러왔습니다.');
});
action('save',async() => {
  if (deck.url && (!/^https?:\/\//i.test(deck.url) || !$('article-url').checkValidity())) throw Error('원문 주소를 확인해 주세요.');
  await api('deck',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(deck)});
  status('카드 4장을 저장했습니다.');
});
action('delete',async() => {
  if (!confirm('저장된 카드 4장을 삭제할까요?')) return;
  await api('deck',{method:'DELETE'});
  remember();use(newDeck());status('저장본을 삭제했습니다.');
});
$('upload').onclick = () => $('file').click();
$('file').onchange = async e => {
  const file=e.target.files[0];
  e.target.value='';
  if (!file) return;
  const activeCard=card(), activeLayer=layer();
  const replacing=activeLayer?.kind==='image';
  if (!replacing && activeCard.layers.length>=30) return status('한 카드에 레이어를 30개까지 추가할 수 있습니다.');
  if (!['image/png','image/jpeg','image/webp'].includes(file.type) || file.size>6*1024*1024) return status('6MB 이하 PNG, JPEG, WebP 이미지를 선택해 주세요.');
  const id='image-'+crypto.randomUUID();
  try {
    const decoded = await createImageBitmap(file);
    const w = Math.min(W,decoded.width), h = Math.round(w/decoded.width*decoded.height);
    decoded.close();
    await api('media/'+id,{method:'PUT',headers:{'Content-Type':file.type},body:file});
    if (!deck.cards.includes(activeCard)) return;
    remember();
    const src='/admin/media/'+id;
    if (replacing && activeCard.layers.includes(activeLayer)) activeLayer.src=src;
    else activeCard.layers.push({kind:'image',name:'업로드 이미지',src,x:0,y:0,w,h:clamp(h,60,H)});
    if (card()===activeCard) selected=replacing ? activeCard.layers.indexOf(activeLayer) : activeCard.layers.length-1;
    sync();status('이미지를 올렸습니다. 저장 버튼으로 카드 배치를 보관하세요.');
  } catch(error) { status(error.message); }
};
action('png',async() => {
  const number=page+1;
  if (!await paint()) return;
  const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
  if (!blob) throw Error('PNG를 만들 수 없습니다.');
  await api('media/png-'+crypto.randomUUID(),{method:'PUT',headers:{'Content-Type':'image/png'},body:blob});
  const href=URL.createObjectURL(blob),link=document.createElement('a');
  link.href=href;link.download=`semiradar-card-${number}.png`;link.click();
  setTimeout(()=>URL.revokeObjectURL(href),10000);
  status(`카드 ${number} PNG를 보관하고 다운로드했습니다.`);
});
(async () => {
  use(newDeck());
  try {
    const project=await (await api('deck')).json();
    const source = JSON.parse(sessionStorage.getItem('semiradar-card-source') || 'null');
    if (source) {
      if (project) { use(project); remember(); }
      use(articleDeck(source));
      sessionStorage.removeItem('semiradar-card-source');
      status(source.paragraphs.length ?
        '기사에서 카드 초안 4장을 만들었습니다. 저장하면 기존 저장본을 갱신합니다.' :
        '기사 제목과 원문을 가져왔습니다. 원문을 확인하고 2·3장에 핵심 내용과 배경을 입력하세요. 저장하면 기존 저장본을 갱신합니다.');
    } else {
      use(project || await starterDeck());
    }
    await document.fonts.load('700 86px MaruBuri');
    await document.fonts.load('400 52px MaruBuri');
    void paint();
  } catch (error) { status(error.message); }
})();
