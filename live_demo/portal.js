"use strict";
const reviewFields = [
  ["contact_method", "Contact", "text"], ["date_of_loss", "Incident date", "date"],
  ["time_of_loss", "Incident time", "time"], ["reported_date", "Reported date", "date"],
  ["loss_location", "Location", "text"], ["loss_description", "What happened", "text"],
  ["damage_description", "Damage", "text"],
];
function reviewValue(value) { return ["not specified", "unknown", null, undefined].includes(value) ? "" : String(value); }
function makePatch(values, facts, version) {
  const patch = {version};
  for (const [key] of reviewFields) {
    const value = String(values[key] || "").trim();
    if (value && value !== reviewValue(facts[key])) patch[key] = value;
  }
  if (values.safety_status) patch.safety_status = values.safety_status;
  return patch;
}
function statusLabel(status) { return String(status || "draft").replaceAll("_", " "); }
function storageLabel(status) { return status?.durably_saved ? "Saved to your claim. This is not insurer submission." : "The latest change has not been confirmed saved."; }
if (typeof module !== "undefined") module.exports = {makePatch, reviewValue, statusLabel, storageLabel};

if (typeof document !== "undefined") (async function () {
  const $ = id => document.getElementById(id);
  let account = null, current = null;
  const uploadKeys = new WeakMap();
  function notify(message, error = false) { $("notice").textContent = message; $("notice").dataset.error = String(error); $("notice").hidden = false; }
  async function api(path, options = {}) {
    const response = await fetch(path, {headers: {"Content-Type": "application/json"}, ...options});
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      if (response.status === 401) showLogin();
      throw new Error(typeof data.detail === "string" ? data.detail : "The request could not be completed. Please try again.");
    }
    return data;
  }
  async function action(button, operation) {
    button.disabled = true;
    try { await operation(); } catch (error) { notify(error.message, true); }
    finally { button.disabled = false; }
  }
  function element(tag, text, className) { const node = document.createElement(tag); if (text) node.textContent = text; if (className) node.className = className; return node; }
  function card(title, lines) { const node = element("article", "", "record-card"); node.append(element("h3", title)); lines.forEach(text => node.append(element("p", text))); return node; }
  function showLogin() { account = null; current = null; $("loginPanel").hidden = false; $("recoveryPanel").hidden = false; $("passwordForm").reset(); $("resetForm").reset(); $("dashboard").hidden = true; $("claimDetail").hidden = true; $("signOut").hidden = true; }
  function showDashboard() { $("loginPanel").hidden = true; $("recoveryPanel").hidden = true; $("dashboard").hidden = false; $("claimDetail").hidden = true; $("signOut").hidden = false; }
  async function dashboard() {
    const [policies, claims, customers] = await Promise.all([api("/api/policies"), api("/api/claims"), api("/api/claimants")]);
    showDashboard();
    $("roleLabel").textContent = account.role === "admin" ? "OPERATIONS PORTAL" : "CLAIMANT PORTAL";
    $("accountLabel").textContent = account.email;
    $("policyList").replaceChildren(); $("claimList").replaceChildren();
    if (!policies.length) $("policyList").append(element("p", "No policies are linked yet. Please contact your administrator."));
    for (const policy of policies) {
      const node = card(policy.policy_number, [policy.policyholder_name, policy.policy_line, `${statusLabel(policy.status)} · ${policy.effective_period}`]);
      if (account.role === "claimant") {
        const button = element("button", "Start a draft", "primary");
        button.onclick = () => action(button, async () => {
          const storageKey = `claim-request:${account.id}:${policy.id}`;
          let key = sessionStorage.getItem(storageKey);
          if (!key) { key = crypto.randomUUID(); sessionStorage.setItem(storageKey, key); }
          const claim = await api("/api/claims", {method: "POST", body: JSON.stringify({policy_number: policy.policy_number, idempotency_key: key})});
          sessionStorage.removeItem(storageKey);
          await openClaim(claim.id);
        }); node.append(button);
      }
      $("policyList").append(node);
    }
    if (!claims.length) $("claimList").append(element("p", "No claims yet. Select a policy to start your first draft."));
    for (const claim of claims) {
      const node = card(`Claim ${claim.id.slice(0, 8)}`, [statusLabel(claim.status), reviewValue(claim.facts?.loss_description) || "Waiting for incident details", `Updated ${new Date(claim.updated_at + "Z").toLocaleString()}`]);
      const button = element("button", account.role === "admin" ? "Review claim" : "Open claim");
      button.onclick = () => action(button, () => openClaim(claim.id)); node.append(button); $("claimList").append(node);
    }
    $("adminPanel").hidden = account.role !== "admin";
    $("customerSelect").replaceChildren(); $("customerList").replaceChildren();
    for (const customer of customers) {
      const option = element("option", customer.name); option.value = customer.id; $("customerSelect").append(option);
      $("customerList").append(card(customer.name, [customer.email, customer.phone || "No phone on file"]));
    }
  }
  async function openClaim(id) {
    current = await api(`/api/claims/${id}`);
    $("dashboard").hidden = true; $("claimDetail").hidden = false;
    $("claimTitle").textContent = `Claim ${id.slice(0, 8)}`;
    $("claimSummary").textContent = `${statusLabel(current.status)} · ${current.facts.policy_number}`;
    const state = current.state;
    $("progress").value = state.progress || 0; $("progressLabel").textContent = `${state.progress || 0}% · ${statusLabel(current.status)}`;
    $("storageStatus").textContent = storageLabel(state.claim_status);
    $("checklist").replaceChildren();
    for (const [field, completion] of Object.entries(state.completion || {})) $("checklist").append(element("li", `${completion.complete ? "✓" : "○"} ${statusLabel(field)}`));
    $("talkLink").href = `/intake?claim=${encodeURIComponent(id)}`;
    $("talkLink").hidden = account.role !== "claimant";
    $("packetLink").href = `/api/claims/${id}/packet`;
    $("finalizeButton").hidden = account.role !== "claimant";
    $("finalizeButton").disabled = !state.claim_status.ready_to_finalize;
    $("reviewForm").hidden = account.role !== "claimant";
    $("uploadForm").hidden = account.role !== "claimant";
    $("reviewFields").replaceChildren();
    for (const [key, title, type] of reviewFields) {
      const label = element("label", title), input = element("input"); input.name = key; input.type = type; input.value = reviewValue(current.facts[key]); input.maxLength = key.includes("description") ? 8000 : key === "loss_location" ? 1000 : 254; label.append(input); $("reviewFields").append(label);
    }
    $("reviewForm").elements.safety_status.value = "";
    $("provenanceList").replaceChildren();
    for (const [field, source] of Object.entries(current.provenance)) {
      const row = element("div", "", "source-row"); row.append(element("span", statusLabel(field)), element("strong", statusLabel(source.kind))); $("provenanceList").append(row);
    }
    $("evidenceList").replaceChildren();
    if (!current.evidence.length) $("evidenceList").append(element("p", "No evidence uploaded yet."));
    for (const photo of current.evidence) {
      const node = card(`Image ${photo.id.slice(0, 8)}`, [statusLabel(photo.analysis_status), photo.analysis.caption || "Analysis pending", "Authenticity requires human review"]);
      const image = element("img"); image.src = `/api/evidence/${photo.id}/file`; image.alt = "Original claim evidence"; image.loading = "lazy"; node.prepend(image);
      if (account.role === "claimant" && photo.analysis_status !== "analyzed") {
        const button = element("button", "Analyze / retry"); button.onclick = () => action(button, async () => {
          const payload = await api(`/api/sessions/${id}/evidence/${photo.id}/retry`, {method: "POST"});
          const result = payload.result || {};
          await openClaim(id); notify(result.message || (result.analyzed ? "Analysis saved; authenticity is unverified." : "Original saved. Analysis could not finish."), !result.analyzed);
        }); node.append(button);
      }
      $("evidenceList").append(node);
    }
  }
  $("loginForm").onsubmit = event => { event.preventDefault(); const form = event.currentTarget; action(form.querySelector("button"), async () => { account = await api("/api/auth/login", {method: "POST", body: JSON.stringify(Object.fromEntries(new FormData(form)))}); form.reset(); await dashboard(); $("notice").hidden = true; }); };
  for (const [id, path] of [["passwordForm", "/api/auth/password"], ["resetForm", "/api/auth/reset"]]) $(id).onsubmit = event => {
    event.preventDefault(); const form = event.currentTarget;
    action(form.querySelector("button"), async () => {
      const values = Object.fromEntries(new FormData(form));
      if (values.new_password !== values.confirmation) throw new Error("The new passwords must match.");
      delete values.confirmation;
      await api(path, {method: "POST", body: JSON.stringify(values)});
      form.reset(); showLogin(); notify("Password changed. Please sign in with your new password.");
    });
  };
  $("signOut").onclick = () => action($("signOut"), async () => { await api("/api/auth/logout", {method: "POST"}); showLogin(); });
  $("refreshButton").onclick = () => action($("refreshButton"), dashboard);
  $("backButton").onclick = () => action($("backButton"), dashboard);
  $("reviewForm").onsubmit = event => { event.preventDefault(); const form = event.currentTarget; action(form.querySelector("button"), async () => { const patch = makePatch(Object.fromEntries(new FormData(form)), current.facts, current.version); await api(`/api/claims/${current.id}`, {method: "PATCH", body: JSON.stringify(patch)}); await openClaim(current.id); notify("Your corrections were saved."); }); };
  $("finalizeButton").onclick = () => action($("finalizeButton"), async () => { const result = await api(`/api/claims/${current.id}/finalize`, {method: "POST"}); await openClaim(current.id); notify(result.message, !result.finalized); });
  $("uploadForm").onsubmit = event => { event.preventDefault(); const form = event.currentTarget; action(form.querySelector("button"), async () => {
    const file = $("uploadFile").files[0]; if (!file || file.size > 5 * 1024 * 1024) throw new Error("Choose a JPEG or PNG under 5 MB.");
    const image = await new Promise((resolve, reject) => { const reader = new FileReader(); reader.onload = () => resolve(String(reader.result).split(",")[1]); reader.onerror = () => reject(new Error("The image could not be read.")); reader.readAsDataURL(file); });
    if (!uploadKeys.has(file)) uploadKeys.set(file, crypto.randomUUID());
    await api(`/api/claims/${current.id}/evidence`, {method: "POST", body: JSON.stringify({idempotency_key: uploadKeys.get(file), image_base64: image, description: form.elements.description.value})});
    form.reset(); await openClaim(current.id); notify("Original image saved. Analysis is pending.");
  }); };
  for (const [id, path] of [["customerForm", "/api/claimants"], ["policyForm", "/api/policies"]]) $(id).onsubmit = event => { event.preventDefault(); const form = event.currentTarget; action(form.querySelector("button"), async () => { await api(path, {method: "POST", body: JSON.stringify(Object.fromEntries(new FormData(form)))}); form.reset(); await dashboard(); notify("Record created."); }); };
  try { account = await api("/api/auth/me"); await dashboard(); } catch (error) { showLogin(); if (!error.message.includes("sign in")) notify(error.message, true); }
})();
