/* Proof, review and file panes for CodeMap. */
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const isUrl = s => /^https?:\/\//i.test(String(s || ""));
const IMG = /\.(png|jpe?g|webp|gif)$/i;
const VID = /\.(mp4|m4v|mov|webm)$/i;   /* a screen recording (clip) of the change */

const TEXT = /\.(log|txt|out|check|md|json|jsonl|xml|tap)$/i;
/* the server serves a proof file from the record's repo or the estate proof folder */
const proofUrl = (src, ref) => isUrl(ref) ? ref
  : "/api/changes/proof?repo=" + encodeURIComponent(src.repo) + "&path=" + encodeURIComponent(ref);
/* a small picture (480 or 960 wide JPEG, a clip's first frame) for the card
   face and the Proof tab; the full file loads only when it is opened. The
   full-size files made the page take a minute to settle (2026-11-06). */
const thumbUrl = (src, ref, w) => isUrl(ref) ? ref
  : "/api/changes/thumb?repo=" + encodeURIComponent(src.repo) + "&path=" + encodeURIComponent(ref) + "&w=" + w;
const isDrawing = item => item.kind === "diagram" && IMG.test(item.ref);   /* the change's drawing: payload and hops */
const isShot = item => IMG.test(item.ref) && !isDrawing(item);
const isClip = item => VID.test(item.ref);
const isMedia = item => isDrawing(item) || isShot(item) || isClip(item);

function proofRef(item, src){
  const ref = item.ref, url = proofUrl(src, ref);
  if (isShot(item) || isDrawing(item))
    return '<code>'+esc(ref)+'</code><img class="shot" loading="lazy" data-zoom data-zoom-src="'+esc(url)+'" alt="'+esc(item.note)+'" src="'+esc(thumbUrl(src, ref, 960))+'" data-ref="'+esc(ref)+'" data-repo="'+esc(src.repo)+'" data-file="'+esc(src.file)+'" data-note="'+esc(item.note)+'" onerror="this.remove()">';
  if (isClip(item))
    return '<code>'+esc(ref)+'</code><video class="shot" controls playsinline preload="none" poster="'+esc(thumbUrl(src, ref, 960))+'" src="'+esc(url)+'" onerror="clipFailed(this)"></video>';
  if (isUrl(ref)) return '<a href="'+esc(ref)+'" target="_blank" rel="noopener">'+esc(ref)+'</a>';
  if (TEXT.test(ref))
    return '<code>'+esc(ref)+'</code><details class="log" data-src="'+esc(url)+'"><summary>Show the output</summary><pre class="log-body">Loading…</pre></details>';
  return '<code>'+esc(ref)+'</code>';
}


function paneProof(r){
  const p = r.proof;
  return '<div class="note">Evidence rule met: '+esc(p.evidence_rule)+
         (p.evidence_page ? ' <small>('+esc(p.evidence_page)+')</small>' : '')+'</div>' +
    p.items.map(i => '<div class="row"><span class="k">'+esc(i.kind.replace(/_/g," "))+'</span>' +
      '<span class="v">'+esc(i.note)+'<small>'+proofRef(i, r._source)+'</small></span></div>').join("");
}
function paneReview(r){
  const v = r.review;
  const head = '<div class="note">'+esc(v.reviewer)+(v.skill ? ' · skill '+esc(v.skill) : '')+
    ' · verdict <b>'+esc(v.verdict.replace(/_/g," "))+'</b>'+
    (v.report ? ' · <small>'+(isUrl(v.report) ? '<a href="'+esc(v.report)+'">report</a>' : esc(v.report))+'</small>' : '')+'</div>';
  if (!v.findings.length) return head + '<div class="note">No findings.</div>';
  return head + v.findings.map(f => '<div class="row"><span class="k"><span class="sev" data-v="'+esc(f.severity)+'">'+
      esc(f.severity)+'</span> · '+esc(f.state)+'</span><span class="v">'+esc(f.summary)+
      (f.resolution ? '<small>'+esc(f.resolution)+'</small>' : '')+'</span></div>').join("");
}
/* a row outside the checkout (a shared skill, EST-283) shows, with no diff
   button: same rule as map_model.in_checkout on the server */
const inCheckout = p => typeof p === "string" && p !== "" && !p.includes("\0") && !/^[\/:~]/.test(p) &&
  !p.split("/").some(s => s === "" || s === "." || s === "..");

function paneFiles(r){
  return r.files.map(f => '<div class="row"><span class="k">'+esc(f.path)+
    (f.change ? ' <small>'+esc(f.change)+'</small>' : '')+
    '</span><span class="v">'+esc(f.reason)+'</span></div>').join("");
}

/* a clip that cannot load: drop its thumbnail (as a broken screenshot is
   dropped), and say so in the Proof tab instead of a dead black player */
function clipFailed(v){
  const thumb = v.closest(".thumb");
  if (thumb) { thumb.remove(); return; }
  const note = document.createElement("div"); note.className = "note";
  note.textContent = "Could not play this clip (the file is missing or not a video this view can play).";
  v.replaceWith(note);
}
