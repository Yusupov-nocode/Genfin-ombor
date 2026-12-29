'use strict';
/* ============ yordamchilar ============ */
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const num = (v) => { const n = parseFloat(String(v ?? '').replace(/\s/g, '').replace(',', '.')); return isFinite(n) ? n : 0; };
const fmt = (n, d = 2) => Number(n || 0).toLocaleString('ru-RU', { minimumFractionDigits: d, maximumFractionDigits: d }).replace(/ | /g, ' ');
const fq = (n) => fmt(n, Number.isInteger(+n) ? 0 : 2);
const today = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const signed = (v, d = 2) => (v > 0.005 ? '+' : v < -0.005 ? '-' : '') + fmt(Math.abs(v), d);
const sgnCls = (v) => (v > 0.005 ? 'ok' : v < -0.005 ? 'bad' : '');
const opts = (arr, sel, empty) => (empty != null ? `<option value="">${esc(empty)}</option>` : '') +
  arr.map((x) => `<option${x === sel ? ' selected' : ''}>${esc(x)}</option>`).join('');

async function api(method, url, body) {
  const r = await fetch(url, { method, headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined, credentials: 'same-origin' });
  if (r.status === 401) { location.href = '/login'; throw new Error('401'); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    let msg = data.detail || ('Ошибка ' + r.status);
    if (data.genfin) msg += ': ' + (typeof data.genfin === 'string' ? data.genfin : JSON.stringify(data.genfin)).slice(0, 300);
    throw new Error(msg);
  }
  return data;
}
let toastT;
function toast(msg, err) {
  let t = document.querySelector('.toast');
  if (!t) { t = document.createElement('div'); document.body.appendChild(t); }
  t.className = 'toast' + (err ? ' err' : ''); t.textContent = msg;
  clearTimeout(toastT); toastT = setTimeout(() => t.remove(), err ? 8000 : 4000);
}
function modal(html) { $('modal').innerHTML = html ? `<div class="modal"><div class="box">${html}</div></div>` : ''; }

/* ============ holat ============ */
const S = {
  me: null, settings: {}, rate: 12950, demo: false, staff: [], projects: [],
  clients: [], goods: [], client: null, q: '', gq: '', openGrp: null,
  drafts: {}, bal: {}, view: 'nakl', lastNakl: null, wait: null, waitN: 0,
  hist: { rows: null, q: '', period: 'all', for: null },
  sal: { month: today().slice(0, 7), fired: false, data: null, emp: null, card: null },
  rep: { mode: 'day', day: today(), month: today().slice(0, 7), manager: '', rows: null },
  set: null,
};
const staffOf = (k) => S.staff.filter((x) => x.kind === k).map((x) => x.name);
const goodsById = () => Object.fromEntries(S.goods.map((g) => [g.id, g]));
// omborda bo'sh qoldiq: genfin'dagi miqdor minus yig'ilayotgan nakladnoylarda band qilingani
// (o'zgartirilayotgan nakladnoyning o'z bandi qaytarib qo'shiladi)
const avail = (g, d = draft()) => g.qty - (g.res || 0) + ((d && d.own && d.own[g.id]) || 0);
const clientName = (id) => (S.clients.find((c) => c.id === id) || {}).name || '';
const draftKey = () => 'ombor_drafts_' + (S.me ? S.me.id : 0);
function draft(id = S.client) {
  if (!id) return null;
  if (!S.drafts[id]) S.drafts[id] = { kind: 'sale', lines: [], buys: {}, project: '', manager: S.me && S.me.role === 'manager' && staffOf('manager').includes(S.me.name) ? S.me.name : '', picker: '', comment: '' };
  return S.drafts[id];
}
function saveDrafts() {
  const keep = {};
  for (const [k, d] of Object.entries(S.drafts)) if (d.lines.length || d.edit_id) keep[k] = d;
  localStorage.setItem(draftKey(), JSON.stringify(keep));
}
const lineTotal = (d) => d.lines.reduce((a, l) => a + num(l.qty) * num(l.price), 0);

/* ============ yuklash ============ */
async function boot() {
  const b = await api('GET', '/api/bootstrap');
  Object.assign(S, { me: b.me, settings: b.settings, rate: b.rate, demo: b.demo, staff: b.staff, projects: b.projects });
  try { S.drafts = JSON.parse(localStorage.getItem(draftKey()) || '{}'); } catch { S.drafts = {}; }
  for (const d of Object.values(S.drafts)) if (!d.buys) d.buys = {};
  $('me').textContent = S.me.name;
  renderTop();
  renderAll();
  await loadData(false);
}
async function loadData(force) {
  $('conn').innerHTML = '<span class="warn">загрузка из genfin…</span>';
  try {
    const [c, g] = await Promise.all([api('GET', '/api/counterparties' + (force ? '?force=1' : '')), api('GET', '/api/goods' + (force ? '?force=1' : ''))]);
    S.clients = c; S.goods = g;
    if (!S.client && c.length) S.client = (Object.keys(S.drafts).map(Number).find((id) => c.some((x) => x.id === id))) || c[0].id;
    renderTop(); renderAll(); loadBalance(); loadWait();
  } catch (e) { $('conn').innerHTML = '<span class="bad">genfin: ошибка</span>'; toast(e.message, true); }
}
async function loadBalance(force) {
  const id = S.client;
  if (!id || (S.bal[id] != null && !force)) return;
  try { S.bal[id] = (await api('GET', '/api/balance/' + id)).usd; if (id === S.client) { renderBalance(); } } catch (e) { toast(e.message, true); }
}
function renderTop() {
  $('conn').innerHTML = S.demo ? '<span class="demo">ДЕМО-режим: API-ключ genfin не задан</span>'
    : `genfin: <span class="ok">подключено</span>${S.settings.direction_name ? ', ' + esc(S.settings.direction_name) : ''}`;
  $('rate').textContent = '1 $ = ' + fmt(S.rate, 0) + ' so‘m';
}

/* ============ chap panel ============ */
function renderClients() {
  const q = S.q.trim().toLowerCase();
  const list = S.clients.filter((c) => !q || c.name.toLowerCase().includes(q) || (c.phone || '').includes(q));
  $('clients').innerHTML = list.map((c) => `<button type="button" class="rowbtn cli${c.id === S.client ? ' sel' : ''}" data-act="client" data-id="${c.id}" title="${esc(c.phone)}${c.tg ? ' · Telegram' : ''}">${esc(c.name)}${c.tg ? ' <span class="tgm" aria-label="Telegram">✈</span>' : ''}${S.drafts[c.id] && S.drafts[c.id].lines.length ? ' •' : ''}</button>`).join('')
    || '<div class="empty">Нет контрагентов</div>';
}
function renderTree() {
  const q = S.gq.trim().toLowerCase();
  const groups = {};
  for (const g of S.goods) {
    if (q && !g.name.toLowerCase().includes(q) && !g.group.toLowerCase().includes(q) && !g.sku.toLowerCase().includes(q)) continue;
    (groups[g.group] = groups[g.group] || []).push(g);
  }
  const minS = num(S.settings.min_stock);
  $('tree').innerHTML = Object.entries(groups).map(([grp, items]) => {
    const open = q || S.openGrp === grp;
    return `<button type="button" class="rowbtn cat${S.openGrp === grp && !q ? ' sel' : ''}" data-act="grp" data-g="${esc(grp)}">${open ? '⊟' : '⊞'} ${esc(grp)} <span style="opacity:.6">(${items.length})</span></button>` +
      (open ? items.map((g) => { const a = avail(g); return `<button type="button" class="rowbtn item" data-act="add" data-id="${g.id}" aria-label="Добавить: ${esc(g.name)}" title="${g.res ? `На складе ${fq(g.qty)}, в сборке ${fq(g.res)}` : ''}"><span>• ${esc(g.name)}</span><span class="st${a <= 0 ? ' z' : a < minS ? ' warn' : ''}">${fq(a)} ${esc(g.unit)}${g.res ? '*' : ''} · ${fmt(g.price)} $</span></button>`; }).join('') : '');
  }).join('') || '<div class="empty">Товары не найдены</div>';
}
function shortRows() {
  const d = draft(); if (!d || d.kind !== 'sale') return [];
  const G = goodsById();
  return d.lines.map((l) => { const g = G[l.inventory_id] || { qty: 0, cost: 0 }; const a = avail(g, d); return { l, g, a, need: +(num(l.qty) - Math.max(0, a)).toFixed(4) }; }).filter((x) => x.need > 0);
}
const buyOf = (d, x) => { const b = d.buys[x.l.inventory_id] || {}; return { sup: b.sup || '', price: b.price != null ? b.price : String(x.g.cost || '') }; };
function renderShort() {
  const rows = shortRows(); const d = draft();
  const sup = S.clients.filter((c) => c.type === 'supplier');
  $('short').innerHTML = `<table class="g"><thead><tr><th style="width:34%">Наименование</th><th class="r" style="width:9%">Есть</th><th class="r" style="width:10%">Не хватает</th><th style="width:22%">У кого берём</th><th class="r" style="width:12%">Цена, $</th><th class="r" style="width:13%">Сумма, $</th></tr></thead><tbody>` +
    (rows.length ? rows.map((x) => {
      const b = buyOf(d, x);
      return `<tr><td title="${esc(x.l.name)}">${esc(x.l.name)}</td><td class="r">${fq(Math.max(0, x.a))}</td><td class="r bad">${fq(x.need)}</td>
      <td class="in"><select class="${b.sup ? '' : 'need'}" data-ch="sup" data-id="${x.l.inventory_id}" aria-label="Поставщик: ${esc(x.l.name)}"><option value="">— выберите —</option>${sup.map((c) => `<option value="${c.id}"${String(c.id) === String(b.sup) ? ' selected' : ''}>${esc(c.name)}</option>`).join('')}</select></td>
      <td class="in"><input class="r" inputmode="decimal" data-in="bprice" data-id="${x.l.inventory_id}" value="${esc(b.price)}" aria-label="Цена закупа: ${esc(x.l.name)}"></td>
      <td class="r" id="bsum-${x.l.inventory_id}">${fmt(num(b.price) * x.need)}</td></tr>`;
    }).join('') : `<tr><td colspan="6" class="ok" style="padding:6px 8px">${d && d.lines.length ? (d.kind === 'sale' ? 'Все товары накладной есть на складе.' : 'Для прихода закуп не нужен.') : 'Здесь появятся товары, которых не хватает на складе.'}</td></tr>`) + '</tbody></table>';
  renderShortFoot();
}
function renderShortFoot() {
  const rows = shortRows(); const d = draft();
  const tot = rows.reduce((a, x) => a + num(buyOf(d, x).price) * x.need, 0);
  $('shortfoot').innerHTML = `<span>Нет в наличии: <b>${rows.length}</b></span><span>Закуп: <b>${fmt(tot)} $</b></span>${rows.length ? '<span style="margin-left:auto;color:#555">будет оприходовано от поставщиков перед продажей</span>' : ''}`;
}

/* ============ o'ng panel: sarlavha ============ */
function renderHead() {
  if (S.view !== 'nakl') { $('naklhead').innerHTML = ''; return; }
  const d = draft();
  if (!d) { $('naklhead').innerHTML = '<div class="cname">Выберите контрагента</div>'; return; }
  const projs = S.projects.filter((p) => p.client_id === S.client).map((p) => p.name);   // loyiha faqat o'z mijozida
  if (d.project && !projs.includes(d.project)) projs.unshift(d.project);
  const cl = S.clients.find((c) => c.id === S.client) || {};
  $('naklhead').innerHTML = `<div class="cname">${esc(cl.name || '')}
    <span class="cphone">📞 ${cl.phone ? esc(cl.phone) : '<span style="color:#999">нет телефона</span>'} <button class="btn ed" data-act="phone" title="Изменить телефон (сохраняется в genfin)">✎</button></span>
    ${cl.tg ? '<span class="tgb" title="Клиент подключён к Telegram-боту: накладные приходят ему в Telegram">✈ Telegram</span>' : ''}</div>
  <div class="head">
    <div class="col">
      <div class="kind" role="group" aria-label="Тип накладной"><button class="${d.kind === 'sale' ? 'on' : ''}" data-act="kind" data-k="sale">Продажа (мы передали)</button><button class="${d.kind === 'purchase' ? 'on' : ''}" data-act="kind" data-k="purchase">Приход (нам передали)</button></div>
      <label>Проект: <select data-ch="d" data-f="project">${opts(projs, d.project, '— без проекта —')}<option value="__new">+ Новый проект…</option></select></label>
    </div>
    <div class="col">
      <label>Менеджер: <select data-ch="d" data-f="manager">${opts(staffOf('manager'), d.manager, '— выберите —')}</select></label>
      <label>Комплектовщик: <select class="${d.picker ? '' : 'need'}" data-ch="d" data-f="picker">${opts(staffOf('picker'), d.picker, '— выберите —')}</select></label>
      <label>Комментарий: <input data-in="dcomment" value="${esc(d.comment)}" placeholder="в описание genfin"></label>
    </div>
    <div class="col" style="align-items:center;min-width:130px">
      <span class="nno">${d.edit_id ? `Накладная № ${esc(d.edit_no)} (изменение)` : 'Накладная (новая)'}</span><span>${today().split('-').reverse().join('.')}</span>
      ${d.edit_id ? '<button class="btn" data-act="eundo">Выйти без изменений</button>' : ''}
      ${S.lastNakl ? `<button class="btn" data-act="print" data-id="${S.lastNakl.id}">🖶 Печать № ${esc(S.lastNakl.no)}</button>` : ''}
    </div>
  </div>`;
}

/* ============ ko'rinishlar ============ */
function renderView() {
  $('view').style.zoom = '';
  if (S.view === 'nakl') return viewNakl();
  if (S.view === 'hist') return viewHist();
  if (S.view === 'rep') return viewRep();
  if (S.view === 'set') return viewSet();
  if (S.view === 'wait') return viewWait();
  if (S.view === 'sal') return viewSal();
}
function viewNakl() {
  const d = draft();
  if (!d) { $('view').innerHTML = '<div class="empty">Выберите контрагента слева.</div>'; return; }
  const G = goodsById();
  const canPrice = S.me.can_edit_price || S.me.role === 'admin';
  $('view').innerHTML = `<div class="tbl" style="border:0;flex:1.6"><table class="g"><thead><tr><th style="width:52%">Наименование</th><th class="c" style="width:12%">Кол-во</th><th class="c" style="width:15%">Цена ${d.kind === 'sale' ? 'продажи' : 'прихода'}</th><th class="c" style="width:16%">Итого</th><th style="width:5%"></th></tr></thead><tbody>` +
    (d.lines.length ? d.lines.map((l, i) => {
      const g = G[l.inventory_id];
      const changed = l.base != null && Math.abs(num(l.price) - l.base) > 0.001;
      return `<tr><td title="${esc(l.name)}">${esc(l.name)}${g ? ` <span style="color:#888">(${fq(avail(g, d))} ${esc(g.unit)})</span>` : ''}</td>
      <td class="in"><input class="c" inputmode="decimal" data-in="qty" data-i="${i}" value="${esc(l.qty)}" aria-label="Количество: ${esc(l.name)}"></td>
      <td class="in"><input class="r${changed ? ' changed' : ''}" inputmode="decimal" data-in="price" data-i="${i}" value="${esc(l.price)}" ${canPrice ? '' : 'readonly'} aria-label="Цена: ${esc(l.name)}"></td>
      <td class="r" id="lsum-${i}">${fmt(num(l.qty) * num(l.price))}</td><td class="c"><button class="del" data-act="dline" data-i="${i}" aria-label="Удалить: ${esc(l.name)}">×</button></td></tr>`;
    }).join('') : '<tr><td colspan="5" class="empty">Добавьте товары из дерева «Товары и группы» слева.</td></tr>') +
    `</tbody></table></div>
    <div class="totals" id="ntotals"></div>
    <div class="balbox" id="balbox"></div>`;
  renderTotals(); renderBalance();
}
function renderTotals() {
  const d = draft(); if (!d || !$('ntotals')) return;
  const q = d.lines.reduce((a, l) => a + num(l.qty), 0);
  $('ntotals').innerHTML = `<span>Позиций: ${d.lines.length} · кол-во: ${fq(q)}</span><span>ВСЕГО: &nbsp;<b>${fmt(lineTotal(d))} $</b> &nbsp;(${fmt(lineTotal(d) * S.rate, 0)} so‘m)</span>`;
}
function renderBalance() {
  const d = draft(); if (!d || !$('balbox')) return;
  const tot = lineTotal(d);
  const owes = S.bal[S.client];              // musbat = u bizdan qarz
  const now = owes == null ? null : -owes;   // ekranda: bizdan qarz = manfiy
  const after = now == null ? null : now + (d.kind === 'sale' ? -tot : tot);   // komplektovshik tasdiqlagandan keyin
  $('balbox').innerHTML = `
    <button class="btn pri" data-act="post" ${d.lines.length ? '' : 'disabled'} title="Накладная уйдёт комплектовщику; в genfin запишется после его подтверждения">${d.edit_id ? 'ОК — сохранить' : 'ОК — на сборку'}</button><span>СУММА НАКЛАДНОЙ: &nbsp;<b>${fmt(tot)} $</b> &nbsp;(${fmt(tot * S.rate, 0)} so‘m)</span>
    <button class="btn" data-act="clear" ${d.lines.length && !d.edit_id ? '' : 'disabled'}>Отмена</button><span>БАЛАНС В GENFIN СЕЙЧАС: &nbsp;${now == null ? '<span class="warn">загрузка…</span>' : `<b class="${sgnCls(now)}">${signed(now)} $</b>`} <button class="btn" style="padding:0 6px" data-act="rebal" title="Обновить баланс">⟳</button></span>
    <span></span><span>ПОСЛЕ ОТПРАВКИ: &nbsp;${after == null ? '—' : `<b class="${sgnCls(after)}">${signed(after)} $</b> &nbsp;(${signed(after * S.rate, 0)} so‘m)`}</span>`;
}

/* ---------- yig'ilayotgan nakladnoylar ---------- */
async function loadWait() {
  try { S.wait = await api('GET', '/api/pending'); S.waitN = S.wait.pending.length; } catch (e) { if (S.view === 'wait') toast(e.message, true); }
  renderTabs(); if (S.view === 'wait') viewWait();
}
const pickInfo = (n) => {
  if (!n.picker_tg) return '<span class="bad">не подключён к боту</span>';
  if (n.pick_status === 'отправлено') return '<span class="ok">✈ отправлено в Telegram</span>';
  return `<span class="warn">${esc(n.pick_status || 'отправляется…')}</span>`;
};
function viewWait() {
  if (!S.wait) { $('view').innerHTML = '<div class="empty">Загрузка…</div>'; return; }
  const W = S.wait; const adm = S.me.role === 'admin';
  const dt = (x) => x ? `${x.slice(8, 10)}.${x.slice(5, 7)} ${x.slice(11, 16)}` : '';
  const buys = (n) => n.buys.length ? `<div class="buys">Закуп: ${n.buys.map((b) => `${esc(b.supplier_name)} — ${esc(b.name)} × ${fq(b.qty)}`).join('; ')}</div>` : '';
  $('view').innerHTML = `<div class="bar"><b>Ожидают отправки</b><span style="color:#555">Накладная записывается в genfin, когда комплектовщик нажмёт в Telegram «Груз отправлен» (для прихода — «Товар принят»).</span>
    <span style="flex:1"></span>${W.bot !== 'ok' ? '<span class="bad">Telegram-бот не работает</span>' : ''}<button class="btn" data-act="wreload">⟳</button></div>
  <div class="tbl" style="border:0"><table class="g auto wait"><thead><tr><th>№</th><th>Создана</th><th>Тип</th><th>Контрагент</th><th>Менеджер</th><th>Комплектовщик</th><th class="r">Сумма, $</th><th></th></tr></thead><tbody>
  ${W.pending.map((n) => `<tr><td><b>${esc(n.no)}</b></td><td>${dt(n.created_at)}<br><span style="color:#777">${esc(n.created_by || '')}</span></td><td>${n.kind === 'sale' ? 'Продажа' : 'Приход'}</td>
    <td>${esc(n.client_name)}${buys(n)}${n.post_error ? `<div class="bad">✗ ${esc(n.post_error)}</div>` : ''}</td><td>${esc(n.manager || '—')}</td>
    <td>${esc(n.picker || '—')}<br>${pickInfo(n)}</td><td class="r">${fmt(n.total)}</td>
    <td class="acts1"><button class="btn" data-act="print" data-id="${n.id}" title="Печать">🖶</button>
      ${n.mine ? `<button class="btn" data-act="pedit" data-id="${n.id}">Изменить</button><button class="btn" data-act="pcancel" data-id="${n.id}">Отменить</button>` : ''}
      ${adm ? `<button class="btn" data-act="ppost" data-id="${n.id}" title="Записать в genfin без подтверждения комплектовщика">Провести вручную</button>` : ''}</td></tr>`).join('')
    || '<tr><td colspan="8" class="empty">Нет накладных, ожидающих отправки</td></tr>'}
  </tbody></table>
  <h4 style="margin:12px 8px 4px">Последние</h4>
  <table class="g auto"><thead><tr><th>№</th><th>Когда</th><th>Тип</th><th>Контрагент</th><th class="r">Сумма, $</th><th>Статус</th><th>Подтвердил</th><th></th></tr></thead><tbody>
  ${W.done.map((n) => `<tr><td>${esc(n.no)}</td><td>${dt(n.posted_at)}</td><td>${n.kind === 'sale' ? 'Продажа' : 'Приход'}</td><td>${esc(n.client_name)}${buys(n)}</td><td class="r">${fmt(n.total)}</td>
    <td>${n.status === 'cancelled' ? '<span class="bad">отменена</span>' : `<span class="ok">${n.kind === 'sale' ? 'отправлена' : 'принят'}, в genfin</span>`}</td><td>${esc(n.posted_by || '')}</td>
    <td>${n.status === 'done' ? `<button class="btn" data-act="print" data-id="${n.id}">🖶</button>` : ''}</td></tr>`).join('') || '<tr><td colspan="8" class="empty">Пока нет</td></tr>'}
  </tbody></table></div>`;
}

/* ---------- xaridlar tarixi ---------- */
async function loadHist() {
  const id = S.client; if (!id) return;
  S.hist.rows = null; S.hist.for = id; viewHist();
  try { const r = await api('GET', '/api/history/' + id); if (S.hist.for === id) { S.hist.rows = r; if (S.view === 'hist') viewHist(); } } catch (e) { toast(e.message, true); }
}
function viewHist() {
  const H = S.hist;
  if (H.for !== S.client) { loadHist(); return; }
  $('view').innerHTML = `<div class="bar"><b>История покупок:</b>
    <select data-ch="hclient" aria-label="Контрагент" style="min-width:220px">${S.clients.map((c) => `<option value="${c.id}"${c.id === S.client ? ' selected' : ''}>${esc(c.name)}</option>`).join('')}</select>
    <label>Период: <select data-ch="hper">${[['all', 'Все время'], ['year', 'Этот год'], ['3m', 'Последние 3 месяца'], ['month', 'Этот месяц']].map(([k, v]) => `<option value="${k}"${H.period === k ? ' selected' : ''}>${v}</option>`).join('')}</select></label>
    <input type="search" data-in="hq" value="${esc(H.q)}" placeholder="🔍 Товар…" style="width:170px" aria-label="Поиск по истории"><button class="btn" data-act="hreload">⟳</button></div>
    <div class="tbl" style="border:0" id="htbl"></div><div class="totals" id="hfoot"></div>`;
  renderHistTable();
}
function renderHistTable() {
  const H = S.hist; if (!$('htbl')) return;
  if (H.rows == null) { $('htbl').innerHTML = '<div class="empty">Загрузка из genfin…</div>'; $('hfoot').innerHTML = ''; return; }
  const now = today(); let from = '';
  if (H.period === 'year') from = now.slice(0, 4) + '-01-01';
  if (H.period === 'month') from = now.slice(0, 7) + '-01';
  if (H.period === '3m') { const d = new Date(); d.setMonth(d.getMonth() - 3); from = d.toISOString().slice(0, 10); }
  const q = H.q.trim().toLowerCase();
  const rows = H.rows.filter((r) => (!from || r.date >= from) && (!q || r.name.toLowerCase().includes(q)));
  $('htbl').innerHTML = `<table class="g"><thead><tr><th style="width:11%">Дата</th><th style="width:22%">Документ</th><th style="width:37%">Наименование</th><th class="c" style="width:8%">Кол-во</th><th class="r" style="width:10%">Цена, $</th><th class="r" style="width:12%">Сумма, $</th></tr></thead><tbody>` +
    (rows.map((r, i) => { const first = i === 0 || rows[i - 1].oid !== r.oid; return `<tr><td style="${first ? 'font-weight:700' : 'color:#AAA'}">${esc((r.date || '').split('-').reverse().join('.'))}</td><td style="${first ? '' : 'color:#AAA'}" title="${esc(r.doc)}">${esc(r.doc)}</td><td title="${esc(r.name)}">${esc(r.name)}</td><td class="c">${fq(r.qty)}</td><td class="r">${fmt(r.price)}</td><td class="r ${r.sum < 0 ? 'bad' : ''}">${fmt(r.sum)}</td></tr>`; }).join('') || '<tr><td colspan="6" class="empty">Нет записей</td></tr>') + '</tbody></table>';
  const docs = new Set(rows.map((r) => r.oid)).size;
  $('hfoot').innerHTML = `<span>Документов: ${docs}</span><span>Позиций: ${rows.length}</span><span>ВСЕГО ЗА ПЕРИОД: <b>${fmt(rows.reduce((a, r) => a + r.sum, 0))} $</b></span>`;
}

/* ---------- hisobotlar ---------- */
async function loadRep() {
  const R = S.rep; R.rows = null; R.loading = true; viewRep();
  try {
    R.rows = await api('GET', `/api/reports?mode=${R.mode}&day=${R.day}&month=${R.month}&manager=${encodeURIComponent(R.manager)}`);
  } catch (e) { R.rows = []; toast(e.message, true); }
  R.loading = false;
  if (S.view === 'rep') viewRep();
}
function repData() {
  const R = S.rep, rows = R.rows || [];
  const sales = rows.filter((r) => r.kind === 'sale'), buys = rows.filter((r) => r.kind !== 'sale');
  const sum = (a, k = 'total') => a.reduce((x, r) => x + (r[k] || 0), 0);
  if (R.mode === 'month') {
    const byDay = {};
    for (const r of rows) { const d = byDay[r.date] = byDay[r.date] || { n: 0, s: 0, b: 0, p: 0 }; d.n++; if (r.kind === 'sale') { d.s += r.total; d.p += r.profit; } else d.b += r.total; }
    return {
      tiles: [['Продажи', fmt(sum(sales)) + ' $', 'ok'], ['Закуп (приход)', fmt(sum(buys)) + ' $', ''], ['Валовая прибыль', fmt(sum(sales, 'profit')) + ' $', 'ok'], ['Накладных', rows.length, '']],
      head: ['Дата', 'Накладных', 'Продажи, $', 'Закуп, $', 'Прибыль, $', 'Продажи, so‘m'],
      body: Object.entries(byDay).sort().map(([d, v]) => [d.split('-').reverse().join('.'), v.n, fmt(v.s), v.b ? fmt(v.b) : '—', fmt(v.p), fmt(v.s * S.rate, 0)]),
      foot: `Итого за месяц: продажи ${fmt(sum(sales))} $ (${fmt(sum(sales) * S.rate, 0)} so‘m) · средний чек ${fmt(sales.length ? sum(sales) / sales.length : 0)} $`,
    };
  }
  return {
    tiles: [['Продажи за день', fmt(sum(sales)) + ' $', 'ok'], ['Приход', fmt(sum(buys)) + ' $', ''], ['Накладных', rows.length, ''], ['Прибыль', fmt(sum(sales, 'profit')) + ' $', 'ok']],
    head: ['Время', '№', 'Контрагент', 'Менеджер', 'Тип', 'Сумма, $'],
    body: rows.map((r) => [(r.created_at || '').slice(11, 16), r.no, r.client_name, r.manager || '—', r.kind === 'sale' ? 'Продажа' : 'Приход', fmt(r.total)]),
    foot: `Итого за день: продажи ${fmt(sum(sales))} $ · приход ${fmt(sum(buys))} $`,
  };
}
function viewRep() {
  const R = S.rep;
  if (!(S.me.role === 'admin' || S.me.can_reports)) { $('view').innerHTML = '<div class="empty">Нет доступа к отчётам. Права выдаёт администратор в настройках.</div>'; return; }
  if (R.rows == null && !R.loading) { loadRep(); return; }
  const D = R.rows ? repData() : null;
  $('view').innerHTML = `<div class="bar noprint"><b>Отчёты</b>
    <div class="kind"><button class="${R.mode === 'day' ? 'on' : ''}" data-act="rmode" data-m="day">За день</button><button class="${R.mode === 'month' ? 'on' : ''}" data-act="rmode" data-m="month">За месяц</button></div>
    ${R.mode === 'day' ? `<label>Дата: <input type="date" data-ch="rday" value="${R.day}"></label>` : `<label>Месяц: <input type="month" data-ch="rmonth" value="${R.month}"></label>`}
    <label>Менеджер: <select data-ch="rman">${opts(staffOf('manager'), R.manager, 'Все')}</select></label>
    <span style="flex:1"></span><button class="btn" data-act="rprint">Печать</button><button class="btn" data-act="rcsv" ${D ? '' : 'disabled'}>Excel (CSV)</button></div>
    ${D ? `<div class="tiles">${D.tiles.map(([k, v, c]) => `<div class="tile"><div>${k}</div><b class="${c}">${v}</b></div>`).join('')}</div>
    <div class="tbl" style="border:0"><table class="g auto"><thead><tr>${D.head.map((h, i) => `<th class="${i >= 2 && R.mode === 'month' || i === 5 ? 'r' : ''}">${h}</th>`).join('')}</tr></thead><tbody>
    ${D.body.map((r) => `<tr>${r.map((c, i) => `<td class="${i >= 2 && R.mode === 'month' || i === 5 ? 'r' : ''}">${esc(c)}</td>`).join('')}</tr>`).join('') || '<tr><td colspan="6" class="empty">Нет накладных за период</td></tr>'}
    </tbody></table></div><div class="totals">${D.foot}<span style="color:#777">· только накладные, проведённые через эту программу</span></div>` : '<div class="empty">Загрузка…</div>'}`;
}


/* ---------- ish haqi (faqat administrator) ---------- */
const som = (n) => fmt(n, 0);
const monthName = (m) => { const [y, mm] = m.split('-'); return ['Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь', 'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь'][+mm - 1] + ' ' + y; };
const PAYK = { advance: 'Аванс', salary: 'Зарплата' };
/* summalarni yashirish: umumiy ko'z + har bir xodim uchun alohida (brauzerda saqlanadi) */
const HIDE = { all: localStorage.getItem('sal_hide') !== '0', open: new Set(JSON.parse(localStorage.getItem('sal_open') || '[]')) };
const hideSave = () => { localStorage.setItem('sal_hide', HIDE.all ? '1' : '0'); localStorage.setItem('sal_open', JSON.stringify([...HIDE.open])); };
const isHid = (eid) => HIDE.all && !HIDE.open.has(eid);
/* ZARPLATA bo'limi o'lchami (A− / A+), brauzerda saqlanadi */
const SALZ = [1, 1.15, 1.3, 1.5, 1.75];
let salZ = Math.min(SALZ.length - 1, Math.max(0, +(localStorage.getItem('sal_zoom') ?? 2) || 0));
const zoomBox = () => `<span class="zbox"><button class="btn" data-act="szoom" data-d="-1" ${salZ ? '' : 'disabled'} title="Мельче" aria-label="Уменьшить шрифт">A−</button><button class="btn" data-act="szoom" data-d="1" ${salZ < SALZ.length - 1 ? '' : 'disabled'} title="Крупнее" aria-label="Увеличить шрифт">A+</button></span>`;
const MASK = '<span class="mask">••••••</span>';
const EYE = (off) => `<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7S1 12 1 12z"/><circle cx="12" cy="12" r="3"/>${off ? '<path d="M3 3l18 18"/>' : ''}</svg>`;
const eyeBtn = (act, hid, id, label) => `<button class="btn eye noprint ${hid ? 'on' : ''}" data-act="${act}" ${id ? `data-id="${id}"` : ''} title="${hid ? 'Показать суммы' : 'Скрыть суммы'}${label ? ': ' + esc(label) : ''}" aria-label="${hid ? 'Показать суммы' : 'Скрыть суммы'}${label ? ': ' + esc(label) : ''}">${EYE(hid)}</button>`;
const photoUrl = (e) => `/api/employees/${e.id}/photo?v=${e.photo_v || 0}`;
const avatar = (e, cls) => `<span class="ava ${cls || ''}">${e.has_photo ? `<img src="${photoUrl(e)}" alt="" onerror="this.remove()">` : ''}<b>${esc((e.name || '?').trim().split(/\s+/).slice(0, 2).map((w) => w[0]).join('').toUpperCase())}</b></span>`;
async function loadSal() {
  const W = S.sal;
  try { W.data = await api('GET', `/api/salary?month=${W.month}&fired=${W.fired ? 1 : 0}`); } catch (e) { toast(e.message, true); W.data = { rows: [], total: {} }; }
  if (S.view === 'sal' && !W.emp) viewSal();
}
async function loadCard() {
  const W = S.sal;
  try { W.card = await api('GET', `/api/employees/${W.emp}?month=${W.month}`); } catch (e) { toast(e.message, true); W.emp = null; return loadSal(); }
  if (S.view === 'sal' && W.emp) viewCard();
}
function viewSal() {
  const W = S.sal;
  if (W.emp) return W.card && W.card.emp.id === W.emp ? viewCard() : ($('view').innerHTML = '<div class="empty">Загрузка…</div>', loadCard());
  if (!W.data) { $('view').innerHTML = '<div class="empty">Загрузка…</div>'; return loadSal(); }
  const D = W.data, T = D.total;
  const tm = (v) => HIDE.all ? MASK : som(v);
  $('view').style.zoom = SALZ[salZ];
  $('view').innerHTML = `<div class="bar noprint"><b>Зарплата</b>${eyeBtn('shide', HIDE.all)}${zoomBox()}
    <label>Месяц: <input type="month" data-ch="smonth" value="${W.month}"></label>
    ${D.fired ? `<label><input type="checkbox" data-ch="sfired" ${W.fired ? 'checked' : ''}> показать уволенных (${D.fired})</label>` : ''}
    <span style="flex:1"></span><button class="btn pri" data-act="enew">+ Сотрудник</button><button class="btn" data-act="rprint">Печать</button><button class="btn" data-act="scsv" ${D.rows.length ? '' : 'disabled'}>Excel (CSV)</button></div>
  <h3 class="onlyprint">Ведомость зарплаты — ${monthName(W.month)}</h3>
  <div class="tbl" style="border:0"><table class="g sal"><colgroup><col style="width:17%"><col style="width:14%"><col style="width:11%">${'<col>'.repeat(7)}</colgroup><thead><tr><th>Имя</th><th>Фамилия</th><th>Должность</th><th class="r">Оклад</th><th class="r">KPI</th><th class="r">Штраф</th><th class="r">Начислено</th><th class="r">Аванс</th><th class="r">Выплачено</th><th class="r">Остаток</th></tr></thead><tbody>
  ${D.rows.map((r) => { const h = isHid(r.id), m = (v, z) => h ? MASK : z && !v ? '—' : som(v); return `<tr class="${r.active ? '' : 'fired'}"><td>${HIDE.all ? eyeBtn('ehide', h, r.id, r.name) : '<span class="eye-ph"></span>'} <button class="link" data-act="eopen" data-id="${r.id}">${avatar(r)}<span class="nm">${esc(r.first_name || '')}</span></button>${r.active ? '' : ' <span class="bad" style="font-weight:400">уволен</span>'}</td><td><button class="link" data-act="eopen" data-id="${r.id}"><span class="nm">${esc(r.last_name || '')}</span></button></td>
    <td>${esc(r.position || '')}</td><td class="r">${m(r.base)}</td><td class="r">${m(r.kpi, 1)}</td><td class="r">${r.fine && !h ? `<span class="bad">${som(r.fine)}</span>` : m(r.fine, 1)}</td>
    <td class="r"><b>${m(r.accrued)}</b></td><td class="r">${m(r.advance, 1)}</td><td class="r">${m(r.paid, 1)}</td><td class="r"><b class="${h ? '' : r.rest < -0.5 ? 'bad' : r.rest > 0.5 ? '' : 'ok'}">${m(r.rest)}</b></td></tr>`; }).join('')
    || `<tr><td colspan="10" class="empty">Сотрудников нет. Нажмите «+ Сотрудник».</td></tr>`}
  </tbody>${D.rows.length ? `<tfoot><tr><td colspan="3"><b>Итого: ${D.rows.length} чел.</b></td><td class="r">${tm(T.base)}</td><td class="r">${tm(T.kpi)}</td><td class="r">${tm(T.fine)}</td><td class="r"><b>${tm(T.accrued)}</b></td><td class="r">${tm(T.advance)}</td><td class="r">${tm(T.paid)}</td><td class="r"><b>${tm(T.rest)}</b></td></tr></tfoot>` : ''}</table></div>
  <div class="totals noprint"><span>Суммы в сумах. Начислено = Оклад + KPI − Штраф. Остаток = Начислено − Аванс − Выплачено (за этот месяц, на следующий не переносится).</span></div>`;
}
function viewCard() {
  const W = S.sal, C = W.card, e = C.emp, M = C.month;
  const h = isHid(e.id), m = (v, z) => h ? MASK : z && !v ? '—' : som(v);
  $('view').style.zoom = SALZ[salZ];
  $('view').innerHTML = `<div class="bar noprint"><button class="btn" data-act="eback">← Назад к списку</button>${eyeBtn(HIDE.all ? 'ehide' : 'shide', h, HIDE.all ? e.id : 0, e.name)}${zoomBox()}
    <label>Месяц: <input type="month" data-ch="smonth" value="${W.month}"></label><span style="flex:1"></span><button class="btn" data-act="rprint">Печать</button></div>
  <div class="card">
    <section class="cinfo">
      <div class="photo">${e.has_photo ? `<img src="${photoUrl(e)}" alt="Фото: ${esc(e.name)}" onerror="this.replaceWith(Object.assign(document.createElement('span'),{textContent:'нет фото'}))">` : '<span>нет фото</span>'}</div>
      <div class="noprint" style="display:flex;gap:4px;justify-content:center;margin:4px 0 8px"><label class="btn">📷 ${e.has_photo ? 'Заменить' : 'Загрузить фото'}<input type="file" accept="image/*" data-ch="ephoto" hidden></label>${e.has_photo ? '<button class="btn" data-act="ecrop">✂ Обрезать</button><button class="btn" data-act="ephdel">Удалить</button>' : ''}</div>
      <h2>${esc(e.name)}</h2>${e.active ? '' : '<div class="bad">Уволен</div>'}
      <dl><dt>Должность</dt><dd>${esc(e.position || '—')}</dd><dt>Телефон</dt><dd>${esc(e.phone || '—')}</dd><dt>Принят</dt><dd>${e.hired ? esc(e.hired.split('-').reverse().join('.')) : '—'}</dd>
      <dt>Оклад сейчас</dt><dd><b>${h ? MASK : som(C.cur_salary) + ' сум'}</b></dd>${e.note ? `<dt>Примечание</dt><dd>${esc(e.note)}</dd>` : ''}</dl>
      <div class="noprint" style="display:flex;gap:4px;margin-top:8px"><button class="btn" data-act="eedit">Изменить</button><button class="btn" data-act="efire">${e.active ? 'Уволить' : 'Вернуть на работу'}</button><button class="btn danger" data-act="edel">Удалить</button></div>
      <h4>История оклада</h4><table class="g auto"><tbody>${C.salary.map((s, i) => `<tr><td>с ${monthName(s.from_month)}</td><td class="r">${m(s.amount)}</td><td class="c noprint">${C.salary.length > 1 ? `<button class="del" data-act="shdel" data-id="${s.id}" aria-label="Удалить">×</button>` : ''}</td></tr>`).join('')}</tbody></table>
    </section>
    <section class="cmonth">
      <h3>${monthName(W.month)}</h3>
      <div class="mgrid ${h ? 'hidm' : ''}">
        <span>Оклад</span><span><input inputmode="numeric" data-in="mf" data-f="base" value="${M.base_custom ? M.base : ''}" placeholder="${som(M.std)}" class="r"></span><span class="hint">${M.base_custom ? `по карточке ${h ? '••••••' : som(M.std)} — изменено на этот месяц` : 'по карточке; можно изменить на этот месяц'}</span>
        <span>KPI</span><span><input inputmode="numeric" data-in="mf" data-f="kpi" value="${M.kpi || ''}" placeholder="0" class="r"></span><span><input data-in="mf" data-f="kpi_note" value="${esc(M.kpi_note)}" placeholder="за что (необязательно)"></span>
        <span>Штраф</span><span><input inputmode="numeric" data-in="mf" data-f="fine" value="${M.fine || ''}" placeholder="0" class="r"></span><span><input data-in="mf" data-f="fine_note" value="${esc(M.fine_note)}" placeholder="за что (необязательно)"></span>
        <span></span><span><button class="btn pri" data-act="msave" style="width:100%">Сохранить</button></span><span></span>
      </div>
      <div class="msum"><div>Начислено<b>${m(M.accrued)}</b></div><div>Аванс<b>${m(M.advance)}</b></div><div>Выплачено<b>${m(M.paid)}</b></div><div>Остаток<b class="${h ? '' : M.rest < -0.5 ? 'bad' : M.rest > 0.5 ? '' : 'ok'}">${m(M.rest)}</b></div></div>
      <div style="display:flex;gap:6px;align-items:center;margin:10px 0 4px" class="noprint"><b>Выплаты за ${monthName(W.month).toLowerCase()}</b><span style="flex:1"></span><button class="btn" data-act="padd" data-k="advance">+ Аванс</button><button class="btn" data-act="padd" data-k="salary" data-v="${Math.max(0, Math.round(M.rest))}">+ Зарплата</button></div>
      <table class="g fix"><colgroup><col style="width:13%"><col style="width:13%"><col style="width:18%"><col><col style="width:64px"></colgroup><thead><tr><th>Дата</th><th>Тип</th><th class="r">Сумма</th><th>Комментарий</th><th class="noprint"></th></tr></thead><tbody>
      ${C.pays.map((p) => `<tr><td>${esc(p.date.split('-').reverse().join('.'))}</td><td>${PAYK[p.kind]}</td><td class="r">${m(p.amount)}</td><td>${esc(p.note || '')}</td><td class="c noprint"><button class="btn ed" data-act="pedit2" data-id="${p.id}">✎</button> <button class="del" data-act="pdel2" data-id="${p.id}" aria-label="Удалить выплату">×</button></td></tr>`).join('') || '<tr><td colspan="5" class="empty">Выплат за этот месяц нет</td></tr>'}
      </tbody></table>
      <h4>По месяцам</h4>
      <table class="g fix"><colgroup><col style="width:16%">${'<col>'.repeat(7)}</colgroup><thead><tr><th>Месяц</th><th class="r">Оклад</th><th class="r">KPI</th><th class="r">Штраф</th><th class="r">Начислено</th><th class="r">Аванс</th><th class="r">Выплачено</th><th class="r">Остаток</th></tr></thead><tbody>
      ${C.history.map((x) => `<tr class="${x.month === W.month ? 'cur' : ''}"><td><button class="link" data-act="emonth" data-m="${x.month}">${monthName(x.month)}</button></td><td class="r">${m(x.base)}</td><td class="r">${m(x.kpi, 1)}</td><td class="r">${m(x.fine, 1)}</td><td class="r"><b>${m(x.accrued)}</b></td><td class="r">${m(x.advance, 1)}</td><td class="r">${m(x.paid, 1)}</td><td class="r ${!h && x.rest < -0.5 ? 'bad' : ''}">${m(x.rest)}</td></tr>`).join('') || '<tr><td colspan="8" class="empty">Пока нет данных</td></tr>'}
      </tbody></table>
    </section>
  </div>`;
}
function empModal(e) {
  const isNew = !e; e = e || { last_name: '', first_name: '', position: '', phone: '', hired: '', note: '' };
  const C = S.sal.card;
  modal(`<h3>${isNew ? 'Новый сотрудник' : 'Сотрудник: ' + esc(e.name)}</h3>
  <div class="row"><span>Имя *</span><input id="e_first" value="${esc(e.first_name || '')}" autocomplete="off"></div>
  <div class="row"><span>Фамилия *</span><input id="e_last" value="${esc(e.last_name || '')}" autocomplete="off"></div>
  <div class="row"><span>Должность</span><input id="e_pos" value="${esc(e.position || '')}" list="e_poslist"><datalist id="e_poslist">${[...new Set(((S.sal.data && S.sal.data.rows) || []).map((r) => r.position).filter(Boolean))].map((p) => `<option value="${esc(p)}">`).join('')}</datalist></div>
  <div class="row"><span>Телефон</span><input id="e_phone" value="${esc(e.phone || '')}" placeholder="+998 90 123 45 67" inputmode="tel"></div>
  <div class="row"><span>Дата приёма</span><input id="e_hired" type="date" value="${esc(e.hired || '')}"></div>
  <div class="row"><span>Оклад, сум</span><input id="e_sal" inputmode="numeric" value="${isNew ? '' : (C ? C.cur_salary : '')}" placeholder="в месяц"></div>
  ${isNew ? '' : `<div class="row"><span>Новый оклад действует с</span><input id="e_from" type="month" value="${S.sal.month}"></div><div style="color:#666;margin:-2px 0 6px">Если оклад изменился, прошлые месяцы считаются по старому окладу.</div>`}
  <div class="row"><span>Примечание</span><input id="e_note" value="${esc(e.note || '')}"></div>
  <div class="acts"><button class="btn" data-act="mclose">Отмена</button><button class="btn pri" data-act="esave">Сохранить</button></div>`);
  setTimeout(() => $('e_first') && $('e_first').focus(), 0);
}
function payModal(p, kind, val) {
  const isNew = !p; p = p || { kind, amount: val || '', date: today(), month: S.sal.month, note: '' };
  modal(`<h3>${isNew ? (p.kind === 'advance' ? 'Аванс' : 'Зарплата') : 'Выплата'}: ${esc(S.sal.card.emp.name)}</h3>
  <div class="row"><span>Тип</span><select id="p_kind">${Object.entries(PAYK).map(([k, v]) => `<option value="${k}"${p.kind === k ? ' selected' : ''}>${v}</option>`).join('')}</select></div>
  <div class="row"><span>Сумма, сум</span><input id="p_amount" inputmode="numeric" value="${esc(p.amount)}"></div>
  <div class="row"><span>Дата выдачи</span><input id="p_date" type="date" value="${esc(p.date)}"></div>
  <div class="row"><span>За месяц</span><input id="p_month" type="month" value="${esc(p.month)}"></div>
  <div class="row"><span>Комментарий</span><input id="p_note" value="${esc(p.note || '')}"></div>
  <div class="acts"><button class="btn" data-act="mclose">Отмена</button><button class="btn pri" data-act="psave" data-id="${p.id || ''}">Сохранить</button></div>`);
  setTimeout(() => $('p_amount') && $('p_amount').select(), 0);
}
/* rasmni kesish: kvadrat ramka, surish va kattalashtirish; natija 600x600 JPEG */
const CROP_V = 320, CROP_OUT = 600;
let CROP = null;
function cropOpen(src, revoke) {
  const img = new Image();
  img.onload = () => {
    const min = Math.max(CROP_V / img.width, CROP_V / img.height);
    CROP = { img, src, revoke, min, s: min, x: (CROP_V - img.width * min) / 2, y: (CROP_V - img.height * min) / 2 };
    modal(`<h3>Фото: выберите область</h3>
    <div class="crop" id="crop_v" style="width:${CROP_V}px;height:${CROP_V}px"><img id="crop_i" src="${src}" alt="" draggable="false"></div>
    <div class="crop_z"><span>−</span><input type="range" id="crop_z" min="1" max="5" step="0.01" value="1" aria-label="Масштаб"><span>+</span></div>
    <div class="hint" style="text-align:center">Перетащите фото мышью, колесо или ползунок — масштаб</div>
    <div class="acts"><button class="btn" data-act="cropno">Отмена</button><button class="btn pri" data-act="cropok">Сохранить</button></div>`);
    cropDraw(); cropBind();
  };
  img.onerror = () => { if (revoke) URL.revokeObjectURL(src); toast('Не удалось открыть изображение. Сохраните фото как JPG или PNG и попробуйте снова.', true); };
  img.src = src;
}
function cropClamp() {
  const C = CROP, w = C.img.width * C.s, h = C.img.height * C.s;
  C.x = Math.min(0, Math.max(CROP_V - w, C.x)); C.y = Math.min(0, Math.max(CROP_V - h, C.y));
}
function cropDraw() {
  const C = CROP, el = $('crop_i'); if (!C || !el) return;
  cropClamp();
  el.style.width = C.img.width * C.s + 'px'; el.style.height = C.img.height * C.s + 'px';
  el.style.transform = `translate(${C.x}px,${C.y}px)`;
}
function cropZoom(s, cx = CROP_V / 2, cy = CROP_V / 2) {
  const C = CROP; s = Math.min(C.min * 5, Math.max(C.min, s));
  C.x = cx - (cx - C.x) * s / C.s; C.y = cy - (cy - C.y) * s / C.s; C.s = s;
  $('crop_z').value = s / C.min; cropDraw();
}
function cropBind() {
  const v = $('crop_v'); let drag = null;
  v.addEventListener('pointerdown', (ev) => { drag = { px: ev.clientX, py: ev.clientY, x: CROP.x, y: CROP.y }; v.setPointerCapture(ev.pointerId); });
  v.addEventListener('pointermove', (ev) => { if (!drag) return; CROP.x = drag.x + ev.clientX - drag.px; CROP.y = drag.y + ev.clientY - drag.py; cropDraw(); });
  const end = () => { drag = null; }; v.addEventListener('pointerup', end); v.addEventListener('pointercancel', end);
  v.addEventListener('wheel', (ev) => { ev.preventDefault(); const r = v.getBoundingClientRect(); cropZoom(CROP.s * (ev.deltaY < 0 ? 1.1 : 1 / 1.1), ev.clientX - r.left, ev.clientY - r.top); }, { passive: false });
  $('crop_z').addEventListener('input', (ev) => cropZoom(CROP.min * +ev.target.value));
}
function cropClose() { if (CROP && CROP.revoke) URL.revokeObjectURL(CROP.src); CROP = null; modal(''); }
async function cropSave() {
  const C = CROP; if (!C) return;
  const c = document.createElement('canvas'); c.width = c.height = CROP_OUT;
  const k = CROP_OUT / CROP_V, ctx = c.getContext('2d');
  ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, CROP_OUT, CROP_OUT);
  ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(C.img, C.x * k, C.y * k, C.img.width * C.s * k, C.img.height * C.s * k);
  try { await api('PUT', `/api/employees/${S.sal.emp}/photo`, { data: c.toDataURL('image/jpeg', 0.88) }); cropClose(); toast('Фото сохранено'); loadCard(); } catch (er) { toast(er.message, true); }
}
function salCSV() {
  const D = S.sal.data;
  const rows = [['Имя', 'Фамилия', 'Должность', 'Оклад', 'KPI', 'Штраф', 'Начислено', 'Аванс', 'Выплачено', 'Остаток'], ...D.rows.map((r) => [r.first_name || '', r.last_name || '', r.position || '', r.base, r.kpi, r.fine, r.accrued, r.advance, r.paid, r.rest].map((v) => typeof v === 'number' ? String(Math.round(v)) : v))];
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob(['\ufeff' + rows.map((r) => r.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(';')).join('\r\n')], { type: 'text/csv;charset=utf-8' }));
  a.download = `zarplata_${S.sal.month}.csv`; a.click();
}

/* ---------- sozlamalar ---------- */
async function loadSet() {
  if (S.me.role !== 'admin') { S.set = {}; viewSet(); return; }
  try { S.set = await api('GET', '/api/settings'); } catch (e) { toast(e.message, true); S.set = {}; }
  if (S.view === 'set') viewSet();
}
function viewSet() {
  if (S.set == null) { $('view').innerHTML = '<div class="empty">Загрузка…</div>'; loadSet(); return; }
  const pw = `<section><h3>Мой пароль</h3><div class="row"><span>Старый пароль</span><input type="password" id="pw_old"><span>Новый пароль</span><input type="password" id="pw_new"><span></span><button class="btn" data-act="pwsave" style="justify-self:start">Сменить пароль</button></div></section>`;
  if (S.me.role !== 'admin') { $('view').innerHTML = `<div class="sets">${pw}<section><h3>Настройки</h3><div class="row"><span></span><span>Остальные настройки доступны администратору.</span></div></section></div>`; return; }
  const s = S.set.settings || {}; const st = S.set.staff || [];
  const v = (k) => esc(s[k] ?? '');
  const ck = (k) => (s[k] === '1' ? 'checked' : '');
  const tgStaff = new Set((S.set.tg_users || []).filter((t) => t.role).map((t) => t.cp_name + '|' + t.role));
  const staffBox = (kind, title) => `<span>${title}</span><div><table class="g auto staff"><tbody>${st.filter((x) => x.kind === kind).map((x) => `<tr><td>${esc(x.name)}</td>
    <td>${x.phone ? '📞 ' + esc(x.phone) : '<span style="color:#999">нет телефона</span>'} <button class="btn ed" data-act="sphone" data-id="${x.id}" title="Телефон для Telegram-бота">✎</button></td>
    <td>${tgStaff.has(x.name + '|' + kind) ? '<span class="tgb">✈ Telegram</span>' : ''}</td>
    <td class="c"><button class="del" data-act="sdel" data-id="${x.id}" aria-label="Удалить ${esc(x.name)}">×</button></td></tr>`).join('') || '<tr><td style="color:#888">пусто</td></tr>'}</tbody></table>
    <div style="display:flex;gap:4px;margin-top:3px"><input type="text" id="new_${kind}" placeholder="Имя" style="flex:1"><input type="text" id="newph_${kind}" placeholder="Телефон" inputmode="tel" style="width:130px"><button class="btn" data-act="sadd" data-k="${kind}">Добавить</button></div></div>`;
  $('view').innerHTML = `<div class="sets">
  <section><h3>Подключение к genfin</h3><div class="row">
    <span>Адрес API</span><input type="text" data-s="api_url" value="${v('api_url')}">
    <span>API-ключ</span><input type="password" data-s="api_key" value="${v('api_key')}" placeholder="gf_live_… (чтение и запись)" autocomplete="off">
    <span>Направление</span><input type="text" data-s="direction_name" value="${v('direction_name')}">
    <span>Статус</span><span id="chk">${S.demo ? '<span class="warn">ДЕМО-режим (ключ не задан)</span>' : '<span class="ok">ключ задан</span>'}</span>
    <span></span><button class="btn" data-act="check" style="justify-self:start">Проверить подключение</button></div></section>
  <section><h3>Валюта и курс</h3><div class="row">
    <span>Курс $</span><select data-s="rate_mode"><option value="auto"${s.rate_mode === 'auto' ? ' selected' : ''}>Автоматически из genfin (ЦБ)</option><option value="manual"${s.rate_mode === 'manual' ? ' selected' : ''}>Вручную</option></select>
    <span>Курс вручную, so‘m</span><input type="text" data-s="rate_manual" value="${v('rate_manual')}">
    <span>Долги в genfin в валюте</span><select data-s="debt_currency">${opts(['UZS', 'USD'], s.debt_currency)}</select>
    <span>Сейчас</span><span>1 $ = ${fmt(S.rate, 0)} so‘m</span></div></section>
  <section class="full"><h3>Пользователи и права</h3>
    <table class="g auto"><thead><tr><th>Логин</th><th>Имя</th><th>Роль</th><th class="c">Менять цену</th><th class="c">Отчёты</th><th class="c">Активен</th><th></th></tr></thead><tbody>
    ${(S.set.users || []).map((u) => `<tr><td>${esc(u.username)}</td><td>${esc(u.name)}</td><td>${{ admin: 'Администратор', manager: 'Менеджер' }[u.role] || 'Менеджер'}</td><td class="c">${u.can_edit_price ? '✓' : ''}</td><td class="c">${u.can_reports ? '✓' : ''}</td><td class="c">${u.active ? '✓' : '—'}</td><td class="c"><button class="btn" style="padding:0 6px" data-act="uedit" data-id="${u.id}">Изменить</button></td></tr>`).join('')}
    </tbody></table><div style="padding:4px 8px"><button class="btn" data-act="uedit" data-id="">+ Добавить пользователя</button></div></section>
  <section><h3>Справочники</h3><div class="row">
    ${staffBox('manager', 'Менеджеры')}${staffBox('picker', 'Комплектовщики')}
    <span>Проекты</span><div class="chips">${(S.set.projects || []).map((p) => ({ ...p, cn: clientName(p.client_id) || 'без клиента' })).sort((a, b) => a.cn.localeCompare(b.cn) || a.name.localeCompare(b.name)).map((p) => `<span class="chip" title="Клиент: ${esc(p.cn)}"><span style="color:#666">${esc(p.cn)}:</span> ${esc(p.name)} <button class="del" data-act="pdel" data-id="${p.id}" aria-label="Удалить ${esc(p.name)}">×</button></span>`).join('') || '<span style="color:#888">создаются из накладной</span>'}</div>
  </div></section>
  <section class="full"><h3>Telegram-бот для клиентов и сотрудников</h3><div class="row">
    <span>Токен бота</span><input type="password" data-s="tg_token" value="${v('tg_token')}" placeholder="получите у @BotFather и вставьте сюда" autocomplete="off">
    <span>Статус</span><span>${tgStatus(S.set.tg || {})}</span>
    <span></span><span style="color:#666">Человек открывает бота, выбирает язык и отправляет свой номер. Номер ищется среди сотрудников (Справочники) и контрагентов genfin.
      Клиент получает накладные (PDF), видит свой долг и покупки. Комплектовщик получает накладные на сборку и нажимает «Груз отправлен» — только после этого продажа записывается в genfin. Менеджер получает уведомления и видит свои продажи, долги своих клиентов и неотправленные накладные.</span></div>
    <table class="g auto"><thead><tr><th>Кто</th><th>Роль</th><th>Телефон</th><th>Имя в Telegram</th><th>Язык</th><th>Подключён</th><th></th></tr></thead><tbody>
    ${(S.set.tg_users || []).map((t) => `<tr><td>${esc(t.cp_name)}</td><td>${{ manager: 'Менеджер', picker: 'Комплектовщик' }[t.role] || 'Клиент'}</td><td>${esc(t.phone)}</td><td>${esc(t.tg_name)}</td><td>${t.lang === 'ru' ? 'Русский' : 'O‘zbekcha'}</td><td>${esc(t.linked_at || '')}</td><td class="c"><button class="btn" style="padding:0 6px" data-act="tgun" data-id="${t.tg_user_id}" data-n="${esc(t.cp_name)}">Отключить</button></td></tr>`).join('') || '<tr><td colspan="7" class="empty">Пока никто не подключился</td></tr>'}
    </tbody></table></section>
  <section><h3>Печать накладной</h3><div class="row">
    <span>Название фирмы</span><input type="text" data-s="firm_name" value="${v('firm_name')}">
    <span>Телефон</span><input type="text" data-s="firm_phone" value="${v('firm_phone')}">
    <span>Формат</span><select data-s="print_format">${opts(['A4', 'A5', 'Чек 80 мм'], s.print_format)}</select>
    <span></span><label><input type="checkbox" data-s="print_balance" ${ck('print_balance')}> Печатать баланс контрагента</label></div>
    <h3>Склад</h3><div class="row">
    <span>Мало на складе, если</span><span>меньше <input type="text" data-s="min_stock" value="${v('min_stock')}" style="width:50px"></span></div></section>
  ${pw}
  <div class="full" style="display:flex;justify-content:flex-end;gap:8px"><button class="btn" data-act="sreset">Отмена</button><button class="btn pri" data-act="ssave">Сохранить</button></div>
  </div>`;
}
function tgStatus(t) {
  if (t.status === 'ok') return `<span class="ok">✓ работает</span> · <a href="https://t.me/${esc(t.username)}" target="_blank" rel="noopener">t.me/${esc(t.username)}</a>`;
  if (t.status === 'starting') return '<span class="warn">запускается… (обновите через несколько секунд)</span>';
  if (t.status === 'error') return `<span class="bad">✗ ${esc(t.error || 'ошибка')}</span>`;
  return '<span style="color:#888">выключен (токен не задан)</span>';
}
function phoneModal() {
  const cl = S.clients.find((c) => c.id === S.client); if (!cl) return;
  modal(`<h3>Телефон: ${esc(cl.name)}</h3>
  <div class="row"><span>Телефон</span><input id="ph_val" value="${esc(cl.phone)}" placeholder="+998 90 123 45 67" inputmode="tel"></div>
  <div style="color:#666;margin:4px 0 8px">Номер сохраняется в genfin. Один номер — только у одного контрагента. По этому номеру клиент подключается к Telegram-боту.</div>
  <div class="acts"><button class="btn" data-act="mclose">Отмена</button><button class="btn pri" data-act="phsave">Сохранить</button></div>`);
  setTimeout(() => $('ph_val') && $('ph_val').focus(), 0);
}
function userModal(id) {
  const u = id ? S.set.users.find((x) => x.id === +id) : { username: '', name: '', role: 'manager', can_edit_price: 1, can_reports: 0, active: 1 };
  modal(`<h3>${id ? 'Пользователь ' + esc(u.username) : 'Новый пользователь'}</h3>
  <div class="row"><span>Логин</span><input id="u_login" value="${esc(u.username)}" ${id ? 'disabled' : ''}></div>
  <div class="row"><span>Имя</span><input id="u_name" value="${esc(u.name)}"></div>
  <div class="row"><span>${id ? 'Новый пароль' : 'Пароль'}</span><input id="u_pw" type="password" placeholder="${id ? 'оставьте пустым — без изменений' : 'не короче 6 символов'}"></div>
  <div class="row"><span>Роль</span><select id="u_role">${[['manager', 'Менеджер'], ['admin', 'Администратор']].map(([k, v]) => `<option value="${k}"${u.role === k ? ' selected' : ''}>${v}</option>`).join('')}</select></div>
  <div class="row"><span></span><label><input type="checkbox" id="u_price" ${u.can_edit_price ? 'checked' : ''}> Может менять цену</label></div>
  <div class="row"><span></span><label><input type="checkbox" id="u_rep" ${u.can_reports ? 'checked' : ''}> Видит отчёты</label></div>
  ${id ? `<div class="row"><span></span><label><input type="checkbox" id="u_act" ${u.active ? 'checked' : ''}> Активен</label></div>` : ''}
  <div class="acts"><button class="btn" data-act="mclose">Отмена</button><button class="btn pri" data-act="usave" data-id="${id || ''}">Сохранить</button></div>`);
}

/* ============ yorliqlar ============ */
function renderTabs() {
  const T = [['nakl', 'НАКЛАДНЫЕ'], ['wait', `ОЖИДАЮТ ОТПРАВКИ${S.waitN ? ` <span class="cnt">${S.waitN}</span>` : ''}`], ['rep', 'ОТЧЕТЫ'], ['hist', 'ИСТОРИЯ ПОКУПОК'], ...(S.me && S.me.role === 'admin' ? [['sal', 'ЗАРПЛАТА']] : []), ['set', '⚙ НАСТРОЙКИ']];
  $('tabs').innerHTML = T.map(([k, n]) => `<button class="${S.view === k ? 'on' : ''}" data-act="tab" data-v="${k}">${n}</button>`).join('');
}
function renderAll() {
  $('left').classList.toggle('hide', S.view !== 'nakl');
  renderClients(); renderTree(); renderShort(); renderHead(); renderView(); renderTabs();
}

/* ============ amallar ============ */
function addLine(g) {
  const d = draft(); if (!d) return toast('Сначала выберите контрагента', true);
  const l = d.lines.find((x) => x.inventory_id === g.id);
  if (l) l.qty = String(num(l.qty) + 1);
  else d.lines.push({ inventory_id: g.id, name: g.name, qty: '1', price: String(d.kind === 'sale' ? g.price : g.cost), base: d.kind === 'sale' ? g.price : g.cost });
  saveDrafts(); renderClients(); renderShort(); if (S.view === 'nakl') viewNakl();
}
async function newProject(clientId) {
  const name = prompt('Название проекта:');
  if (!name || !name.trim()) return '';
  try { const r = await api('POST', '/api/projects', { name: name.trim(), client_id: clientId }); S.projects.push({ id: r.id, name: name.trim(), client_id: clientId }); return name.trim(); } catch (e) { toast(e.message, true); return ''; }
}
async function postNakl() {
  const d = draft(); const tot = lineTotal(d);
  const bad = d.lines.find((l) => num(l.qty) <= 0 || num(l.price) < 0);
  if (bad) return toast('Проверьте количество и цену: ' + bad.name, true);
  if (!d.picker) return toast('Выберите комплектовщика: он соберёт груз и подтвердит отправку в Telegram', true);
  const short = shortRows();
  const noSup = short.find((x) => !buyOf(d, x).sup);
  if (noSup) return toast(`Не хватает на складе: ${noSup.l.name}. Выберите в таблице ниже, у кого берём.`, true);
  const noPrice = short.find((x) => num(buyOf(d, x).price) <= 0);
  if (noPrice) return toast('Укажите цену закупа: ' + noPrice.l.name, true);
  const bySup = {};
  for (const x of short) { const b = buyOf(d, x); const k = clientName(+b.sup); bySup[k] = (bySup[k] || 0) + num(b.price) * x.need; }
  const pre = Object.entries(bySup).map(([k, v]) => `Приход от «${k}»: ${fmt(v)} $`).join('\n');
  const msg = `${d.edit_id ? `Изменить накладную № ${d.edit_no}` : (d.kind === 'sale' ? 'Продажа (мы передали)' : 'Приход (нам передали)')}\nКонтрагент: ${clientName(S.client)}\nСумма: ${fmt(tot)} $\n`
    + (pre ? `\nПеред продажей будет оприходовано:\n${pre}\n` : '')
    + `\nНакладная уйдёт комплектовщику «${d.picker}» в Telegram. В genfin она запишется, когда он нажмёт «${d.kind === 'sale' ? 'Груз отправлен' : 'Товар принят'}».\n\nПродолжить?`;
  if (!confirm(msg)) return;
  const btn = document.querySelector('[data-act="post"]'); if (btn) btn.disabled = true;
  const buys = {}; for (const x of short) buys[x.l.inventory_id] = { sup: +buyOf(d, x).sup, price: num(buyOf(d, x).price) };
  const body = { kind: d.kind, project: d.project, manager: d.manager, picker: d.picker, comment: d.comment, buys, client_id: S.client, client_name: clientName(S.client),
    lines: d.lines.map((l) => ({ inventory_id: l.inventory_id, name: l.name, qty: num(l.qty), price: num(l.price) })) };
  try {
    const r = d.edit_id ? await api('PUT', '/api/nakl/' + d.edit_id, body) : await api('POST', '/api/nakl', body);
    const pm = { sending: `отправлена комплектовщику ${r.picker} в Telegram`, no_tg: `комплектовщик ${r.picker} не подключён к Telegram-боту — проведите её вручную во вкладке «Ожидают отправки»`, bot_off: 'Telegram-бот не работает — проведите вручную во вкладке «Ожидают отправки»' }[r.pick];
    S.lastNakl = r; toast(`Накладная № ${r.no} ${d.edit_id ? 'изменена' : 'создана'}: ${pm}`, r.pick !== 'sending');
    delete S.drafts[S.client]; saveDrafts();
    S.goods = await api('GET', '/api/goods?force=1');
    renderAll(); loadWait();
  } catch (e) { toast(e.message, true); if (btn) btn.disabled = false; }
}
function downloadCSV() {
  const D = repData();
  const rows = [D.head, ...D.body].map((r) => r.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(';')).join('\r\n');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob(['﻿' + rows], { type: 'text/csv;charset=utf-8' }));
  a.download = `otchet_${S.rep.mode === 'day' ? S.rep.day : S.rep.month}.csv`; a.click();
}

const ACT = {
  client: (el) => { S.client = +el.dataset.id; renderClients(); renderShort(); renderHead(); if (S.view === 'hist') loadHist(); else renderView(); loadBalance(); },
  grp: (el) => { S.openGrp = S.openGrp === el.dataset.g ? null : el.dataset.g; renderTree(); },
  add: (el) => { const g = S.goods.find((x) => x.id === +el.dataset.id); if (g) addLine(g); },
  kind: (el) => { const d = draft(); if (!d || d.kind === el.dataset.k) return; d.kind = el.dataset.k; const G = goodsById(); d.lines.forEach((l) => { const g = G[l.inventory_id]; if (g) { l.price = String(d.kind === 'sale' ? g.price : g.cost); l.base = num(l.price); } }); saveDrafts(); renderShort(); renderHead(); renderView(); },
  dline: (el) => { const d = draft(); d.lines.splice(+el.dataset.i, 1); saveDrafts(); renderClients(); renderShort(); viewNakl(); },
  clear: () => { if (confirm('Очистить накладную?')) { delete S.drafts[S.client]; saveDrafts(); renderAll(); } },
  post: postNakl,
  rebal: () => { delete S.bal[S.client]; renderBalance(); loadBalance(true); },
  print: (el) => window.open('/print/' + el.dataset.id, '_blank'),
  tab: (el) => { S.view = el.dataset.v; if (S.view === 'rep') S.rep.rows = null; if (S.view === 'set') S.set = null; if (S.view === 'wait') loadWait(); if (S.view === 'sal') { S.sal.data = null; S.sal.emp = null; } renderAll(); },
  wreload: () => loadWait(),
  // ish haqi
  enew: () => empModal(null),
  eopen: (el) => { S.sal.emp = +el.dataset.id; S.sal.card = null; viewSal(); },
  szoom: (el) => { salZ = Math.min(SALZ.length - 1, Math.max(0, salZ + +el.dataset.d)); localStorage.setItem('sal_zoom', salZ); viewSal(); },
  shide: () => { HIDE.all = !HIDE.all; HIDE.open.clear(); hideSave(); viewSal(); },
  ehide: (el) => { const id = +el.dataset.id; HIDE.open.has(id) ? HIDE.open.delete(id) : HIDE.open.add(id); hideSave(); viewSal(); },
  eback: () => { S.sal.emp = null; S.sal.card = null; S.sal.data = null; viewSal(); },
  emonth: (el) => { S.sal.month = el.dataset.m; loadCard(); },
  eedit: () => empModal(S.sal.card.emp),
  esave: async () => {
    const C = S.sal.card; const isNew = !S.sal.emp || !C || !$('e_from');
    const last = $('e_last').value.trim(), first = $('e_first').value.trim();
    if (!first) { toast('Укажите имя', true); return $('e_first').focus(); }
    if (!last) { toast('Укажите фамилию', true); return $('e_last').focus(); }
    const b = { last_name: last, first_name: first, position: $('e_pos').value, phone: $('e_phone').value, hired: $('e_hired').value, note: $('e_note').value, salary: $('e_sal').value };
    if (!isNew) b.salary_from = $('e_from').value;
    try {
      if (isNew) { const r = await api('POST', '/api/employees', b); modal(''); toast('Сотрудник добавлен'); S.sal.emp = r.id; S.sal.data = null; return loadCard(); }
      await api('PUT', '/api/employees/' + S.sal.emp, b); modal(''); toast('Сохранено'); loadCard();
    } catch (e) { toast(e.message, true); }
  },
  efire: async () => {
    const e = S.sal.card.emp;
    if (!confirm(e.active ? `Отметить «${e.name}» как уволенного? История выплат сохранится, в списке он будет скрыт.` : `Вернуть «${e.name}» на работу?`)) return;
    try { await api('PUT', '/api/employees/' + e.id, { active: !e.active }); loadCard(); } catch (er) { toast(er.message, true); }
  },
  edel: async () => {
    const C = S.sal.card, e = C.emp;
    if (!confirm(`Удалить сотрудника «${e.name}»?\n\nБудут удалены также: история оклада, KPI/штрафы${C.pay_count ? ` и ${C.pay_count} выплат(ы)` : ''}${e.has_photo ? ', фото' : ''}.\nВосстановить нельзя.\n\nЕсли человек просто ушёл — лучше «Уволить», тогда история сохранится.`)) return;
    try { await api('DELETE', '/api/employees/' + e.id); toast(`«${e.name}» удалён`); HIDE.open.delete(e.id); hideSave(); S.sal.emp = null; S.sal.card = null; S.sal.data = null; viewSal(); } catch (er) { toast(er.message, true); }
  },
  shdel: async (el) => { if (!confirm('Удалить эту запись оклада?')) return; try { await api('DELETE', '/api/salary-history/' + el.dataset.id); loadCard(); } catch (e) { toast(e.message, true); } },
  msave: async () => {
    const v = {}; document.querySelectorAll('[data-in=mf]').forEach((el) => { v[el.dataset.f] = el.value; });
    for (const k of ['base', 'kpi', 'fine']) v[k] = v[k].trim() === '' ? (k === 'base' ? '' : 0) : num(v[k]);
    try { await api('PUT', `/api/employees/${S.sal.emp}/month/${S.sal.month}`, v); toast('Сохранено'); loadCard(); } catch (e) { toast(e.message, true); }
  },
  padd: (el) => payModal(null, el.dataset.k, el.dataset.v && +el.dataset.v ? el.dataset.v : ''),
  pedit2: (el) => payModal(S.sal.card.pays.find((p) => p.id === +el.dataset.id)),
  psave: async (el) => {
    const b = { kind: $('p_kind').value, amount: num($('p_amount').value), date: $('p_date').value, month: $('p_month').value, note: $('p_note').value };
    try { el.dataset.id ? await api('PUT', '/api/pay/' + el.dataset.id, b) : await api('POST', `/api/employees/${S.sal.emp}/pay`, b); modal(''); toast(`${PAYK[b.kind]} ${som(b.amount)} сум записан`); loadCard(); } catch (e) { toast(e.message, true); }
  },
  pdel2: async (el) => { const p = S.sal.card.pays.find((x) => x.id === +el.dataset.id); if (!p || !confirm(`Удалить: ${PAYK[p.kind]} ${som(p.amount)} сум от ${p.date.split('-').reverse().join('.')}?`)) return; try { await api('DELETE', '/api/pay/' + p.id); loadCard(); } catch (e) { toast(e.message, true); } },
  ecrop: () => cropOpen(photoUrl(S.sal.card.emp)),
  cropok: () => cropSave(),
  cropno: () => cropClose(),
  ephdel: async () => { if (!confirm('Удалить фото?')) return; try { await api('DELETE', `/api/employees/${S.sal.emp}/photo`); loadCard(); } catch (e) { toast(e.message, true); } },
  scsv: () => salCSV(),
  eundo: () => { if (!confirm('Выйти без сохранения изменений? Накладная останется как была.')) return; delete S.drafts[S.client]; saveDrafts(); renderAll(); },
  pedit: (el) => {
    const n = S.wait.pending.find((x) => x.id === +el.dataset.id); if (!n) return;
    const cur = S.drafts[n.client_id];
    if (cur && cur.lines.length && cur.edit_id !== n.id && !confirm(`У «${n.client_name}» есть несохранённая накладная. Заменить её накладной № ${n.no} для изменения?`)) return;
    const G = goodsById(); const own = {};
    for (const l of n.lines) own[l.inventory_id] = (own[l.inventory_id] || 0) + l.qty;
    for (const b of n.buys) own[b.inventory_id] = (own[b.inventory_id] || 0) - b.qty;
    S.drafts[n.client_id] = { kind: n.kind, project: n.project || '', manager: n.manager || '', picker: n.picker || '', comment: n.comment || '',
      edit_id: n.id, edit_no: n.no, own: n.kind === 'sale' ? own : {},
      buys: Object.fromEntries(n.buys.map((b) => [b.inventory_id, { sup: String(b.supplier_id), price: String(b.price) }])),
      lines: n.lines.map((l) => { const g = G[l.inventory_id]; const base = g ? (n.kind === 'sale' ? g.price : g.cost) : l.price; return { inventory_id: l.inventory_id, name: l.name, qty: String(l.qty), price: String(l.price), base }; }) };
    saveDrafts(); S.client = n.client_id; S.view = 'nakl'; renderAll(); loadBalance();
  },
  pcancel: async (el) => {
    const n = S.wait.pending.find((x) => x.id === +el.dataset.id); if (!n) return;
    if (!confirm(`Отменить накладную № ${n.no} (${n.client_name})? В genfin она не записывалась. Комплектовщику придёт сообщение об отмене.`)) return;
    try { await api('POST', `/api/nakl/${n.id}/cancel`); toast(`Накладная № ${n.no} отменена`); S.goods = await api('GET', '/api/goods?force=1'); renderTree(); loadWait(); } catch (e) { toast(e.message, true); }
  },
  ppost: async (el) => {
    const n = S.wait.pending.find((x) => x.id === +el.dataset.id); if (!n) return;
    if (!confirm(`Провести накладную № ${n.no} (${n.client_name}, ${fmt(n.total)} $) в genfin вручную, без подтверждения комплектовщика?${n.buys.length ? '\nСначала будут оприходованы товары от поставщиков.' : ''}`)) return;
    el.disabled = true;
    try { const r = await api('POST', `/api/nakl/${n.id}/post`); toast(`Накладная № ${r.no} проведена в genfin (${fmt(r.total)} $)`); S.bal = {}; S.hist.for = null; S.goods = await api('GET', '/api/goods?force=1'); renderTree(); loadWait(); loadBalance(true); } catch (e) { toast(e.message, true); loadWait(); }
  },
  // tarix, hisobot
  hreload: () => { S.hist.for = null; loadHist(); },
  rmode: (el) => { S.rep.mode = el.dataset.m; loadRep(); },
  rprint: () => window.print(),
  rcsv: downloadCSV,
  // sozlamalar
  check: async () => { $('chk').innerHTML = '<span class="warn">проверка…</span>'; try { const r = await api('GET', '/api/check'); $('chk').innerHTML = r.ok ? `<span class="ok">✓ подключено${r.demo ? ' (демо)' : ''}</span> · направление ${r.direction_found ? '<span class="ok">найдено</span>' : '<span class="bad">не найдено</span>'}` : `<span class="bad">✗ ${esc(r.error || 'ошибка')}</span>`; } catch (e) { $('chk').innerHTML = `<span class="bad">${esc(e.message)}</span>`; } },
  sadd: async (el) => { const k = el.dataset.k; const inp = $('new_' + k); if (!inp.value.trim()) return; try { await api('POST', '/api/staff', { kind: k, name: inp.value.trim(), phone: $('newph_' + k).value }); await refreshStaff(); } catch (e) { toast(e.message, true); } },
  sdel: async (el) => { if (!confirm('Удалить из списка? Сотрудник будет отключён от Telegram-бота.')) return; try { await api('DELETE', '/api/staff/' + el.dataset.id); await refreshStaff(); } catch (e) { toast(e.message, true); } },
  sphone: (el) => {
    const x = (S.set.staff || []).find((y) => y.id === +el.dataset.id); if (!x) return;
    modal(`<h3>Телефон: ${esc(x.name)}</h3>
    <div class="row"><span>Телефон</span><input id="ph_val" value="${esc(x.phone || '')}" placeholder="+998 90 123 45 67" inputmode="tel"></div>
    <div style="color:#666;margin:4px 0 8px">По этому номеру сотрудник подключается к Telegram-боту. Один номер — только у одного человека. При смене номера старый Telegram-аккаунт отключается.</div>
    <div class="acts"><button class="btn" data-act="mclose">Отмена</button><button class="btn pri" data-act="sphsave" data-id="${x.id}">Сохранить</button></div>`);
    setTimeout(() => $('ph_val') && $('ph_val').focus(), 0);
  },
  sphsave: async (el) => { try { await api('PUT', '/api/staff/' + el.dataset.id, { phone: $('ph_val').value }); modal(''); toast('Телефон сохранён'); await refreshStaff(); } catch (e) { toast(e.message, true); } },
  pdel: async (el) => { if (!confirm('Удалить проект из списка?')) return; await api('DELETE', '/api/projects/' + el.dataset.id); await refreshStaff(); },
  uedit: (el) => userModal(el.dataset.id),
  phone: () => phoneModal(),
  phsave: async () => {
    const id = S.client;
    try {
      const r = await api('PUT', `/api/counterparties/${id}/phone`, { phone: $('ph_val').value });
      const cl = S.clients.find((c) => c.id === id); if (cl) { cl.phone = r.phone; cl.tg = r.tg; }
      modal(''); toast('Телефон сохранён в genfin'); renderClients(); renderHead();
    } catch (e) { toast(e.message, true); }
  },
  tgun: async (el) => {
    if (!confirm(`Отключить «${el.dataset.n}» от Telegram-бота? Клиент перестанет получать накладные и видеть долг.`)) return;
    try { await api('DELETE', '/api/tg/users/' + el.dataset.id); toast('Отключено'); S.set = null; viewSet(); loadData(true); } catch (e) { toast(e.message, true); }
  },
  mclose: () => modal(''),
  usave: async (el) => {
    const id = el.dataset.id;
    const b = { id: id || null, username: $('u_login').value, name: $('u_name').value, password: $('u_pw').value, role: $('u_role').value, can_edit_price: $('u_price').checked, can_reports: $('u_rep').checked, active: id ? ($('u_act').checked ? 1 : 0) : 1 };
    try { await api('POST', '/api/users', b); modal(''); toast('Сохранено'); S.set = null; viewSet(); } catch (e) { toast(e.message, true); }
  },
  sreset: () => { S.set = null; viewSet(); },
  ssave: async () => {
    const vals = {};
    document.querySelectorAll('[data-s]').forEach((el) => { vals[el.dataset.s] = el.type === 'checkbox' ? (el.checked ? '1' : '0') : el.value; });
    try { await api('PUT', '/api/settings', vals); toast('Настройки сохранены'); const b = await api('GET', '/api/bootstrap'); Object.assign(S, { settings: b.settings, rate: b.rate, demo: b.demo }); renderTop(); S.set = null; viewSet(); loadData(true); } catch (e) { toast(e.message, true); }
  },
  pwsave: async () => { try { await api('POST', '/api/password', { old: $('pw_old').value, new: $('pw_new').value }); toast('Пароль изменён'); $('pw_old').value = $('pw_new').value = ''; } catch (e) { toast(e.message, true); } },
};
async function refreshStaff() {
  const b = await api('GET', '/api/bootstrap'); S.staff = b.staff; S.projects = b.projects; S.set = null; viewSet();
}

document.addEventListener('click', (e) => {
  const el = e.target.closest('[data-act]');
  if (el && ACT[el.dataset.act]) { e.preventDefault(); ACT[el.dataset.act](el); }
});
document.addEventListener('input', (e) => {
  const el = e.target; const k = el.dataset.in;
  if (el.id === 'q') { S.q = el.value; return renderClients(); }
  if (el.id === 'gq') { S.gq = el.value; return renderTree(); }
  if (!k) return;
  const d = draft();
  if (k === 'qty' || k === 'price') {
    const l = d.lines[+el.dataset.i]; l[k] = el.value;
    if (k === 'price') el.classList.toggle('changed', l.base != null && Math.abs(num(l.price) - l.base) > 0.001);
    $('lsum-' + el.dataset.i).textContent = fmt(num(l.qty) * num(l.price));
    saveDrafts(); renderTotals(); renderBalance(); renderShort();
  } else if (k === 'dcomment') { d.comment = el.value; saveDrafts(); }
  else if (k === 'bprice') { const id = +el.dataset.id; d.buys[id] = { ...(d.buys[id] || {}), price: el.value }; saveDrafts(); const x = shortRows().find((r) => r.l.inventory_id === id); if (x) $('bsum-' + id).textContent = fmt(num(el.value) * x.need); renderShortFoot(); }
  else if (k === 'hq') { S.hist.q = el.value; renderHistTable(); }
});
document.addEventListener('change', async (e) => {
  const el = e.target; const k = el.dataset.ch; if (!k) return;
  if (k === 'd') {
    const d = draft(); let v = el.value;
    if (v === '__new') { v = await newProject(S.client); }
    d[el.dataset.f] = v; saveDrafts(); renderHead();
  } else if (k === 'sup') { const d = draft(); const id = +el.dataset.id; d.buys[id] = { ...(d.buys[id] || {}), sup: el.value }; saveDrafts(); el.classList.toggle('need', !el.value); }
  else if (k === 'hclient') { S.client = +el.value; loadHist(); loadBalance(); }
  else if (k === 'hper') { S.hist.period = el.value; renderHistTable(); }
  else if (k === 'rday') { S.rep.day = el.value; loadRep(); }
  else if (k === 'rmonth') { S.rep.month = el.value; loadRep(); }
  else if (k === 'rman') { S.rep.manager = el.value; loadRep(); }
  else if (k === 'smonth') { if (!el.value) return; S.sal.month = el.value; if (S.sal.emp) loadCard(); else { S.sal.data = null; loadSal(); } }
  else if (k === 'sfired') { S.sal.fired = el.checked; S.sal.data = null; loadSal(); }
  else if (k === 'ephoto') {
    const f = el.files && el.files[0]; if (!f) return;
    el.value = ''; cropOpen(URL.createObjectURL(f), true);
  }
});
$('refresh').onclick = () => { S.bal = {}; S.hist.for = null; loadData(true); };
$('logout').onclick = async () => { await api('POST', '/api/logout'); location.href = '/login'; };
boot().catch((e) => toast(e.message, true));
setInterval(() => { if (!document.hidden && S.me) loadWait(); }, 30000);   // komplektovshik tasdiqlagani ko'rinib tursin

/* ---------- oyna o'lchamlarini sudrab o'zgartirish ---------- */
(function splitters() {
  const KEY = 'ombor_layout';
  let L = {}; try { L = JSON.parse(localStorage.getItem(KEY)) || {}; } catch (e) { L = {}; }
  const els = { cli: $('pcli'), top: document.querySelector('.top'), left: $('left') };
  const apply = () => {
    els.cli.style.width = L.cli ? L.cli + 'px' : '240px';
    els.top.style.flexBasis = L.top ? L.top + 'px' : '';
    els.left.style.flex = L.left ? `0 0 ${L.left}px` : '';
  };
  apply();
  document.querySelectorAll('.split').forEach((sp) => {
    const k = sp.dataset.split; const horiz = sp.classList.contains('h');
    sp.addEventListener('dblclick', () => { delete L[k]; localStorage.setItem(KEY, JSON.stringify(L)); apply(); });
    sp.addEventListener('pointerdown', (ev) => {
      ev.preventDefault(); sp.setPointerCapture(ev.pointerId);
      const el = els[k]; const start = horiz ? ev.clientY : ev.clientX;
      const size0 = horiz ? el.getBoundingClientRect().height : el.getBoundingClientRect().width;
      const box = el.parentElement.getBoundingClientRect(); const max = (horiz ? box.height : box.width) - 150;
      sp.classList.add('drag'); document.body.classList.add('resizing', horiz ? 'h' : 'v');
      const move = (e) => { L[k] = Math.round(Math.max(120, Math.min(max, size0 + (horiz ? e.clientY : e.clientX) - start))); apply(); };
      const up = () => { sp.removeEventListener('pointermove', move); sp.removeEventListener('pointerup', up); sp.classList.remove('drag'); document.body.classList.remove('resizing', 'h', 'v'); localStorage.setItem(KEY, JSON.stringify(L)); };
      sp.addEventListener('pointermove', move); sp.addEventListener('pointerup', up);
    });
  });
})();
