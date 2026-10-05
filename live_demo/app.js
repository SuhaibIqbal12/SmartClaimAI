const transcriptEl = document.querySelector("#transcript");
const notesEl = document.querySelector("#notes");
const pinboardEl = document.querySelector("#pinboard");
const stampEl = document.querySelector("#stamp");
const penEl = document.querySelector("#pen");
const neededListEl = document.querySelector("#neededList");
const teamFeedEl = document.querySelector("#teamFeed");
const readinessEl = document.querySelector("#readiness");
const callStatus = document.querySelector("#callStatus");
const modelLabel = document.querySelector("#modelLabel");
const pageDate = document.querySelector("#pageDate");
const micButton = document.querySelector("#micButton");
const cameraButton = document.querySelector("#cameraButton");
const cameraStage = document.querySelector("#cameraStage");
const cameraPreview = document.querySelector("#cameraPreview");
const frameCanvas = document.querySelector("#frameCanvas");
const newIntakeButton = document.querySelector("#newIntakeButton");
const textForm = document.querySelector("#textForm");
const textInput = document.querySelector("#textInput");
const packetDialog = document.querySelector("#packetDialog");
const packetMarkdownEl = document.querySelector("#packetMarkdown");

const DEFAULT_API_ORIGIN = "http://127.0.0.1:4177";
const API_ORIGIN = window.location.protocol === "file:" ? DEFAULT_API_ORIGIN : window.location.origin;
const WS_ORIGIN = API_ORIGIN.replace(/^http/, "ws");
const FRAME_INTERVAL_MS = 1000;
const FRAME_WIDTH = 512;

if (window.location.protocol === "file:") {
  window.location.replace(`${API_ORIGIN}/index.html`);
}

let liveSocket = null;
let connectionPromise = null;
let generation = 0;
let processing = false;
let micPending = false;
let cameraPending = false;
let resetting = false;
const playbackSources = new Set();
let audioContext = null;
let workletLoaded = false;
let reconnectTimer = null;
let reconnectAttempts = 0;
let intentionalClose = false;
let recoveringConnection = false;
const seenEvents = new Set();
const pendingTyped = new Map();
const serviceNotices = new Map();
let retryTyped = null;
let inputProcessor = null;
let inputSource = null;
let audioStream = null;
let cameraStream = null;
let frameTimer = null;
let isRecording = false;
let nextPlaybackTime = 0;
let sessionId = null;
let state = null;
let writing = false;
const seenNotes = new Set();

const routeLabels = {
  emergency_escalation: ["Escalate to human", "danger"],
  policy_review: ["Policy review", "warning"],
  needs_docs: ["Needs docs", "warning"],
  special_investigation: ["SIU review", "info"],
  ready_for_adjuster: ["Ready for adjuster", "success"],
};

const blockerQuestions = {
  policyholder_name: "Name?",
  policy_number: "Policy number?",
  contact_method: "Best contact?",
  date_of_loss: "When did it happen?",
  loss_location: "Where?",
  loss_description: "What happened?",
};

const teamLabels = {
  lookup_policy: "Policy desk",
  sync_claim_packet: "Claim writer",
  pin_evidence_photo: "Evidence",
  draw_incident_sketch: "Sketch artist",
  finalize_claim_packet: "Packet review",
};

const emptyState = {
  route: "needs_docs",
  progress: 0,
  fields: {},
  transcript: [],
  events: [],
  tool_activity: [],
  missing_blockers: [],
  documents: [],
  evidence_photos: [],
  camera_notes: [],
  sketch: null,
  policy: null,
  handoff: {},
  packet_markdown: "# Adjuster handoff\n\nNo packet yet.",
};

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function now() {
  return new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function isFilled(field) {
  if (!field || field.status === "missing") return false;
  return !/^(missing:|not captured|not specified|unknown|none)/i.test(String(field.value || "").trim());
}

function shortBlocker(blocker) {
  if (blockerQuestions[blocker]) return blockerQuestions[blocker];
  let text = String(blocker).replace(/\s*\([^)]*\)/g, "").trim();
  if (text.length > 42) text = `${text.slice(0, 40).trim()}...`;
  return text.endsWith("?") ? text : `${text}?`;
}

function setStatus(text, tone = "") {
  callStatus.textContent = text;
  callStatus.className = `pill ${tone}`.trim();
}

function setWriting(next) {
  writing = next;
  penEl.hidden = !next;
}

function setState(nextState) {
  const previous = state || emptyState;
  state = {
    ...emptyState,
    ...nextState,
    tool_activity: nextState.tool_activity ?? previous.tool_activity,
  };
  render();
}

function render() {
  renderTranscript();
  renderNotes();
  renderPinboard();
  renderNeeded();
  renderTeam();
  renderStamp();
  document.querySelector("#downloadPacket").href = sessionId ? `${API_ORIGIN}/api/sessions/${sessionId}/packet` : "#";
  packetMarkdownEl.textContent = state.packet_markdown || emptyState.packet_markdown;
}

function renderTranscript() {
  transcriptEl.innerHTML = (state.transcript || [])
    .filter((turn) => !turn.serviceNotice)
    .map((turn) => {
      const cls = turn.speaker === "Agent" ? "agent" : turn.speaker === "System" ? "system" : "claimant";
      const who = turn.speaker === "Agent" ? "AI" : turn.speaker === "System" ? "!" : "You";
      return `<article class="turn ${cls} ${turn.streaming ? "streaming" : ""}"><span class="who">${who}</span><p>${escapeHtml(turn.text)}</p></article>`;
    })
    .join("");
  transcriptEl.scrollTop = transcriptEl.scrollHeight;
}

function buildNotes() {
  const f = state.fields || {};
  const notes = [];
  const name = isFilled(f.claimant) ? f.claimant.value : "";
  const policy = isFilled(f.policy) ? f.policy.value : "";
  if (name || policy) {
    notes.push({ key: `title:${name}|${policy}`, cls: "title", text: [name, policy].filter(Boolean).join("  ·  ") });
  }
  const record = state.policy;
  if (record) {
    if (record.found) {
      const active = record.status === "active";
      const extras = (record.coverages || []).slice(0, 1).join("");
      notes.push({
        key: `policy:${record.policy_number}:${record.status}`,
        cls: active ? "check" : "flag urgent",
        text: active
          ? `${record.policy_line}, active. ${extras}`
          : `${record.policy_line}, ${record.status}. Human review before anything else.`,
      });
    } else {
      notes.push({ key: `policy:notfound:${record.policy_number}`, cls: "flag urgent", text: `Policy ${record.policy_number || ""} not found, confirm the number.` });
    }
  }
  const when = isFilled(f.date) ? f.date.value : "";
  const where = isFilled(f.location) ? f.location.value : "";
  if (when || where) {
    notes.push({ key: `whenwhere:${when}|${where}`, cls: "", text: [where, when].filter(Boolean).join(", ") });
  }
  if (isFilled(f.incidentTime)) {
    notes.push({ key: `incident-time:${f.incidentTime.value}`, cls: "", text: `Incident time: ${f.incidentTime.value}` });
  }
  if (isFilled(f.description)) {
    notes.push({ key: `desc:${f.description.value}`, cls: "", text: f.description.value });
  }
  if (isFilled(f.damage)) {
    notes.push({ key: `damage:${f.damage.value}`, cls: "", text: `Damage: ${f.damage.value}` });
  }
  if (isFilled(f.injuries)) {
    const urgent = f.injuries.status === "urgent";
    notes.push({ key: `inj:${f.injuries.value}`, cls: urgent ? "flag urgent" : "", text: urgent ? `Injury: ${f.injuries.value}` : f.injuries.value });
  }
  if (isFilled(f.contact)) {
    notes.push({ key: `contact:${f.contact.value}`, cls: "aside", text: `Reach at ${f.contact.value}` });
  }
  if (isFilled(f.photos)) {
    notes.push({ key: `ev:${f.photos.value}`, cls: "aside", text: `Has: ${f.photos.value}` });
  }
  if (isFilled(f.police)) {
    notes.push({ key: `rep:${f.police.value}`, cls: "aside", text: `Report: ${f.police.value}` });
  }
  if (claimantHasSpoken()) {
    const seenQuestions = new Set();
    for (const blocker of state.missing_blockers || []) {
      const question = shortBlocker(blocker);
      const dedupe = question.toLowerCase().replace(/[^a-z]/g, "");
      if (seenQuestions.has(dedupe) || seenQuestions.size >= 3) continue;
      seenQuestions.add(dedupe);
      notes.push({ key: `blank:${blocker}`, cls: "blank", text: question, blank: true });
    }
  }
  if (!notes.length) {
    notes.push({ key: "empty", cls: "aside", text: "Waiting for the claimant. Tap Talk, show the camera, or type below." });
  }
  const notices = [...serviceNotices.values()].map(id =>
    (state.transcript || []).find(turn => turn.id === id)).filter(Boolean);
  if (state.workflow_error || state.updates_paused) {
    notes.push({ key: 'claim-update-pending', cls: 'aside', text: 'Your latest details still need to be added to the claim draft. You can keep typing, then select Retry claim update. This claim has not been submitted.' });
  }
  for (const notice of notices) {
    if ((state.workflow_error || state.updates_paused) && notice.noticeScope === 'claim_update') continue;
    notes.push({ key: notice.id, cls: 'aside', text: notice.text });
  }
  return notes;
}

function claimantHasSpoken() {
  return (state.transcript || []).some((turn) => turn.speaker === "Claimant" && String(turn.text || "").trim());
}

function renderNotes() {
  const notes = buildNotes();
  notesEl.innerHTML = notes
    .map((note) => {
      const fresh = !seenNotes.has(note.key);
      seenNotes.add(note.key);
      return `<div class="note ${note.cls} ${fresh ? "ink-in" : ""}">${escapeHtml(note.text)}${note.blank ? '<span class="blank-line"></span>' : ""}</div>`;
    })
    .join("");
}

function renderPinboard() {
  const photos = state.evidence_photos || [];
  const sketch = state.sketch;
  const cards = photos.map(
    (photo, index) => `
      <figure class="polaroid" style="--tilt: ${index % 2 ? 2 : -2.5}deg" data-key="${escapeHtml(photo.id)}">
        <img src="${photo.data_url}" alt="Camera frame pinned as evidence" />
        <figcaption>${escapeHtml(photo.caption)}</figcaption>
        <span class="tag">${escapeHtml(['failed', 'pending', 'processing'].includes(photo.analysis_status) ? 'Photo captured · review pending' : 'Photo reviewed')} · Authenticity not verified</span>
        ${['failed', 'pending'].includes(photo.analysis_status) ? `<button type="button" data-retry-photo="${escapeHtml(photo.id)}">Retry analysis</button>` : ''}
        <span class="tag ${photo.confirmed ? "" : "unconfirmed"}">${photo.claimant_description ? `Claimant says: ${escapeHtml(photo.claimant_description)} · ` : ""}${photo.confirmed ? "Supported by this image" : ["failed", "pending", "processing"].includes(photo.analysis_status) ? "Claim support has not been assessed yet" : "Claim not confirmed by this image"}</span>
        <span class="tag">Seen on camera ${escapeHtml(photo.captured_at || "")} · ${escapeHtml(photo.evidence_type || "evidence")}</span>
      </figure>`
  );
  if (sketch) {
    cards.push(`
      <figure class="polaroid sketch" style="--tilt: 1.5deg" data-key="sketch-${sketch.version}">
        <img src="${sketch.data_url}" alt="Hand drawn sketch of the incident scene" />
        <figcaption>Does this look right?</figcaption>
        <span class="tag">Sketch ${sketch.version}, drawn from what you described</span>
      </figure>`);
  }
  const currentKeys = pinboardEl.dataset?.signature || '';
  const nextKeys = JSON.stringify([photos.map(p => [p.id, p.analysis_status, p.caption, p.confirmed]), sketch?.version]);
  if (currentKeys !== nextKeys) {
    pinboardEl.innerHTML = cards.join("");
    if (pinboardEl.dataset) pinboardEl.dataset.signature = nextKeys;
  }
}

function renderStamp() {
  const route = state.route;
  const [label, tone] = routeLabels[route] || [route, "warning"];
  stampEl.hidden = !claimantHasSpoken() || writing;
  stampEl.textContent = state.claim_status?.finalized ? 'Packet ready to download' : label;
  if (state.classification_pending && claimantHasSpoken()) stampEl.textContent = 'Draft — update pending';
  if (stampEl.dataset.route !== route) {
    stampEl.dataset.route = route;
    stampEl.className = `stamp ${tone}`;
    stampEl.style.animation = "none";
    void stampEl.offsetWidth;
    stampEl.style.animation = "";
  }
}

function renderNeeded() {
  const items = [];
  const factLabels = { policyholder_name: 'Name', policy_number: 'Policy number', contact_method: 'Contact', date_of_loss: 'Incident date', loss_location: 'Location', loss_description: 'Description', damage: 'Damage details', safety: 'Safety status' };
  for (const [key, fact] of Object.entries(state.completion || {})) {
    if (fact.complete && factLabels[key]) items.push({ text: `${factLabels[key]} — collected`, cls: 'done' });
  }
  for (const blocker of state.missing_blockers || []) {
    items.push({ text: shortBlocker(blocker).replace(/\?$/, ""), cls: "blocker" });
  }
  for (const doc of state.documents || []) {
    items.push({ text: `${doc.item} — ${doc.status || "unknown"}`, cls: doc.already_provided ? "done" : "" });
  }
  neededListEl.innerHTML = items.length
    ? items.map((item) => `<li class="${item.cls}"><span class="tick-box"></span><span>${escapeHtml(item.text)}</span></li>`).join("")
    : `<li class="empty">Nothing yet. The list fills in as the claim team reads the call.</li>`;
  const progress = Number(state.progress || 0);
  readinessEl.textContent = state.classification_pending || state.workflow_error || state.updates_paused ? `${progress}% collected · update pending` : `${progress}% collected`;
  readinessEl.className = `pill ${progress >= 80 ? "" : progress >= 40 ? "warning" : "neutral"}`;
  const retryButton = document.querySelector('#retryUpdate');
  if (retryButton) retryButton.hidden = !state.workflow_error;
}

function renderTeam() {
  const activity = [...(state.tool_activity || [])].slice(-6).reverse();
  teamFeedEl.innerHTML = activity.length
    ? activity
        .map((item) => {
          const phase = item.phase || "running";
          let headline = item.headline || "";
          if (item.name === "sync_claim_packet" && phase === "done" && item.result) {
            const facts = (item.result.open_items || []).length;
            const docs = (item.result.open_documents || []).length;
            headline = `${String(item.result.routing_decision || "").replaceAll("_", " ")}: ${facts} open fact${facts === 1 ? "" : "s"}${docs ? ", documents still needed" : ""}`;
          }
          if (phase === 'error' || phase === 'cancelled') {
            headline = item.name === 'finalize_claim_packet' ? 'Draft needs review before completion' : item.name === 'analyze_damage_photo' ? 'Photo captured; review pending' : 'Not completed yet';
          }
          const meta = phase === "running" ? "working" : item.scheduling === "INTERRUPT" ? "interrupted the agent" : item.duration_ms != null ? `${item.duration_ms} ms` : "";
          return `<li><span class="team-dot ${phase}"></span><span><span class="team-name">${escapeHtml(teamLabels[item.name] || "Claim assistant")}</span> · ${escapeHtml(headline)}</span><span class="team-meta ${item.scheduling === "INTERRUPT" ? "interrupt" : ""}">${escapeHtml(meta)}</span></li>`;
        })
        .join("")
    : `<li class="empty">Policy desk, claim writer, evidence, and sketch artist will show up here as the agent calls them.</li>`;
  setWriting(processing || (state.tool_activity || []).some((item) => item.phase === "running"));
}

function appendSystem(text) {
  showServiceNotice({ message: text }, "request");
}

function customerNotice(message, scope) {
  if (['microphone', 'camera', 'request'].includes(scope)) return message.message;
  if (scope === 'evidence_analysis') return 'Your photo is captured. Its review is pending; select Retry analysis to try again.';
  if (scope === 'connection') return 'Voice is unavailable right now. You can continue by typing or reconnect later.';
  return 'Your latest claim update is pending. You can keep typing and select Retry claim update. Your claim has not been submitted.';
}

function showServiceNotice(message, scope = 'claim_update') {
  const key = `${message.scope || scope}:notice`;
  const id = serviceNotices.get(key) || crypto.randomUUID();
  serviceNotices.set(key, id);
  const transcript = [...(state.transcript || [])];
  const index = transcript.findIndex(turn => turn.id === id);
  const noticeScope = message.scope || scope;
  const turn = { id, speaker: 'System', serviceNotice: true, noticeScope, text: customerNotice(message, noticeScope) };
  if (index < 0) transcript.push(turn); else transcript[index] = turn;
  setState({ ...state, transcript });
}

function mergeTranscript(authoritative, local) {
  const byId = new Map((authoritative || []).map(turn => [turn.id, turn]));
  for (const turn of local || []) {
    if (!byId.has(turn.id)) byId.set(turn.id, turn);
  }
  return [...byId.values()];
}

function applyServerState(nextState) {
  if (nextState.session_id !== sessionId) return;
  if (nextState.sequence != null && state?.sequence != null && nextState.sequence < state.sequence) return;
  for (const turn of nextState.transcript || []) pendingTyped.delete(turn.id);
  if (nextState.claim_status?.updated_in_session && !nextState.workflow_error) {
    for (const [key] of serviceNotices) if (key.startsWith('claim_update:')) serviceNotices.delete(key);
  }
  setState({
    ...nextState,
    transcript: mergeTranscript(nextState.transcript, state?.transcript),
    tool_activity: mergeToolActivity(nextState.tool_activity, state?.tool_activity),
  });
}

function mergeToolActivity(authoritative, local) {
  const finished = new Set(["done", "error", "cancelled"]);
  const byId = new Map();
  for (const item of authoritative || []) byId.set(item.id, item);
  for (const item of local || []) {
    const current = byId.get(item.id);
    if (!current || (finished.has(item.phase) && !finished.has(current.phase))) byId.set(item.id, item);
  }
  return [...byId.values()];
}

function applyToolEvent(message) {
  const { type, ...entry } = message;
  const others = (state.tool_activity || []).filter((item) => item.id !== entry.id);
  setState({ ...state, tool_activity: [...others, entry] });
}

function upsertStreamingTurn(speaker, text, final = false, id = crypto.randomUUID()) {
  if (!String(text || "").trim()) return;
  const transcript = [...(state.transcript || [])];
  const index = transcript.findIndex(turn => turn.id === id);
  if (index >= 0 && transcript[index].streaming === false && !final) return;
  const turn = { id, speaker, text, streaming: !final };
  if (index >= 0) transcript[index] = turn;
  else transcript.push(turn);
  setState({ ...state, transcript });
}

async function api(path, options = {}) {
  const response = await fetch(`${API_ORIGIN}${path}`, { headers: { "Content-Type": "application/json" }, ...options });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof payload.detail === 'string' ? payload.detail : "We couldn't complete that request. Please retry.");
  return payload;
}

function stopPlayback() {
  window.claimAvatar?.interrupt();
  for (const source of playbackSources) { try { source.stop(); } catch (_) {} }
  playbackSources.clear();
  nextPlaybackTime = audioContext?.currentTime || 0;
}

function clearBusy() {
  processing = false;
  state.tool_activity = (state.tool_activity || []).map(item => item.phase === "running" ? { ...item, phase: "cancelled", headline: "Connection ended" } : item);
  render();
}

function disconnectLive() {
  intentionalClose = true;
  clearTimeout(reconnectTimer);
  reconnectTimer = null;
  reconnectAttempts = 0;
  recoveringConnection = false;
  generation += 1;
  micPending = false;
  cameraPending = false;
  const socket = liveSocket;
  liveSocket = null;
  connectionPromise = null;
  stopLiveVoice(false);
  stopCamera();
  stopPlayback();
  window.claimAvatar?.reset();
  if (socket) socket.close();
  if (state) clearBusy();
}

async function createSession(resume = false) {
  if (resetting) return;
  resetting = true;
  newIntakeButton.disabled = true;
  const productClaim = window.location.search?.includes("claim=") ? new URLSearchParams(window.location.search).get("claim") : null;
  const previous = productClaim || sessionId || sessionStorage.getItem("intakeSession");
  disconnectLive();
  const epoch = generation;
  seenEvents.clear();
  serviceNotices.clear();
  pendingTyped.clear();
  retryTyped = null;
  seenNotes.clear();
  setStatus("Connecting", "neutral");
  sessionId = null;
  setState(emptyState);
  pageDate.textContent = `Claim intake notes · ${new Date().toLocaleDateString([], { month: "short", day: "numeric" })}`;
  try {
    let payload;
    if (productClaim) {
      payload = await api(`/api/sessions/${productClaim}`);
      document.querySelector("#packetDisclosure").textContent = "Your acknowledged claim data is saved. This packet has not been submitted to an insurer.";
      document.querySelector("#backToDashboard").hidden = false;
    } else if (resume && previous) {
      try { payload = await api(`/api/sessions/${previous}`); } catch (_) { sessionStorage.removeItem("intakeSession"); }
    } else if (previous) {
      await api(`/api/sessions/${previous}`, { method: "DELETE" }).catch(() => {});
    }
    payload = payload || await api("/api/sessions", { method: "POST" });
    if (epoch !== generation) return;
    sessionId = payload.session_id;
    sessionStorage.setItem("intakeSession", sessionId);
    setState(payload.state);
    const health = await api("/api/health");
    window.claimAvatar?.configure(health.avatar);
    modelLabel.textContent = productClaim ? "Your claims assistant · AI-assisted intake" : `${health.live_model} · sketches by ${health.sketch_model}`;
    setStatus(payload.has_api_key ? "Ready" : productClaim ? "Assistant temporarily unavailable" : "API key required", payload.has_api_key ? "" : "danger");
    textInput.focus();
  } catch (error) {
    setStatus("Backend unavailable", "danger");
    showServiceNotice({scope: "connection"});
  } finally {
    resetting = false;
    newIntakeButton.disabled = false;
  }
}

function connectLive() {
  if (connectionPromise) return connectionPromise;
  if (!sessionId || resetting) return Promise.reject(new Error("Wait for the intake to be ready."));
  intentionalClose = false;
  const epoch = generation;
  let retryBlocked = false;
  const avatarMode = window.claimAvatar?.supported === false ? "&avatar=off" : "";
  window.claimAvatar?.connecting();
  const socket = new WebSocket(`${WS_ORIGIN}/ws/live?session_id=${encodeURIComponent(sessionId)}${avatarMode}`);
  liveSocket = socket;
  connectionPromise = new Promise((resolve, reject) => {
    let ready = false;
    const timeout = setTimeout(() => { reject(new Error("Live connection timed out.")); socket.close(); }, 20000);
    const current = () => epoch === generation && liveSocket === socket;
    socket.onmessage = (event) => {
      if (!current()) return;
      const message = JSON.parse(event.data);
      if (message.session_id !== sessionId) return;
      if (message.event_id) {
        if (seenEvents.has(message.event_id)) return;
        seenEvents.add(message.event_id);
        if (seenEvents.size > 2000) seenEvents.delete(seenEvents.values().next().value);
      }
      if (message.type === "ready") {
        ready = true;
        recoveringConnection = false;
        clearTimeout(timeout);
        setStatus("Live", "");
        // The preceding server snapshot acknowledges accepted IDs. Resend only
        // unacknowledged text using the same IDs, so the server can deduplicate.
        for (const [id, text] of pendingTyped) socket.send(JSON.stringify({ type: 'text', text, id }));
        api(`/api/sessions/${sessionId}`).then(payload => {
          if (current()) applyServerState(payload.state);
        }).catch(() => {});
        resolve();
      } else if (message.type === "session") {
        window.claimAvatar?.configure(message.avatar);
        modelLabel.textContent = window.location.search?.includes("claim=") ? "Your claims assistant · AI-assisted intake" : `${message.model} · sketches by ${message.sketch_model}`;
      } else if (message.type === "processing") {
        processing = message.active;
        render();
      } else if (message.type === "transcript") {
        if (message.final && message.speaker === 'Claimant') pendingTyped.delete(message.id);
        upsertStreamingTurn(message.speaker, message.text, message.final, message.id);
      } else if (message.type === "tool") {
        applyToolEvent(message);
      } else if (message.type === "audio") {
        playPcm24(message.data);
      } else if (message.type === "avatar_video") {
        window.claimAvatar?.append(message.data);
      } else if (message.type === "turn_complete") {
        window.claimAvatar?.finishTurn();
      } else if (message.type === "state") {
        applyServerState(message.state);
      } else if (message.type === "interrupted") {
        stopPlayback();
      } else if (message.type === "error") {
        processing = false;
        if (message.scope === 'connection' && ['provider_quota', 'provider_access', 'provider_model', 'provider_request'].includes(message.code)) retryBlocked = true;
        showServiceNotice(message);
        if (!ready) { reject(new Error(message.message)); socket.close(); }
      }
    };
    socket.onerror = () => { clearTimeout(timeout); reject(new Error("Live connection failed.")); socket.close(); };
    socket.onclose = () => {
      clearTimeout(timeout);
      if (!ready) reject(new Error("Live connection ended before it was ready."));
      if (!current()) return;
      liveSocket = null;
      connectionPromise = null;
      generation += 1;
      micPending = false; cameraPending = false;
      stopLiveVoice(false);
      stopCamera();
      stopPlayback();
      window.claimAvatar?.reset();
      clearBusy();
      setStatus("Connection interrupted — reconnect to continue", "warning");
      if ((ready || recoveringConnection) && !intentionalClose && !retryBlocked && reconnectAttempts < 3) {
        recoveringConnection = true;
        const attempt = ++reconnectAttempts;
        const reconnectEpoch = generation;
        setStatus("Connection interrupted — reconnecting", "warning");
        reconnectTimer = setTimeout(async () => {
          if (reconnectEpoch !== generation || intentionalClose) return;
          try { await connectLive(); } catch (_) { setStatus("Please reconnect to continue", "warning"); }
        }, 1000 * attempt);
      }
    };
  });
  return connectionPromise;
}

async function unlockAudio() {
  if (window.AudioContext) {
    audioContext = audioContext || new AudioContext();
    await audioContext.resume();
  }
}

async function sendClaimantTurn(text) {
  const epoch = generation;
  const requestedSession = sessionId;
  let turnId;
  try {
    stopPlayback();
    await unlockAudio();
    await connectLive();
    if (epoch !== generation) {
      if (requestedSession === sessionId) textInput.value = text;
      return;
    }
    const id = retryTyped?.text === text ? retryTyped.id : crypto.randomUUID();
    turnId = id;
    retryTyped = null;
    pendingTyped.set(id, text);
    liveSocket.send(JSON.stringify({ type: "text", text, id }));
    upsertStreamingTurn("Claimant", text, true, id);
    processing = true;
    render();
  } catch (error) {
    if (requestedSession !== sessionId) return;
    if (turnId) retryTyped = { id: turnId, text };
    // Conversation transport and structured extraction are separate services.
    // Record a typed turn through HTTP when Live cannot establish a connection.
    try {
      const id = turnId || retryTyped?.id || crypto.randomUUID();
      // Retain the identifier before sending: the server may accept a request
      // even when its response never reaches the browser.
      retryTyped = { id, text };
      const payload = await api('/api/messages', { method: 'POST', body: JSON.stringify({ session_id: requestedSession, text, id }) });
      if (requestedSession !== sessionId) return;
      if (payload.state?.session_id !== sessionId) throw new Error('Invalid intake response');
      pendingTyped.delete(id);
      retryTyped = null;
      applyServerState(payload.state);
      processing = false;
      render();
      setStatus('Text mode', 'neutral');
      if (payload.error) showServiceNotice({ message: payload.error, code: payload.state?.workflow_error?.code });
      return;
    } catch (_) {
      if (requestedSession !== sessionId) return;
      textInput.value = text;
      appendSystem("We couldn't connect. Your message is back in the input; send it again to retry.");
      processing = false;
      render();
    }
  }
}

async function startLiveVoice() {
  if (micPending || isRecording) return;
  const epoch = generation;
  if (!navigator.mediaDevices?.getUserMedia || !window.AudioContext) {
    showServiceNotice({code: "microphone_unsupported", message: "Voice is not available in this browser. Please continue by typing."}, "microphone");
    return;
  }
  try {
    micPending = true;
    await unlockAudio();
    await connectLive();
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    if (epoch !== generation || !liveSocket || liveSocket.readyState !== WebSocket.OPEN) { stream.getTracks().forEach(track => track.stop()); return; }
    audioStream = stream;
    stream.getAudioTracks?.().forEach(track => track.addEventListener('ended', () => {
      if (epoch !== generation || audioStream !== stream) return;
      stopLiveVoice(false);
      showServiceNotice({code: "microphone_disconnected", message: "Your microphone disconnected. Reconnect it or continue by typing."}, "microphone");
    }, { once: true }));
    audioContext = audioContext || new AudioContext();
    await audioContext.resume();
    inputSource = audioContext.createMediaStreamSource(audioStream);
    if (!audioContext.audioWorklet || !window.AudioWorkletNode) {
      throw new Error("AudioWorkletUnavailable");
    }
    if (!workletLoaded) {
      await audioContext.audioWorklet.addModule(`${API_ORIGIN}/pcm-worklet.js`);
      workletLoaded = true;
    }
    if (epoch !== generation) return;
    if (!liveSocket || liveSocket.readyState !== WebSocket.OPEN) { stopLiveVoice(false); return; }
    inputProcessor = new AudioWorkletNode(audioContext, 'claim-pcm-capture', {
      numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1],
    });
    inputProcessor.port.onmessage = event => {
      if (epoch !== generation || !isRecording || !liveSocket || liveSocket.readyState !== WebSocket.OPEN || liveSocket.bufferedAmount > 256000) return;
      liveSocket.send(JSON.stringify({ type: "audio", data: arrayBufferToBase64(event.data) }));
    };
    inputSource.connect(inputProcessor);
    inputProcessor.connect(audioContext.destination);
    for (const [key] of serviceNotices) if (key.startsWith('microphone:')) serviceNotices.delete(key);
    renderNotes();
    isRecording = true;
    micButton.classList.add("active");
    micButton.querySelector(".round-label").textContent = "Listening";
    setStatus("Live, listening", "");
  } catch (error) {
    if (epoch !== generation) return;
    const denied = error.name === "NotAllowedError" || /denied|permission/i.test(error.message);
    const missing = error.name === 'NotFoundError';
    const unsupported = error.message === 'AudioWorkletUnavailable';
    showServiceNotice({code: denied ? 'microphone_permission' : missing ? 'microphone_missing' : unsupported ? 'microphone_unsupported' : 'voice_unavailable', message: denied ? 'Please allow microphone access, or continue by typing.' : missing ? 'Connect a microphone, or continue by typing.' : unsupported ? 'Voice is not available in this browser. Please continue by typing.' : 'Voice could not start. Please try again or continue by typing.'}, 'microphone');
    stopLiveVoice(false);
  } finally { if (epoch === generation) micPending = false; }
}

function stopLiveVoice(closeSocket = true) {
  isRecording = false;
  micButton.classList.remove("active");
  micButton.querySelector(".round-label").textContent = "Talk";
  if (inputProcessor?.port) {
    inputProcessor.port.postMessage('stop');
    inputProcessor.port.onmessage = null;
    inputProcessor.port.close();
  }
  inputProcessor?.disconnect();
  inputSource?.disconnect();
  audioStream?.getTracks().forEach((track) => track.stop());
  inputProcessor = null;
  inputSource = null;
  audioStream = null;
  if (closeSocket) {
    disconnectLive();
    setStatus("Call ended — conversation retained in this session", "neutral");
  }
}

async function startCamera() {
  if (cameraPending || cameraStream) return;
  const epoch = generation;
  if (!navigator.mediaDevices?.getUserMedia) {
    appendSystem("This browser cannot access a camera.");
    return;
  }
  try {
    cameraPending = true;
    await unlockAudio();
    await connectLive();
    const stream = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: "environment" } });
    if (epoch !== generation || !liveSocket || liveSocket.readyState !== WebSocket.OPEN) { stream.getTracks().forEach(track => track.stop()); return; }
    cameraStream = stream;
    stream.getVideoTracks().forEach(track => track.addEventListener("ended", () => {
      if (cameraStream === stream) stopCamera();
    }, { once: true }));
    liveSocket.send(JSON.stringify({ type: "camera_state", enabled: true }));
    cameraPreview.srcObject = cameraStream;
    cameraStage.hidden = false;
    cameraButton.classList.add("active");
    cameraButton.querySelector(".round-label").textContent = "Stop camera";
    frameTimer = window.setInterval(sendFrame, FRAME_INTERVAL_MS);
    if (!isRecording) setStatus("Camera on, agent can see", "");
  } catch (error) {
    if (epoch !== generation) return;
    const denied = error.name === "NotAllowedError" || /denied|permission/i.test(error.message);
    const missing = error.name === 'NotFoundError';
    appendSystem(denied ? "We couldn't access your camera. Please allow camera access or continue without camera evidence." : missing ? "No camera is available. Connect a camera or continue without camera evidence." : "We couldn't start your camera. Please check browser permissions or continue without camera evidence.");
    stopCamera();
  } finally { if (epoch === generation) cameraPending = false; }
}

function stopCamera() {
  const stream = cameraStream;
  const wasOn = Boolean(stream);
  cameraStream = null;
  if (frameTimer) window.clearInterval(frameTimer);
  frameTimer = null;
  stream?.getTracks().forEach((track) => track.stop());
  cameraStream = null;
  cameraPreview.srcObject = null;
  cameraStage.hidden = true;
  cameraButton.classList.remove("active");
  cameraButton.querySelector(".round-label").textContent = "Show camera";
  if (wasOn && liveSocket?.readyState === WebSocket.OPEN) {
    liveSocket.send(JSON.stringify({ type: "camera_state", enabled: false }));
    if (!isRecording) setStatus("Camera off, describing the scene", "");
  }
}

function sendFrame() {
  if (!cameraStream || !liveSocket || liveSocket.readyState !== WebSocket.OPEN) return;
  if (!cameraPreview.videoWidth || cameraPreview.readyState < 2 || liveSocket.bufferedAmount > 256000) return;
  const scale = FRAME_WIDTH / cameraPreview.videoWidth;
  frameCanvas.width = FRAME_WIDTH;
  frameCanvas.height = Math.round(cameraPreview.videoHeight * scale);
  const ctx = frameCanvas.getContext("2d");
  ctx.drawImage(cameraPreview, 0, 0, frameCanvas.width, frameCanvas.height);
  try {
    const dataUrl = frameCanvas.toDataURL("image/jpeg", 0.6);
    liveSocket.send(JSON.stringify({ type: "video", data: dataUrl.split(",")[1] }));
  } catch (_) {
    stopCamera();
    appendSystem("Camera capture stopped. Please try showing your camera again.");
  }
}

function arrayBufferToBase64(buffer) {
  let binary = "";
  const bytes = new Uint8Array(buffer);
  for (let i = 0; i < bytes.byteLength; i += 1) binary += String.fromCharCode(bytes[i]);
  return btoa(binary);
}

function playPcm24(base64) {
  audioContext = audioContext || new AudioContext();
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  const pcm = new Int16Array(bytes.buffer);
  const audioBuffer = audioContext.createBuffer(1, pcm.length, 24000);
  const channel = audioBuffer.getChannelData(0);
  for (let i = 0; i < pcm.length; i += 1) channel[i] = pcm[i] / 32768;
  const source = audioContext.createBufferSource();
  source.buffer = audioBuffer;
  source.connect(audioContext.destination);
  const startAt = Math.max(audioContext.currentTime, nextPlaybackTime);
  playbackSources.add(source);
  source.onended = () => playbackSources.delete(source);
  source.start(startAt);
  nextPlaybackTime = startAt + audioBuffer.duration;
}

micButton.addEventListener("click", () => (isRecording ? stopLiveVoice() : startLiveVoice()));
cameraButton.addEventListener("click", () => (cameraStream ? stopCamera() : startCamera()));
newIntakeButton.addEventListener("click", () => {
  if (window.location.search?.includes("claim=")) { window.location.href = "/"; return; }
  createSession(false);
});
window.addEventListener("pagehide", disconnectLive);
textForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const value = textInput.value.trim();
  if (!value) return;
  textInput.value = "";
  sendClaimantTurn(value);
});
document.querySelector("#openPacket").addEventListener("click", () => packetDialog.showModal());
document.querySelector("#closePacket").addEventListener("click", () => packetDialog.close());
if (window.claimAvatar) {
  window.claimAvatar.onFallback = () => {
    disconnectLive();
    setStatus("Voice mode — tap Talk to reconnect", "neutral");
  };
}

document.querySelector('#retryUpdate')?.addEventListener('click', async () => {
  if (!sessionId || processing) return;
  const epoch = generation;
  processing = true; render();
  try {
    const payload = await api(`/api/sessions/${sessionId}/retry`, { method: 'POST' });
    if (epoch !== generation) return;
    applyServerState(payload.state);
    if (payload.error) showServiceNotice({ message: payload.error, code: payload.state?.workflow_error?.code });
  } catch (_) { if (epoch === generation) appendSystem("We couldn't reconnect to the server. Please retry."); }
  finally { if (epoch === generation) { processing = false; render(); } }
});
pinboardEl.addEventListener('click', async event => {
  const button = event.target.closest?.('[data-retry-photo]');
  if (!button || !sessionId) return;
  button.disabled = true;
  const epoch = generation;
  try {
    const payload = await api(`/api/sessions/${sessionId}/evidence/${button.dataset.retryPhoto}/retry`, { method: 'POST' });
    if (epoch !== generation) return;
    applyServerState(payload.state);
    if (payload.result?.analyzed === false) showServiceNotice({ message: payload.result.message, code: payload.result.error_code, scope: 'evidence_analysis' });
  } catch (_) { if (epoch === generation) appendSystem("We couldn't analyze that photo. The original remains in this session."); }
  finally { button.disabled = false; }
});

createSession(true);
