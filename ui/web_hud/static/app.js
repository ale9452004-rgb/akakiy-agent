/* Акакий // MK-VII Web HUD — клиентский контроллер */
(function () {
  const qs = new URLSearchParams(window.location.search);
  const wsPort = qs.get("ws") || "";
  const token = qs.get("token") || "";

  let ws = null;
  let state = null;
  let currentView = "home";
  let pendingAttachments = [];
  let activeConfirmId = null;
  let settingsInitialized = false;
  let settingsDirty = false;

  const SLASH_COMMANDS = [
    { cmd: "/help", desc: "Справка по возможностям", send: ":help" },
    { cmd: "/briefing", desc: "Утренняя сводка дня", send: "сводка дня" },
    { cmd: "/screenshot", desc: "Скриншот экрана", send: "сделай скриншот" },
    { cmd: "/status", desc: "Состояние CPU / RAM / диска", send: "статус системы" },
    { cmd: "/quiz", desc: "Интерактивная HTML-викторина", send: "создай викторину по python" },
    { cmd: "/flashcards", desc: "HTML флэш-карточки", send: "сделай флэш-карточки по английскому" },
    { cmd: "/excel", desc: "Создать Excel-таблицу", send: "создай excel таблицу расходов" },
    { cmd: "/expenses", desc: "Показать расходы", send: "покажи расходы" },
    { cmd: "/settings", desc: "Настройки и Cloud LLM", nav: "settings" },
    { cmd: "/tasks", desc: "Экран задач", nav: "tasks" },
  ];

  const PALETTE_ITEMS = [
    { label: "Перейти: Главная (MK-VII Core)", nav: "home" },
    { label: "Перейти: Чат и системный лог", nav: "chat" },
    { label: "Перейти: Задачи", nav: "tasks" },
    { label: "Перейти: Напоминания", nav: "reminders" },
    { label: "Перейти: Заметки и расходы", nav: "notes" },
    { label: "Перейти: Списки", nav: "lists" },
    { label: "Перейти: Долговременная память", nav: "memory" },
    { label: "Перейти: Настройки (Cloud LLM / DPAPI)", nav: "settings" },
    { label: "Действие: Сделать скриншот", send: "сделай скриншот" },
    { label: "Действие: Сводка дня", send: "сводка дня" },
    { label: "Действие: Выгрузить модели VRAM", action: "power_off" },
  ];

  const $ = (id) => document.getElementById(id);

  function el(tag, attrs = {}, text = "") {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === "class") node.className = v;
      else if (k === "onclick") node.addEventListener("click", v);
      else if (v !== undefined && v !== null) node.setAttribute(k, String(v));
    }
    if (text !== "") node.textContent = String(text);
    return node;
  }

  function clear(node) {
    if (!node) return;
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function send(action, payload = {}) {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ action, payload }));
    }
  }

  const CLOUD_PRESETS = {
    openrouter: { url: "https://openrouter.ai/api/v1", model: "qwen/qwen3-235b-a22b" },
    deepseek: { url: "https://api.deepseek.com/v1", model: "deepseek-chat" },
    groq: { url: "https://api.groq.com/openai/v1", model: "llama-3.3-70b-versatile" },
    openai: { url: "https://api.openai.com/v1", model: "gpt-4o-mini" },
    lmstudio: { url: "http://localhost:1234/v1", model: "local-model" },
  };

  const TTS_VOICE_OPTIONS = {
    gemini_tts: [
      { value: "Charon", label: "Charon — глубокий мужской (Джарвис)" },
      { value: "Orus", label: "Orus — спокойный уверенный мужской" },
      { value: "Puck", label: "Puck — живой энергичный мужской" },
      { value: "Fenrir", label: "Fenrir — выразительный мужской" },
      { value: "Kore", label: "Kore — спокойный женский" },
      { value: "Aoede", label: "Aoede — мягкий женский" },
      { value: "Zephyr", label: "Zephyr — лёгкий яркий женский" },
    ],
    silero: [
      { value: "eugene", label: "Eugene — мужской спокойный (48 кГц)" },
      { value: "aidar", label: "Aidar — мужской бодрый (48 кГц)" },
      { value: "xenia", label: "Xenia — женский мягкий (48 кГц)" },
      { value: "baya", label: "Baya — женский чёткий (48 кГц)" },
      { value: "kseniya", label: "Kseniya — женский нейтральный (48 кГц)" },
    ],
    custom_clone: [
      { value: "eugene", label: "Слот клонирования (временно: Eugene)" },
    ],
    sapi: [
      { value: "Microsoft Pavel", label: "Microsoft Pavel (системный SAPI)" },
    ],
  };

  function populateTtsVoices(engine, selectedVoice) {
    const sel = $("set-tts-voice");
    if (!sel) return;
    const opts = TTS_VOICE_OPTIONS[engine] || TTS_VOICE_OPTIONS.gemini_tts;
    clear(sel);
    for (const o of opts) {
      sel.appendChild(el("option", { value: o.value }, o.label));
    }
    const target = opts.some((o) => o.value === selectedVoice) ? selectedVoice : opts[0].value;
    sel.value = target;
    const pill = $("tts-engine-pill");
    if (pill) {
      const labels = {
        gemini_tts: "Gemini TTS",
        silero: "Silero 48 кГц",
        custom_clone: "Слот клона",
        sapi: "Windows SAPI",
      };
      pill.textContent = labels[engine] || "Gemini TTS";
    }
  }

  function showView(name) {
    currentView = name;
    document.querySelectorAll(".nav-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.view === name);
    });
    document.querySelectorAll(".view").forEach((v) => {
      v.classList.toggle("active", v.id === `view-${name}`);
    });
    if (name === "settings") {
      send("ollama_list_models", { notify: false });
    }
  }

  function showToast(kind, title, text) {
    const stack = $("toast-stack");
    const box = el("div", { class: `toast ${kind || ""}` });
    box.appendChild(el("strong", {}, title || "Акакий"));
    box.appendChild(el("div", {}, text || ""));
    stack.appendChild(box);
    setTimeout(() => box.remove(), 5500);
  }

  // ==================== ЧАСЫ ====================
  function updateClock() {
    const now = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    const clk = $("hud-clock");
    if (clk) clk.textContent = `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
  }
  updateClock();
  setInterval(updateClock, 1000);

  // ==================== ТЕЛЕМЕТРИЯ ====================
  const RING_CIRC = 2 * Math.PI * 34;
  function setRing(id, pct) {
    const circle = $(id);
    if (!circle) return;
    const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
    circle.style.strokeDashoffset = String(RING_CIRC * (1 - clamped / 100));
  }

  function renderTelemetry(t) {
    if (!t) return;
    const cpu = Math.round(Number(t.cpu_percent) || 0);
    const ram = Math.round(Number(t.ram_percent) || 0);
    const gpu = t.gpu || {};
    const vramPct = gpu.available ? Math.round(Number(gpu.vram_percent) || 0) : 0;

    setRing("ring-cpu", cpu);
    setRing("ring-ram", ram);
    setRing("ring-vram", vramPct);
    $("val-cpu").textContent = `${cpu}%`;
    $("val-ram").textContent = `${ram}%`;
    $("val-vram").textContent = gpu.available ? `${gpu.vram_used_gb}/${gpu.vram_total_gb}G` : "N/A";

    const gpuTag = $("top-gpu-temp");
    if (gpuTag) gpuTag.textContent = gpu.available && gpu.temp_c !== null ? `GPU ${gpu.temp_c}°C` : "GPU --°C";
  }

  // ==================== РЕНДЕР РАЗДЕЛОВ ====================
  function renderStateBadge(st, text) {
    const map = {
      idle: "ГОТОВ",
      listening: "СЛУШАЮ",
      thinking: "АНАЛИЗ",
      working: "РАБОТА",
      speaking: "ОТВЕТ",
      success: "ГОТОВО",
      error: "СБОЙ",
    };
    const titleMap = {
      idle: "NEURAL CORE // ACTIVE",
      listening: "AUDIO INPUT // LISTENING",
      thinking: "SYNAPSE // THINKING",
      working: "EXECUTOR // WORKING",
      speaking: "VOCAL SYNTH // SPEAKING",
      success: "TASK COMPLETE // OK",
      error: "SYSTEM ALERT // ERROR",
    };
    const label = text || map[st] || st.toUpperCase();
    $("top-status-text").textContent = `● ${label}`;
    $("core-state-label").textContent = label;
    const stage = document.querySelector(".core-stage");
    if (stage) stage.setAttribute("data-state", st);
    const callTitle = $("core-callout-title");
    if (callTitle) callTitle.textContent = titleMap[st] || "NEURAL CORE // ACTIVE";
    const callSub = $("core-callout-sub");
    if (callSub) callSub.textContent = `SYNC: 98.4% • ${label}`;
    if (window.AkakiyCoreHUD) window.AkakiyCoreHUD.setState(st);
  }

  function renderServices(snap) {
    if (snap.llm) {
      $("chip-llm-label").textContent = snap.llm.label || "QWEN3:8B";
      const dot = $("chip-llm").querySelector(".pill-dot");
      if (dot) dot.className = `pill-dot ${snap.llm.tone === "amber" ? "amber" : "cyan"}`;
    }
    if (snap.comfyui) {
      $("chip-comfy-label").textContent = snap.comfyui.ok ? "COMFYUI ●" : "COMFYUI";
      $("chip-comfy-dot").className = `pill-dot ${snap.comfyui.ok ? "green" : "muted"}`;
    }
    const vOn = Boolean(snap.voice_active);
    $("chip-voice-label").textContent = vOn ? "ГОЛОС: ВКЛ" : "ГОЛОС: ВЫКЛ";
    $("chip-voice-dot").className = `pill-dot ${vOn ? "amber" : "muted"}`;
    $("btn-mic").classList.toggle("active", vOn);
  }

  function renderHome(snap) {
    // Задачи (до 5)
    const ht = $("home-tasks");
    clear(ht);
    const activeTasks = (snap.tasks || []).slice(0, 5);
    if (!activeTasks.length) {
      ht.appendChild(el("div", { class: "muted-note" }, "Активных задач пока нет."));
    } else {
      for (const task of activeTasks) {
        const done = Boolean(task.done || task.completed);
        const row = el("div", { class: `row-item ${done ? "done" : ""}` });
        const left = el("div", { class: "row-left" });
        const chk = el("button", {
          type: "button",
          class: `chk-btn ${done ? "checked" : ""}`,
          onclick: () => send("task_toggle", { id: task.id }),
        }, done ? "✓" : "");
        left.appendChild(chk);
        left.appendChild(el("span", { class: "row-title" }, task.text || task.title || ""));
        row.appendChild(left);
        ht.appendChild(row);
      }
    }

    // Напоминания (до 4)
    const hr = $("home-reminders");
    clear(hr);
    const rems = (snap.reminders || []).filter((r) => !r.completed && !r.done).slice(0, 4);
    if (!rems.length) {
      hr.appendChild(el("div", { class: "muted-note" }, "Ближайших напоминаний нет."));
    } else {
      for (const rem of rems) {
        const row = el("div", { class: "row-item" });
        const left = el("div", { class: "row-left" });
        const when = String(rem.remind_at || rem.time || "").slice(-8, -3) || String(rem.remind_at || "скоро");
        left.appendChild(el("span", { class: "time-tag" }, when));
        left.appendChild(el("span", { class: "row-title" }, rem.text || ""));
        row.appendChild(left);
        hr.appendChild(row);
      }
    }

    // Активность субагентов (пилюли как на эскизе Classic Stark HUD)
    const ha = $("home-agents");
    clear(ha);
    const agents = Object.entries(snap.active_agents || {});
    $("agents-online-tag").textContent = `${agents.length} В СЕТИ`;
    for (const [name, status] of agents) {
      const isAct = String(status).toLowerCase().includes("актив");
      const pill = el("div", { class: `agent-pill ${isAct ? "active" : ""}`, title: status });
      pill.appendChild(el("span", { class: `pill-dot ${isAct ? "green" : "green"}` }));
      pill.appendChild(el("span", {}, name));
      ha.appendChild(pill);
    }
  }

  function appendChatBubble(msg) {
    const feed = $("chat-feed");
    const isUser = msg.role === "user";
    const cls = `chat-msg ${isUser ? "user" : "assistant"} ${msg.is_error ? "error" : ""}`;
    const card = el("div", { class: cls });
    const meta = el("div", { class: "msg-meta" });
    meta.appendChild(el("strong", {}, msg.author || "Акакий"));
    if (msg.badge) meta.appendChild(el("span", { class: "msg-badge" }, msg.badge));
    meta.appendChild(el("span", {}, msg.time || ""));
    if (!isUser && msg.text && window.AkakiyMarkdown && window.AkakiyMarkdown.copyText) {
      const copyBtn = el("button", { type: "button", class: "msg-copy-btn", title: "Копировать ответ" }, "Копировать");
      copyBtn.addEventListener("click", () => window.AkakiyMarkdown.copyText(String(msg.text || ""), copyBtn, "Копировать"));
      meta.appendChild(copyBtn);
    }
    card.appendChild(meta);

    if (Array.isArray(msg.attachments) && msg.attachments.length) {
      const attRow = el("div", { class: "msg-attachments" });
      for (const att of msg.attachments) {
        const icon = att.kind === "image" ? "🖼" : "📄";
        attRow.appendChild(el("span", { class: "attach-badge" }, `${icon} ${att.name || "файл"}`));
      }
      card.appendChild(attRow);
    }

    if (!isUser && window.AkakiyMarkdown && window.AkakiyMarkdown.render) {
      const body = el("div", { class: "md-body" });
      window.AkakiyMarkdown.render(body, msg.text || "");
      card.appendChild(body);
    } else {
      card.appendChild(el("div", { class: "chat-plain" }, msg.text || ""));
    }

    if (Array.isArray(msg.artifacts) && msg.artifacts.length) {
      const grid = el("div", { class: "artifact-grid" });
      for (const art of msg.artifacts) {
        const ac = el("div", { class: "artifact-card" });
        if (art.url && (art.type === "image" || /\.(png|jpg|jpeg|webp)$/i.test(art.name || ""))) {
          ac.appendChild(el("img", { src: art.url, alt: art.name || "artifact" }));
        }
        ac.appendChild(el("span", { class: "row-title" }, art.name || art.path || "Файл"));
        if (art.path) {
          ac.appendChild(el("button", { type: "button", onclick: () => send("open_artifact", { path: art.path }) }, "Открыть"));
        }
        grid.appendChild(ac);
      }
      card.appendChild(grid);
    }
    feed.appendChild(card);
    feed.scrollTop = feed.scrollHeight;

    if (Array.isArray(msg.suggestions) && msg.suggestions.length) {
      renderChips(msg.suggestions);
    }
  }

  function renderChips(chips) {
    const wrap = $("chat-chips");
    clear(wrap);
    for (const c of chips.slice(0, 5)) {
      wrap.appendChild(el("button", {
        type: "button",
        class: "chip-btn",
        onclick: () => submitCommand(c.prompt),
      }, c.label));
    }
  }

  function appendLogLine(entry) {
    const feed = $("log-feed");
    const line = el("div", { class: `log-line ${entry.level || ""}` }, `[${entry.time || ""}] [${entry.level || "INFO"}] ${entry.text || ""}`);
    feed.appendChild(line);
    feed.scrollTop = feed.scrollHeight;
  }

  function renderTasks(tasks) {
    const box = $("tasks-list");
    clear(box);
    if (!tasks.length) { box.appendChild(el("div", { class: "muted-note" }, "Список задач пуст.")); return; }
    for (const task of tasks) {
      const done = Boolean(task.done || task.completed);
      const row = el("div", { class: `row-item ${done ? "done" : ""}` });
      const left = el("div", { class: "row-left" });
      left.appendChild(el("button", {
        type: "button",
        class: `chk-btn ${done ? "checked" : ""}`,
        onclick: () => send("task_toggle", { id: task.id }),
      }, done ? "✓" : ""));
      left.appendChild(el("span", { class: "row-title" }, `#${task.id} ${task.text || task.title || ""}`));
      row.appendChild(left);
      row.appendChild(el("button", { type: "button", class: "del-btn", onclick: () => send("task_delete", { id: task.id }) }, "×"));
      box.appendChild(row);
    }
  }

  function renderReminders(rems) {
    const box = $("reminders-list");
    clear(box);
    if (!rems.length) { box.appendChild(el("div", { class: "muted-note" }, "Напоминаний нет.")); return; }
    for (const rem of rems) {
      const done = Boolean(rem.completed || rem.done);
      const row = el("div", { class: `row-item ${done ? "done" : ""}` });
      const left = el("div", { class: "row-left" });
      left.appendChild(el("span", { class: "time-tag" }, rem.remind_at || rem.time || "—"));
      left.appendChild(el("span", { class: "row-title" }, `#${rem.id} ${rem.text || ""}`));
      row.appendChild(left);
      const right = el("div", { class: "row-left", style: "flex:0" });
      if (!done) {
        right.appendChild(el("button", { type: "button", class: "hud-btn-sm", onclick: () => send("reminder_complete", { id: rem.id }) }, "✓"));
      }
      right.appendChild(el("button", { type: "button", class: "del-btn", onclick: () => send("reminder_delete", { id: rem.id }) }, "×"));
      row.appendChild(right);
      box.appendChild(row);
    }
  }

  function renderNotesAndExpenses(notes, expenses) {
    const nbox = $("notes-list");
    clear(nbox);
    if (!notes.length) { nbox.appendChild(el("div", { class: "muted-note" }, "Заметок нет.")); }
    for (const n of notes) {
      const row = el("div", { class: "row-item" });
      const left = el("div", { class: "row-left" });
      left.appendChild(el("span", { class: "row-title" }, `#${n.id} ${n.title ? n.title + " — " : ""}${n.content || n.text || ""}`));
      row.appendChild(left);
      row.appendChild(el("button", { type: "button", class: "del-btn", onclick: () => send("note_delete", { id: n.id }) }, "×"));
      nbox.appendChild(row);
    }

    const ebox = $("expenses-list");
    clear(ebox);
    const items = (expenses && (expenses.items || expenses.expenses)) || [];
    const total = (expenses && (expenses.total || 0)) || 0;
    $("expenses-total").textContent = `${total} ₽`;
    for (const e of items.slice(-15).reverse()) {
      const row = el("div", { class: "row-item" });
      const left = el("div", { class: "row-left" });
      left.appendChild(el("span", { class: "time-tag" }, `${e.amount} ₽`));
      const noteTxt = e.note || e.description || "";
      left.appendChild(el("span", { class: "row-title" }, `${e.category || "разное"} ${noteTxt ? "— " + noteTxt : ""}`));
      row.appendChild(left);
      ebox.appendChild(row);
    }
  }

  function renderLists(lists) {
    const grid = $("lists-grid");
    clear(grid);
    if (!lists || !lists.length) { grid.appendChild(el("div", { class: "muted-note" }, "Списки ещё не созданы.")); return; }
    for (const lst of lists) {
      const name = lst.name || lst.title || "Список";
      const card = el("div", { class: "list-card" });
      const head = el("div", { class: "panel-head", style: "margin-bottom:4px" });
      head.appendChild(el("h2", {}, name));
      head.appendChild(el("button", { type: "button", class: "del-btn", onclick: () => send("list_delete", { name }) }, "×"));
      card.appendChild(head);
      for (const item of lst.items || []) {
        const done = Boolean(item.done || item.completed);
        const row = el("div", { class: `row-item ${done ? "done" : ""}` });
        const left = el("div", { class: "row-left" });
        left.appendChild(el("button", {
          type: "button",
          class: `chk-btn ${done ? "checked" : ""}`,
          onclick: () => send("list_toggle_item", { list_name: name, item_id: item.id }),
        }, done ? "✓" : ""));
        left.appendChild(el("span", { class: "row-title" }, item.text || String(item)));
        row.appendChild(left);
        row.appendChild(el("button", {
          type: "button",
          class: "del-btn",
          title: "Удалить пункт",
          onclick: () => send("list_delete_item", { list_name: name, item_id: item.id }),
        }, "×"));
        card.appendChild(row);
      }
      const addForm = el("form", { class: "inline-form" });
      const inp = el("input", { type: "text", placeholder: "Новый пункт..." });
      const btn = el("button", { type: "submit", class: "hud-btn-sm" }, "+");
      addForm.appendChild(inp);
      addForm.appendChild(btn);
      addForm.addEventListener("submit", (ev) => {
        ev.preventDefault();
        if (inp.value.trim()) {
          send("list_add_item", { list_name: name, text: inp.value.trim() });
          inp.value = "";
        }
      });
      card.appendChild(addForm);
      grid.appendChild(card);
    }
  }

  function renderMemory(memories) {
    const box = $("memory-list");
    clear(box);
    if (!memories.length) { box.appendChild(el("div", { class: "muted-note" }, "Долговременная память пуста.")); return; }
    for (const m of memories) {
      const row = el("div", { class: "row-item" });
      const left = el("div", { class: "row-left" });
      left.appendChild(el("span", { class: "time-tag" }, `#${m.id}`));
      left.appendChild(el("span", { class: "row-title" }, m.text || m.content || ""));
      row.appendChild(left);
      row.appendChild(el("button", { type: "button", class: "del-btn", onclick: () => send("memory_delete", { id: m.id }) }, "×"));
      box.appendChild(row);
    }
  }

  function syncModeCards(mode) {
    const active = mode || "local_only";
    $("set-llm-mode").value = active;
    document.querySelectorAll(".mode-card").forEach((btn) => {
      const isActive = btn.dataset.mode === active;
      btn.classList.toggle("active", isActive);
      btn.setAttribute("aria-pressed", String(isActive));
    });
    const secOllama = $("section-ollama");
    const secCloud = $("section-cloud");
    if (secOllama) secOllama.classList.toggle("dimmed", active === "cloud_only");
    if (secCloud) secCloud.classList.toggle("dimmed", active === "local_only");
    updateLlmBanner();
  }

  function updateLlmBanner() {
    const mode = $("set-llm-mode").value || "local_only";
    const localModel = $("set-local-model").value.trim() || "qwen3:8b";
    const cloudModel = $("set-cloud-model").value.trim();
    const bannerTxt = $("llm-banner-text");
    const bannerDot = $("llm-banner-dot");
    if (!bannerTxt || !bannerDot) return;
    const names = {
      local_only: "Только Ollama",
      smart_hybrid: "Умный гибрид",
      cloud_with_fallback: "Облако + резерв Ollama",
      cloud_only: "Только облако",
    };
    const isCloud = mode !== "local_only";
    bannerDot.className = `pill-dot ${isCloud ? "amber" : "cyan"}`;
    const target = mode === "cloud_only"
      ? `Cloud: ${cloudModel || "не указана"}`
      : (isCloud ? `Ollama: ${localModel} ⇄ Cloud: ${cloudModel || "не указана"}` : `Ollama: ${localModel}`);
    bannerTxt.textContent = `Активный контур: ${names[mode] || mode} • ${target}`;
  }

  function renderOllamaModels(info) {
    if (!info) return;
    const listEl = $("ollama-models-list");
    if (listEl) {
      clear(listEl);
      for (const m of info.models || []) {
        listEl.appendChild(el("option", { value: m }));
      }
    }
    const pill = $("ollama-status-pill");
    if (pill) {
      if (info.running === true) {
        const cnt = (info.models || []).length;
        pill.className = "status-chip-inline ok";
        pill.textContent = `Ollama онлайн (${cnt})`;
      } else if (info.running === false) {
        pill.className = "status-chip-inline err";
        pill.textContent = "Ollama не запущен";
      } else {
        pill.className = "status-chip-inline muted";
        pill.textContent = "не проверялось";
      }
    }
  }

  function renderSettings(s) {
    if (!s) return;
    $("set-local-model").value = s.local_model || "qwen3:8b";
    $("set-vision-model").value = s.vision_model || "qwen3-vl:4b";
    $("set-cloud-url").value = s.cloud_provider_url || "";
    $("set-cloud-model").value = s.cloud_model || "";
    $("set-cloud-mem").checked = Boolean(s.cloud_share_memory);
    $("set-cloud-files").checked = Boolean(s.cloud_allow_files);
    $("set-net-tools").checked = Boolean(s.allow_network_tools);
    $("set-sound").checked = Boolean(s.notification_sound);
    $("set-tts").checked = Boolean(s.speak_reminders);
    const keyBadge = $("key-status-badge");
    keyBadge.textContent = s.has_cloud_key ? "● Ключ сохранён в DPAPI" : "Ключ не задан";
    keyBadge.classList.toggle("missing", !s.has_cloud_key);
    const delBtn = $("btn-delete-cloud-key");
    if (delBtn) delBtn.disabled = !s.has_cloud_key;
    const ttsEngine = TTS_VOICE_OPTIONS[s.tts_engine] ? s.tts_engine : "gemini_tts";
    if ($("set-tts-engine")) $("set-tts-engine").value = ttsEngine;
    populateTtsVoices(ttsEngine, s.tts_voice || "Charon");
    if ($("set-tts-gemini-model")) $("set-tts-gemini-model").value = s.tts_gemini_model || "gemini-2.5-flash-preview-tts";
    if ($("set-tts-rate")) $("set-tts-rate").value = s.tts_rate || "+0%";
    if ($("set-tts-pitch")) $("set-tts-pitch").value = s.tts_pitch || "+0Hz";
    if ($("set-tts-ref-audio")) $("set-tts-ref-audio").value = s.tts_ref_audio || "";
    if ($("set-tts-ref-text")) $("set-tts-ref-text").value = s.tts_ref_text || "";
    const sampleBadge = $("tts-sample-badge");
    if (sampleBadge) {
      const p = String(s.tts_ref_audio || "").trim();
      const base = p ? p.split(/[\\/]/).pop() : "";
      sampleBadge.textContent = base ? `● ${base}` : "не загружен";
      sampleBadge.classList.toggle("missing", !base);
    }
    syncModeCards(s.llm_mode || "local_only");
    renderOllamaModels({
      running: s.ollama_running,
      models: s.installed_ollama_models || [],
    });
  }

  function applySnapshot(snap) {
    state = snap;
    renderStateBadge(snap.state || "idle");
    renderServices(snap);
    renderTelemetry(snap.telemetry);
    renderHome(snap);
    renderTasks(snap.tasks || []);
    renderReminders(snap.reminders || []);
    renderNotesAndExpenses(snap.notes || [], snap.expenses || {});
    renderLists(snap.lists || []);
    renderMemory(snap.memories || []);
    // Не затираем несохранённые правки пользователя в форме при фоновых snapshot
    if (!settingsInitialized || !settingsDirty) {
      renderSettings(snap.settings || {});
      settingsInitialized = true;
    }

    const cf = $("chat-feed");
    clear(cf);
    for (const m of snap.chat || []) appendChatBubble(m);

    const lf = $("log-feed");
    clear(lf);
    for (const l of snap.logs || []) appendLogLine(l);
  }

  // ==================== COMMAND BAR / ФАЙЛЫ / SLASH / CTRL+V ====================
  const ALLOWED_ATTACH_RE = /\.(png|jpe?g|webp|gif|bmp|pdf|docx|txt|md|csv|json|py|js|html|css|log|xlsx|pptx|xml|yaml|yml|zip)$/i;
  const MAX_ATTACH_BYTES = 15 * 1024 * 1024;

  function renderPendingAttachments() {
    const bar = $("attached-files-bar");
    if (!bar) return;
    clear(bar);
    if (!pendingAttachments.length) {
      bar.hidden = true;
      return;
    }
    pendingAttachments.forEach((att, idx) => {
      const chip = el("div", { class: "attach-badge", title: att.name });
      const icon = att.isImage ? "🖼 " : "📄 ";
      chip.appendChild(el("span", {}, `${icon}${att.name}`));
      const rm = el("button", { type: "button", "aria-label": `Убрать ${att.name}` }, "×");
      rm.addEventListener("click", () => {
        pendingAttachments.splice(idx, 1);
        renderPendingAttachments();
      });
      chip.appendChild(rm);
      bar.appendChild(chip);
    });
    bar.hidden = false;
  }

  function addFilesToAttachments(fileList) {
    const files = Array.from(fileList || []);
    for (const file of files) {
      if (pendingAttachments.length >= 6) {
        showToast("amber", "Лимит вложений", "Можно прикрепить до 6 файлов за один запрос.");
        break;
      }
      const isImage = Boolean(file.type && file.type.startsWith("image/"));
      if (!isImage && !ALLOWED_ATTACH_RE.test(file.name || "")) {
        showToast("error", "Файл не поддерживается", `Формат «${file.name}» нельзя прикрепить.`);
        continue;
      }
      if (file.size > MAX_ATTACH_BYTES) {
        showToast("error", "Файл слишком большой", `${file.name} превышает 15 МБ.`);
        continue;
      }
      const reader = new FileReader();
      reader.onload = () => {
        const fname = file.name || (isImage ? "screenshot.png" : "file.txt");
        pendingAttachments.push({ name: fname, data_b64: String(reader.result || ""), isImage });
        renderPendingAttachments();
        if (!$("cmd-input").value.trim()) {
          $("cmd-input").value = isImage ? "опиши что на картинке" : "изучи прикреплённый файл";
        }
      };
      reader.readAsDataURL(file);
    }
  }

  function submitCommand(rawText) {
    const text = String(rawText || "").trim();
    if (!text && !pendingAttachments.length) return;
    hideSlashMenu();
    send("chat_send", {
      text,
      attachments: pendingAttachments.map((a) => ({ name: a.name, data_b64: a.data_b64 })),
    });
    clearAttachment();
    $("cmd-input").value = "";
    if (currentView === "home") showView("chat");
  }

  function clearAttachment() {
    pendingAttachments = [];
    renderPendingAttachments();
    if ($("inp-chat-file")) $("inp-chat-file").value = "";
  }

  function hideSlashMenu() {
    $("slash-popup").hidden = true;
  }

  function updateSlashMenu(val) {
    const pop = $("slash-popup");
    if (!val.startsWith("/")) { pop.hidden = true; return; }
    const q = val.toLowerCase();
    const list = SLASH_COMMANDS.filter((c) => q === "/" || c.cmd.includes(q) || c.desc.toLowerCase().includes(q.slice(1)));
    clear(pop);
    if (!list.length) { pop.hidden = true; return; }
    for (const item of list) {
      const btn = el("button", {
        type: "button",
        class: "slash-item",
        onclick: () => {
          hideSlashMenu();
          $("cmd-input").value = "";
          if (item.nav) showView(item.nav);
          else if (item.send) submitCommand(item.send);
        },
      });
      btn.appendChild(el("code", {}, item.cmd));
      btn.appendChild(el("span", {}, item.desc));
      pop.appendChild(btn);
    }
    pop.hidden = false;
  }

  // ==================== ПАЛИТРА CTRL+K & ДИАЛОГИ ====================
  const paletteDlg = $("palette-dialog");
  const confirmDlg = $("confirm-dialog");

  function renderPaletteResults(query) {
    const box = $("palette-results");
    clear(box);
    const q = String(query || "").trim().toLowerCase();
    const items = PALETTE_ITEMS.filter((i) => !q || i.label.toLowerCase().includes(q));
    for (const item of items) {
      box.appendChild(el("button", {
        type: "button",
        class: "palette-item",
        onclick: () => {
          paletteDlg.close();
          if (item.nav) showView(item.nav);
          else if (item.action === "power_off") send("power_off_models");
          else if (item.send) submitCommand(item.send);
        },
      }, item.label));
    }
  }

  function openPalette() {
    if (!paletteDlg.open) {
      $("palette-input").value = "";
      renderPaletteResults("");
      paletteDlg.showModal();
    }
  }

  // Fallback light-dismiss для браузеров без dialog.closedBy (modern-web-guidance)
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    let pressedOutside = false;
    const isOutside = (e, d) => {
      const r = d.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    paletteDlg.addEventListener("pointerdown", (e) => { pressedOutside = isOutside(e, paletteDlg); });
    paletteDlg.addEventListener("pointerup", (e) => { if (pressedOutside && isOutside(e, paletteDlg)) paletteDlg.close(); });
  }

  let pendingLocalConfirm = null;

  function askLocalConfirm(title, details, onApprove) {
    activeConfirmId = null;
    pendingLocalConfirm = onApprove;
    $("confirm-tool-label").textContent = title;
    $("confirm-details").textContent = details;
    if (!confirmDlg.open) confirmDlg.showModal();
  }

  confirmDlg.addEventListener("close", () => {
    const approved = confirmDlg.returnValue === "approve";
    confirmDlg.returnValue = "";
    if (pendingLocalConfirm) {
      const fn = pendingLocalConfirm;
      pendingLocalConfirm = null;
      if (approved) fn();
      return;
    }
    if (activeConfirmId) {
      send("confirm_response", { id: activeConfirmId, approved });
      activeConfirmId = null;
    }
  });

  // ==================== ПРИВЯЗКА СОБЫТИЙ ====================
  document.querySelectorAll(".nav-btn").forEach((b) => {
    b.addEventListener("click", () => showView(b.dataset.view));
  });
  document.querySelectorAll("[data-jump]").forEach((b) => {
    b.addEventListener("click", () => showView(b.dataset.jump));
  });
  document.querySelectorAll("[data-view-jump]").forEach((b) => {
    b.addEventListener("click", () => showView(b.dataset.viewJump));
  });
  document.querySelectorAll("[data-cmd]").forEach((b) => {
    b.addEventListener("click", () => submitCommand(b.dataset.cmd));
  });

  $("chip-llm").addEventListener("click", () => showView("settings"));
  $("chip-voice").addEventListener("click", () => send("toggle_voice"));
  if ($("arc-voice-btn")) $("arc-voice-btn").addEventListener("click", () => send("toggle_voice"));
  $("btn-mic").addEventListener("click", () => send("toggle_voice"));
  $("btn-power-off").addEventListener("click", () => send("power_off_models"));
  $("btn-settings-vram").addEventListener("click", () => send("power_off_models"));
  $("btn-validate-project").addEventListener("click", () => send("run_validation"));
  $("btn-clear-chat").addEventListener("click", () => send("clear_chat"));
  $("btn-clear-tasks").addEventListener("click", () => {
    const cnt = ((state && state.tasks) || []).length;
    if (!cnt) { showToast("", "Задачи", "Список задач уже пуст."); return; }
    askLocalConfirm("Удалить все задачи?", `Будут удалены все задачи (${cnt} шт.). Действие необратимо.`, () => send("tasks_clear"));
  });
  $("btn-clear-reminders").addEventListener("click", () => {
    const cnt = ((state && state.reminders) || []).length;
    if (!cnt) { showToast("", "Напоминания", "Список напоминаний уже пуст."); return; }
    askLocalConfirm("Удалить все напоминания?", `Будут удалены все напоминания (${cnt} шт.). Действие необратимо.`, () => send("reminders_clear"));
  });
  $("btn-clear-notes").addEventListener("click", () => {
    const cnt = ((state && state.notes) || []).length;
    if (!cnt) { showToast("", "Заметки", "Список заметок уже пуст."); return; }
    askLocalConfirm("Удалить все заметки?", `Будут удалены все заметки (${cnt} шт.). Действие необратимо.`, () => send("notes_clear"));
  });
  $("btn-clear-lists").addEventListener("click", () => {
    const cnt = ((state && state.lists) || []).length;
    if (!cnt) { showToast("", "Списки", "Списков пока нет."); return; }
    askLocalConfirm("Удалить все списки?", `Будут удалены все списки и их пункты (${cnt} шт.). Действие необратимо.`, () => send("lists_clear"));
  });

  $("btn-send").addEventListener("click", () => submitCommand($("cmd-input").value));
  $("cmd-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); submitCommand($("cmd-input").value); }
    else if (e.key === "Escape") hideSlashMenu();
  });
  $("cmd-input").addEventListener("input", (e) => updateSlashMenu(e.target.value));
  $("cmd-input").addEventListener("paste", (e) => {
    const items = (e.clipboardData && e.clipboardData.items) || [];
    const pastedFiles = [];
    for (const it of items) {
      if (it.kind === "file") {
        const f = it.getAsFile();
        if (f) pastedFiles.push(f);
      }
    }
    if (pastedFiles.length) {
      addFilesToAttachments(pastedFiles);
      e.preventDefault();
    }
  });
  if ($("btn-attach") && $("inp-chat-file")) {
    $("btn-attach").addEventListener("click", () => $("inp-chat-file").click());
    $("inp-chat-file").addEventListener("change", (e) => {
      addFilesToAttachments(e.target.files);
      e.target.value = "";
    });
  }
  for (const dropTarget of [$("command-bar-wrap"), $("view-chat")]) {
    if (!dropTarget) continue;
    dropTarget.addEventListener("dragover", (e) => {
      e.preventDefault();
      if ($("command-bar-wrap")) $("command-bar-wrap").classList.add("drag-over");
    });
    dropTarget.addEventListener("dragleave", () => {
      if ($("command-bar-wrap")) $("command-bar-wrap").classList.remove("drag-over");
    });
    dropTarget.addEventListener("drop", (e) => {
      e.preventDefault();
      if ($("command-bar-wrap")) $("command-bar-wrap").classList.remove("drag-over");
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
        addFilesToAttachments(e.dataTransfer.files);
      }
    });
  }

  $("palette-close").addEventListener("click", () => paletteDlg.close());
  $("palette-input").addEventListener("input", (e) => renderPaletteResults(e.target.value));
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      openPalette();
    }
  });

  // Формы CRUD
  $("form-task").addEventListener("submit", (e) => {
    e.preventDefault();
    const v = $("inp-task").value.trim();
    if (v) { send("task_add", { text: v }); $("inp-task").value = ""; }
  });
  $("form-reminder").addEventListener("submit", (e) => {
    e.preventDefault();
    const t = $("inp-rem-text").value.trim();
    const w = $("inp-rem-time").value.trim() || "через 1 час";
    if (t) { send("reminder_add", { text: t, time: w }); $("inp-rem-text").value = ""; $("inp-rem-time").value = ""; }
  });
  $("form-note").addEventListener("submit", (e) => {
    e.preventDefault();
    const ti = $("inp-note-title").value.trim();
    const b = $("inp-note-body").value.trim();
    if (ti || b) { send("note_add", { title: ti, content: b }); $("inp-note-title").value = ""; $("inp-note-body").value = ""; }
  });
  $("form-expense").addEventListener("submit", (e) => {
    e.preventDefault();
    const amt = parseFloat($("inp-exp-amount").value);
    if (!Number.isNaN(amt) && amt > 0) {
      send("expense_add", { amount: amt, category: $("inp-exp-cat").value.trim() || "разное", description: $("inp-exp-desc").value.trim() });
      $("inp-exp-amount").value = ""; $("inp-exp-desc").value = "";
    }
  });
  $("form-list").addEventListener("submit", (e) => {
    e.preventDefault();
    const n = $("inp-list-name").value.trim();
    if (n) { send("list_create", { name: n }); $("inp-list-name").value = ""; }
  });
  $("form-memory").addEventListener("submit", (e) => {
    e.preventDefault();
    const txt = $("inp-memory").value.trim();
    if (txt) { send("memory_add", { text: txt }); $("inp-memory").value = ""; }
  });

  function collectSettingsPayload() {
    return {
      llm_mode: $("set-llm-mode").value,
      local_model: $("set-local-model").value.trim() || "qwen3:8b",
      vision_model: $("set-vision-model").value.trim() || "qwen3-vl:4b",
      cloud_provider_url: $("set-cloud-url").value.trim(),
      cloud_model: $("set-cloud-model").value.trim(),
      cloud_api_key: $("set-cloud-key").value.trim(),
      cloud_share_memory: $("set-cloud-mem").checked,
      cloud_allow_files: $("set-cloud-files").checked,
      allow_network_tools: $("set-net-tools").checked,
      notification_sound: $("set-sound").checked,
      speak_reminders: $("set-tts").checked,
      tts_engine: $("set-tts-engine") ? $("set-tts-engine").value : "gemini_tts",
      tts_voice: $("set-tts-voice") ? $("set-tts-voice").value : "Charon",
      tts_rate: $("set-tts-rate") ? $("set-tts-rate").value : "+0%",
      tts_pitch: $("set-tts-pitch") ? $("set-tts-pitch").value : "+0Hz",
      tts_gemini_model: $("set-tts-gemini-model") ? $("set-tts-gemini-model").value : "gemini-2.5-flash-preview-tts",
      tts_ref_audio: $("set-tts-ref-audio") ? $("set-tts-ref-audio").value.trim() : "",
      tts_ref_text: $("set-tts-ref-text") ? $("set-tts-ref-text").value.trim() : "",
    };
  }
  function collectTtsPayload() {
    return {
      tts_engine: $("set-tts-engine") ? $("set-tts-engine").value : "gemini_tts",
      tts_voice: $("set-tts-voice") ? $("set-tts-voice").value : "Charon",
      tts_rate: $("set-tts-rate") ? $("set-tts-rate").value : "+0%",
      tts_pitch: $("set-tts-pitch") ? $("set-tts-pitch").value : "+0Hz",
      tts_gemini_model: $("set-tts-gemini-model") ? $("set-tts-gemini-model").value : "gemini-2.5-flash-preview-tts",
      tts_ref_audio: $("set-tts-ref-audio") ? $("set-tts-ref-audio").value.trim() : "",
      tts_ref_text: $("set-tts-ref-text") ? $("set-tts-ref-text").value.trim() : "",
    };
  }
  function saveTtsImmediately() {
    send("tts_save", collectTtsPayload());
  }
  if ($("set-tts-engine")) {
    $("set-tts-engine").addEventListener("change", (e) => {
      populateTtsVoices(e.target.value, "");
      saveTtsImmediately();
    });
  }
  for (const tid of ["set-tts-voice", "set-tts-rate", "set-tts-pitch", "set-tts-gemini-model", "set-tts-ref-text"]) {
    const node = $(tid);
    if (node) node.addEventListener("change", saveTtsImmediately);
  }
  if ($("btn-tts-preview")) {
    $("btn-tts-preview").addEventListener("click", () => {
      // Сохраняем выбранные параметры голоса сразу, чтобы голосовой чат говорил тем же голосом
      saveTtsImmediately();
      send("tts_preview", collectTtsPayload());
    });
  }
  const settingsFormEl = $("form-settings");
  if (settingsFormEl) {
    settingsFormEl.addEventListener("input", () => { settingsDirty = true; });
    settingsFormEl.addEventListener("change", () => { settingsDirty = true; });
  }
  if ($("btn-tts-stop")) {
    $("btn-tts-stop").addEventListener("click", () => {
      send("tts_stop");
    });
  }
  if ($("inp-tts-sample")) {
    $("inp-tts-sample").addEventListener("change", (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      if (file.size > 8 * 1024 * 1024) {
        showToast("error", "Образец голоса", "Файл больше 8 МБ. Загрузите короткий клип 5–15 секунд.");
        e.target.value = "";
        return;
      }
      const reader = new FileReader();
      reader.onload = () => {
        send("tts_upload_sample", {
          filename: file.name,
          data_b64: String(reader.result || ""),
        });
      };
      reader.readAsDataURL(file);
    });
  }
  document.querySelectorAll(".mode-card").forEach((btn) => {
    btn.addEventListener("click", () => syncModeCards(btn.dataset.mode));
  });
  document.querySelectorAll(".preset-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const preset = CLOUD_PRESETS[btn.dataset.preset];
      if (!preset) return;
      $("set-cloud-url").value = preset.url;
      $("set-cloud-model").value = preset.model;
      if ($("set-llm-mode").value === "local_only") {
        syncModeCards("smart_hybrid");
      } else {
        updateLlmBanner();
      }
      showToast("", "Пресет применён", `${btn.textContent}: введите API-ключ и нажмите «Проверить облако».`);
    });
  });
  $("set-local-model").addEventListener("input", updateLlmBanner);
  $("set-cloud-model").addEventListener("input", updateLlmBanner);
  $("btn-ollama-refresh").addEventListener("click", () => send("ollama_list_models", { notify: true }));
  $("btn-ollama-test").addEventListener("click", () => send("ollama_test", collectSettingsPayload()));
  $("btn-delete-cloud-key").addEventListener("click", () => {
    askLocalConfirm("Удалить API-ключ?", "Сохранённый облачный ключ будет удалён из Windows DPAPI.", () => send("cloud_delete_key"));
  });
  $("form-settings").addEventListener("submit", (e) => {
    e.preventDefault();
    settingsDirty = false;
    send("settings_save", collectSettingsPayload());
    $("set-cloud-key").value = "";
  });
  $("btn-test-cloud").addEventListener("click", () => {
    send("cloud_test", collectSettingsPayload());
  });

  // ==================== WEBSOCKET ПОДКЛЮЧЕНИЕ ====================
  function connectWS() {
    if (!wsPort) {
      showToast("error", "Нет порта WebSocket", "Запустите HUD командой: python main.py --hud");
      return;
    }
    const url = `ws://127.0.0.1:${wsPort}/?token=${encodeURIComponent(token)}`;
    ws = new WebSocket(url);

    ws.addEventListener("open", () => {
      renderStateBadge("idle", "СИСТЕМА ГОТОВА");
    });

    ws.addEventListener("message", (ev) => {
      let data;
      try { data = JSON.parse(ev.data); } catch { return; }
      const { type, payload } = data;
      if (type === "snapshot") applySnapshot(payload);
      else if (type === "state") renderStateBadge(payload.state, payload.text);
      else if (type === "audio_level" && window.AkakiyCoreHUD) window.AkakiyCoreHUD.setAudioLevel(payload.level);
      else if (type === "telemetry") renderTelemetry(payload);
      else if (type === "chat_message") appendChatBubble(payload);
      else if (type === "log") appendLogLine(payload);
      else if (type === "service_status") renderServices({ ...(state || {}), ...payload });
      else if (type === "ollama_models") renderOllamaModels(payload);
      else if (type === "toast") showToast(payload.kind, payload.title, payload.text);
      else if (type === "reminder_due") showToast("amber", `НАПОМИНАНИЕ ${payload.remind_at || ""}`, payload.text);
      else if (type === "confirm_request") {
        activeConfirmId = payload.id;
        $("confirm-tool-label").textContent = `Инструмент: ${payload.tool}`;
        $("confirm-details").textContent = payload.details || "";
        if (!confirmDlg.open) confirmDlg.showModal();
      }
    });

    ws.addEventListener("close", () => {
      renderStateBadge("error", "ПЕРЕПОДКЛЮЧЕНИЕ...");
      setTimeout(connectWS, 2000);
    });
  }
  connectWS();
})();
