const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
let jobs = [];
let filter = "all";
const tokenKey = "jobmate_access_token";
const token = () => sessionStorage.getItem(tokenKey) || "";
const headers = () => ({ "Content-Type":"application/json", "Authorization":"Bearer "+token() });
function toast(msg){const t=$("#toast");t.textContent=msg;t.classList.add("show");setTimeout(()=>t.classList.remove("show"),2600)}
function go(view){$$(".view").forEach(v=>v.classList.toggle("active",v.id==="view-"+view));$$(".nav").forEach(n=>n.classList.toggle("active",n.dataset.view===view));$("#sidebar").classList.remove("open");if(view==="tracker"||view==="home")loadJobs()}
$$(".nav").forEach(n=>n.addEventListener("click",()=>go(n.dataset.view)));
$$("[data-go]").forEach(b=>b.addEventListener("click",()=>go(b.dataset.go)));
$("#hamburger").onclick=()=>$("#sidebar").classList.toggle("open");
$("#save-token").onclick=()=>{sessionStorage.setItem(tokenKey,$("#token-input").value.trim());$("#token-status").textContent="Saved for this browser session.";loadJobs()};
$("#token-input").value=token();
async function api(url,opts={}){const res=await fetch(url,{...opts,headers:{...headers(),...(opts.headers||{})}});let data={};try{data=await res.json()}catch{}if(!res.ok)throw new Error(data.detail||"Request failed");return data}
function esc(s){return String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]))}
function jobCard(j){const good=j.meets_hard_filters;return `<article class="job-card"><div class="job-top"><div><h3>${esc(j.title)}</h3><div class="company">${esc(j.company)} · ${esc(j.location)}</div></div><span class="pill ${good?'good':'warn'}">${good?'Meets stated filters':'Needs verification'}</span></div><div class="job-meta"><span>💰 ${esc(j.salary||"Pay not listed")}</span><span>📍 Nigeria: ${esc(j.nigeria_eligible||"Unverified")}</span><span>✦ Fit estimate: ${esc(j.fit_score)}/100</span><span>Deadline: ${esc(j.deadline||"Not listed")}</span></div><p class="job-summary">${esc(j.fit_summary||"Review the original posting and compare its requirements with your evidence.")}</p><div class="job-actions"><button class="outline blue-outline" onclick="details(${j.id})">Review details</button><button class="outline" onclick="pursue(${j.id})">＋ Pursue role</button><a class="outline" href="${esc(j.source_url)}" target="_blank" rel="noreferrer">Original posting ↗</a></div></article>`}
function renderJobs(){const recent=jobs.slice(0,3);$("#recent-jobs").innerHTML=recent.length?recent.map(jobCard).join(""):`<div class="empty-state"><div class="empty-icon">⌕</div><b>Your next opportunity is waiting</b><p>Search current international roles that accept applicants in Nigeria.</p><button class="primary" onclick="go('discover')">Start searching</button></div>`;$("#stat-total").textContent=jobs.length;$("#stat-pursued").textContent=jobs.filter(j=>["Pursued","Verified"].includes(j.status)).length;$("#stat-qualified").textContent=jobs.filter(j=>j.meets_hard_filters).length;const tracked=jobs.filter(j=>filter==="all"||j.status===filter);$("#tracker-list").innerHTML=tracked.length?tracked.map(jobCard).join(""):`<div class="empty-state compact">No roles in this view yet.</div>`}
async function loadJobs(){if(!token()){return}try{jobs=await api("/api/jobs");renderJobs()}catch(e){toast(e.message)}}
$("#search-btn").onclick=async()=>{if(!token()){toast("Add your workspace token in Settings first.");go("settings");return}const btn=$("#search-btn");btn.disabled=true;btn.textContent="Searching current postings…";$("#search-message").className="message";$("#search-message").textContent="Checking live job listings and comparing role requirements. This can take a little while.";try{const result=await api("/api/search",{method:"POST",body:JSON.stringify({query:$("#query").value,domains:$("#domains").value.split(",").map(x=>x.trim()).filter(Boolean)})});jobs=result.jobs;renderJobs();$("#result-count").textContent=`${result.found} found · ${result.added} new`;$("#search-message").className="message success";$("#search-message").textContent=`Search complete. ${result.found} candidate listings found; ${result.added} new records added. Open each original posting to verify it.`;$("#search-results").innerHTML=jobs.slice(0,15).map(jobCard).join("")||`<div class="empty-state compact">No roles returned. Try broader keywords.</div>`}catch(e){$("#search-message").className="message error";$("#search-message").textContent=e.message}finally{btn.disabled=false;btn.innerHTML='Search opportunities <b>⌕</b>'}};
async function pursue(id){if(!confirm("Add this opportunity to your pursued-job tracker? This does not submit an application."))return;try{await api(`/api/jobs/${id}/pursue`,{method:"POST"});toast("Added to your pursued jobs.");await loadJobs()}catch(e){toast(e.message)}}
window.pursue=pursue;
window.details=(id)=>{const j=jobs.find(x=>x.id===id);if(!j)return;$("#modal-content").innerHTML=`<div class="eyebrow">ROLE REVIEW · JOB #${j.id}</div><h2>${esc(j.title)}</h2><p><b>${esc(j.company)}</b> · ${esc(j.location)}</p><div class="job-meta"><span>${esc(j.salary||"Pay not listed")}</span><span>Nigeria eligibility: ${esc(j.nigeria_eligible)}</span><span>Fit estimate: ${esc(j.fit_score)}/100</span></div><h3>Why it may match</h3><p>${esc(j.fit_summary)}</p><h3>Requirements</h3><ul>${(j.requirements||[]).map(x=>`<li>${esc(x)}</li>`).join("")}</ul><h3>Potential evidence</h3><ul>${(j.evidence||[]).map(x=>`<li>${esc(x.requirement)} — ${esc(x.profile_evidence)}</li>`).join("")||"<li>No mapped evidence supplied.</li>"}</ul><h3>Gaps to address</h3><ul>${(j.gaps||[]).map(x=>`<li>${esc(x)}</li>`).join("")||"<li>Review CV evidence against the full description.</li>"}</ul><div class="notice warning"><b>Before you pursue</b><p>Re-open the employer's source. Confirm employer, role, Nigeria eligibility, compensation, deadline and application method. Search snippets and AI fit scores are not proof.</p></div><p><a href="${esc(j.source_url)}" target="_blank" rel="noreferrer">Open original source ↗</a> · <a href="${esc(j.application_url)}" target="_blank" rel="noreferrer">Application page ↗</a></p><button class="primary" onclick="pursue(${j.id});closeModal()">Pursue this role</button>`;$("#modal").classList.remove("hidden")};
function closeModal(){$("#modal").classList.add("hidden")}$("#modal-close").onclick=closeModal;$("#modal").onclick=e=>{if(e.target.id==="modal")closeModal()};
$$(".filter").forEach(b=>b.onclick=()=>{$$(".filter").forEach(x=>x.classList.remove("active"));b.classList.add("active");filter=b.dataset.filter;renderJobs()});
if("serviceWorker" in navigator)window.addEventListener("load",()=>navigator.serviceWorker.register("/sw.js").catch(()=>{}));
loadJobs();


// Mobile hybrid navigation and the friendly in-app navigation helper.
function syncMobileNav(view){
  $$(".mobile-nav-item").forEach(n=>n.classList.toggle("active",n.dataset.view===view));
}
const originalGo = go;
go = function(view){ originalGo(view); syncMobileNav(view); };
$$(".mobile-nav-item").forEach(n=>n.addEventListener("click",()=>go(n.dataset.view)));
const matePanel=$("#mate-panel");
$("#mate-launcher").addEventListener("click",()=>matePanel.classList.toggle("hidden"));
$("#mate-close").addEventListener("click",()=>matePanel.classList.add("hidden"));
$$("[data-mate-go]").forEach(b=>b.addEventListener("click",()=>{
  go(b.dataset.mateGo);
  matePanel.classList.add("hidden");
}));
