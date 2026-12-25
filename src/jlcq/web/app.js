"use strict";
const $ = id => document.getElementById(id);
const money = n => Number(n).toLocaleString("en-US",{style:"currency",currency:"USD"});
const amount = r => r.status==="refused"?"No price":money(r.total);
const escapeText = s => String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const labels = {
 width_mm:"Width",height_mm:"Height",qty:"Quantity",thickness:"PCB thickness",color:"Solder mask",silk_color:"Silkscreen color",
 finish:"Surface finish",outer_copper_oz:"Outer copper",inner_copper_oz:"Inner copper",material:"Material grade",brand:"Laminate brand",
 min_via:"Minimum via tier",via_in_pad:"Vias in pads (count)",min_hole_mm:"Smallest hole (mm)",min_trace_mm:"Smallest trace (mm)",
 impedance:"Impedance control",castellated:"Castellated holes",kelvin_test:"4-wire Kelvin test",ul_marking:"UL marking",barcode_2d:"2D barcode",
 no_xout:"Reject X-outs",paper_between:"Paper separators",panel:"Panelization",panel_x:"Boards across",panel_y:"Boards down",
 rail_mm:"Rail width (mm)",panel_spacing_mm:"Board spacing (mm)",designs:"Distinct designs",tier:"Assembly service",sides:"Assembly sides",
 smt_joints:"SMT joints / board",tht_joints:"THT joints / board",parts_cost:"Parts cost / board ($)",extra_smt_joints:"Spare SMT joints / order",
 extra_tht_joints:"Spare THT joints / order",xray_components:"X-ray parts / board",nitrogen:"Nitrogen reflow",depanel:"Depanel before delivery",baking:"Bake components",unique_extended:"Unique extended parts",
 unique_basic:"Unique basic parts",unique_preferred:"Unique preferred parts",auto_confirm_file:"Automatic file confirmation"
};
const pretty = s => String(s).replaceAll("_"," ").replace(/^./,c=>c.toUpperCase());
const label = k=>labels[k] || pretty(k);
function display(k,v) {
 if(k==="min_via" && v===null)return "Auto";
 if(v===null) return k==="countersink"?"None":"Automatic";
 if(typeof v==="boolean")return v?"Yes":"No";
 const title={hasl_lead_free:"Lead-free HASL",hasl_leaded:"HASL with lead",enig:"ENIG",osp:"OSP",fr4:"FR-4",jlc:"JLCPCB",auto:"Automatic",kb:"KB",none:"None"};
 if(k==="layers")return v+" layers";
 if(k==="material")return v.toUpperCase();
 if(k.endsWith("_oz"))return v+" oz";
 if(["outline_tolerance","thickness","min_via"].includes(k))return (k==="outline_tolerance"?"±":"")+v+" mm";
 if(k==="impedance_tolerance")return "±"+v+"%";
 if(k==="countersink")return v+"°";
 if(k==="panel")return {none:"Single board",customer:"Customer panel",jlc:"Panel by JLCPCB"}[v];
 return title[v] || pretty(v);
}

let report;
const esc=escapeText;
const signed=n=>n===0?"$0.00":(n<0?"−":"+")+money(Math.abs(n));
const diff=n=>`<b class="diff ${n>0?"up":n<0?"down":""}">${signed(n)}</b>`;
function unit(){
 return report.settings.panel==="customer"&&report.settings.panel_x*report.settings.panel_y===1?"panel":"board";
}
const glossary={
 board:"Base fabrication price for the batch, including any applicable prototype discount.",
 engineering:"One-time preparation of the manufacturing data and production tools.",
 film:"Imaging films used to transfer the copper pattern to each layer.",
 etest:"Electrical testing for opens and shorts in the bare board.",
 designs:"Additional distinct circuit designs fabricated on the same panel.",
 big_board:"Extra handling for boards above the standard fabrication area.",
 long_side:"Surcharge for boards or panels with a side of 600 mm or more.",
 edge_rounding:"Deburring or rounding the edges of small boards.",
 setup:"Preparing the assembly line and placement program for the run. This is a batch fee, not a fee per component.",
 panel:"Extra setup for multiple designs assembled on one panel.",
 stencil:"Laser-cut sheet that deposits solder paste onto the pads. A second populated SMT side may need its own stencil.",
 smt:"Automated assembly billed by surface-mount solder joints, including billable spares.",
 hand_labor:"Fixed labor charge when the order requires hand soldering.",
 manual:"Per-joint cost of soldering through-hole components, including billable spares.",
 pre_reflow:"Soldering through-hole pins with paste during the reflow step.",
 single_board:"Minimum assembly charge applied when the calculated placement cost is too low.",
 feeder:"Loading distinct part types into the placement machine. The rate depends on the component library class.",
 packing:"Packaging the assembled boards for shipment. Freight is separate.",
 large_size:"Handling surcharge for a large assembled board or panel.",
 confirm:"Manual review of component positions before starting assembly.",
 nitrogen:"A nitrogen atmosphere during reflow reduces solder oxidation.",
 xray:"Inspection of hidden connections underneath packages flagged for X-ray.",
 fixtures:"Custom supports that hold the boards during assembly.",
 handling:"An adjustment applied to meet the minimum Standard assembly price gap.",
 parts:"Purchased component quantities multiplied by their unit prices, including spares and minimum purchases.",
 finish:"The coating on exposed copper. ENIG uses nickel and gold. HASL uses leveled solder. A different finish can also change assembly eligibility.",
 layers:"Number of copper layers. More layers require additional imaging, alignment and lamination.",
 thickness:"Finished board thickness, including the core and insulating layers.",
 color:"The protective solder mask color. Some colors carry a surcharge depending on layer count and run size.",
 silk_color:"Ink color for printed part labels and markings.",
 outer_copper_oz:"Copper weight on the two external faces. Heavier copper can carry more current.",
 inner_copper_oz:"Copper weight used on internal signal and power layers.",
 min_via:"Smallest via drill tier. Small drills require tighter manufacturing tolerances.",
 via_covering:"Tenting covers vias with mask. Plugging and filling add material inside the hole and may add plating.",
 via_plating:"The process used to deposit copper inside holes. Filled vias may automatically require horizontal plating.",
 material:"The laminate grade. Tg is the temperature at which its resin begins to soften.",
 brand:"Which manufacturer supplies the laminate.",
 impedance:"Control of trace impedance through the copper geometry and dielectric stack.",
 impedance_tolerance:"Allowed deviation from the target impedance. Tighter values can require extra control.",
 outline_tolerance:"Allowed manufacturing variation in the routed board dimensions.",
 castellated:"Plated half holes at a board edge for soldering a module onto another PCB.",
 gold_fingers:"Exposed edge contacts for a mating connector.",
 gold_fingers_bevel:"A chamfer that guides an edge connector into its socket.",
 blind_slots:"Milled recesses that stop partway through the board.",
 countersink:"Angled recesses that let screw heads sit flush with the surface.",
 edge_plating:"Metal deposited over the routed edge for shielding or electrical connection.",
 press_fit:"Controlled plated hole dimensions for connectors inserted without solder.",
 backdrill:"A second drilling pass removes unused plated via stubs.",
 kelvin_test:"Four-wire resistance measurement for low-resistance connections.",
 impedance_report:"A supplied record of measured impedance.",
 inspection_report:"Additional quality or compliance documentation for the order.",
 confirm_production_file:"A fabrication file review before production starts.",
 appearance:"Cosmetic inspection requirements for the finished board.",
 silkscreen_tech:"Printing process used for text, markings and graphics.",
 package_box:"Choice of shipping carton or unbranded box.",
 product_type:"Intended application class used for manufacturing requirements.",
 remove_order_number:"Omit the manufacturer's order number from the printed board.",
 ul_marking:"Request the applicable UL certification marking.",
 barcode_2d:"Machine-readable identification mark for traceability.",
 no_xout:"Reject panels containing marked defective boards.",
 paper_between:"Interleaving sheets to protect finished board surfaces.",
 humidity_card:"Indicator card for checking moisture exposure in the package.",
 flying_probe:"Moving probes test connections on the unassembled board.",
 tier:"Economic or Standard assembly pricing. Automatic selection follows what JLC accepts in Economic: board, quantity, sides and parts.",
 confirm_placement:"Request a placement preview for approval before assembly.",
 edge_rails:"Rails and fiducials added by JLC. Standard needs them, and the larger board is billed.",
 depanel:"JLC separates the boards and removes the rails before delivery.",
 baking:"Drying of moisture-sensitive parts before soldering.",
 per_board:"How many copies of this component are fitted to each board or quoted panel.",
 buy:"Total units purchased, including attrition allowances and minimum purchases.",
 extra:"Units purchased beyond the number placed, including spares and minimum order quantities.",
 unit:"Price per purchased part at the applicable quantity break.",
 cost:"Total purchase cost for this BOM line. Assembly labor and setup are listed separately.",
 joints:"Solder connections per placement. This can differ from the package pin count.",
 difference:"Full order price with the current setting minus the comparison price. Changes can interact and should not be added together."
};
function help(key,text){
 return glossary[key]?'<span class="term" tabindex="0" data-help="'+key+'" aria-label="'+esc(text+'. '+glossary[key])+'">'+esc(text)+'</span>':esc(text);
}
function tooltip(e){
 const term=e.target.closest?.("[data-help]"),tip=$("tooltip");
 if(!term){tip.hidden=true;return}
 tip.textContent=glossary[term.dataset.help];tip.hidden=false;
 const box=term.getBoundingClientRect();
 tip.style.left=Math.max(8,Math.min(box.left,innerWidth-tip.offsetWidth-12))+"px";
 tip.style.top=(box.bottom+tip.offsetHeight+14<innerHeight?box.bottom+7:Math.max(6,box.top-tip.offsetHeight-7))+"px";
}
for(const evt of ["mouseover","focusin","touchstart"])document.addEventListener(evt,tooltip);
for(const evt of ["mouseout","focusout","scroll"])document.addEventListener(evt,()=>$("tooltip").hidden=true,true);
document.addEventListener("keydown",e=>{if(e.key==="Escape")$("tooltip").hidden=true});
let face="F",highlight=[],zoom=1,active="fees",original=null,pending=false;
function drawing(mini=false){
 const a=report.artwork;
 if(!a)return "";
 const side=mini?"F":face, w=Number(a.width),h=Number(a.height);
 const path=pts=>"M"+pts.map(p=>p.map(Number).join(",")).join("L");
 const outline=a.loops.map(l=>path(l)+"Z").join("");
 const mask={green:"#105449",black:"#272d31",blue:"#194d87",red:"#8c3030",purple:"#583774",yellow:"#b99122",white:"#c8d4ca"}[report.settings.color]||"#105449";
 const metal=report.settings.finish==="enig"?"#f6cb78":"#d0d9d6";
 const tracks=a.tracks.filter(t=>t[0]===side).map(([,width,pts])=>'<path d="'+path(pts)+'" stroke-width="'+Number(width)+'"/>').join("");
 const pads=a.pads.filter(p=>p[0]===side).map(([,x,y,pw,ph,angle,shape,ref])=>{
  const hit=!mini&&highlight.includes(ref);
  return '<rect transform="translate('+Number(x)+' '+Number(y)+') rotate('+Number(angle)+')" x="'+(-pw/2)+'" y="'+(-ph/2)+'" width="'+Number(pw)+'" height="'+Number(ph)+'" rx="'+Math.min(pw,ph)*(["circle","oval"].includes(shape)?.5:.08)+'" fill="'+(hit?"#ff6a26":metal)+'" '+(hit?'stroke="#fff" stroke-width=".22"':'')+'><title>'+esc(ref||"Pad")+'</title></rect>';
 }).join("");
 const circles=(items,idx,color)=>items.map(p=>'<circle cx="'+Number(p[0])+'" cy="'+Number(p[1])+'" r="'+p[idx]/2+'" fill="'+color+'"/>').join("");
 const id=mini?"miniClip":"artClip";
 return '<svg role="img" aria-label="PCB '+(side==="F"?"front":"back")+'" viewBox="-1 -1 '+(w+2)+' '+(h+2)+'"><g transform="'+(side==="F"?"":"translate("+Number(w)+" 0) scale(-1 1)")+'"><defs><clipPath id="'+id+'"><path d="'+outline+'" clip-rule="evenodd"/></clipPath></defs><path d="'+outline+'" fill-rule="evenodd" fill="'+mask+'" stroke="#35433b" stroke-width=".15"/><g clip-path="url(#'+id+')"><g fill="none" stroke="#a2ddbd" stroke-opacity=".46" stroke-linecap="round" stroke-linejoin="round">'+tracks+'</g>'+circles(a.vias,2,"#93ac8c")+pads+circles(a.vias,3,"#20382f")+circles(a.drills,2,"#f4f4ed")+'</g></g></svg>';
}
function layout(){
 if(!report.artwork)return '<p class="foot">No closed board outline found. Include the profile layer or KiCad Edge.Cuts to see the board.</p>';
 return '<div class="flex layoutbar"><div><button data-face="F" aria-pressed="'+(face==="F")+'">Front</button><button data-face="B" aria-pressed="'+(face==="B")+'">Back</button></div><div><button data-zoom="-1" aria-label="Zoom out">−</button><button data-zoom="0">Fit</button><button data-zoom="1" aria-label="Zoom in">+</button></div></div>'+
 (highlight.length?'<button id="clearHighlight">Highlighted · '+esc(highlight.join(", "))+' ×</button>':"")+
 '<div class="viewport"><div style="width:'+zoom*100+'%;max-width:'+zoom*(560*(report.artwork.width+2)/(report.artwork.height+2)+44)+'px;margin:auto">'+drawing()+'</div></div><p class="foot">'+(report.example?"Illustrative layout":"Original file geometry")+' · Outline, outer traces, pads and drills. The preview omits copper pours, part bodies and printed markings. Pricing changes do not reroute the board.</p>';
}

const sum = (r=report) => r.price===null?"subtotal":"total";
function impact(n){
 return '<b class="'+(n>0?"up":n<0?"down":"")+'">'+(n===0?"Same price":(n<0?"Save ":"Add ")+money(Math.abs(n)))+'</b>';
}
function switchRow(s){
 const current=esc(display(s.key,s.current)), key=esc(s.key);
 const source=s.source==="Modified"?"Your choice":esc(s.source);
 const tier=t=>t?esc(pretty(t))+" assembly":"PCB only";
 const options=s.options.map((r,i)=>`<button class="pick" data-set="${key}" data-index="${i}">
 <span>${esc(display(s.key,r.value))}<small>${tier(r.tier)}</small></span>
 ${impact(r.change)}<strong>${money(r.total)}<small>New ${sum(r.price===undefined?report:r)}</small></strong><span class="use">Select</span></button>`).join("");
 const ref=s.options[0];
 return `<details class="choice" id="choice-${key}"><summary class="setting">
 <strong>${help(s.key,label(s.key))}</strong>
 <span class="selected"><strong>${current}</strong><small>${source}</small></span>
 <span class="preview">${impact(ref.change)}<small>with ${esc(display(s.key,ref.value))}</small></span>
 <span class="edit"><span>Change</span><span>Close</span></span></summary>
 <div class="detail"><p>${esc(glossary[s.key]||"")}</p>
 <div class="pick chosen"><span>${current}<small>${tier(report.tier)}</small></span>
 <strong>${money(report.total)}<small>Current ${sum()}</small></strong><span>Selected</span></div>
 ${options}</div></details>`;
}
function switches(){
 const main=report.switches.filter(s=>!s.optional);
 const additional=report.switches.filter(s=>s.optional);
 const single=window.savedReport&&Object.keys(report.changes).length;
 return `<p class="guide"><strong>${money(report.total)} · Current ${sum()}</strong>
 ${single?"Reset to try a different feature in this saved report.":"Open Change to see all prices. Select an option to update the estimate."}</p>
 ${report.switches.length?'<div class="setting headings"><span>Feature</span><span>Selected now</span><span>Example change</span></div>':""}
 ${main.map(switchRow).join("")}
 ${additional.length?`<details id="extras"><summary>Other fabrication and assembly options · ${additional.length}</summary>${additional.map(switchRow).join("")}</details>`:""}
 <p class="foot">Each change is priced against the current order. Some choices require design changes. Your files stay unchanged.</p>`;
}
function categories(){
 const fab=report.pcb.lines,asm=report.pcba?.lines||[];
 return [
  ["Bare boards","#245846",fab.filter(l=>!l.key.startsWith("opt."))],
  ["Fabrication options","#88aa92",fab.filter(l=>l.key.startsWith("opt."))],
  ["Assembly","#df774c",asm.filter(l=>l.key!=="parts")],
  ["Components","#d5ae63",asm.filter(l=>l.key==="parts")]
 ].filter(([name,,items])=>items.length||(name==="Components"&&report.parts.length)).map(([name,color,items])=>({name,color,items,amount:items.reduce((n,i)=>n+Number(i.amount),0)}));
}
function parts(){
 if(!report.parts.length)return '<p class="foot">No BOM supplied. Include a BOM CSV to price components and assembly.</p>';
 const rows=report.parts.map((p,i)=>{
  const extra=p.buy-p.per_board*report.count;
  const canFind=p.refs?.some(ref=>report.artwork?.pads.some(pad=>pad[7]===ref));
  return `<tr><td>${canFind?`<button class="locate" data-locate="${i}">${esc(p.part)} ↗</button>`:esc(p.part)}
   <small>${esc(p.desc)} · ${esc(p.type)} · ${esc(p.mount.toUpperCase())}${p.standard_only?" · Standard only":""}${p.xray?" · X-ray":""}</small>
   <small>${esc(p.refs?.join(", ")||"")} · ${p.stock!=null?esc(p.stock)+" in stock"+(p.stock_checked_at?" as of "+esc(String(p.stock_checked_at).slice(0,10)):"")+" · ":""}${esc(p.joints)} joints via ${esc(p.joints_from)}</small></td>
   <td>${esc(p.per_board)}</td><td>${extra}</td><td>${esc(p.buy)}</td>
   <td>${p.price_from==="none"?"—":"$"+p.unit.toFixed(5)}<small>${esc(p.price_from)}</small></td>
   <td>${p.price_from==="none"?"Unpriced":p.cost<.01&&p.cost>0?"$"+p.cost.toFixed(5):money(p.cost)}</td></tr>`;
 }).join("");
 const total=report.pcba.lines.find(l=>l.key==="parts")?.amount||0;
 return `<div class="parts"><table><thead><tr><th>Component</th><th>${help("per_board","Per "+unit())}</th><th>${help("extra","Extra")}</th><th>${help("buy","Bought")}</th><th>${help("unit","Unit price")}</th><th>${help("cost","Line total")}</th></tr></thead><tbody>${rows}</tbody>
 <tfoot><tr><td colspan="5">${report.incomplete?"Priced parts only":"Component total"}</td><td>${money(total)}</td></tr></tfoot></table></div>
 <p class="foot">Totals use unrounded unit prices. Linked part numbers locate pads on the board.</p>`;
}
function availability(){
 const alt=report.available_assembly, bare=report.bare_pcb;
 if(!alt||!bare||!report.parts.length||report.example)return "";
 const missing=alt.hand_solder.map(p=>{
  const why=p.reasons.map(reason=>reason==="unpriced"?"No price":p.stock+" in stock, "+p.required+" needed").join(" · ");
  return `<li><b>${esc(p.part)}</b> · ${esc(p.quantity)} placements · ${esc(why)}<br>${esc(p.refs.join(", "))}</li>`;
 }).join("");
 const card=(title,total,note)=>`<div><span>${title}</span><strong>${total===null?"No price":money(total)}</strong><small>${esc(note)}</small></div>`;
 const tier=alt.assembly_tier?pretty(alt.assembly_tier)+" assembly":"Bare boards only";
 return `<section class="stock" aria-label="Order estimates">
 <div class="estimates">
 ${card("Full assembly"+(report.incomplete?" · partial":""),report.incomplete?report.total:report.price,report.incomplete?"Subtotal · "+report.missing_prices.length+" unpriced":pretty(report.tier)+" assembly")}
 ${card("Excluding shortages & unpriced",alt.total,tier+" · "+alt.hand_solder.length+" lines removed")}
 ${card("Bare PCB",bare.total,"Fabrication only")}
 </div>
 ${missing?`<details open><summary>Source and hand solder separately · ${alt.hand_solder.length}</summary>
 <p>The second estimate excludes these parts and manual labor.</p><ul>${missing}</ul></details>`:""}
 <p>${alt.unknown_stock.length?Number(alt.unknown_stock.length)+" retained part numbers have unverified stock. Confirm availability before ordering.":"Stock is a snapshot. Confirm availability before ordering."}</p></section>`;
}
function fees(){
 const cats=categories();
 const bar=cats.map(c=>`<i style="flex:${c.amount};background:${c.color}" title="${c.name} · ${money(c.amount)}"></i>`).join("");
 const rows=cats.map(c=>{
  const lines=c.items.map(l=>{
   const k=l.key.replace(/^opt\./,"");
   const title=k==="setup"?"Assembly setup":l.label.replaceAll("_"," ");
   const option=!(window.savedReport&&Object.keys(report.changes).length)&&report.switches.find(s=>s.key===k);
   return `<div class="row fee"><span>${help(k,title)}<small>${esc(l.note)}</small></span>
   ${option?`<button class="jump" data-jump="${esc(k)}">Change ↗</button>`:""}<b>${money(l.amount)}</b></div>`;
  }).join("");
  const component=c.name==="Components";
  return `<details open><summary class="cost"><strong><i style="background:${c.color}"></i>${c.name}</strong><b>${money(c.amount)}</b><span class="sub">${Math.round(100*c.amount/report.total)}%</span></summary>
   ${component?parts():`<div class="detail">${lines}</div>`}</details>`;
 }).join("");
 return availability()+`<div class="bar">${bar}</div>${rows}<p class="foot">Fees are for the full order. Setup is charged once per run. Hover or focus a dotted label for its meaning.</p>`;
}
function scale(){
 if(window.savedReport&&Object.keys(report.changes).length)return '<p class="foot">Reset to compare another quantity.</p>';
 const rows=Object.entries(report.breaks).filter(([,n])=>n!==null);
 const factor=report.count/report.settings.qty;
 const max=Math.max(...rows.map(([q,n])=>n/q));
 if(!rows.length)return '<p class="foot">Quantity pricing is unavailable until all component prices are known.</p>';
 return `<div class="head qty"><span>${report.settings.panel==="none"?"Boards":"Panels"}</span><span>Unit cost</span><span>Per ${unit()}</span><span>${report.price===null?"Subtotal":"Order"}</span></div>`+
 rows.map(([q,n])=>`<button data-qty="${esc(q)}" class="qtyrow ${+q===report.settings.qty?"active":""}"><span>${esc(q)}${+q===report.settings.qty?" · current":""}</span><i style="width:${n/q/max*100}%"></i><span>${money(n/q/factor)}</span><span>${money(n)}</span></button>`).join("")+
 '<p class="foot">Select a quantity to update the report.</p>';
}
function showView(key){
 active=key;
 $("tooltip").hidden=true;
 for(const button of document.querySelectorAll("[data-view]"))button.setAttribute("aria-pressed",button.dataset.view===key);
 $("content").innerHTML=({switches,fees,scale,parts,layout})[key]();
}
function focusOption(key){
 showView("switches");
 const el=$("choice-"+key);
 if(!el)return;
 if(el.closest("#extras"))$("extras").open=true;
 el.open=true;el.scrollIntoView?.({block:"nearest"});
}
async function change(key,value){
 if(pending)return;
 const changes={...report.changes,[key]:value};
 // Taking the default that stands in for an option that JLC doesn't sell is a change too
 const same=(original.settings[key]??original.assembly[key])===value&&!original.unsold?.[key];
 if(same)delete changes[key];
 pending=true;$("notice").textContent="Updating estimate…";
 try{
  let next;
  if(window.savedReport){
   if(same){
    render(original,true);
    if(active==="switches")focusOption(key);
    return;
   }
   const option=original.simulations.find(s=>s.key===key&&s.value===value);
   if(!option)throw Error("Reset the report before starting a new comparison.");
   next={...original,price:undefined,...option.result,parts:original.purchases[option.result.purchaseIndex],changes:{[key]:value},switches:[]};
   const base=original.switches.find(s=>s.key===key);
   if(base){
    const choices=[...(original.unsold?.[key]?[]:[{value:base.current,total:original.total,price:original.price,tier:original.tier}]),...base.options];
    const options=choices.filter(r=>r.value!==value).map(r=>({...r,change:+(r.total-next.total).toFixed(2)}));
    next.switches=[{...base,current:value,source:"Modified",optional:false,options}];
   }
  }else{
   next=await request({id:original.id,changes},"reprice");
  }
  render({...next,artwork:original.artwork,id:original.id},true);
  if(active==="switches")focusOption(key);
 }catch(e){$("notice").textContent=e.message}
 finally{pending=false}
}
document.addEventListener("click",event=>{
 const b=event.target.closest("button");if(!b)return;
 const d=b.dataset;
 if(d.jump)focusOption(d.jump);
 if(d.set)change(d.set,report.switches.find(s=>s.key===d.set).options[+d.index].value);
 if(d.qty)change("qty",+d.qty);
 if(b.id==="undo")render(original,true);
 if(d.face){face=d.face;showView("layout")}
 if(d.zoom){zoom=+d.zoom?Math.max(1,Math.min(5,zoom+Number(d.zoom))):1;showView("layout")}
 if(d.locate){
  highlight=report.parts[+d.locate].refs;
  face=report.artwork.pads.find(p=>highlight.includes(p[7]))[0];
  zoom=1;showView("layout");$("content").scrollIntoView?.({block:"start"});
 }
 if(b.id==="clearHighlight"){highlight=[];showView("layout")}
});
$("thumb").onclick=()=>showView("layout");

function render(data,update=false){
 if(!update){original=data;face="F";zoom=1;highlight=[]}
 report=data;
 $("thumb").hidden=!data.artwork;
 $("thumb").innerHTML=drawing(true);
 const edits=Object.keys(data.changes||{});
 $("scenario").hidden=!edits.length;
 $("scenario").innerHTML=edits.length?`<span>What if · ${edits.map(k=>esc(label(k))+" "+esc(display(k,data.changes[k]))).join(" · ")} &nbsp; ${diff(data.total-original.total)} vs. original</span><button id="undo">Reset</button>`:"";
 const p=data.settings;
 $("notice").textContent="";
 $("report").hidden=false;
 $("project").textContent=data.name;
 $("status").textContent=window.savedReport?"Shared estimate · One change at a time":data.example?"Example report":data.incomplete?"Partial estimate":"Design report";
 $("spec").textContent=`${p.width_mm} × ${p.height_mm} mm · ${p.layers} layers · ${data.tier?pretty(data.tier)+" assembly":"PCB only"}`;
 const refused=Object.values(data.refused||{});
 data.price??=data.incomplete||refused.length?null:data.total;      // reports shared before 2026-12-25 don't have it
 $("total").textContent=amount(data);
 $("caption").textContent=refused.length?"JLCPCB doesn't take this order":data.incomplete?"Priced items only":"Estimated total";
 $("each").textContent=`${data.count} ${unit()}${data.count===1?"":"s"} · ${refused.length?"the fees below add up to "+money(data.total):money(data.total/data.count)+" each"}`;
 const saving=!refused.length&&data.switches.filter(s=>!s.optional&&s.delta>0&&s.options[0].price!==null&&typeof s.current!=="boolean").sort((a,b)=>b.delta-a.delta)[0];
 let text;
 if(data.incomplete)text=`Missing prices for ${esc(data.missing_prices.join(", "))}. The full subtotal still includes placement fees. ${data.available_assembly?"Cost breakdown also shows the price without those placements.":"Add unit_price to the BOM to complete the estimate."}`;
 else if(window.savedReport&&edits.length){text="Saved report · One change at a time. Reset to try a different feature."}
 else if(saving){
  const alt=saving.options[0];
  const feature=saving.key==="finish"?display(saving.key,saving.current):label(saving.key)+" ("+display(saving.key,saving.current)+")";
  text=`<b>${esc(feature)} adds ${money(saving.delta)}</b> vs. ${esc(display(saving.key,alt.value))} for this order. Alternative total ${money(alt.total)}. <button id="why">Change ↗</button>`;
 }else text=`The largest charge is ${esc(categories().sort((a,b)=>b.amount-a.amount)[0]?.name.toLowerCase()||"unavailable")}. <button id="why">View fees ↗</button>`;
 const missing=data.not_in_library||[];
 if(missing.length)text=`<b>${esc(missing.join(", "))} not in JLC's assembly library</b> according to JLCSearch. JLC may refuse to place ${missing.length>1?"them":"it"}, even with stock shown. Check the order form before relying on this total. ${text}`;
 if(refused.length)text=`<b>${esc(refused.join(" "))}</b> ${text}`;
 $("insight").classList.toggle("alert",data.incomplete||missing.length>0||refused.length>0);
 $("insight").innerHTML=`<svg width="19" height="19" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.65" aria-hidden="true"><path d="M10 0v20M0 10h20M3 3l14 14M3 17 17 3"/></svg><div>${text}</div>`;
 if($("why"))$("why").onclick=()=>saving?focusOption(saving.key):showView("fees");
 $("notes").innerHTML=data.warnings.length?`<details><summary>Assumptions and notes · ${data.warnings.length}</summary>${data.warnings.map(n=>`<p>${esc(n)}</p>`).join("")}</details>`:"";
 $("share").disabled=false;
 $("json").disabled=false;
 $("export").disabled=false;
 showView(update&&!(window.savedReport&&edits.length&&active==="scale")?active:"fees");
}
document.querySelectorAll("[data-view]").forEach(btn=>btn.onclick=()=>showView(btn.dataset.view));
$("export").onclick=()=>{
 const rows=[["Board",report.name,report.status,report.status==="refused"?"No price":report.total],["Feature","Selected now","Alternative","Change to order total"]];
 for(const s of report.switches)for(const r of s.options)rows.push([label(s.key),display(s.key,s.current),display(s.key,r.value),r.change]);
 for(const c of categories())for(const l of c.items)rows.push([c.name,l.label,l.note,l.amount]);
 rows.push(["Component","Description","References","Per board","Extra","Bought","Unit price","Cost","Source"]);
 for(const l of report.parts)rows.push([l.part,l.desc,l.refs.join(" "),l.per_board,l.buy-l.per_board*report.count,l.buy,l.price_from==="none"?"":l.unit,l.price_from==="none"?"Unpriced":l.cost,l.price_from]);
 if(report.available_assembly){
  rows.push(["Order option","USD"],["Full assembly",report.full_assembly.total??"No price"],
   ["Excluding shortages and unpriced parts",report.available_assembly.total??"No price"],["Bare PCB",report.bare_pcb.total??"No price"],
   ["Hand solder","References","Quantity","Reasons"]);
  for(const p of report.available_assembly.hand_solder)rows.push([p.part,p.refs.join(" "),p.quantity,p.reasons.join(", ")]);
 }
 for(const w of report.warnings)rows.push(["Note",w]);
 const csv=rows.map(row=>row.map(v=>'"'+(typeof v==="string"?v.replace(/^[\s]*[=+@-]/,"'$&"):String(v)).replaceAll('"','""')+'"').join(",")).join("\r\n");
 const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([csv],{type:"text/csv"}));a.download="trace.csv";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000);
};
async function request(data,method="report"){
 if(window.browserQuote)return window.browserQuote(method,data);
 const response=await fetch(method,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
 const result=await response.json();
 if(!response.ok)throw Error(result.error);
 return result;
}
let picked=[];
function groupFiles(){
 const groups=new Map();
 const catalog=picked.find(p=>p.key==="catalog")?.records;
 const multiple=picked.some(({key},i)=>picked.slice(0,i).some(f=>f.key===key));
 if(multiple&&!window.jlcq)throw Error("Use one design at a time in the local app.");
 for(const {file,key} of picked){
  if(key==="catalog")continue;
  const stem=file.name.replace(/\.[^.]+$/,"").replace(/[-_ .](gerbers?|bom|cpl|pos|positions|placements|pick.?and.?place)$/i,"");
  const id=multiple?stem.toLowerCase():"single";
  if(!groups.has(id))groups.set(id,{files:{},catalog,name:stem,lookupParts:$("lookup")?.checked||false});
  const group=groups.get(id);
  if(group.files[key])throw Error("Duplicate "+key+" file for "+stem);
  group.files[key]=file;
  if(key==="gerbers"||key==="design")group.name=stem;
 }
 for(const group of groups.values()){
  if(!group.files.design&&!group.files.gerbers)throw Error("Include a board for "+group.name+". Use matching names such as left-gerbers.zip and left-bom.csv.");
 }
 return [...groups.values()];
}
function batchMenu(designs,results){
 $("batch").innerHTML=results.map((r,i)=>`<button data-board="${i}" ${r.status==="error"?"disabled":""}>${esc(r.name||designs[i].name)} · ${r.error?esc(r.error):(r.status==="partial"?"Partial ":"")+amount(r)}</button>`).join("");
 $("batch").querySelectorAll("button").forEach(b=>b.onclick=async()=>{
  try{render(await request(designs[+b.dataset.board]))}catch(e){$("notice").textContent=e.message}
 });
}
window.jlcqFiles=()=>{
 if(!picked.length||!$("dialog").open)return;
 const groups=groupFiles();
 if(groups.length!==1)throw Error("Use Create report for multiple selected boards.");
 return groups[0];
};
window.jlcqShow=(result,update=false)=>{
 if(!update)batchMenu([],[]);
 render(update?{...result,artwork:original.artwork,id:original.id}:result,update);
 if($("dialog").open){$("dialog").close();picked=[];choose([])}
};
window.jlcqCurrent=()=>report;
$("json").onclick=()=>{
 const a=document.createElement("a");
 a.href=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:"application/json"}));
 a.download="trace.json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000);
};
async function choose(files){
 try{
  for(const file of files){
   let key,records;
   if(window.jlcq&&/\.json$/i.test(file.name)){
    key="catalog";
    const parsed=JSON.parse(await file.text());
    records=parsed.catalog||parsed;
    if(!Object.keys(records).some(code=>/^C[0-9]+$/.test(code)))throw Error("Use a parts catalog JSON keyed by LCSC number.");
    picked=picked.filter(p=>p.key!=="catalog");
   }else if(/\.zip$/i.test(file.name))key="gerbers";
   else if(/\.kicad_pcb$/i.test(file.name))key="design";
   else if(/\.csv$/i.test(file.name)){
    const header=(await file.slice(0,2048).text()).split(/\r?\n/)[0];
    key=/mid[ _-]?x|pos[ _-]?x|center[ _-]?x|rotation/i.test(header)?"cpl":"bom";
   }else throw Error("Use a ZIP, KiCad board or CSV.");
   picked=picked.filter(p=>p.file.name!==file.name);
   picked.push({key,file,records});
  }
  $("picked").innerHTML=picked.map(({key,file},i)=>`<div class="flex"><span>${key.toUpperCase()} · ${esc(file.name)}</span><button type="button" data-remove="${i}" aria-label="Remove ${key}">×</button></div>`).join("");
  $("picked").querySelectorAll("button").forEach(btn=>btn.onclick=()=>{picked.splice(+btn.dataset.remove,1);choose([])});
  $("fileerror").textContent="";
 }catch(e){$("fileerror").textContent=e.message}
}
$("import").onclick=()=>$("dialog").showModal();
$("close").onclick=()=>$("dialog").close();
$("picker").onchange=e=>{choose([...e.target.files]);e.target.value=""};
$("drop").ondragover=e=>e.preventDefault();
$("drop").ondrop=e=>{e.preventDefault();choose([...e.dataTransfer.files])};
$("files").onsubmit=async event=>{
 event.preventDefault();$("load").disabled=true;$("load").textContent="Reading design…";
 try{
  const designs=groupFiles();
  if(!designs.length)throw Error("Choose a design first.");
  if(designs.length>1){
   const results=await window.jlcq.batch(designs);
   if(results.every(r=>r.status==="error"))throw Error(results.map(r=>r.error).join(" · "));
   batchMenu(designs,results);
  }else{
   const design=designs[0];
   if(!window.jlcq){
    for(const [key,file] of Object.entries(design.files)){
     design.files[key]=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(",")[1]);reader.onerror=()=>reject(reader.error);reader.readAsDataURL(file)});
    }
   }
   window.jlcqShow(await request(design));
  }
  if(location.hash)history.replaceState(null,"",location.pathname);
 }catch(e){$("fileerror").textContent=e.message}
 finally{$("load").disabled=false;$("load").textContent="Create report ↗"}
};
if(window.jlcqReview){
 $("share").hidden=false;
 $("share").onclick=async()=>{
  const dialog=$("sharing"), message=$("shareStatus"), copy=$("copyLink"), file=$("saveReview");
  copy.disabled=file.disabled=true;
  message.textContent="Preparing the current quote…";
  dialog.showModal();
  try{
   const saved=await window.jlcqReview();
   message.textContent=saved.url?"If your messaging app trims long links, send the HTML file.":"This board is too large for a reliable link. Send the interactive HTML file.";
   copy.disabled=!saved.url;
   file.disabled=false;
   copy.onclick=async()=>{
    try{await navigator.clipboard.writeText(saved.url);message.textContent="Link copied."}
    catch{message.textContent="Clipboard access failed. Download the HTML file instead."}
   };
   file.onclick=()=>saved.download().catch(e=>message.textContent=e.message);
  }catch(e){message.textContent=e.message}
 };
}
if(window.savedReport){
 $("import").hidden=$("prints").hidden=true;
 render(window.savedReport);
}else{
 $("notice").textContent="Loading the pricing engine…";
 $("import").disabled=true;
 const id=new URLSearchParams(location.hash.slice(1)).get("review");
 const initial=id&&!window.browserQuote?request({id},"review"):request({example:true});
 initial.then(render).catch(e=>$("notice").textContent=e.message).finally(()=>$("import").disabled=false);
}
