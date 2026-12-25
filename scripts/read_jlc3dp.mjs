// Reads what JLC3DP's quote form offers into src/jlcq/printing.json: materials, colours, finishes, rates and limits.
// With --delivery it reads the delivery prices by country and weight into src/jlcq/delivery.json instead.
//
//   node scripts/read_jlc3dp.mjs [--delivery]            compare the form with the file. Exit code 1 when something differs
//   node scripts/read_jlc3dp.mjs [--delivery] --write    also write the file
//
// It asks the form's public addresses one at a time with pauses: about 105 requests (4 minutes) for the catalogue, 280
// (10 minutes) for delivery. Nothing is uploaded or ordered. It runs the state script inside JLC's page to read it, so
// run it in a container (see CONTRIBUTING.md).
import { readFileSync, writeFileSync } from 'node:fs';
import vm from 'node:vm';

const PAGE = 'https://jlc3dp.com/3d-printing-quote';
const API = 'https://jlc3dp.com/api/overseas3dpOrderPlatform/';
const DELIVERY = process.argv.includes('--delivery');
const FILE = new URL(`../src/jlcq/${DELIVERY ? 'delivery' : 'printing'}.json`, import.meta.url);
const LEAD = { 1: 'expedited', 2: 'standard' };
const COUNTRIES = ['US', 'CA', 'MX', 'BR', 'GB', 'DE', 'FR', 'ES', 'IT', 'NL', 'CH', 'SE', 'PL', 'AU', 'NZ', 'JP', 'KR', 'SG', 'TH', 'IN'];
const KG = [0.05, 0.1, 0.2, 0.3, 0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5];
const ORDER_USD = 20;

const slug = s => s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
const today = () => new Date().toISOString().slice(0, 10);
const pause = () => new Promise(r => setTimeout(r, 1500 + Math.random() * 700));

async function ask(path, body) {
  await pause();
  const r = await fetch(API + path, body && { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const a = await r.json();
  if (a.code !== 200) throw Error(`${path}: ${a.code} ${a.message}`);
  return a.data ?? [];
}

async function pageState() {
  const html = await (await fetch(PAGE)).text();
  const from = html.indexOf('window.__NUXT__');
  if (from < 0) throw Error('the page no longer carries its data in window.__NUXT__');
  const window = {};
  vm.runInNewContext(html.slice(from, html.indexOf('</script>', from)), { window });
  return JSON.parse(JSON.stringify(window.__NUXT__)).data.find(d => d.allMaterialInfoList);
}

// "glossy/sky-blue" for every choice below a finish; [] when there is only one
function looks(option, path = []) {
  const all = (option?.attributes ?? []).flatMap(a => {
    const here = [...path, slug(a.value)];
    return a.option?.showType && a.option.attributes?.length ? looks(a.option, here) : [here.join('/')];
  });
  return path.length || all.length > 1 ? all : [];
}

// The form refuses a size with the text "... (Min: 2x2x10mm) ..." or "(Max: 780x780x530mm)"
async function limits(materials, cm, word) {
  const list = materials.map(m => ({ materialAccessId: m.materialAccessId, fileAccessId: '1', fileName: 'a.stl', sizeX: cm, sizeY: cm, sizeZ: cm, uuid: m.materialAccessId }));
  const out = {};
  for (const r of await ask('materialQuotation/sizeValidate', { batchEditFlag: false, validateList: list })) {
    const found = r.resultDsc?.match(new RegExp(`${word}: ([\\d.]+)x([\\d.]+)x([\\d.]+)mm`));
    if (found) out[r.uuid] = found.slice(1).map(Number).sort((a, b) => b - a);
  }
  return out;
}

// The regular price of every service. The customer's own courier accounts ("My FedEx Account") are left out, and so are
// special offers, which end after a month or three orders.
async function readDelivery() {
  const countries = {};
  for (const countryCode of COUNTRIES) {
    const services = {};
    for (const [n, chargeWeight] of KG.entries()) {
      for (const d of await ask('tdpCart/calculateShippingCost', { countryCode, orderTotalFee: ORDER_USD, chargeWeight })) {
        if (!d.support || !d.day || d.showOptions.startsWith('My ')) continue;
        const name = d.showOptions.replace(/\s*[（(]DDP[)）]/, ' (DDP)');
        services[name] ??= { days: d.day.replace(/\s+/g, ' '), max_usd: Number(d.priceLimit?.match(/\d+/)) || null, cost: KG.map(() => null) };
        services[name].cost[n] = Number(d.cost);
      }
    }
    countries[countryCode] = services;
  }
  return { source: PAGE, read: today(), kg: KG, countries };
}

async function readCatalogue() {
  const state = await pageState();
  const materials = state.allMaterialInfoList;
  const min = await limits(materials, 0.01, 'Min'), max = await limits(materials, 1000, 'Max');
  const out = { source: PAGE, read: today(), technologies: {}, inserts: [], materials: {} };
  const technology = {};
  for (const t of state.technology3DList) {
    technology[t.materialTechnicsId] = slug(t.materialTechnicsName.split('(')[0]);
    out.technologies[technology[t.materialTechnicsId]] = t.materialTechnicsName;
  }
  for (const m of materials) {
    const lead = {};
    for (const d of m.materialDeliveryVOList) {
      if (!LEAD[d.deliveryType] || !d.openFlag) continue;
      const batch = m.batchMaterialDeliveryVOList?.find(b => b.deliveryType === d.deliveryType);
      lead[LEAD[d.deliveryType]] = { per_gram: d.price, minimum: d.startPrice, hours: d.deliveryDate, batch_hours: batch?.deliveryDate ?? null,
        ...(d.maxSizeLimitValueX && { max_mm: [d.maxSizeLimitValueX, d.maxSizeLimitValueY, d.maxSizeLimitValueZ].map(v => v * 10) }) };
    }
    const colors = {};
    for (const c of m.materialColorList) {
      const q = `?materialAccessId=${m.materialAccessId}&materialColorAccessId=${c.materialColorAccessId}&languageCode=en`;
      const finishes = await ask('craftOption/listTdpCraftOptionByMaterialAccessId' + q);
      const inserts = (await ask('craftOption/listTdpThreadCraftOptionByMaterialAccessId' + q)).flatMap(i => i.option.attributes.map(a => a.value));
      if (inserts.length) out.inserts = inserts;
      const preselected = c.noSelectCraft ? null : finishes.find(f => f.defaultSelectFlag);
      colors[c.materialColor] = { coefficient: c.quoteCoefficient, finishes: Object.fromEntries(finishes.map(f => [slug(f.craftName), looks(f.option)])),
        preselected: preselected ? slug(preselected.craftName) : null, required: finishes.filter(f => f.requiredSelectFlag).map(f => slug(f.craftName)), inserts: inserts.length > 0 };
    }
    out.materials[slug(m.materialName)] = {
      name: m.materialName, code: m.materialCode, technology: technology[m.materialTechnicsId], density: m.materialDensity,
      min_mm: min[m.materialAccessId], max_mm: max[m.materialAccessId], max_qty: m.receiveShopMax,
      discount_percent: m.materialDiscountRate ?? 0, large: { from_mm: m.modelSize * 10, per_kg: m.volumeAccumulationCoefficient },
      hollow: m.hollowFillRate ? { below: m.hollowFillRate, fee: m.hollowUnitPrice } : null,
      batch: { pieces: m.batchDeliveryQuantity, kg: m.batchDeliveryWeight }, lead, colors };
  }
  return out;
}

// Every value with its path as params.toml writes it, for a [[superseded]] entry
const leaves = (v, path = DELIVERY ? 'printing.delivery' : 'printing') => v && typeof v === 'object' && !Array.isArray(v)
  ? Object.entries(v).flatMap(([k, x]) => leaves(x, `${path}.${k}`)) : [[path, JSON.stringify(v)]];

const now = await (DELIVERY ? readDelivery() : readCatalogue());
let before = {};
try { before = JSON.parse(readFileSync(FILE, 'utf8')); } catch (e) { if (e.code !== 'ENOENT') throw e; }
const old = new Map(leaves({ ...before, read: 0 })), fresh = new Map(leaves({ ...now, read: 0 }));
const changes = [...new Set([...old.keys(), ...fresh.keys()])].filter(k => old.get(k) !== fresh.get(k));
for (const k of changes) console.log(`${k}: ${old.get(k) ?? '(new)'} -> ${fresh.get(k) ?? '(gone)'}`);
console.log(`${Object.keys(now.materials ?? now.countries).length} ${DELIVERY ? 'countries' : 'materials'} read on ${now.read}, ${changes.length} differences from the file of ${before.read ?? '(none)'}`);
if (process.argv.includes('--write')) {
  // one line for every list of plain values, so that a change shows up as one changed line
  const text = JSON.stringify(now, null, 1).replace(/\[\s+([^[\]{}]*?)\s+\]/g, (_, items) => `[${items.replace(/\s*\n\s*/g, ' ')}]`);
  writeFileSync(FILE, text + '\n');
} else if (changes.length) process.exitCode = 1;
