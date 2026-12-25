'use strict';
const one = selector => document.querySelector(selector);
const all = selector => [...document.querySelectorAll(selector)];
const set = (id, text) => { document.getElementById(id).textContent = text; };

const menu = one('.menu');
function toggleMenu(open) {
  one('#nav').classList.toggle('open', open);
  menu.setAttribute('aria-expanded', String(open));
  menu.setAttribute('aria-label', open ? '收起导航' : '展开导航');
}
menu.addEventListener('click', () => toggleMenu(menu.getAttribute('aria-expanded') !== 'true'));
document.addEventListener('click', e => { if (!menu.contains(e.target)) toggleMenu(false); });
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && one('#nav').classList.contains('open')) {
    toggleMenu(false);
    menu.focus();
  }
});
const navLinks = all('#nav a').map(link => [link, one(link.hash)]);
function markSection() {
  const current = navLinks.filter(([, section]) => section.getBoundingClientRect().top <= 128).pop();
  for (const pair of navLinks) {
    if (current === pair && one('#get').getBoundingClientRect().top > 125) pair[0].setAttribute('aria-current', 'location');
    else pair[0].removeAttribute('aria-current');
  }
}
window.addEventListener('scroll', markSection, {passive:true});
window.addEventListener('resize', markSection);
markSection();

function choices(selector, select) {
  const buttons = all(selector);
  buttons.forEach(btn => btn.addEventListener('click', () => {
    buttons.forEach(b => b.setAttribute('aria-pressed', String(b === btn)));
    select(btn);
  }));
}

const node = one('#node');
const exits = ['192.0.2.42', '198.51.100.17', '192.0.2.83'];
let fixed = true;
function redraw(moved) {
  const last = one('#address').textContent;
  const address = fixed ? '203.0.113.28' : exits[node.selectedIndex];
  set('node-name', node.value);
  set('node-role', fixed ? '共享前置' : '转发与出口');
  one('#fixed').hidden = one('#extra-hop').hidden = !fixed;
  set('address', address);
  const tip = fixed
    ? '前置只负责转发，AI 服务看到的是洛杉矶的静态出口。'
    : 'AI 服务看到的是订阅节点的出口。试着切换前置节点，看看地址如何变化。';
  const change = last === address ? '出口 IP 未变。' : '上一次是 ' + last + '。';
  set('explain', (moved ? change : '') + tip);
}
node.addEventListener('change', () => redraw(true));
choices('[data-mode]', btn => {
  const next = btn.dataset.mode === 'fixed';
  if (next === fixed) return;
  fixed = next;
  redraw(true);
});

const form = one('#calculator');
const inputs = all('#calculator input');
const fmt = (n, digits = 2) => n.toLocaleString('zh-CN', {maximumFractionDigits:digits});
const money = n => '¥' + fmt(n);
function calculate() {
  const valid = inputs.every(x => x.validity.valid && (!x.value || x.valueAsNumber <= 1000000));
  const sum = one('#sum');
  for (const box of all('.compare')) box.hidden = !valid;
  if (!valid) {
    sum.textContent = '请检查输入';
    set('verdict','月费和用量不能为负，套餐流量与倍率应至少为 0.01。出口上限可留空，各项上限为 100 万。');
    return;
  }
  const n = id => document.getElementById(id).valueAsNumber;
  const usage = n('usage');
  const priceA = Math.round(n('price-a') * 100);
  const priceB = Math.round(n('price-b') * 100) + Math.round(n('price-ip') * 100);
  const caps = [n('cap-a') / n('rate-a'), n('cap-b') / n('rate-b')];
  const ipCap = n('cap-ip') || Infinity;
  const limits = [caps[0], Math.min(caps[1], ipCap)];
  const shortage = limits.map(limit => usage > limit + 1e-9);
  const shortNames = [];
  if (shortage[0]) shortNames.push('精品节点');
  if (usage > caps[1] + 1e-9) shortNames.push('共享前置');
  if (usage > ipCap + 1e-9) shortNames.push('静态出口');
  const diff = priceA - priceB;
  const amount = document.createElement('strong');
  for (const [i, key] of ['a','b'].entries()) {
    const price = i ? priceB : priceA;
    set('total-' + key, money(price / 100));
    one('#bar-' + key).style.width = 100 * price / Math.max(1,priceA,priceB) + '%';
    set('usage-' + key, '套餐扣量 ' + fmt(usage * n('rate-' + key)) + ' GB · 实际可用约 ' + fmt(limits[i]) + ' GB' + (shortage[i] ? '（不足）' : ''));
  }
  if (shortNames.length) {
    sum.textContent = '套餐流量不足';
    set('verdict', shortNames.join('、') + '的额度不够。上方仅列固定月费，请先核对补流量或升级套餐的费用。');
  } else {
    sum.textContent = diff === 0 ? '两种方案月费相同' : diff > 0 ? '组合方案省 ' : '组合方案多花 ';
    if (diff) {
      amount.textContent = money(Math.abs(diff) / 100);
      sum.append(amount);
    }
    set('verdict','两种方案都够用。组合月费为前置 ' + money(n('price-b')) + ' + 静态 IP ' + money(n('price-ip')) + '。');
  }
}
form.addEventListener('input', calculate);
form.addEventListener('submit', event => event.preventDefault());
form.addEventListener('reset', () => requestAnimationFrame(calculate));
calculate();

const shots = [
  ['nodes','节点页 · 选中东京 02，颜色表示延迟'],
  ['editor','住宅代理配置 · 示例入口为 HTTP，请使用自己的地址'],
  ['home','首页 · 前置位于东京，查询出口位于洛杉矶']
];
const screenImage = one('#screen');
choices('[data-step]', btn => {
  const [name, label] = shots[Number(btn.dataset.step)];
  screenImage.src = 'assets/guide/' + name + '.png';
  screenImage.alt = label;
  set('caption', label);
});
const dialog = one('dialog');
one('.shot').addEventListener('click', () => {
  one('#enlarged').src = screenImage.src;
  one('#enlarged').alt = screenImage.alt;
  dialog.showModal();
});
one('#close').addEventListener('click', () => dialog.close());
dialog.addEventListener('click', event => { if (event.target === dialog) dialog.close(); });
