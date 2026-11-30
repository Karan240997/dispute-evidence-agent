"use strict";
const $ = id => document.getElementById(id);
let cases, latest, call = 0;
const add = (parent, name, content, cls) => {
  const e = document.createElement(name);
  e.textContent = content;
  if (cls) e.className = cls;
  parent.append(e);
  return e;
};
async function request(url) {
  const r = await fetch(url);
  const data = await r.json();
  if (!r.ok) throw Error(data.error || "Request failed.");
  return data;
}
function option(parent,value,label) { add(parent,"option",label).value=value; }
function setCase() {
  $("handoff").textContent="";
  const c = cases.find(c=>c.id===$("case").value);
  $("date").value=c.filing;
  $("date").max=c.as_of;
  $("visibility").replaceChildren();
  option($("visibility"),"","All available records");
  c.docs.forEach(d=>option($("visibility"),d.id,"Hide "+d.kind.replaceAll("_"," ")));
  $("fault").value="none";
}
function render(out) {
  $("draft").replaceChildren();
  $("citations").replaceChildren();
  const a = out.draft;
  add($("draft"),"p",a.status==="draft"?"Ready for analyst review":"Abstain: evidence incomplete","chip");
  add($("draft"),"p","Workflow: "+out.workflow+" · "+out.model,"muted");
  if (out.what_if) add($("draft"),"p","What-if only: the original filing is unchanged.","warning");
  if (a.status==="abstain") add($("draft"),"p",a.reason.replaceAll("_"," "));
  const list = add($("draft"),"ul","");
  for (const c of a.claims) {
    const value = Array.isArray(c.value) ? (c.value[0]/100).toFixed(2)+" "+c.value[1] : c.value;
    add(list,"li",c.type.replaceAll("_"," ")+": "+value+" · "+c.cite.join(", ")+" · effective "+c.policy_effective);
  }
  const cited = new Set(a.claims.flatMap(c=>[...c.cite,c.policy_id]));
  for (const t of out.trace) {
    const title = t.tool+" · attempt "+t.attempt+" · "+t.status;
    add($("citations"),"h3",title);
    for (const r of t.records) {
      const details = (r.available ? " ("+r.available+")" : "") + ": "+r.text;
      add($("citations"),"p",(cited.has(r.id)?"Cited · ":"")+r.id+details);
    }
  }
  $("state").textContent="Case "+out.case_id+" · as of "+out.cutoff+" · analyst owns final disposition";
}
async function replay(e) {
  if (e) e.preventDefault();
  const req=++call;
  $("state").textContent="Replaying…";
  $("draft").replaceChildren();
  $("citations").replaceChildren();
  $("trace").disabled=true;
  try {
    const c=cases.find(x=>x.id===$("case").value);
    const q = new URLSearchParams({case:c.id,fault:$("fault").value,hidden:$("visibility").value});
    if ($("date").value!==c.filing) q.set("filing",$("date").value);
    const out=await request("/api/review?"+q);
    if(req!==call) return;
    latest=out;
    render(out);
    $("trace").disabled=false;
  } catch (err) {
    if(req===call) $("state").textContent=err.message;
  }
}
$("form").addEventListener("submit",replay);
$("case").addEventListener("change",()=>{setCase();replay();});
$("trace").addEventListener("click",()=>{
  const url=URL.createObjectURL(new Blob([JSON.stringify(latest,null,2)],{type:"application/json"}));
  const a=document.createElement("a");a.download=latest.case_id+"-trace.json";a.href=url;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
});
$("scores").addEventListener("click",async()=>{
  $("score").textContent="Evaluating frozen cases…";
  try {$("score").textContent=JSON.stringify(await request("/api/scorecard"),null,2);}
  catch(err) {$("score").textContent=err.message;}
});
request("/api/cases").then(value=>{
  cases=value;
  cases.forEach(c=>option($("case"),c.id,c.id+" · "+c.family));
  setCase();replay();
}).catch(err=>$("state").textContent=err.message);

$("saved").addEventListener("click", async () => {
  const caseId = $("case").value;
  const target = $("handoff");
  target.textContent = "Loading saved handoff…";
  try {
    const saved = await request("/api/saved?" + new URLSearchParams({case:caseId}));
    if ($("case").value === caseId) target.textContent = JSON.stringify(saved, null, 2);
  } catch (err) {
    if ($("case").value === caseId) target.textContent = err.message;
  }
});
