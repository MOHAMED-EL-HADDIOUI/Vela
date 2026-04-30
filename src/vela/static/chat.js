/* Vela Chat UI — Vanilla JS (v2.0) */
(function () {
  "use strict";

  // ── DOM refs ──
  const $ = (s) => document.querySelector(s);
  const messagesEl = $("#messages");
  const inputEl = $("#input");
  const sendBtn = $("#send-btn");
  const convListEl = $("#conv-list");
  const citationsPanel = $("#citations-panel");
  const citationsBody = $("#citations-body");
  const chatTitle = $("#chat-title");

  // ── Settings (persisted in localStorage) ──
  const DEFAULTS = { hits: 5, k: 3, query_k: 3, temp: 0.3, multiquery: true, streaming: true };
  let settings = { ...DEFAULTS, ...JSON.parse(localStorage.getItem("vela_settings") || "{}") };

  // ── Conversations (persisted in localStorage) ──
  let conversations = JSON.parse(localStorage.getItem("vela_convs") || "[]");
  let activeConvId = null;

  // ── Init ──
  function init() {
    applyTheme(localStorage.getItem("vela_theme") || "dark");
    renderConvList();
    if (conversations.length > 0) {
      loadConversation(conversations[0].id);
    }
    bindEvents();
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/static/sw.js").catch(() => { });
    }
  }

  // ── Theme ──
  function applyTheme(t) {
    document.documentElement.setAttribute("data-theme", t);
    localStorage.setItem("vela_theme", t);
    const btn = $("#theme-toggle-btn");
    if (btn) {
      // Update icon text only (keep SVG intact via innerHTML update)
      const svg = btn.querySelector("svg");
      btn.innerHTML = "";
      if (svg) btn.appendChild(svg);
      btn.appendChild(document.createTextNode(" " + (t === "dark" ? "Light" : "Dark")));
    }
  }

  // ── Conversations ──
  function newConv() {
    const conv = {
      id: Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
      title: "New conversation",
      messages: [],
      created: new Date().toISOString(),
    };
    conversations.unshift(conv);
    saveConvs();
    loadConversation(conv.id);
    renderConvList();
  }

  function loadConversation(id) {
    activeConvId = id;
    const conv = conversations.find((c) => c.id === id);
    if (!conv) return;
    chatTitle.textContent = conv.title;
    messagesEl.innerHTML = "";
    citationsBody.innerHTML = "";
    if (conv.messages.length === 0) {
      messagesEl.innerHTML = `
        <div class="welcome" id="welcome">
          <div class="welcome-logo">
            <div class="welcome-ring"></div>
            <div class="welcome-ring"></div>
            <div class="welcome-ring"></div>
            <div class="welcome-logo-inner">
              <svg width="38" height="38" viewBox="0 0 24 24" fill="none" stroke="rgba(255,255,255,0.95)" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                <circle cx="12" cy="12" r="10"/>
                <polygon points="16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88 16.24 7.76"/>
              </svg>
            </div>
          </div>
          <h2>How can I help you today?</h2>
          <p>Ask anything — answers are grounded in your documents with full source citations.</p>
        </div>`;
    } else {
      conv.messages.forEach((m) => appendMessage(m.role, m.content, m.chunks, false));
    }
    renderConvList();
    scrollBottom();
  }

  function saveConvs() { localStorage.setItem("vela_convs", JSON.stringify(conversations)); }
  function getActiveConv() { return conversations.find((c) => c.id === activeConvId) || null; }

  function renderConvList() {
    convListEl.innerHTML = "";
    const searchInput = $("#conv-search");
    const query = searchInput ? searchInput.value.toLowerCase() : "";
    const filtered = conversations.filter(c => c.title.toLowerCase().includes(query));

    filtered.forEach((c) => {
      const el = document.createElement("div");
      el.className = "conv-item" + (c.id === activeConvId ? " active" : "");

      const label = document.createElement("span");
      label.textContent = c.title;
      el.appendChild(label);

      const actions = document.createElement("div");
      actions.className = "conv-actions";

      const renameBtn = document.createElement("button");
      renameBtn.title = "Rename";
      renameBtn.innerHTML = `<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>`;
      renameBtn.onclick = (e) => { e.stopPropagation(); renameConv(c.id); };

      const delBtn = document.createElement("button");
      delBtn.title = "Delete";
      delBtn.innerHTML = `<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>`;
      delBtn.onclick = (e) => { e.stopPropagation(); deleteConv(c.id); };

      actions.appendChild(renameBtn);
      actions.appendChild(delBtn);
      el.appendChild(actions);
      el.onclick = () => loadConversation(c.id);
      convListEl.appendChild(el);
    });
  }

  function renameConv(id) {
    const conv = conversations.find((c) => c.id === id);
    if (!conv) return;
    const name = prompt("Rename conversation:", conv.title);
    if (name && name.trim()) {
      conv.title = name.trim();
      saveConvs(); renderConvList();
      if (id === activeConvId) chatTitle.textContent = conv.title;
    }
  }

  function deleteConv(id) {
    conversations = conversations.filter((c) => c.id !== id);
    saveConvs();
    if (id === activeConvId) {
      if (conversations.length > 0) loadConversation(conversations[0].id);
      else { activeConvId = null; messagesEl.innerHTML = ""; chatTitle.textContent = "Vela"; }
    }
    renderConvList();
  }

  // ── Messages ──
  function appendMessage(role, content, chunks, save) {
    const wel = messagesEl.querySelector(".welcome");
    if (wel) wel.remove();

    const wrapper = document.createElement("div");
    wrapper.className = "msg-row " + role;

    // Avatar
    const avatarEl = document.createElement("div");
    avatarEl.className = "msg-avatar";
    if (role === "assistant") {
      avatarEl.innerHTML = `
        <div class="ai-avatar">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="rgba(255,255,255,0.9)" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
            <circle cx="12" cy="12" r="10"/>
            <polygon points="16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88 16.24 7.76"/>
          </svg>
        </div>`;
    } else {
      avatarEl.innerHTML = `<div class="user-avatar">U</div>`;
    }
    wrapper.appendChild(avatarEl);

    const div = document.createElement("div");
    div.className = "msg " + role;

    if (role === "assistant") {
      const contentDiv = document.createElement("div");
      contentDiv.className = "content";
      contentDiv.innerHTML = DOMPurify.sanitize(marked.parse(content || ""));
      div.appendChild(contentDiv);

      const copyBtn = document.createElement("button");
      copyBtn.className = "copy-btn";
      copyBtn.innerHTML = `<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg> Copy`;
      copyBtn.onclick = () => {
        navigator.clipboard.writeText(content || "");
        copyBtn.innerHTML = `<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"><polyline points="20 6 9 17 4 12"/></svg> Copied`;
        setTimeout(() => { copyBtn.innerHTML = `<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg> Copy`; }, 2000);
      };
      div.appendChild(copyBtn);
    } else {
      div.textContent = content;
    }

    wrapper.appendChild(div);
    messagesEl.appendChild(wrapper);

    if (chunks && chunks.length > 0) renderCitations(chunks);
    if (save) {
      const conv = getActiveConv();
      if (conv) {
        conv.messages.push({ role, content, chunks: chunks || [] });
        if (conv.messages.length === 2 && role === "assistant") {
          const firstQ = conv.messages[0].content || "";
          conv.title = firstQ.slice(0, 42) + (firstQ.length > 42 ? "…" : "");
          chatTitle.textContent = conv.title;
          renderConvList();
        }
        saveConvs();
      }
    }
    scrollBottom();
    return div;
  }

  function showSkeleton() {
    const wel = messagesEl.querySelector(".welcome");
    if (wel) wel.remove();
    const sk = document.createElement("div");
    sk.className = "skeleton"; sk.id = "skeleton";
    sk.innerHTML = '<div class="skeleton-line"></div><div class="skeleton-line"></div><div class="skeleton-line"></div>';
    messagesEl.appendChild(sk);
    scrollBottom();
  }

  function removeSkeleton() { const sk = $("#skeleton"); if (sk) sk.remove(); }

  // ── Citations ──
  function renderCitations(chunks) {
    citationsBody.innerHTML = "";
    if (!chunks || chunks.length === 0) return;
    citationsPanel.classList.remove("collapsed");

    chunks.forEach((c) => {
      const card = document.createElement("div");
      card.className = "citation-card";

      const title = document.createElement("div");
      title.className = "source-title";
      title.textContent = c.title || "Untitled source";
      card.appendChild(title);

      if (c.loc) {
        const url = document.createElement("a");
        url.className = "source-url";
        url.href = c.loc; url.target = "_blank"; url.rel = "noopener";
        url.textContent = c.loc;
        card.appendChild(url);
      }

      if (c.score !== undefined) {
        const score = document.createElement("div");
        score.className = "score";
        score.textContent = "↑ " + (c.score * 100).toFixed(1) + "% relevance";
        card.appendChild(score);
      }

      if (c.content) {
        const text = document.createElement("div");
        text.className = "chunk-text";
        const snippet = c.content.slice(0, 300);
        text.innerHTML = DOMPurify.sanitize("<mark>" + snippet.slice(0, 60) + "</mark>" + snippet.slice(60));
        card.appendChild(text);
      }

      citationsBody.appendChild(card);
    });
  }

  // ── Send ──
  async function send() {
    const text = inputEl.value.trim();
    if (!text) return;
    if (!activeConvId) newConv();
    appendMessage("user", text, null, true);
    inputEl.value = ""; autoResize();
    sendBtn.disabled = true;
    showSkeleton();

    const body = {
      message: text,
      hits: settings.hits,
      k: settings.k,
      query_k: settings.multiquery ? settings.query_k : 0,
      temperature: settings.temp,
    };

    try {
      if (settings.streaming) await streamResponse(body);
      else await blockResponse(body);
    } catch (err) {
      removeSkeleton();
      appendMessage("assistant", "⚠ Error: " + err.message, null, true);
    }
    sendBtn.disabled = false;
    inputEl.focus();
  }

  async function blockResponse(body) {
    const resp = await fetch("/chat", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!resp.ok) throw new Error("HTTP " + resp.status);
    const data = await resp.json();
    removeSkeleton();
    appendMessage("assistant", data.answer || "", data.chunks || [], true);
  }

  async function streamResponse(body) {
    const resp = await fetch("/chat/stream", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!resp.ok) throw new Error("HTTP " + resp.status);
    removeSkeleton();
    const div = appendMessage("assistant", "", null, false);
    let fullText = "", chunks = [];
    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() || "";
      for (const line of lines) {
        if (!line.startsWith("data: ")) continue;
        const payload = line.slice(6).trim();
        if (payload === "[DONE]") continue;
        try {
          const evt = JSON.parse(payload);
          if (evt.type === "token") {
            fullText += evt.content;
            const contentDiv = div.querySelector(".content");
            if (contentDiv) contentDiv.innerHTML = DOMPurify.sanitize(marked.parse(fullText));
            else div.innerHTML = DOMPurify.sanitize(marked.parse(fullText));
            scrollBottom();
          } else if (evt.type === "chunks") {
            chunks = evt.chunks || [];
          } else if (evt.type === "thinking") {
            let thinkEl = div.querySelector(".thinking");
            if (!thinkEl) { thinkEl = document.createElement("div"); thinkEl.className = "thinking"; div.prepend(thinkEl); }
            thinkEl.textContent += evt.content;
          } else if (evt.type === "error") {
            fullText = "⚠ " + (evt.content || "An unexpected error occurred.");
            const contentDiv = div.querySelector(".content");
            if (contentDiv) contentDiv.innerHTML = DOMPurify.sanitize(marked.parse(fullText));
            else div.innerHTML = DOMPurify.sanitize(marked.parse(fullText));
            div.classList.add("error");
            scrollBottom();
          }
        } catch (_) { /* skip malformed */ }
      }
    }

    if (chunks.length > 0) renderCitations(chunks);
    const conv = getActiveConv();
    if (conv) {
      conv.messages.push({ role: "assistant", content: fullText, chunks });
      if (conv.messages.length === 2) {
        const firstQ = conv.messages[0].content || "";
        conv.title = firstQ.slice(0, 42) + (firstQ.length > 42 ? "…" : "");
        chatTitle.textContent = conv.title;
        renderConvList();
      }
      saveConvs();
    }
  }

  // ── Settings modal ──
  function openSettings() {
    $("#s-hits").value = settings.hits;
    $("#s-k").value = settings.k;
    $("#s-query-k").value = settings.query_k;
    $("#s-temp").value = settings.temp;
    $("#s-temp-val").textContent = settings.temp;
    setToggle($("#t-multiquery"), settings.multiquery);
    setToggle($("#t-streaming"), settings.streaming);
    $("#settings-modal").classList.add("open");
  }
  function closeSettings() { $("#settings-modal").classList.remove("open"); }
  function saveSettings() {
    settings.hits = parseInt($("#s-hits").value) || 5;
    settings.k = parseInt($("#s-k").value) || 3;
    settings.query_k = parseInt($("#s-query-k").value) || 3;
    settings.temp = parseFloat($("#s-temp").value) || 0.3;
    settings.multiquery = $("#t-multiquery").classList.contains("on");
    settings.streaming = $("#t-streaming").classList.contains("on");
    localStorage.setItem("vela_settings", JSON.stringify(settings));
    closeSettings();
  }
  function setToggle(el, v) { el.classList.toggle("on", v); el.setAttribute("aria-checked", v); }

  // ── Helpers ──
  function scrollBottom() { messagesEl.scrollTop = messagesEl.scrollHeight; }
  function autoResize() {
    inputEl.style.height = "auto";
    inputEl.style.height = Math.min(inputEl.scrollHeight, 130) + "px";
    sendBtn.disabled = !inputEl.value.trim();
  }

  // ── Event binding ──
  function bindEvents() {
    sendBtn.onclick = send;
    inputEl.addEventListener("input", autoResize);
    inputEl.addEventListener("keydown", (e) => {
      // Mobile: Enter just adds a newline. Desktop: Enter sends, Shift+Enter adds newline.
      const isMobile = window.innerWidth <= 768;
      if (e.key === "Enter") {
        if (isMobile) {
          // Normal behavior (newline)
        } else if (!e.shiftKey) {
          e.preventDefault();
          send();
        }
      }
    });
    $("#new-chat-btn").onclick = newConv;
    const searchInput = $("#conv-search");
    if (searchInput) searchInput.addEventListener("input", renderConvList);

    $("#theme-toggle-btn").onclick = () => {
      const cur = document.documentElement.getAttribute("data-theme");
      applyTheme(cur === "dark" ? "light" : "dark");
    };
    $("#settings-open-btn").onclick = openSettings;
    $("#settings-cancel-btn").onclick = closeSettings;
    $("#settings-save-btn").onclick = saveSettings;
    $("#s-temp").oninput = function () { $("#s-temp-val").textContent = this.value; };

    document.querySelectorAll(".toggle").forEach((t) => {
      t.onclick = () => { t.classList.toggle("on"); t.setAttribute("aria-checked", t.classList.contains("on")); };
    });

    $("#citations-toggle-btn").onclick = () => citationsPanel.classList.toggle("collapsed");
    $("#citations-close-btn").onclick = () => citationsPanel.classList.add("collapsed");
    $("#menu-btn").onclick = () => $("#sidebar").classList.toggle("open");

    document.addEventListener("click", (e) => {
      const sb = $("#sidebar");
      if (sb.classList.contains("open") && !sb.contains(e.target) && e.target.id !== "menu-btn") {
        sb.classList.remove("open");
      }
    });

    // Touch swipe for sidebar (Mobile)
    let touchStartX = 0;
    document.addEventListener("touchstart", (e) => { touchStartX = e.changedTouches[0].screenX; }, { passive: true });
    document.addEventListener("touchend", (e) => {
      const touchEndX = e.changedTouches[0].screenX;
      const diff = touchEndX - touchStartX;
      const sb = $("#sidebar");
      if (diff > 100 && touchStartX < 50) sb.classList.add("open"); // Swipe from left edge
      if (diff < -100 && sb.classList.contains("open")) sb.classList.remove("open"); // Swipe to close
    }, { passive: true });

    $("#settings-modal").onclick = (e) => { if (e.target.id === "settings-modal") closeSettings(); };
  }

  // ── Start ──
  init();
})();