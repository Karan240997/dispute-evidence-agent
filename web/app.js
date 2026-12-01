"use strict";
const $ = id => document.getElementById(id);
let cases, latest, call = 0, savedCall = 0;
let revisions = [];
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
  ++savedCall;
  $("revision-panel").hidden = true;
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

function changedRecords(before, after) {
  const changes = [];
  for (const tool of ["history", "payments", "policies"]) {
    const previous = new Map((before[tool] || []).map(r => [r.id, r]));
    const current = new Map((after[tool] || []).map(r => [r.id, r]));
    for (const id of new Set([...previous.keys(), ...current.keys()])) {
      if (!previous.has(id)) changes.push(tool + " · added " + id);
      else if (!current.has(id)) changes.push(tool + " · removed " + id);
      else {
        const oldRow = previous.get(id), newRow = current.get(id);
        for (const field of new Set([...Object.keys(oldRow), ...Object.keys(newRow)])) {
          if (JSON.stringify(oldRow[field]) !== JSON.stringify(newRow[field]))
            changes.push(id + " · " + field + " · " + JSON.stringify(oldRow[field]) + " → " + JSON.stringify(newRow[field]));
        }
      }
    }
  }
  for (const field of ["filing", "cutoff", "expected_payment_id"])
    if (before[field] !== after[field]) changes.push(field + " · " + before[field] + " → " + after[field]);
  return changes;
}
async function showRevision() {
  const seq = ++savedCall, caseId = $("case").value;
  const item = revisions.find(r => r.revision === $("revision").value);
  if (!item) return;
  const fetchSaved = revision => request("/api/saved?" + new URLSearchParams({case:caseId, revision}));
  try {
    const [current, previous] = await Promise.all([
      fetchSaved(item.revision), item.parent ? fetchSaved(item.parent) : Promise.resolve(null)
    ]);
    if (seq !== savedCall) return;
    const target = $("revision-changes");
    target.replaceChildren();
    const superseded = revisions.some(r => r.parent === item.revision);
    const receipt = item.acknowledged_by ? "Acknowledged by " + item.acknowledged_by
      : (superseded ? "No acknowledgment recorded" : "Awaiting acknowledgment");
    add(target, "p", (superseded ? "Superseded revision · " : "Current revision · ") + receipt);
    add(target, "p", "Trace SHA-256 · " + item.trace_sha256, "trace-digest");
    if (previous) {
      add(target, "h3", "Evidence changes from " + item.parent);
      const list = add(target, "ul", "");
      changedRecords(previous, current).forEach(change => add(list, "li", change));
    } else add(target, "p", "Original saved handoff");
    $("handoff").textContent = JSON.stringify(current, null, 2);
  } catch (err) {
    if (seq === savedCall) $("handoff").textContent = err.message;
  }
}
$("revision").addEventListener("change", showRevision);
$("saved").addEventListener("click", async () => {
  const seq = ++savedCall, caseId = $("case").value;
  $("revision-panel").hidden = true;
  $("handoff").textContent = "Loading saved handoff…";
  try {
    const list = await request("/api/revisions?" + new URLSearchParams({case:caseId}));
    if (seq !== savedCall) return;
    revisions = list;
    $("revision").replaceChildren();
    if (!list.length) { $("handoff").textContent = "No saved review for this assignment."; return; }
    list.forEach(r => option($("revision"), r.revision, r.revision + " · " + r.status));
    const parents = new Set(list.map(r => r.parent));
    const tip = list.find(r => r.parent && !parents.has(r.revision));
    $("revision").value = tip ? tip.revision : list[0].revision;
    $("revision-panel").hidden = false;
    await showRevision();
  } catch (err) {
    if (seq === savedCall) $("handoff").textContent = err.message;
  }
});
