const $ = (id) => document.getElementById(id);

const recordBtn = $("record");
const status = $("status");
const vuFill = $("vu-fill");
const transcript = $("transcript");
const transcriptSection = document.querySelector(".transcript-section");
const prompt = $("prompt");

const forgeBtn = $("forge");
const rerollBtn = $("reroll");
const efficientBtn = $("efficient");
const embellishBtn = $("embellish");
const copyBtn = $("copy");
const exportBtn = $("export");
const clearBtn = $("clear");

const sidebar = $("sidebar");
const toggleSidebar = $("toggle-sidebar");
const newSessionBtn = $("new-session");
const historyList = $("history");

const modeChips = document.querySelectorAll(".mode-chip");
const lengthRadio = $("length-radio");
const asrEngineSel = $("asr-engine");
const whisperSel = $("whisper");
const ollamaSel = $("ollama");
const silenceMs = $("silence-ms");
const silenceMsVal = $("silence-ms-val");
const autoForgeCb = $("auto-forge");
const hideTranscriptCb = $("hide-transcript");

const SETTINGS_KEY = "promptscribe.settings.v1";
const SIDEBAR_KEY = "promptscribe.sidebar.collapsed";

let ws = null;
let recording = false;
let hasTranscript = false;
let hasPrompt = false;
let currentMode = "general";
let currentLength = "medium";
let currentPromptText = "";
let currentTranscriptText = "";

// ─── Settings persistence ────────────────────────────────────────

function loadSettings() {
  try {
    const s = JSON.parse(localStorage.getItem(SETTINGS_KEY) || "{}");
    if (s.mode) currentMode = s.mode;
    if (s.length) currentLength = s.length;
    if (s.asrEngine) asrEngineSel.value = s.asrEngine;
    if (s.whisper) whisperSel.value = s.whisper;
    if (s.ollama) ollamaSel.value = s.ollama;
    if (s.silenceMs) { silenceMs.value = s.silenceMs; silenceMsVal.textContent = `${s.silenceMs} ms`; }
    if (typeof s.autoForge === "boolean") autoForgeCb.checked = s.autoForge;
    if (typeof s.hideTranscript === "boolean") {
      hideTranscriptCb.checked = s.hideTranscript;
      transcriptSection.classList.toggle("hidden", s.hideTranscript);
    }
  } catch {}
  if (localStorage.getItem(SIDEBAR_KEY) === "1") sidebar.classList.add("collapsed");
  applyMode(currentMode, false);
  applyLength(currentLength, false);
}

function saveSettings() {
  const s = {
    mode: currentMode,
    length: currentLength,
    asrEngine: asrEngineSel.value,
    whisper: whisperSel.value,
    ollama: ollamaSel.value,
    silenceMs: parseInt(silenceMs.value, 10),
    autoForge: autoForgeCb.checked,
    hideTranscript: hideTranscriptCb.checked,
  };
  localStorage.setItem(SETTINGS_KEY, JSON.stringify(s));
}

function getSettings() {
  return {
    mode: currentMode,
    length: currentLength,
    asr_engine: asrEngineSel.value,
    ollama_model: ollamaSel.value,
    silence_ms: parseInt(silenceMs.value, 10),
    auto_forge_on_stop: autoForgeCb.checked,
  };
}

// ─── State + helpers ─────────────────────────────────────────────

function setState(s) {
  status.textContent = s;
  status.classList.toggle("live", s !== "idle");
  recordBtn.className =
    "record " + (s === "idle" ? "idle" : s === "thinking" ? "thinking" : "armed");
  recordBtn.textContent = s === "idle" ? "●" : "■";
}

function send(msg) {
  if (ws && ws.readyState === 1) ws.send(JSON.stringify(msg));
}

function refreshButtons() {
  forgeBtn.disabled = !hasTranscript;
  rerollBtn.disabled = !hasPrompt;
  efficientBtn.disabled = !hasPrompt;
  embellishBtn.disabled = !hasPrompt;
  copyBtn.disabled = !hasPrompt;
  exportBtn.disabled = !hasPrompt;
  clearBtn.hidden = !hasTranscript;
}

function resetPanels() {
  prompt.textContent = "";
  transcript.innerHTML = "";
  hasTranscript = false;
  hasPrompt = false;
  currentPromptText = "";
  currentTranscriptText = "";
  delete prompt.dataset.streaming;
  refreshButtons();
}

function applyMode(m, sendUpdate = true) {
  currentMode = m;
  modeChips.forEach((c) => c.classList.toggle("active", c.dataset.mode === m));
  prompt.dataset.mode = m;
  saveSettings();
  if (sendUpdate && ws && ws.readyState === 1) {
    send({ type: "set_mode", mode: m });
  }
}

function applyLength(ln, sendUpdate = true) {
  currentLength = ln;
  lengthRadio.querySelectorAll("button").forEach((b) =>
    b.classList.toggle("active", b.dataset.length === ln)
  );
  saveSettings();
  if (sendUpdate && ws && ws.readyState === 1) {
    send({ type: "set_length", length: ln });
  }
}

// ─── WebSocket ───────────────────────────────────────────────────

function connect() {
  ws = new WebSocket(`ws://${location.host}/ws`);
  ws.addEventListener("open", () => console.log("ws open"));
  ws.addEventListener("close", () => setTimeout(connect, 1000));
  ws.addEventListener("message", (ev) => {
    const m = JSON.parse(ev.data);
    switch (m.type) {
      case "session_started":
        setState("listening");
        break;
      case "session_stopped":
        setState("idle");
        break;
      case "session_saved":
        loadHistory();
        break;
      case "vad":
        vuFill.style.width = `${Math.min(100, m.level * 140)}%`;
        break;
      case "segment": {
        const span = document.createElement("span");
        span.className = "seg" + (m.avg_logprob < -1 ? " low-conf" : "");
        span.textContent = m.text;
        transcript.appendChild(span);
        transcript.scrollTop = transcript.scrollHeight;
        currentTranscriptText += (currentTranscriptText ? " " : "") + m.text;
        hasTranscript = true;
        refreshButtons();
        break;
      }
      case "prompt_token":
        if (!prompt.dataset.streaming) {
          prompt.textContent = "";
          prompt.dataset.streaming = "1";
        }
        prompt.textContent += m.delta;
        setState("thinking");
        break;
      case "prompt_complete":
        prompt.textContent = m.text;
        currentPromptText = m.text;
        delete prompt.dataset.streaming;
        hasPrompt = true;
        refreshButtons();
        setState(recording ? "listening" : "idle");
        break;
      case "transcript_cleared":
        resetPanels();
        break;
      case "mode_changed":
      case "length_changed":
      case "settings_updated":
        break;
      case "error":
        console.error(m);
        const friendly = new Set(["EMPTY_TRANSCRIPT", "NO_PROMPT", "NO_ACTIVE_SESSION"]);
        if (!friendly.has(m.code)) alert(`${m.code}: ${m.message}`);
        setState(recording ? "listening" : "idle");
        break;
    }
  });
}

// ─── Recording controls ──────────────────────────────────────────

recordBtn.addEventListener("click", () => {
  if (!recording) {
    resetPanels();
    send({ type: "start_session", settings: getSettings() });
    recording = true;
  } else {
    send({ type: "stop_session" });
    recording = false;
  }
});

forgeBtn.addEventListener("click", () => {
  prompt.textContent = "";
  delete prompt.dataset.streaming;
  send({ type: "forge_prompt" });
});
rerollBtn.addEventListener("click", () => {
  prompt.textContent = "";
  delete prompt.dataset.streaming;
  send({ type: "reroll_prompt" });
});
efficientBtn.addEventListener("click", () => {
  prompt.textContent = "";
  delete prompt.dataset.streaming;
  send({ type: "refine_prompt", operation: "efficient" });
});
embellishBtn.addEventListener("click", () => {
  prompt.textContent = "";
  delete prompt.dataset.streaming;
  send({ type: "refine_prompt", operation: "embellish" });
});
clearBtn.addEventListener("click", () => send({ type: "clear_transcript" }));

// ─── Mode chips + length radio ───────────────────────────────────

modeChips.forEach((chip) =>
  chip.addEventListener("click", () => applyMode(chip.dataset.mode))
);

lengthRadio.querySelectorAll("button").forEach((btn) =>
  btn.addEventListener("click", () => applyLength(btn.dataset.length))
);

// ─── Settings dropdowns ──────────────────────────────────────────

[asrEngineSel, whisperSel, ollamaSel, autoForgeCb].forEach((el) =>
  el.addEventListener("change", () => {
    saveSettings();
    if (recording) send({ type: "update_settings", settings: getSettings() });
  })
);

silenceMs.addEventListener("input", () => {
  silenceMsVal.textContent = `${silenceMs.value} ms`;
});
silenceMs.addEventListener("change", () => {
  saveSettings();
  if (recording) send({ type: "update_settings", settings: { silence_ms: parseInt(silenceMs.value, 10) } });
});

hideTranscriptCb.addEventListener("change", () => {
  transcriptSection.classList.toggle("hidden", hideTranscriptCb.checked);
  saveSettings();
});

// ─── Copy / export ───────────────────────────────────────────────

copyBtn.addEventListener("click", async () => {
  if (!currentPromptText) return;
  try {
    await navigator.clipboard.writeText(currentPromptText);
    copyBtn.textContent = "Copied ✓";
    setTimeout(() => (copyBtn.textContent = "Copy"), 1200);
  } catch {
    alert("Clipboard access denied. Select and copy manually.");
  }
});

exportBtn.addEventListener("click", () => {
  const ts = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
  const md =
    `# PromptScribe — ${currentMode} prompt — ${ts}\n\n` +
    `## Final prompt\n\n${currentPromptText}\n\n` +
    `## Original dictation\n\n${currentTranscriptText}\n`;
  const blob = new Blob([md], { type: "text/markdown" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `promptscribe-${currentMode}-${ts}.md`;
  document.body.appendChild(a); a.click(); a.remove();
  URL.revokeObjectURL(url);
});

// ─── Sidebar / history ───────────────────────────────────────────

toggleSidebar.addEventListener("click", () => {
  sidebar.classList.toggle("collapsed");
  localStorage.setItem(SIDEBAR_KEY, sidebar.classList.contains("collapsed") ? "1" : "0");
});

newSessionBtn.addEventListener("click", () => {
  if (recording) return;
  resetPanels();
  document.querySelectorAll(".history li").forEach((el) => el.classList.remove("active"));
});

async function loadHistory() {
  try {
    const r = await fetch("/api/sessions");
    const items = await r.json();
    historyList.innerHTML = "";
    if (items.length === 0) {
      const li = document.createElement("li");
      li.style.color = "var(--muted)"; li.style.fontSize = "12px";
      li.textContent = "No saved sessions yet."; li.style.cursor = "default";
      historyList.appendChild(li);
      return;
    }
    for (const s of items) {
      const li = document.createElement("li");
      li.dataset.id = s.id;
      const date = new Date(s.started_at);
      li.innerHTML = `
        <button class="h-delete" title="Delete">×</button>
        <div><span class="h-mode">${s.mode || "general"}</span></div>
        <div class="h-preview">${(s.preview || "(no prompt yet)").replace(/</g, "&lt;")}</div>
        <div class="h-date">${date.toLocaleString()}</div>
      `;
      li.addEventListener("click", (e) => {
        if (e.target.classList.contains("h-delete")) return;
        openSession(s.id);
      });
      li.querySelector(".h-delete").addEventListener("click", async (e) => {
        e.stopPropagation();
        if (!confirm("Delete this session permanently?")) return;
        await fetch(`/api/sessions/${s.id}`, { method: "DELETE" });
        loadHistory();
      });
      historyList.appendChild(li);
    }
  } catch (err) { console.error("history load failed", err); }
}

async function openSession(id) {
  if (recording) {
    if (!confirm("Stop current recording and open this session?")) return;
    send({ type: "stop_session" }); recording = false;
  }
  document.querySelectorAll(".history li").forEach((el) => {
    el.classList.toggle("active", el.dataset.id === id);
  });
  try {
    const r = await fetch(`/api/sessions/${id}`);
    const s = await r.json();
    resetPanels();
    if (s.mode) applyMode(s.mode, false);
    if (s.length) applyLength(s.length, false);
    for (const seg of s.transcript || []) {
      const span = document.createElement("span");
      span.className = "seg" + (seg.avg_logprob < -1 ? " low-conf" : "");
      span.textContent = seg.text;
      transcript.appendChild(span);
      currentTranscriptText += (currentTranscriptText ? " " : "") + seg.text;
    }
    hasTranscript = (s.transcript || []).length > 0;
    if (s.prompts && s.prompts.length > 0) {
      const last = s.prompts[s.prompts.length - 1];
      prompt.textContent = last.text;
      currentPromptText = last.text;
      hasPrompt = true;
    }
    refreshButtons();
  } catch (err) { console.error("open session failed", err); }
}

// ─── Boot ────────────────────────────────────────────────────────

loadSettings();
silenceMsVal.textContent = `${silenceMs.value} ms`;
connect();
setState("idle");
refreshButtons();
loadHistory();
