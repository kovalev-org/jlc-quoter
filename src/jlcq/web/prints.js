"use strict";
// Prices of 3D printed parts. The same page shows a saved order of boards and parts (window.savedOrder) without an engine.
const $ = id => document.getElementById(id);
const usd = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD"}), money = n => usd.format(n);
const text = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const words = s => s.replaceAll("-", " ").replaceAll("/", ", ");
const days = hours => `${+(hours / 24).toFixed(1)} day${hours === 24 ? "" : "s"}`;
const filled = part => Object.fromEntries(Object.entries(part).filter(([, v]) => v !== "" && v != null));

// ---- the engine: a worker on the public site, the local program behind `jlcq web`
const post = (url, type, body) => fetch(url, {method: "POST", headers: {"Content-Type": type}, body});
async function local(method, {file, ...data}) {
  const response = await (file ? post(`${method}?${new URLSearchParams({name: file.name})}`, "application/octet-stream", file) :
    post(method, "application/json", JSON.stringify(data)));
  const answer = await response.json();
  if (!response.ok) throw Error(answer.error);
  return answer;
}
const ask = typeof invoke === "function" ? invoke : local;

// Each part has the fields of a [[print]] section of an order file. `file` is measured once and replaced by the result.
const measured = new WeakMap();
async function measure({file, ...part}) {
  if (!file) return filled(part);
  if (!measured.has(file)) {
    measured.set(file, ask("measure", {file}));
    measured.get(file).catch(() => measured.delete(file));         // the next try may go better
  }
  return filled({...await measured.get(file), ...part});
}

// ---- state and drawing. Each part gets an `id`: a card stays on the page until the next answer, when the list may have changed.
let catalogue, parts = [], country = "", order = window.savedOrder, made = 0;
const fresh = part => ({...part, id: ++made});         // for every part that comes in: a link can bring any `id` along

// `data-key` tells `become` which element of the last answer is which: the fields of a part come and go with its material
const field = (name, label, control) => `<label data-key="${name}">${label}${control}</label>`;
const select = (name, label, options) => field(name, label, `<select name="${name}">${options}</select>`);
const option = (value, chosen, shown = value) => `<option value="${text(value)}"${value === chosen ? " selected" : ""}>${text(shown)}</option>`;
const number = (name, value, label, step = 1) => field(name, label, `<input name="${name}" type="number" min="0" step="${step}" value="${text(value)}">`);
const chosen = (item, kind) => item.finish.find(f => f.split("/")[0] === kind) ?? "";

function controls(part, item) {
  const m = catalogue.materials[item.material], color = m.colors[item.color];
  const cost = Object.fromEntries(item.materials.map(r => [r.material, r[part.build ?? "standard"].total]));
  const materials = Object.entries(catalogue.technologies).map(([tech, name]) => `<optgroup label="${text(name)}">` +
    Object.entries(catalogue.materials).filter(([, x]) => x.technology === tech).map(([k, x]) =>
      option(k, item.material, `${x.name}  ${cost[k] == null ? "–" : money(cost[k])}`)).join("") + "</optgroup>").join("");
  const finishes = Object.entries(color.finishes).map(([kind, looks]) => {
    const now = chosen(item, kind);
    return select(`finish/${kind}`, text(words(kind)), (color.required.includes(kind) ? "" : option("", now, "no")) +
      (looks.length ? looks.map(l => option(`${kind}/${l}`, now, words(l))) : [option(kind, now, "yes")]).join(""));
  });
  const measures = part.problems ? [] : [field("size", "Size in mm", `<input name="size" value="${text(part.size)}" placeholder="40x30x20">`),
    number("volume_cm3", part.volume_cm3, "Volume, cm³", "any"), number("area_cm2", part.area_cm2, "Surface, cm²", "any")];
  return `<form class="controls" data-part="${part.id}">${[...measures, select("material", "Material", materials),
    select("color", "Colour", Object.keys(m.colors).map(c => option(c, item.color)).join("")), ...finishes,
    color.inserts || part.inserts ? number("inserts", part.inserts ?? 0, "Threaded inserts") : "", number("qty", part.qty ?? 1, "Pieces"),
    select("build", "Build", option("standard", part.build) + option("expedited", part.build))].join("")}</form>`;
}

function materialTable(rows, current, part) {
  const cell = b => b.total == null ? `<td class="muted" title="${text(b.why)}">–</td>` : `<td>${money(b.total)}<small>${days(b.hours)}</small></td>`;
  return `<details><summary><strong>The same part in every material</strong></summary><div class="parts"><table>
    <thead><tr><th>Material</th><th>Standard</th><th>Expedited</th></tr></thead><tbody>${rows.map(r => `<tr data-key="${text(r.material)}"${r.material === current ? ' class="current"' : ""}>
    <td>${!part ? text(r.name) : `<button data-part="${part.id}" data-material="${text(r.material)}">${text(r.name)}</button>`}<small>${text(r.technology.toUpperCase())} · ${text(r.colors.join(", "))}${r.standard.why ? " · " + text(r.standard.why) : ""}</small></td>
    ${cell(r.standard)}${cell(r.expedited)}</tr>`).join("")}</tbody></table></div>
    <p class="foot">All materials with their first colour and the finish the form preselects, without inserts.</p></details>`;
}

function card(item, n) {
  const part = parts[n], s = item.spec, details = [];         // no parts with a saved order
  if (s) details.push(s.size.join(" × ") + " mm", `${+s.volume_cm3.toFixed(2)} cm³`, `${+s.area_cm2.toFixed(2)} cm²`);
  if (item.build_hours) details.push(`built in ${days(item.build_hours)}`);
  return `<article class="part"${part ? ` data-key="${part.id}"` : ""}><div class="flex"><div><h2>${text(part ? part.name ?? "Part " + (n + 1) : item.title)}</h2><p>${details.join(" · ")}</p></div>
    <div class="price"><strong>${item.total == null ? "no price" : money(item.total)}</strong>${item.total != null && item.qty > 1 ? `<p>${money(item.total / item.qty)} per ${text(item.unit)}</p>` : ""}</div></div>
    ${part ? controls(part, item) : ""}
    <div class="lines">${item.lines.map(l => `<div class="row"><span>${text(l.label)}<small>${text(l.note)}</small></span><b>${money(l.amount)}</b></div>`).join("")}</div>
    <div>${item.warnings.map(w => `<p class="warning">${text(w)}</p>`).join("")}</div>
    ${item.materials ? materialTable(item.materials, item.material, part) : ""}
    ${part ? `<button class="remove" data-remove="${part.id}">Remove</button>` : ""}</article>`;
}

// Every answer is drawn into the elements that are there, as far as they can stay. So the focus, a click under way, open tables and
// what somebody types meanwhile survive it.
function render(box, html) {
  const next = box.cloneNode(false);
  next.innerHTML = html;
  become(box, next);
}
const key = node => node.dataset?.key ?? node.nodeName;
function become(old, next) {
  if (old.nodeName === "#text") { old.data = next.data; return old; }
  const {value} = next;             // a menu loses it along with the options that move
  for (const {name} of [...old.attributes]) if (name !== "open" && !next.hasAttribute(name)) old.removeAttribute(name);
  for (const {name, value} of next.attributes) if (old.getAttribute(name) !== value) old.setAttribute(name, value);
  const left = [...old.childNodes];
  const children = [...next.childNodes].map(child => {
    const n = left.findIndex(node => key(node) === key(child));
    return n < 0 ? child : become(left.splice(n, 1)[0], child);
  });
  for (const node of left) node.remove();
  children.forEach((child, n) => {
    const here = old.childNodes[n] ?? null;
    if (child === here) return;
    if (child.parentNode === old && old.moveBefore) old.moveBefore(child, here);       // keeps the focus, in browsers that have it
    else old.insertBefore(child, here);
  });
  if (old.nodeName === "SELECT" || old.nodeName === "INPUT" && old !== document.activeElement) old.value = value;
  return old;
}

function draw() {
  $("start").hidden = !!order;
  $("order").hidden = !order;
  if (!order) return;
  const pieces = order.items.filter(i => i.kind === "print").reduce((n, i) => n + i.qty, 0);
  $("status").textContent = order.complete ? "Estimate" : "Incomplete: something has no price";
  $("project").textContent = window.savedOrder ? "Order estimate" : "3D printed parts";
  $("spec").textContent = [pieces && `${pieces} printed piece${pieces === 1 ? "" : "s"}`, order.print_build_hours && `built in ${days(order.print_build_hours)}`].filter(Boolean).join(" · ");
  $("total").textContent = order.total == null ? "no price" : money(order.total);
  render($("parts"), order.items.map(card).join(""));
  const d = order.print_delivery;
  render($("delivery"), `<div class="flex"><h2>Delivery</h2>${window.savedOrder ? "" : `<select id="country" aria-label="Country">${option("", country, "Choose a country")}${catalogue.countries.map(c =>
    option(c, country, new Intl.DisplayNames("en", {type: "region"}).of(c))).join("")}</select>`}</div>` +
    (d ? `<p>${text(d.country)}, ${d.kg ? d.kg + " kg packed, " : ""}prices of ${text(d.read)}. ${text(d.note)}</p>` + d.services.map(s => `<div class="row"><span>${text(s.service)}<small>${text(s.days)}</small></span><b>${money(s.cost)}</b></div>`).join("") : ""));
  $("delivery").hidden = !d && !!window.savedOrder;
  $("foot").textContent = `USD · Shipping, duties and taxes excluded${order.print_prices_read ? ` · JLC3DP's catalogue of ${order.print_prices_read}` : ""} · Not affiliated with JLCPCB`;
  $("json").hidden = false;
  $("link").hidden = !!window.savedOrder;
}

// From the press of a button to its click nothing is drawn: a new price can move the rows, and the click must hit the one it was meant
// for. On a touch screen the click comes some time after the finger is gone, and if the finger has slipped, none comes.
let held = false, waiting = null, timer;           // `waiting`: the notice of a drawing that was held back
function paint(notice) {
  waiting = held ? notice : null;
  if (held) return;
  draw();
  $("notice").textContent = notice;
}
const releaseIn = ms => { clearTimeout(timer); timer = setTimeout(() => { held = false; if (waiting != null) paint(waiting); }, ms); };
document.addEventListener("pointerdown", e => { if (e.target.closest("button")) { held = true; releaseIn(3000); } });
document.addEventListener("pointerup", () => releaseIn(400));
for (const end of ["click", "pointercancel"]) document.addEventListener(end, () => releaseIn(0));

let queue = Promise.resolve();
// Measure, price and draw, one change after the other. `edit` makes the new parts from those there are by then. What can't be
// priced leaves the page as it was, with a notice.
function show(edit, to) {
  const answer = queue.then(async () => {
    const next = edit(parts), where = to ?? country, bad = [];
    $("notice").textContent = catalogue ? next.some(p => p.file) ? "Measuring…" : "" : "Loading the pricing engine…";
    try {
      catalogue ??= await ask("materials", {});
      const ready = (await Promise.all(next.map(part => measure(part).catch(e => { bad.push(e.message); })))).filter(Boolean);
      const plain = ready.map(({id, ...part}) => part), url = link(plain, where);
      const result = ready.length ? await ask("print", {parts: plain, to: where}) : null;
      [parts, country, order] = [ready, where, result];
      history.replaceState(null, "", ready.length ? url : location.pathname);
      return {...result, url};
    } catch (e) {
      bad.push(e.message);
      throw e;
    } finally {
      paint(bad.join(" "));
    }
  });
  queue = answer.catch(() => {});
  return answer;
}
const update = (edit, to) => show(edit, to).catch(() => {});      // the notice says what went wrong

// The parts as numbers: whoever opens the link gets them priced again. Model files aren't in it.
const link = (parts, to) => location.href.split("#")[0] + "#" + encodeURIComponent(JSON.stringify({parts, to}));
const add = (...more) => update(parts => [...parts, ...more.map(fresh)]);
const addFiles = files => add(...[...files].map(file => ({file})));

// `fields` makes the changed fields of a part from the last answer about it
const change = (id, fields) => update(parts => parts.map((part, n) => part.id === +id ? {...part, ...fields(order.items[n])} : part));
const inMaterial = material => ({material, color: undefined, finish: undefined, inserts: undefined, insert_size: undefined});

function changed(form, {name, type, value}) {
  const [field, kind] = name.split("/");
  change(form.dataset.part, item => {
    if (field === "material") return inMaterial(value);
    if (field === "color") return {color: value, finish: undefined};
    if (field !== "finish") return {[field]: type === "number" ? Number(value) : value};
    const offered = Object.keys(catalogue.materials[item.material].colors[item.color].finishes);
    const all = offered.map(k => k === kind ? value : chosen(item, k)).filter(Boolean);
    return {finish: all.length ? all : "none"};
  });
}

if (window.savedOrder) {
  for (const id of ["add", "boards"]) $(id).hidden = true;
  draw();
} else {
  document.addEventListener("change", e => {
    if (e.target === $("picker")) { addFiles(e.target.files); e.target.value = ""; }
    else if (e.target === $("country")) update(parts => parts, e.target.value);
    else if (e.target.form?.className === "controls") changed(e.target.form, e.target);
  });
  document.addEventListener("submit", e => e.preventDefault());
  document.addEventListener("click", e => {
    const {remove, part, material} = e.target.dataset;
    if (remove) update(parts => parts.filter(p => p.id !== +remove));
    if (material) change(part, () => inMaterial(material));
  });
  window.addEventListener("hashchange", () => location.reload());       // another shared link, opened in the same tab
  document.addEventListener("dragover", e => e.preventDefault());
  document.addEventListener("drop", e => { e.preventDefault(); addFiles(e.dataTransfer.files); });
  $("add").onclick = () => $("picker").click();
  $("numbers").onclick = () => add({name: "Part 1", size: "40x30x20", volume_cm3: 10, area_cm2: 60});       // there is none yet
  $("link").onclick = async () => { await navigator.clipboard.writeText(location.href); $("link").textContent = "Copied"; setTimeout(() => $("link").textContent = "Copy link", 1500); };
  window.jlcq = {
    materials: () => ask("materials", {}),
    // jlcq.print([{file} or {volume_cm3, area_cm2, size, material, …}], {to: "US"}) shows the order and returns it with its link
    print: async (next, {to = ""} = {}) => {
      const ready = await Promise.all(next.map(part => measure(fresh(part))));
      return show(() => ready, to);
    }
  };
  let shared = [], to, flaw = "";
  try {
    if (location.hash) {
      const link = JSON.parse(decodeURIComponent(location.hash.slice(1)));
      [shared, to] = [link.parts.map(fresh), link.to];
    }
  } catch { flaw = "This link is incomplete."; }
  update(() => shared, to).then(() => {
    if (catalogue) $("offer").textContent = `${Object.keys(catalogue.materials).length} materials`;
    if (flaw) $("notice").textContent = flaw;
  });
}
$("json").onclick = () => {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(order, null, 1)], {type: "application/json"}));
  a.download = "print-order.json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
};
