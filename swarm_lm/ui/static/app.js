let lastStatus = null;
let chatHistory = [];
let activeTab = "lobby";
let lobbyFilter = "all";
let lastRecommendCmd = "";

const SKILLS_STORAGE_KEY = "swarmlm_local_skills_v1";
const SETTINGS_STORAGE_KEY = "swarmlm_settings_v1";
const DEFAULT_SETTINGS = {
  lang: "en",
  nickname: "@you",
  tray: true,
  autostart: false,
  device: "auto",
  vramGb: 4,
  schedule: "auto",
  autoSlice: true,
  rotateChain: true,
  defaultTee: false,
  verifiedOnly: false,
  dtype: "int8",
  failoverMs: 1000,
  temp: 0.7,
  rep: 1.15,
  dht: true,
  askDeleteWeights: true,
};

const I18N = {
  en: {
    invite: "Invite",
    sec_workspace: "Workspace",
    sec_extensions: "Extensions",
    sec_system: "Node",
    nav_models: "Models",
    nav_chat: "Chat",
    nav_skills: "Skills",
    nav_plugins: "Plugins",
    nav_node: "My Node",
    settings: "Settings",
    set_general_title: "Profile & System",
    set_lang_label: "Language",
    set_nick_label: "Display name in lobby",
    models_title: "Models in this network",
    models_sub: "Pick a ready model to chat or help launch a waiting one.",
    launch_model: "+ Launch model",
    filter_all: "All",
    filter_ready: "Ready",
    filter_waiting: "Waiting",
    sum_peers: "Peers online",
    sum_ready: "Ready models",
    sum_waiting: "Waiting for peers",
    ready_badge: "Ready to chat",
    waiting_badge: "Waiting for peers",
    open_chat: "Open chat",
    help_launch: "Help launch",
    chat_params: "Parameters",
    new_chat: "New chat",
    send: "Send",
    chat_placeholder: "Type a message...",
    all_skills: "All skills →",
    skills_title: "Chat Skills",
    skills_sub: "Toggle response styles in one click. Stored locally on your PC only.",
    new_skill: "+ New skill",
    plugins_title: "Plugins & Integrations",
    plugins_sub: "Extend your local desktop client with P2P discovery, local API, and tools.",
    node_title: "My Node & Contribution",
    node_sub: "Share spare resources and earn quotas for steady uptime.",
    apply: "Apply",
    online: "online",
    offline: "offline",
    quota_prefix: "Quota",
    leave_node: "Stop / Leave Node",
    leave_node_title: "Stop Seed Node?",
    leave_node_sub: "Your node will go offline and stop serving model layers to the swarm.",
    delete_weights_chk: "Also delete downloaded layer weights from disk",
    cache_free_hint: "Currently cached:",
    cancel: "Cancel",
    confirm_leave_node: "Stop Node",
    cache_title: "Model Weights Cache",
    clear_cache: "Clear cache",
    ask_delete_weights_title: "Ask to delete weights when leaving node",
    ask_delete_weights_desc: "Show a checkbox to free downloaded layer shards when stopping My Node",
  },
  ru: {
    invite: "Пригласить",
    sec_workspace: "Работа",
    sec_extensions: "Расширения",
    sec_system: "Узел",
    nav_models: "Модели",
    nav_chat: "Чат",
    nav_skills: "Скиллы",
    nav_plugins: "Плагины",
    nav_node: "Мой узел",
    settings: "Настройки",
    set_general_title: "Профиль и система",
    set_lang_label: "Язык",
    set_nick_label: "Ваше имя в лобби",
    models_title: "Модели в этой сети",
    models_sub: "Выберите готовую модель для чата или помогите добрать слои ожидающей.",
    launch_model: "+ Запустить модель",
    filter_all: "Все",
    filter_ready: "Готовы",
    filter_waiting: "Ждут участников",
    sum_peers: "Участников в сети",
    sum_ready: "Готовых моделей",
    sum_waiting: "Ожидают участников",
    ready_badge: "Готова к чату",
    waiting_badge: "Ждёт участников",
    open_chat: "Открыть чат",
    help_launch: "Помочь запустить",
    chat_params: "Параметры",
    new_chat: "Новый чат",
    send: "Отправить",
    chat_placeholder: "Напишите сообщение...",
    all_skills: "Все скиллы →",
    skills_title: "Скиллы для чата",
    skills_sub: "Включайте нужные роли и правила ответа одним кликом. Хранятся только на вашем ПК.",
    new_skill: "+ Новый скилл",
    plugins_title: "Плагины и интеграции",
    plugins_sub: "Расширения десктоп-клиента: P2P без сервера, локальный API и инструменты.",
    node_title: "Мой узел и вклад в сеть",
    node_sub: "Вы делитесь частью ресурсов и получаете квоты за стабильный аптайм.",
    apply: "Применить",
    online: "онлайн",
    offline: "офлайн",
    quota_prefix: "Квота",
    leave_node: "Выйти из ноды",
    leave_node_title: "Выйти из сид-ноды?",
    leave_node_sub: "Ваша нода перейдёт в офлайн и перестанет раздавать слои модели в сеть.",
    delete_weights_chk: "Также удалить скачанные веса слоёв с диска",
    cache_free_hint: "Сейчас в кэше:",
    cancel: "Отмена",
    confirm_leave_node: "Остановить ноду",
    cache_title: "Кэш весов моделей",
    clear_cache: "Очистить кэш",
    ask_delete_weights_title: "Предлагать удалять веса при выходе из ноды",
    ask_delete_weights_desc: "Показывать галку очистки скачанных шардов при остановке «Моего узла»",
  },
};

function t(key) {
  const lang = appSettings && appSettings.lang === "ru" ? "ru" : "en";
  return (I18N[lang] && I18N[lang][key]) || I18N.en[key] || key;
}

function applyLanguage() {
  const lang = appSettings.lang === "ru" ? "ru" : "en";
  document.documentElement.lang = lang;
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const k = el.getAttribute("data-i18n");
    if (k) el.textContent = t(k);
  });
  const quickBtn = document.getElementById("btn-lang-quick");
  if (quickBtn) quickBtn.textContent = lang.toUpperCase();

  // Translate main section headers & buttons cleanly
  const setText = (sel, key) => {
    const el = document.querySelector(sel);
    if (el) el.textContent = t(key);
  };
  setText("#tab-lobby .panel-header h2", "models_title");
  setText("#tab-lobby .panel-header .subtitle", "models_sub");
  setText("#btn-open-announce-modal", "launch_model");
  setText('[data-filter="all"]', "filter_all");
  setText('[data-filter="ready"]', "filter_ready");
  setText('[data-filter="waiting"]', "filter_waiting");
  const sumLabels = document.querySelectorAll("#tab-lobby .summary-label");
  if (sumLabels.length >= 3) {
    sumLabels[0].textContent = t("sum_peers");
    sumLabels[1].textContent = t("sum_ready");
    sumLabels[2].textContent = t("sum_waiting");
  }
  setText("#btn-toggle-chat-opts", "chat_params");
  setText("#btn-new-chat", "new_chat");
  setText("#btn-send", "send");
  setText("#btn-go-skills", "all_skills");
  setText("#tab-skills .panel-header h2", "skills_title");
  setText("#tab-skills .panel-header .subtitle", "skills_sub");
  setText("#btn-open-skill-modal", "new_skill");
  setText("#tab-seeding .panel-header h2", "node_title");
  setText("#tab-seeding .panel-header .subtitle", "node_sub");
  setText("#btn-apply-limits", "apply");
  const inp = document.getElementById("prompt-input");
  if (inp) inp.placeholder = t("chat_placeholder");
}

function loadSettings() {
  try {
    const raw = localStorage.getItem(SETTINGS_STORAGE_KEY);
    if (raw) return { ...DEFAULT_SETTINGS, ...JSON.parse(raw) };
  } catch (_) {}
  return { ...DEFAULT_SETTINGS };
}

let appSettings = loadSettings();

function saveSettings() {
  try {
    localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(appSettings));
  } catch (_) {}
}

function applySettingsToUI() {
  document.getElementById("inp-model-host").value = appSettings.nickname;
  document.getElementById("chk-tee").checked = !!appSettings.defaultTee;
  document.getElementById("sel-dtype").value = appSettings.dtype;
  document.getElementById("num-temp").value = appSettings.temp;
  document.getElementById("num-rep").value = appSettings.rep;
  const sbTransport = document.getElementById("sb-transport");
  if (sbTransport) {
    sbTransport.textContent = `Onion • ${appSettings.dtype.toUpperCase()} • ${appSettings.vramGb} GB VRAM${appSettings.dht ? " • DHT" : ""}`;
  }
  document.getElementById("set-api-url").textContent = `${window.location.origin}/v1`;
}

function populateSettingsModal() {
  document.getElementById("set-lang").value = appSettings.lang || "en";
  document.getElementById("set-nickname").value = appSettings.nickname;
  document.getElementById("set-tray").checked = !!appSettings.tray;
  document.getElementById("set-autostart").checked = !!appSettings.autostart;
  document.getElementById("set-device").value = appSettings.device;
  document.getElementById("set-vram").value = appSettings.vramGb;
  document.getElementById("set-vram-val").textContent = `${appSettings.vramGb} ГБ`;
  document.getElementById("set-schedule").value = appSettings.schedule;
  document.getElementById("set-auto-slice").checked = !!appSettings.autoSlice;
  document.getElementById("set-rotate-chain").checked = !!appSettings.rotateChain;
  document.getElementById("set-default-tee").checked = !!appSettings.defaultTee;
  document.getElementById("set-verified-only").checked = !!appSettings.verifiedOnly;
  document.getElementById("set-dtype").value = appSettings.dtype;
  document.getElementById("set-failover-ms").value = String(appSettings.failoverMs);
  document.getElementById("set-temp").value = appSettings.temp;
  document.getElementById("set-rep").value = appSettings.rep;
  document.getElementById("set-dht").checked = !!appSettings.dht;
  const askDel = document.getElementById("set-ask-delete-weights");
  if (askDel) askDel.checked = appSettings.askDeleteWeights !== false;
}
const DEFAULT_SKILLS = [
  {
    id: "code-review",
    name: "Strict Code Review",
    tag: "Разработка",
    prompt: "Выполняй строгий разбор кода: указывай баги, гонки, утечки памяти и слабые места архитектуры кратким списком.",
    enabled: false,
    builtin: true,
  },
  {
    id: "concise",
    name: "Без воды",
    tag: "Стиль",
    prompt: "Отвечай предельно кратко и по делу, без вводных фраз и общих рассуждений.",
    enabled: true,
    builtin: true,
  },
  {
    id: "translator",
    name: "Технический перевод RU/EN",
    tag: "Текст",
    prompt: "Переводи технический текст точно, сохраняя терминологию и идентификаторы кода.",
    enabled: false,
    builtin: true,
  },
  {
    id: "architect",
    name: "Архитектор систем",
    tag: "Дизайн",
    prompt: "Оценивай решения с точки зрения надёжности, сетевых задержек, отказоустойчивости и простоты поддержки.",
    enabled: false,
    builtin: true,
  },
];

function loadSkills() {
  try {
    const raw = localStorage.getItem(SKILLS_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed) && parsed.length > 0) return parsed;
    }
  } catch (_) {}
  return DEFAULT_SKILLS.map((s) => ({ ...s }));
}

let skills = loadSkills();

function saveSkills() {
  try {
    localStorage.setItem(SKILLS_STORAGE_KEY, JSON.stringify(skills));
  } catch (_) {}
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.classList.add("hidden"), 2600);
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// Section navigation (Left Sidebar)
function switchTab(tabName) {
  activeTab = tabName;
  document.querySelectorAll(".side-item").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tabName);
  });
  document.querySelectorAll(".panel").forEach((p) => {
    p.classList.toggle("active", p.id === `tab-${tabName}`);
  });
}

document.querySelectorAll(".side-item").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

function getModelLogoHtml(modelName, size = 24) {
  const n = (modelName || "").toLowerCase();
  if (n.includes("qwen")) {
    return `<span style="width:${size}px;height:${size}px;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;" title="Qwen"><svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none"><path d="M12.604 1.34c.393.69.784 1.382 1.174 2.075a.18.18 0 00.157.091h5.552c.174 0 .322.11.446.327l1.454 2.57c.19.337.24.478.024.837-.26.43-.513.864-.76 1.3l-.367.658c-.106.196-.223.28-.04.512l2.652 4.637c.172.301.111.494-.043.77-.437.785-.882 1.564-1.335 2.34-.159.272-.352.375-.68.37-.777-.016-1.552-.01-2.327.016a.099.099 0 00-.081.05 575.097 575.097 0 01-2.705 4.74c-.169.293-.38.363-.725.364-.997.003-2.002.004-3.017.002a.537.537 0 01-.465-.271l-1.335-2.323a.09.09 0 00-.083-.049H4.982c-.285.03-.553-.001-.805-.092l-1.603-2.77a.543.543 0 01-.002-.54l1.207-2.12a.198.198 0 000-.197 550.951 550.951 0 01-1.875-3.272l-.79-1.395c-.16-.31-.173-.496.095-.965.465-.813.927-1.625 1.387-2.436.132-.234.304-.334.584-.335a338.3 338.3 0 012.589-.001.124.124 0 00.107-.063l2.806-4.895a.488.488 0 01.422-.246c.524-.001 1.053 0 1.583-.006L11.704 1c.341-.003.724.032.9.34zm-3.432.403a.06.06 0 00-.052.03L6.254 6.788a.157.157 0 01-.135.078H3.253c-.056 0-.07.025-.041.074l5.81 10.156c.025.042.013.062-.034.063l-2.795.015a.218.218 0 00-.2.116l-1.32 2.31c-.044.078-.021.118.068.118l5.716.008c.046 0 .08.02.104.061l1.403 2.454c.046.081.092.082.139 0l5.006-8.76.783-1.382a.055.055 0 01.096 0l1.424 2.53a.122.122 0 00.107.062l2.763-.02a.04.04 0 00.035-.02.041.041 0 000-.04l-2.9-5.086a.108.108 0 010-.113l.293-.507 1.12-1.977c.024-.041.012-.062-.035-.062H9.2c-.059 0-.073-.026-.043-.077l1.434-2.505a.107.107 0 000-.114L9.225 1.774a.06.06 0 00-.053-.031zm6.29 8.02c.046 0 .058.02.034.06l-.832 1.465-2.613 4.585a.056.056 0 01-.05.029.058.058 0 01-.05-.029L8.498 9.841c-.02-.034-.01-.052.028-.054l.216-.012 6.722-.012z" fill="#615CED"/></svg></span>`;
  }
  if (n.includes("deepseek")) {
    return `<span style="width:${size}px;height:${size}px;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;" title="DeepSeek"><svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none"><path d="M22.34 5.93c-.45-.3-.82-.12-1.17.16-.45.35-.88.72-1.43.89-.86.26-1.64-.04-2.34-.54-.55-.39-1.08-.8-1.71-1.05-1.05-.42-2.12-.36-3.15.08-.44.19-.85.44-1.26.67-.31.18-.62.3-.99.21-.39-.1-.76-.27-1.15-.35-1.19-.24-2.18.23-2.97 1.07-.32.34-.59.73-.89 1.09-.24.28-.53.47-.91.47-.42 0-.77-.19-1.08-.44-.41-.32-.81-.66-1.25-.95-.38-.25-.78-.24-1.03.11-.24.33-.19.72-.06 1.08.28.76.62 1.49.94 2.23.22.52.27 1.04.06 1.57-.32.8-.49 1.63-.44 2.51.12 2.25 1.38 3.93 3.45 4.86 1.56.7 3.22.86 4.91.7 2.59-.24 4.84-1.25 6.76-3.02 1.67-1.54 2.81-3.42 3.35-5.64.26-1.07.37-2.16.21-3.26-.08-.54-.21-1.06-.86-1.39zM16.1 11.4c-.52 0-.94-.42-.94-.94 0-.52.42-.94.94-.94.52 0 .94.42.94.94 0 .52-.42.94-.94.94z" fill="#4D6BFE"/></svg></span>`;
  }
  if (n.includes("llama")) {
    return `<span style="width:${size}px;height:${size}px;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;" title="Meta Llama"><svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none"><path d="M6.897 4h-.024l-.031 2.615h.022c1.715 0 3.046 1.357 5.94 6.246l.175.297.012.02 1.62-2.438-.012-.019a48.763 48.763 0 00-1.098-1.716 28.01 28.01 0 00-1.175-1.629C10.413 4.932 8.812 4 6.896 4z" fill="#0081FB"/><path d="M6.873 4C4.95 4.01 3.247 5.258 2.02 7.17l-.01.017 2.254 1.231.011-.017c.718-1.083 1.61-1.774 2.568-1.785h.021L6.896 4h-.023z" fill="#0081FB"/><path d="M2.019 7.17l-.011.017C1.2 8.447.598 9.995.274 11.664l-.005.022 2.534.6.004-.022c.27-1.467.786-2.828 1.456-3.845l.011-.017L2.02 7.17z" fill="#0081FB"/><path d="M2.807 12.264l-2.533-.6-.005.022c-.177.918-.267 1.851-.269 2.786v.023l2.598.233v-.023a12.591 12.591 0 01.21-2.44z" fill="#0081FB"/><path d="M3.27 16.89c-.284-.31-.484-.756-.589-1.328l-.004-.021-2.535.585.004.021c.192 1.01.568 1.85 1.106 2.487l.014.017 2.018-1.745z" fill="#0081FB"/><path d="M10.78 9.654c-1.528 2.35-2.454 3.825-2.454 3.825-2.035 3.2-2.739 3.917-3.871 3.917a1.545 1.545 0 01-1.186-.508l-2.017 1.744.014.017C2.01 19.518 3.058 20 4.356 20c1.963 0 3.374-.928 5.884-5.33l1.766-3.13a41.283 41.283 0 00-1.227-1.886z" fill="#0081FB"/><path d="M20.918 5.713C19.853 4.633 18.583 4 17.225 4c-1.432 0-2.637.787-3.723 1.944l-.016.016 1.382 1.24.016-.017c.715-.747 1.408-1.12 2.176-1.12.826 0 1.6.39 2.27 1.075l.015.016 1.589-1.425-.016-.016z" fill="#0081FB"/><path d="M23.998 14.125c-.06-3.467-1.27-6.566-3.064-8.396l-.016-.016-1.588 1.424.015.016c1.35 1.392 2.277 3.98 2.361 6.971v.023h2.292v-.022z" fill="#0081FB"/><path d="M18.308 16.517c-.456-.562-.99-1.365-1.698-2.528l-2.002-3.255-.012-.02-1.62 2.438.012.02 1.44 2.423c.682 1.132 1.36 2.133 2.047 2.848l.016.016 1.832-1.916-.015-.026z" fill="#0064E0"/></svg></span>`;
  }
  if (n.includes("mistral")) {
    return `<span style="width:${size}px;height:${size}px;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;" title="Mistral AI"><svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none"><path d="M3 4h3.6v3.2H3V4zm14.4 0H21v3.2h-3.6V4z" fill="#FFD800"/><path d="M3 7.2h7.2v3.2H3V7.2zm10.8 0H21v3.2h-7.2V7.2z" fill="#FFAF00"/><path d="M3 10.4h18v3.2H3v-3.2z" fill="#FF8205"/><path d="M3 13.6h3.6v3.2H3v-3.2zm7.2 0h3.6v3.2h-3.6v-3.2zm7.2 0H21v3.2h-3.6v-3.2z" fill="#FA500F"/><path d="M1.2 16.8h7.2V20H1.2v-3.2zm14.4 0h7.2V20h-7.2v-3.2z" fill="#E10500"/></svg></span>`;
  }
  return `<span style="width:${size}px;height:${size}px;border-radius:8px;background:rgba(255,255,255,0.06);display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;" title="AI Model"><svg width="${Math.round(size*0.6)}" height="${Math.round(size*0.6)}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="m12 3-1.912 5.813a2 2 0 0 1-1.275 1.275L3 12l5.813 1.912a2 2 0 0 1 1.275 1.275L12 21l1.912-5.813a2 2 0 0 1 1.275-1.275L21 12l-5.813-1.912a2 2 0 0 1-1.275-1.275L12 3Z"/></svg></span>`;
}

// Local Plugins Catalog (Install / Remove in Plugins tab; toggle ON/OFF inside ⋯ menu)
const PLUGINS_STORAGE_KEY = "swarmlm_plugins_v2";
const DEFAULT_PLUGINS = [
  { id: "p2p-dht", name: "Google STUN + Mainline DHT", tag: "Network", desc: "Zero-server NAT traversal and room discovery via public DHT.", installed: true, enabled: true },
  { id: "openai-api", name: "OpenAI-Compatible API", tag: "API", desc: "Exposes /v1/chat/completions locally for Cursor, VS Code & scripts.", installed: true, enabled: true },
  { id: "safetensors-guard", name: "Safetensors Integrity Guard", tag: "Security", desc: "Blocks pickle/remote code and verifies SHA-256 layer hashes.", installed: true, enabled: true },
  { id: "mcp-bridge", name: "Local MCP Tools Bridge", tag: "Tools", desc: "Connect local Model Context Protocol servers to your chat.", installed: false, enabled: false },
];

function loadPlugins() {
  try {
    const raw = localStorage.getItem(PLUGINS_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed) && parsed.length > 0) return parsed;
    }
  } catch (_) {}
  return DEFAULT_PLUGINS.map((p) => ({ ...p }));
}

let plugins = loadPlugins();

function renderPlugins() {
  const installedCount = plugins.filter((p) => p.installed).length;
  const badge = document.getElementById("badge-plugins-count");
  if (badge) badge.textContent = String(installedCount);

  const grid = document.getElementById("plugins-grid");
  if (!grid) return;
  grid.innerHTML = plugins
    .map(
      (p) => `
      <div class="skill-card">
        <div>
          <div class="skill-card-top">
            <span class="skill-name">${escapeHtml(p.name)}</span>
            <span class="badge">${escapeHtml(p.tag)}</span>
          </div>
          <p class="skill-prompt">${escapeHtml(p.desc)}</p>
        </div>
        <div class="skill-card-foot">
          <span class="${p.installed ? "status-ok" : "muted"}">${p.installed ? "Installed" : "Available"}</span>
          <button type="button" class="btn ${p.installed ? "secondary" : "primary"} xs" data-install-plugin="${p.id}">
            ${p.installed ? "Remove" : "Install"}
          </button>
        </div>
      </div>
    `
    )
    .join("");

  grid.querySelectorAll("[data-install-plugin]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const item = plugins.find((x) => x.id === btn.dataset.installPlugin);
      if (item) {
        item.installed = !item.installed;
        item.enabled = item.installed;
        try { localStorage.setItem(PLUGINS_STORAGE_KEY, JSON.stringify(plugins)); } catch (_) {}
        renderPlugins();
        showToast(item.installed ? `Installed ${item.name}` : `Removed ${item.name}`);
      }
    });
  });
}

const btnGoSkills = document.getElementById("btn-go-skills");
if (btnGoSkills) btnGoSkills.addEventListener("click", () => switchTab("skills"));

// Lobby filter pills
document.querySelectorAll(".filter-pill").forEach((btn) => {
  btn.addEventListener("click", () => {
    lobbyFilter = btn.dataset.filter;
    document.querySelectorAll(".filter-pill").forEach((b) => {
      b.classList.toggle("active", b.dataset.filter === lobbyFilter);
    });
    if (lastStatus) renderLobby(lastStatus);
  });
});

// Modals
function openModal(id) {
  document.getElementById(id).classList.remove("hidden");
}
function closeModal(id) {
  document.getElementById(id).classList.add("hidden");
}
document.querySelectorAll("[data-close-modal]").forEach((btn) => {
  btn.addEventListener("click", () => closeModal(btn.dataset.closeModal));
});
document.querySelectorAll(".modal-backdrop").forEach((bd) => {
  bd.addEventListener("click", (e) => {
    if (e.target === bd) bd.classList.add("hidden");
  });
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    document.querySelectorAll(".modal-backdrop:not(.hidden)").forEach((m) => m.classList.add("hidden"));
  }
});

// Server modal tabs (Join vs Zero-Server P2P Create)
let serverModalMode = "join";
document.getElementById("btn-open-server-modal").addEventListener("click", () => openModal("modal-server"));
document.getElementById("srv-tab-join").addEventListener("click", () => {
  serverModalMode = "join";
  document.getElementById("srv-tab-join").classList.add("active");
  document.getElementById("srv-tab-create").classList.remove("active");
  document.getElementById("srv-create-hint").classList.add("hidden");
  document.getElementById("field-srv-url").classList.remove("hidden");
  document.getElementById("inp-srv-url").required = true;
  document.getElementById("btn-submit-server").textContent = "Открыть вкладку";
});
document.getElementById("srv-tab-create").addEventListener("click", () => {
  serverModalMode = "create_p2p";
  document.getElementById("srv-tab-create").classList.add("active");
  document.getElementById("srv-tab-join").classList.remove("active");
  document.getElementById("srv-create-hint").classList.remove("hidden");
  document.getElementById("field-srv-url").classList.add("hidden");
  document.getElementById("inp-srv-url").required = false;
  document.getElementById("btn-submit-server").textContent = "Создать P2P-комнату";
});

document.getElementById("form-add-server").addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = document.getElementById("inp-srv-name").value.trim();
  let secret = document.getElementById("inp-srv-secret").value.trim();

  if (serverModalMode === "create_p2p") {
    try {
      const resp = await fetch("/api/p2p/create_room", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, secret: secret || null }),
      });
      if (!resp.ok) throw new Error(await resp.text());
      const res = await resp.json();
      closeModal("modal-server");
      document.getElementById("form-add-server").reset();
      try {
        await navigator.clipboard.writeText(res.room.invite);
        showToast(`P2P-комната создана! Инвайт скопирован: ${res.room.invite}`);
      } catch (_) {
        showToast(`P2P-комната создана: ${res.room.invite}`);
      }
      await refreshStatus();
    } catch (err) {
      showToast(`Ошибка создания P2P-комнаты: ${err.message}`);
    }
    return;
  }

  let rawUrl = document.getElementById("inp-srv-url").value.trim();
  const isDht = rawUrl.startsWith("strata://dht/") || rawUrl.startsWith("dht://");
  if (rawUrl.includes("#") && !secret) {
    const parts = rawUrl.split("#");
    rawUrl = parts[0];
    secret = parts.slice(1).join("#");
  }
  if (!isDht) {
    if (rawUrl.startsWith("strata://")) rawUrl = rawUrl.slice("strata://".length);
    if (!/^https?:\/\//i.test(rawUrl)) rawUrl = `http://${rawUrl}`;
  }

  try {
    const resp = await fetch("/api/servers", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name,
        tracker_url: rawUrl,
        secret: secret || null,
        server_type: secret ? "private" : "public",
      }),
    });
    if (!resp.ok) throw new Error(await resp.text());
    closeModal("modal-server");
    document.getElementById("form-add-server").reset();
    showToast(`Вкладка «${name}» открыта`);
    await refreshStatus();
  } catch (err) {
    showToast(`Ошибка подключения: ${err.message}`);
  }
});

// Announce model modal
document.getElementById("btn-open-announce-modal").addEventListener("click", () => openModal("modal-announce"));
document.getElementById("form-announce").addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    name: document.getElementById("inp-model-name").value.trim(),
    architecture: document.getElementById("inp-model-arch").value.trim(),
    num_layers: parseInt(document.getElementById("inp-model-layers").value, 10) || 32,
    host_label: document.getElementById("inp-model-host").value.trim() || "@вы",
  };
  try {
    const resp = await fetch("/api/lobby/announce", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!resp.ok) throw new Error(await resp.text());
    closeModal("modal-announce");
    showToast(`Модель «${payload.name}» опубликована в лобби`);
    await refreshStatus();
  } catch (err) {
    showToast(`Не удалось опубликовать: ${err.message}`);
  }
});

// Copy invite
document.getElementById("btn-copy-invite").addEventListener("click", async () => {
  if (!lastStatus || !lastStatus.active_server) return;
  const invite = lastStatus.active_server.invite || `strata://${lastStatus.active_server.tracker_url}`;
  try {
    await navigator.clipboard.writeText(invite);
    showToast(`Инвайт скопирован: ${invite}`);
  } catch (_) {
    showToast(`Инвайт: ${invite}`);
  }
});

document.getElementById("btn-copy-rec").addEventListener("click", async () => {
  if (!lastRecommendCmd) return;
  try {
    await navigator.clipboard.writeText(lastRecommendCmd);
    showToast("Команда запуска сида скопирована");
  } catch (_) {
    showToast("Скопируйте команду вручную");
  }
});

document.getElementById("btn-retry-status").addEventListener("click", refreshStatus);

// Skills UI
document.getElementById("btn-open-skill-modal").addEventListener("click", () => openModal("modal-skill"));
document.getElementById("form-skill").addEventListener("submit", (e) => {
  e.preventDefault();
  const name = document.getElementById("inp-skill-name").value.trim();
  const tag = document.getElementById("inp-skill-tag").value.trim() || "Свой";
  const prompt = document.getElementById("inp-skill-prompt").value.trim();
  if (!name || !prompt) return;
  skills.unshift({
    id: `custom-${Date.now()}`,
    name,
    tag,
    prompt,
    enabled: true,
    builtin: false,
  });
  saveSkills();
  renderSkills();
  closeModal("modal-skill");
  document.getElementById("form-skill").reset();
  showToast(`Скилл «${name}» добавлен`);
});

function buildActiveSystemPrompt() {
  const active = skills.filter((s) => s.enabled);
  if (active.length === 0) return null;
  return active.map((s) => `[${s.name}]: ${s.prompt}`).join("\n");
}

function renderSkills() {
  const enabled = skills.filter((s) => s.enabled);
  document.getElementById("badge-skills-count").textContent = `${enabled.length} вкл`;

  // Clickable skill pills with clear active checkmark vs inactive dot
  const strip = document.getElementById("chat-active-skills");
  if (strip) {
    strip.innerHTML = "";
  }

  const grid = document.getElementById("skills-grid");
  grid.innerHTML = skills
    .map(
      (s) => `
      <div class="skill-card">
        <div>
          <div class="skill-card-top">
            <div style="display:flex;align-items:center;gap:8px;">
              <span class="skill-name">${escapeHtml(s.name)}</span>
              <span class="badge">${escapeHtml(s.tag)}</span>
            </div>
            <label class="switch" title="${s.enabled ? "Выключить" : "Включить"}">
              <input type="checkbox" ${s.enabled ? "checked" : ""} data-toggle-skill="${s.id}" />
              <span class="switch-slider"></span>
            </label>
          </div>
          <p class="skill-prompt">${escapeHtml(s.prompt)}</p>
        </div>
        <div class="skill-card-foot">
          <span class="${s.enabled ? "status-ok" : "muted"}">${s.enabled ? "Включён в чате" : "Выключен"}</span>
          ${!s.builtin ? `<button class="btn ghost xs danger-text" data-del-skill="${s.id}">Удалить</button>` : `<span class="muted">Встроенный</span>`}
        </div>
      </div>
    `
    )
    .join("");

  grid.querySelectorAll("[data-toggle-skill]").forEach((inp) => {
    inp.addEventListener("change", () => {
      const item = skills.find((x) => x.id === inp.dataset.toggleSkill);
      if (item) {
        item.enabled = inp.checked;
        saveSkills();
        renderSkills();
      }
    });
  });

  grid.querySelectorAll("[data-del-skill]").forEach((btn) => {
    btn.addEventListener("click", () => {
      skills = skills.filter((x) => x.id !== btn.dataset.delSkill);
      saveSkills();
      renderSkills();
      showToast("Скилл удалён");
    });
  });
}

// Render top browser-style server tabs
function renderServerTabs(data) {
  const container = document.getElementById("server-tabs");
  const servers = data.servers || [];
  container.innerHTML = servers
    .map((s) => {
      const dotCls = s.active && data.online ? "online" : "";
      return `
        <div class="server-tab ${s.active ? "active" : ""}" data-select-server="${escapeHtml(s.id)}" title="${escapeHtml(s.tracker_url)}">
          <span class="tab-dot ${dotCls}"></span>
          <span>${escapeHtml(s.name)}</span>
          ${s.has_secret ? '<span class="tab-lock" title="Приватная сеть">Private</span>' : ""}
          ${!s.builtin ? `<button class="tab-close" data-close-server="${escapeHtml(s.id)}" title="Закрыть вкладку">×</button>` : ""}
        </div>
      `;
    })
    .join("");

  container.querySelectorAll("[data-select-server]").forEach((tab) => {
    tab.addEventListener("click", async (e) => {
      if (e.target.closest("[data-close-server]")) return;
      const serverId = tab.dataset.selectServer;
      await fetch("/api/servers/select", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ server_id: serverId }),
      });
      await refreshStatus();
    });
  });

  container.querySelectorAll("[data-close-server]").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const serverId = btn.dataset.closeServer;
      await fetch(`/api/servers/${encodeURIComponent(serverId)}`, { method: "DELETE" });
      showToast("Вкладка сети закрыта");
      await refreshStatus();
    });
  });
}

// Render lobby
function renderLobby(data) {
  const list = document.getElementById("lobby-list");
  const models = data.models || [];
  const readyCount = models.filter((m) => m.status === "ready").length;
  const waitingCount = models.length - readyCount;
  const aliveSeeds = (data.seeds || []).filter((s) => s.alive).length;

  document.getElementById("badge-waiting").textContent = waitingCount > 0 ? `${waitingCount} ждут` : `${models.length}`;
  document.getElementById("sum-peers").textContent = String(aliveSeeds);
  document.getElementById("sum-ready").textContent = String(readyCount);
  document.getElementById("sum-waiting").textContent = String(waitingCount);

  const filtered = models.filter((m) => {
    if (lobbyFilter === "waiting") return m.status !== "ready";
    if (lobbyFilter === "ready") return m.status === "ready";
    return true;
  });

  if (filtered.length === 0) {
    const isDht = data.active_server && data.active_server.transport === "dht+stun";
    list.innerHTML = `
      <div class="empty-lobby-card">
        <div class="empty-title">${isDht ? "Приватная P2P-комната готова" : "Пока нет моделей в этой категории"}</div>
        <p class="subtitle" style="max-width:460px;">
          ${isDht
            ? "Отправьте ссылку-приглашение друзьям (кнопка «Пригласить» справа сверху) или запустите модель, чтобы начать сборку цепочки."
            : "Нажмите «+ Запустить модель», чтобы опубликовать её в лобби и дождаться других участников."}
        </p>
        <div style="display:flex;gap:8px;margin-top:6px;">
          ${isDht ? `<button class="btn secondary" onclick="document.getElementById('btn-copy-invite').click()">Скопировать приглашение</button>` : ""}
          <button class="btn primary" onclick="document.getElementById('btn-open-announce-modal').click()">+ Запустить модель</button>
        </div>
      </div>
    `;
    return;
  }

  list.innerHTML = filtered
    .map((m) => {
      const manifest = m.manifest;
      const health = m.layer_health || [];
      const total = m.total_layers || manifest.num_layers || health.length;
      const covered = typeof m.covered_layers === "number" ? m.covered_layers : health.filter((c) => c > 0).length;
      const isReady = m.status === "ready" || (total > 0 && covered >= total);
      const pct = total > 0 ? Math.round((covered / total) * 100) : 0;
      const missingCount = Math.max(0, total - covered);
      const shortTitle = manifest.name.includes("/") ? manifest.name.split("/").pop() : manifest.name;

      const segs = health
        .map((cnt, idx) => {
          const cls = cnt === 0 ? "" : cnt === 1 ? "h1" : "h2";
          return `<div class="health-seg ${cls}" title="Слой ${idx}: ${cnt} участник(а)"></div>`;
        })
        .join("");

      return `
        <div class="card">
          <div class="model-card-head">
            <div style="display:flex;align-items:center;gap:12px;">
              ${getModelLogoHtml(manifest.name, 34)}
              <div>
                <div class="model-title-row">
                  <span class="model-title">${escapeHtml(shortTitle)}</span>
                  <span class="status-badge ${isReady ? "ready" : "waiting"}">${isReady ? "Готова к чату" : "Ждёт участников"}</span>
                </div>
                <div class="model-meta">
                  Запустил ${escapeHtml(m.host_label || "@swarm")} • Участников: ${m.active_seeds ?? 0} • ${total} слоёв • SHA-256 проверен
                </div>
              </div>
            </div>
            <div class="model-actions">
              ${
                isReady
                  ? `<button class="btn primary" data-open-chat="1">Открыть чат</button>`
                  : `<button class="btn secondary" data-rec-model="${escapeHtml(manifest.model_id)}">Помочь запустить</button>`
              }
            </div>
          </div>
          <div class="health-wrap">
            <div class="health-meta">
              <span>Собрано ${pct}% (${covered} из ${total} слоёв)</span>
              <span>${isReady ? "Можно общаться" : `Не хватает ${missingCount} слоёв`}</span>
            </div>
            <div class="health-bar">${segs}</div>
          </div>
        </div>
      `;
    })
    .join("");

  list.querySelectorAll("[data-open-chat]").forEach((btn) => {
    btn.addEventListener("click", () => switchTab("chat"));
  });

  list.querySelectorAll("[data-rec-model]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const modelId = btn.dataset.recModel;
      try {
        const resp = await fetch("/api/lobby/recommend", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ model_id: modelId, slice_size: 8 }),
        });
        if (!resp.ok) throw new Error(await resp.text());
        const rec = await resp.json();
        lastRecommendCmd = rec.join_command;
        document.getElementById("rec-summary").textContent =
          `Вашему ПК рекомендован дефицитный отрезок: слои [${rec.layer_start}..${rec.layer_end}).`;
        document.getElementById("rec-command").textContent = rec.join_command;
        openModal("modal-recommend");
      } catch (err) {
        showToast(`Ошибка подбора слоёв: ${err.message}`);
      }
    });
  });
}

// Chat helpers
function appendMsg(cls, text) {
  const empty = document.getElementById("chat-empty-state");
  if (empty) empty.classList.add("hidden");
  const log = document.getElementById("chat-log");
  const div = document.createElement("div");
  div.className = `msg ${cls}`;
  div.textContent = text;
  log.appendChild(div);
  log.scrollTop = log.scrollHeight;
  return div;
}

function renderChain(hops, swapped = false) {
  const container = document.getElementById("chain-nodes");
  container.innerHTML = "";
  const addChip = (label, extraCls = "") => {
    const span = document.createElement("span");
    span.className = `hop-chip ${extraCls}`;
    span.textContent = label;
    container.appendChild(span);
  };
  const addArrow = () => {
    const a = document.createElement("span");
    a.textContent = "→";
    a.className = "muted";
    container.appendChild(a);
  };

  addChip("Клиент (embed)", "local");
  hops.forEach((h) => {
    addArrow();
    const label =
      typeof h === "string"
        ? h
        : `${h.node_id} [${h.layer_start}-${h.layer_end}]${h.tee_enabled ? " TEE" : ""}`;
    addChip(label, swapped ? "swap" : "");
  });
  addArrow();
  addChip("Клиент (lm_head)", "local");
}

async function sendPrompt() {
  const input = document.getElementById("prompt-input");
  const rawPrompt = input.value.trim();
  if (!rawPrompt && !attachedFiles.length) return;

  const filePrefix = attachedFiles.length
    ? attachedFiles.map((f) => `[File: ${f.name}]\n${f.content}`).join("\n\n") + "\n\n"
    : "";
  const prompt = filePrefix + rawPrompt;
  const displayPrompt = attachedFiles.length
    ? `${attachedFiles.map((f) => `📎 ${f.name}`).join("  ")}\n${rawPrompt}`
    : rawPrompt;

  attachedFiles = [];
  renderAttachments();
  input.value = "";
  appendMsg("user", displayPrompt);
  chatHistory.push({ role: "user", content: prompt });
  const assistantEl = appendMsg("assistant", "");
  const btn = document.getElementById("btn-send");
  btn.disabled = true;

  const payload = {
    messages: chatHistory,
    system_prompt: buildActiveSystemPrompt(),
    max_new_tokens: parseInt(document.getElementById("num-tokens").value, 10) || 64,
    require_tee: document.getElementById("chk-tee").checked,
    spot_check_rate: document.getElementById("chk-spot").checked ? 1.0 : 0.1,
    temperature: parseFloat(document.getElementById("num-temp").value) || 0.7,
    top_p: 0.9,
    repetition_penalty: parseFloat(document.getElementById("num-rep").value) || 1.15,
    tensor_dtype: document.getElementById("sel-dtype").value,
  };

  let finalAssistantText = "";

  try {
    const resp = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n\n");
      buffer = lines.pop();

      for (const line of lines) {
        if (!line.startsWith("data: ")) continue;
        const ev = JSON.parse(line.slice(6));
        if (ev.event === "chain_ready") {
          renderChain(ev.hops);
          document.getElementById("chain-metrics").textContent =
            `${ev.tensor_dtype.toUpperCase()} • ~${ev.estimated_latency_ms} мс • ${ev.priority_tier}`;
        } else if (ev.event === "token") {
          if (typeof ev.full_text === "string") {
            assistantEl.textContent = ev.full_text;
            finalAssistantText = ev.full_text;
          } else {
            assistantEl.textContent += ev.text;
            finalAssistantText += ev.text;
          }
          document.getElementById("chain-metrics").textContent =
            `${ev.tok_per_sec} ток/с • шаг ${ev.step} • ${ev.hop_elapsed_ms} мс`;
          const log = document.getElementById("chat-log");
          log.scrollTop = log.scrollHeight;
        } else if (ev.event === "done") {
          finalAssistantText = ev.full_text || finalAssistantText;
        } else if (ev.event === "hot_swap") {
          renderChain(ev.new_hops, true);
          appendMsg("event", `Горячая подмена: узел ${ev.failed_node} выпал — переключение на резерв + прогрев KV-кэша`);
        } else if (ev.event === "spot_check") {
          const ok = ev.cosine_similarity >= 0.98;
          appendMsg(
            ok ? "event" : "danger",
            `Spot-Check (${ev.target} vs ${ev.reference}): cos_sim=${ev.cosine_similarity} → ${ev.action}`
          );
        } else if (ev.event === "error") {
          appendMsg("danger", `Ошибка: ${ev.message}`);
        }
      }
    }
    if (finalAssistantText) {
      chatHistory.push({ role: "assistant", content: finalAssistantText });
    }
    const curThread = getActiveThread();
    if (curThread) {
      curThread.messages = chatHistory.slice();
      if (curThread.title === "New chat" && chatHistory.length > 0) {
        curThread.title = chatHistory[0].content.slice(0, 28);
      }
      saveProjects();
      renderProjectsAndThreads();
    }
  } catch (err) {
    appendMsg("danger", `Сбой соединения: ${err}`);
  } finally {
    btn.disabled = false;
    refreshStatus();
  }
}

// Poll status
async function refreshStatus() {
  try {
    const r = await fetch("/api/status");
    const data = await r.json();
    lastStatus = data;

    renderServerTabs(data);

    const srv = data.active_server || { name: "Main Swarm", tracker_url: "" };
    const sbNetName = document.getElementById("sb-net-name");
    if (sbNetName) sbNetName.textContent = srv.name;
    const aliveCount = (data.seeds || []).filter((s) => s.alive).length;
    const totalSeeds = (data.seeds || []).length;
    document.getElementById("server-meta").textContent = data.online
      ? `${aliveCount} онлайн • ${srv.tracker_url.replace(/^https?:\/\//, "")}`
      : `Офлайн • ${srv.tracker_url.replace(/^https?:\/\//, "")}`;
    document.getElementById("badge-seeds-online").textContent = `${aliveCount}/${totalSeeds}`;
    document.getElementById("mode-badge").textContent = `${data.ui_mode || "demo"} • v1.0`;

    // Bottom status bar
    document.getElementById("sb-dot").className = `tab-dot ${data.online ? "online" : ""}`;
    document.getElementById("sb-node").textContent = data.online
      ? `${srv.name}: ${aliveCount}/${totalSeeds} узлов`
      : `${srv.name}: офлайн`;
    const totalCredits = (data.seeds || []).reduce((acc, s) => acc + (Number(s.credits) || 0), 0);
    document.getElementById("sb-quota").textContent = `Квоты роя: ${Math.round(totalCredits)} кр.`;

    if (data.active_model && data.active_model.name) {
      const shortName = data.active_model.name.split("/").pop();
      document.getElementById("badge-chat-model").textContent = shortName;
      document.getElementById("chat-active-model-name").textContent = shortName;
      const opt = document.getElementById("chat-active-model-opt");
      if (opt) opt.textContent = shortName;
      const logoSlot = document.getElementById("chat-header-model-logo");
      if (logoSlot) logoSlot.innerHTML = getModelLogoHtml(data.active_model.name, 24);
    }

    document.getElementById("node-sum-online").textContent = `${aliveCount} / ${totalSeeds}`;
    document.getElementById("node-sum-credits").textContent = `${Math.round(totalCredits)} кр.`;
    document.getElementById("node-sum-audits").textContent = String((data.audit_log || []).length);

    const banner = document.getElementById("offline-banner");
    if (data.online === false) {
      document.getElementById("offline-banner-text").textContent = `Трекер ${srv.tracker_url} недоступен: ${data.error || "нет ответа"}`;
      banner.classList.remove("hidden");
    } else {
      banner.classList.add("hidden");
    }

    renderLobby(data);

    // Clean Seeds table + Developer controls
    const tbody = document.getElementById("seeds-tbody");
    const devList = document.getElementById("dev-seeds-controls");
    tbody.innerHTML = "";
    devList.innerHTML = "";
    (data.seeds || []).forEach((s) => {
      const tr = document.createElement("tr");
      const statusText = s.banned ? "Заблокирован" : s.alive ? "Онлайн" : "Офлайн";
      const statusCls = s.banned || !s.alive ? "status-bad" : "status-ok";
      tr.innerHTML = `
        <td><strong>${escapeHtml(s.node_id)}</strong>${s.tee_enabled ? ' <span class="badge">TEE</span>' : ""}</td>
        <td class="mono">[${s.layer_start}..${s.layer_end})</td>
        <td class="mono">${s.latency_ms} мс</td>
        <td class="mono">${Math.floor(s.uptime_sec)}с (${s.uptime_multiplier}x)</td>
        <td class="mono">${s.credits} кр.</td>
        <td class="${statusCls}"><strong>${statusText}</strong></td>
      `;
      tbody.appendChild(tr);

      const devRow = document.createElement("div");
      devRow.className = "dev-seed-row";
      devRow.innerHTML = `
        <span class="mono">${escapeHtml(s.node_id)} [${s.layer_start}..${s.layer_end})</span>
        <div style="display:flex;gap:4px;">
          <button class="btn ghost xs" onclick="toggleSeed('${escapeHtml(s.url)}', 'offline', true)">Убить</button>
          <button class="btn ghost xs" onclick="toggleSeed('${escapeHtml(s.url)}', 'offline', false)">Поднять</button>
          <button class="btn danger-outline xs" onclick="toggleSeed('${escapeHtml(s.url)}', 'malicious', true)">Саботаж</button>
        </div>
      `;
      devList.appendChild(devRow);
    });

    // Audit log
    const audit = document.getElementById("audit-log");
    const logs = data.audit_log || [];
    if (logs.length === 0) {
      audit.textContent = "Проверок пока не было.";
    } else {
      audit.innerHTML = logs
        .slice()
        .reverse()
        .map(
          (a) =>
            `<div class="audit-item"><strong>${escapeHtml(a.target)}</strong> vs ${escapeHtml(a.reference)} (${escapeHtml(a.layers)}) → cos=${a.cosine_similarity} [${escapeHtml(a.action)}]</div>`
        )
        .join("");
    }
  } catch (_) {}
}

window.toggleSeed = async function (url, action, value) {
  const endpoint = action === "offline" ? "/api/seed/toggle_offline" : "/api/seed/toggle_malicious";
  await fetch(endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url, value }),
  });
  refreshStatus();
};

// Projects & Chat Threads (persisted locally)
const PROJECTS_KEY = "swarmlm_projects_v1";
const DEFAULT_PROJECTS = [
  { id: "proj-core", name: "swarm-lm", open: true, threads: [{ id: "t-1", title: "Architecture notes", messages: [] }] },
  { id: "proj-code", name: "backend-api", open: false, threads: [{ id: "t-2", title: "FastAPI endpoints", messages: [] }] },
  { id: "proj-personal", name: "personal", open: false, threads: [{ id: "t-3", title: "General chat", messages: [] }] },
];

function loadProjects() {
  try {
    const raw = localStorage.getItem(PROJECTS_KEY);
    if (raw) {
      const p = JSON.parse(raw);
      if (Array.isArray(p) && p.length > 0) return p;
    }
  } catch (_) {}
  return JSON.parse(JSON.stringify(DEFAULT_PROJECTS));
}

let projects = loadProjects();
let activeProjectId = projects[0].id;
let activeThreadId = projects[0].threads[0].id;

function saveProjects() {
  try { localStorage.setItem(PROJECTS_KEY, JSON.stringify(projects)); } catch (_) {}
}

function getActiveProject() {
  return projects.find((p) => p.id === activeProjectId) || projects[0];
}

function getActiveThread() {
  const proj = getActiveProject();
  return proj.threads.find((th) => th.id === activeThreadId) || proj.threads[0];
}

const ctxMenuEl = document.getElementById("ctx-menu");
function closeCtxMenu() {
  if (ctxMenuEl) ctxMenuEl.classList.add("hidden");
}
document.addEventListener("click", (e) => {
  if (!e.target.closest("#ctx-menu") && !e.target.closest("[data-menu-trigger]") && !e.target.closest("#btn-chat-proj-menu")) {
    closeCtxMenu();
  }
});

function openActionMenu(anchorEl, items, coords = null) {
  if (!ctxMenuEl) return;
  ctxMenuEl.innerHTML = items
    .map((it, idx) => {
      if (it.divider) return `<div class="ctx-menu-divider"></div>`;
      if (it.header) return `<div class="ctx-menu-header">${escapeHtml(it.header)}</div>`;
      if (it.toggle) {
        return `<button type="button" class="ctx-menu-item" data-ctx-idx="${idx}" data-keep-open="1"><span>${escapeHtml(it.label)}</span><span class="ctx-toggle-check ${it.checked ? "on" : ""}">✓</span></button>`;
      }
      return `<button type="button" class="ctx-menu-item ${it.danger ? "danger" : ""}" data-ctx-idx="${idx}">${escapeHtml(it.label)}</button>`;
    })
    .join("");
  ctxMenuEl.classList.remove("hidden");
  const rect = anchorEl ? anchorEl.getBoundingClientRect() : null;
  const x = coords ? coords.x : Math.min(window.innerWidth - 230, rect.left);
  const y = coords ? coords.y : Math.min(window.innerHeight - 300, rect.bottom + 4);
  ctxMenuEl.style.left = `${Math.max(8, x)}px`;
  ctxMenuEl.style.top = `${Math.max(8, y)}px`;
  ctxMenuEl.querySelectorAll("[data-ctx-idx]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      const item = items[Number(btn.dataset.ctxIdx)];
      if (btn.dataset.keepOpen) {
        e.stopPropagation();
        item.action();
        openActionMenu(anchorEl, getProjectMenuItems(getActiveProject()), coords);
      } else {
        closeCtxMenu();
        item.action();
      }
    });
  });
}

function getProjectMenuItems(p) {
  const pluginToggles = plugins
    .filter((pl) => pl.installed)
    .map((pl) => ({
      toggle: true,
      label: pl.name,
      checked: !!pl.enabled,
      action: () => {
        pl.enabled = !pl.enabled;
        try { localStorage.setItem(PLUGINS_STORAGE_KEY, JSON.stringify(plugins)); } catch (_) {}
        showToast(`${pl.name}: ${pl.enabled ? "ON" : "OFF"}`);
      },
    }));
  return [
    {
      label: p.pinned ? "Unpin project" : "Pin project",
      action: () => {
        p.pinned = !p.pinned;
        saveProjects();
        renderProjectsAndThreads();
      },
    },
    {
      label: "Rename project",
      action: () => {
        const n = window.prompt("Rename project:", p.name);
        if (n && n.trim()) {
          p.name = n.trim();
          saveProjects();
          renderProjectsAndThreads();
        }
      },
    },
    {
      label: "Open folder",
      action: () => showToast(`Folder: C:\\Projects\\${p.name}`),
    },
    { divider: true },
    { header: "Active Plugins" },
    ...pluginToggles,
    { divider: true },
    {
      label: "Delete project",
      danger: true,
      action: () => {
        if (projects.length <= 1) return showToast("Keep at least one project");
        projects = projects.filter((x) => x.id !== p.id);
        activeProjectId = projects[0].id;
        activeThreadId = projects[0].threads[0].id;
        saveProjects();
        loadActiveThreadToChat();
        renderProjectsAndThreads();
        showToast(`Deleted "${p.name}"`);
      },
    },
  ];
}

function getThreadMenuItems(p, th) {
  return [
    {
      label: th.pinned ? "Unpin chat" : "Pin chat",
      action: () => {
        th.pinned = !th.pinned;
        saveProjects();
        renderProjectsAndThreads();
      },
    },
    {
      label: "Rename",
      action: () => {
        const n = window.prompt("Rename chat:", th.title);
        if (n && n.trim()) {
          th.title = n.trim();
          saveProjects();
          renderProjectsAndThreads();
        }
      },
    },
    {
      label: "Open folder",
      action: () => showToast(`Folder: C:\\Projects\\${p.name}`),
    },
    { divider: true },
    {
      label: "Delete chat",
      danger: true,
      action: () => {
        p.threads = p.threads.filter((x) => x.id !== th.id);
        if (!p.threads.length) p.threads.push({ id: `t-${Date.now()}`, title: "New chat", messages: [] });
        activeThreadId = p.threads[0].id;
        saveProjects();
        loadActiveThreadToChat();
        renderProjectsAndThreads();
        showToast("Chat deleted");
      },
    },
  ];
}

function renderProjectsAndThreads() {
  const list = document.getElementById("chat-threads-list");
  if (!list) return;

  const activeProj = getActiveProject();
  const activeTh = getActiveThread();
  const badge = document.getElementById("chat-empty-project-badge");
  if (badge) badge.textContent = activeProj.name;
  const threadTitleEl = document.getElementById("chat-thread-title");
  if (threadTitleEl && activeTh) threadTitleEl.textContent = activeTh.title;
  const titleEl = document.getElementById("chat-proj-title");
  if (titleEl) titleEl.textContent = activeProj.name;

  const sortedProjs = [...projects].sort((a, b) => (b.pinned ? 1 : 0) - (a.pinned ? 1 : 0));
  list.innerHTML = sortedProjs
    .map((p) => {
      const isOpen = p.open !== false;
      const sortedThreads = [...p.threads].sort((a, b) => (b.pinned ? 1 : 0) - (a.pinned ? 1 : 0));
      const threadsHtml = isOpen
        ? sortedThreads
            .map((th) => {
              const isAct = p.id === activeProjectId && th.id === activeThreadId;
              return `
                <div class="proj-thread-wrap ${isAct ? "active" : ""}" data-proj-id="${escapeHtml(p.id)}" data-thread-id="${escapeHtml(th.id)}">
                  <span class="truncate">${th.pinned ? "📌 " : ""}${escapeHtml(th.title)}</span>
                  <span class="proj-row-actions">
                    <button type="button" class="sub-ghost-icon" style="width:20px;height:20px;" data-menu-trigger="thread" data-proj-id="${escapeHtml(p.id)}" data-thread-id="${escapeHtml(th.id)}" title="Chat actions">⋯</button>
                  </span>
                </div>`;
            })
            .join("")
        : "";
      return `
        <div>
          <div class="proj-folder-row ${p.id === activeProjectId ? "active" : ""}" data-toggle-proj="${escapeHtml(p.id)}">
            <span class="proj-folder-left">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="transform:${isOpen ? "rotate(0deg)" : "rotate(-90deg)"};transition:transform 0.14s;"><polyline points="6 9 12 15 18 9"/></svg>
              <span class="truncate">${p.pinned ? "📌 " : ""}${escapeHtml(p.name)}</span>
            </span>
            <span class="proj-row-actions">
              <button type="button" class="sub-ghost-icon" style="width:20px;height:20px;" data-menu-trigger="proj" data-proj-id="${escapeHtml(p.id)}" title="Project actions">⋯</button>
            </span>
          </div>
          ${threadsHtml}
        </div>
      `;
    })
    .join("");

  list.querySelectorAll("[data-toggle-proj]").forEach((row) => {
    row.addEventListener("click", (e) => {
      if (e.target.closest("button")) return;
      const p = projects.find((x) => x.id === row.dataset.toggleProj);
      if (p) {
        p.open = p.open === false ? true : false;
        activeProjectId = p.id;
        saveProjects();
        renderProjectsAndThreads();
      }
    });
    row.addEventListener("contextmenu", (e) => {
      e.preventDefault();
      const p = projects.find((x) => x.id === row.dataset.toggleProj);
      if (p) openActionMenu(null, getProjectMenuItems(p), { x: e.clientX, y: e.clientY });
    });
  });

  list.querySelectorAll("[data-thread-id]").forEach((row) => {
    if (row.tagName === "BUTTON") return;
    row.addEventListener("click", (e) => {
      if (e.target.closest("button")) return;
      activeProjectId = row.dataset.projId;
      activeThreadId = row.dataset.threadId;
      switchTab("chat");
      loadActiveThreadToChat();
      renderProjectsAndThreads();
    });
    row.addEventListener("contextmenu", (e) => {
      e.preventDefault();
      const p = projects.find((x) => x.id === row.dataset.projId);
      const th = p && p.threads.find((x) => x.id === row.dataset.threadId);
      if (p && th) openActionMenu(null, getThreadMenuItems(p, th), { x: e.clientX, y: e.clientY });
    });
  });

  list.querySelectorAll('[data-menu-trigger="proj"]').forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const p = projects.find((x) => x.id === btn.dataset.projId);
      if (p) openActionMenu(btn, getProjectMenuItems(p));
    });
  });

  list.querySelectorAll('[data-menu-trigger="thread"]').forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const p = projects.find((x) => x.id === btn.dataset.projId);
      const th = p && p.threads.find((x) => x.id === btn.dataset.threadId);
      if (p && th) openActionMenu(btn, getThreadMenuItems(p, th));
    });
  });
}

const btnChatProjMenu = document.getElementById("btn-chat-proj-menu");
if (btnChatProjMenu) {
  btnChatProjMenu.addEventListener("click", (e) => {
    e.stopPropagation();
    openActionMenu(btnChatProjMenu, getProjectMenuItems(getActiveProject()));
  });
}

// Toggle Chat submenu collapse when clicking chevron
const chatChev = document.getElementById("chat-chevron");
const chatSubmenu = document.getElementById("chat-submenu");
if (chatChev && chatSubmenu) {
  chatChev.addEventListener("click", (e) => {
    e.stopPropagation();
    chatSubmenu.classList.toggle("hidden");
    chatChev.classList.toggle("collapsed");
  });
}

function loadActiveThreadToChat() {
  const th = getActiveThread();
  chatHistory = (th.messages || []).slice();
  const log = document.getElementById("chat-log");
  log.querySelectorAll(".msg").forEach((m) => m.remove());
  const empty = document.getElementById("chat-empty-state");
  if (chatHistory.length === 0) {
    if (empty) empty.classList.remove("hidden");
  } else {
    if (empty) empty.classList.add("hidden");
    chatHistory.forEach((m) => appendMsg(m.role === "user" ? "user" : "assistant", m.content));
  }
}

const btnFilterProj = document.getElementById("btn-filter-projects");
if (btnFilterProj) {
  btnFilterProj.addEventListener("click", () => {
    const anyClosed = projects.some((p) => p.open === false);
    projects.forEach((p) => { p.open = anyClosed; });
    saveProjects();
    renderProjectsAndThreads();
  });
}

document.getElementById("btn-new-project").addEventListener("click", () => {
  const name = window.prompt("Project name:", "new-project");
  if (!name || !name.trim()) return;
  const proj = { id: `proj-${Date.now()}`, name: name.trim(), open: true, threads: [{ id: `t-${Date.now()}`, title: "New chat", messages: [] }] };
  projects.unshift(proj);
  activeProjectId = proj.id;
  activeThreadId = proj.threads[0].id;
  saveProjects();
  loadActiveThreadToChat();
  renderProjectsAndThreads();
  showToast(`Project "${proj.name}" created`);
});

let attachedFiles = [];

function renderAttachments() {
  const wrap = document.getElementById("chat-attachments");
  if (!wrap) return;
  if (!attachedFiles.length) {
    wrap.classList.add("hidden");
    wrap.innerHTML = "";
    return;
  }
  wrap.classList.remove("hidden");
  wrap.innerHTML = attachedFiles
    .map(
      (f, idx) =>
        `<span class="att-chip"><span>${escapeHtml(f.name)}</span><button type="button" data-rm-file="${idx}">×</button></span>`
    )
    .join("");
  wrap.querySelectorAll("[data-rm-file]").forEach((b) => {
    b.addEventListener("click", () => {
      attachedFiles.splice(Number(b.dataset.rmFile), 1);
      renderAttachments();
    });
  });
}

document.getElementById("btn-attach-ctx").addEventListener("click", () => {
  const fileInp = document.getElementById("file-attach-input");
  if (fileInp) fileInp.click();
});

const fileAttachInput = document.getElementById("file-attach-input");
if (fileAttachInput) {
  fileAttachInput.addEventListener("change", async (e) => {
    for (const file of Array.from(e.target.files || [])) {
      try {
        const text = (await file.text()).slice(0, 6000);
        attachedFiles.push({ name: file.name, content: text });
      } catch (_) {}
    }
    e.target.value = "";
    renderAttachments();
  });
}

const promptTextarea = document.getElementById("prompt-input");
const sendBtnEl = document.getElementById("btn-send");
function syncComposerHeight() {
  if (!promptTextarea) return;
  promptTextarea.style.height = "auto";
  promptTextarea.style.height = `${Math.min(150, promptTextarea.scrollHeight)}px`;
  if (sendBtnEl) {
    sendBtnEl.style.opacity = promptTextarea.value.trim() || attachedFiles.length ? "1" : "0.42";
  }
}
if (promptTextarea) {
  promptTextarea.addEventListener("input", syncComposerHeight);
  syncComposerHeight();
}

document.getElementById("btn-send").addEventListener("click", sendPrompt);
document.getElementById("prompt-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    sendPrompt();
  }
});

document.getElementById("btn-toggle-chat-opts").addEventListener("click", () => {
  document.getElementById("chat-options-drawer").classList.toggle("hidden");
});

document.querySelectorAll(".suggestion-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.getElementById("prompt-input").value = btn.dataset.suggest;
    sendPrompt();
  });
});

document.getElementById("btn-new-chat").addEventListener("click", () => {
  const proj = getActiveProject();
  const th = { id: `t-${Date.now()}`, title: "New chat", messages: [] };
  proj.threads.unshift(th);
  activeThreadId = th.id;
  saveProjects();
  switchTab("chat");
  loadActiveThreadToChat();
  renderProjectsAndThreads();
});

document.getElementById("btn-chaos").addEventListener("click", async () => {
  if (!lastStatus || !lastStatus.seeds.length) return;
  const target = lastStatus.seeds.find((s) => s.node_id === "seed-2") || lastStatus.seeds[0];
  if (target) {
    await window.toggleSeed(target.url, "offline", true);
    appendMsg("event", `Хаос-тест: сид ${target.node_id} переведён в OFFLINE`);
  }
});

document.getElementById("btn-revive").addEventListener("click", async () => {
  if (!lastStatus) return;
  for (const s of lastStatus.seeds) {
    await window.toggleSeed(s.url, "offline", false);
    await window.toggleSeed(s.url, "malicious", false);
  }
  appendMsg("event", "Все локальные сиды восстановлены");
});

document.getElementById("rng-power").addEventListener("input", (e) => {
  document.getElementById("lbl-power").textContent = `${e.target.value}%`;
});
document.getElementById("rng-latency").addEventListener("input", (e) => {
  document.getElementById("lbl-latency").textContent = `${e.target.value} мс`;
});
document.getElementById("btn-apply-limits").addEventListener("click", async () => {
  if (!lastStatus) return;
  const power = parseInt(document.getElementById("rng-power").value, 10);
  const lat = parseFloat(document.getElementById("rng-latency").value);
  for (const s of lastStatus.seeds) {
    await fetch("/api/seed/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: s.url, power_limit_pct: power, latency_ms: lat }),
    });
  }
  showToast("Лимиты применены ко всем сидам");
  refreshStatus();
});

// Model Weights Cache & Leave Node Modal
let lastCacheStats = null;

async function refreshCacheStats() {
  try {
    const resp = await fetch("/api/cache");
    if (!resp.ok) return null;
    const data = await resp.json();
    lastCacheStats = data;
    const pathEl = document.getElementById("cache-dir-path");
    const sizeEl = document.getElementById("cache-total-size");
    const leaveSizeEl = document.getElementById("leave-node-cache-size");
    const listEl = document.getElementById("cache-models-list");
    if (pathEl) pathEl.textContent = data.cache_dir || "~/.cache/strata/models";
    if (sizeEl) sizeEl.textContent = data.total_human || "0 B";
    if (leaveSizeEl) leaveSizeEl.textContent = data.total_human || "0 B";
    if (listEl) {
      if (!data.models || !data.models.length) {
        listEl.innerHTML = `<span class="muted">${appSettings.lang === "ru" ? "Кэш пуст — веса моделей не скачаны." : "Cache is empty — no model shards stored."}</span>`;
      } else {
        listEl.innerHTML = data.models
          .map(
            (m) => `
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:4px 8px;border-radius:8px;background:rgba(255,255,255,0.03);">
            <span class="mono" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(m.name)}</span>
            <span style="display:flex;align-items:center;gap:8px;flex-shrink:0;">
              <span class="muted mono">${escapeHtml(m.human)} (${m.shard_count} shards)</span>
              <button type="button" class="btn danger-outline xs" data-clear-model="${escapeHtml(m.name)}">×</button>
            </span>
          </div>`
          )
          .join("");
        listEl.querySelectorAll("[data-clear-model]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const name = btn.dataset.clearModel;
            const r = await fetch("/api/cache/clear", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ model_name: name }),
            });
            const res = await r.json();
            await refreshCacheStats();
            showToast(
              appSettings.lang === "ru"
                ? `Удалены веса ${name} (освобождено ${res.freed_human})`
                : `Deleted ${name} weights (freed ${res.freed_human})`
            );
          });
        });
      }
    }
    return data;
  } catch (_) {
    return null;
  }
}

async function stopLocalNode(deleteWeights) {
  const seedUrls = lastStatus && Array.isArray(lastStatus.seeds) ? lastStatus.seeds.map((s) => s.url) : [];
  const resp = await fetch("/api/node/stop", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ delete_weights: !!deleteWeights, seed_urls: seedUrls }),
  });
  const res = await resp.json();
  await refreshCacheStats();
  refreshStatus();
  if (res.deleted_weights) {
    showToast(
      appSettings.lang === "ru"
        ? `Нода остановлена, кэш очищен (освобождено ${res.freed_human})`
        : `Node stopped and weights deleted (freed ${res.freed_human})`
    );
  } else {
    showToast(appSettings.lang === "ru" ? "Нода остановлена (веса сохранены в кэше)" : "Node stopped (weights kept in cache)");
  }
}

const btnClearCache = document.getElementById("btn-clear-cache");
if (btnClearCache) {
  btnClearCache.addEventListener("click", async () => {
    const resp = await fetch("/api/cache/clear", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });
    const res = await resp.json();
    await refreshCacheStats();
    showToast(
      appSettings.lang === "ru"
        ? `Кэш очищен (освобождено ${res.freed_human})`
        : `Cache cleared (freed ${res.freed_human})`
    );
  });
}

const btnLeaveNode = document.getElementById("btn-leave-node");
if (btnLeaveNode) {
  btnLeaveNode.addEventListener("click", async () => {
    if (appSettings.askDeleteWeights === false) {
      await stopLocalNode(false);
      return;
    }
    await refreshCacheStats();
    const chk = document.getElementById("chk-delete-weights-on-leave");
    if (chk) chk.checked = false;
    openModal("modal-leave-node");
  });
}

const btnConfirmLeave = document.getElementById("btn-confirm-leave-node");
if (btnConfirmLeave) {
  btnConfirmLeave.addEventListener("click", async () => {
    const chk = document.getElementById("chk-delete-weights-on-leave");
    const del = !!(chk && chk.checked);
    closeModal("modal-leave-node");
    await stopLocalNode(del);
  });
}

// Settings Modal events
document.getElementById("btn-open-settings").addEventListener("click", () => {
  populateSettingsModal();
  refreshCacheStats();
  openModal("modal-settings");
});

document.querySelectorAll(".settings-nav-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const sec = btn.dataset.settingsSec;
    document.querySelectorAll(".settings-nav-btn").forEach((b) => b.classList.toggle("active", b === btn));
    document.querySelectorAll(".settings-section").forEach((s) => s.classList.toggle("active", s.id === `set-sec-${sec}`));
  });
});

document.getElementById("set-vram").addEventListener("input", (e) => {
  document.getElementById("set-vram-val").textContent = `${e.target.value} ГБ`;
});

document.getElementById("btn-probe-p2p").addEventListener("click", async () => {
  const statusEl = document.getElementById("p2p-probe-status");
  const detailEl = document.getElementById("p2p-probe-detail");
  statusEl.textContent = "Запрашиваю Google STUN (stun.l.google.com:19302) и BitTorrent DHT...";
  detailEl.classList.add("hidden");
  try {
    const resp = await fetch("/api/p2p/probe", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ timeout_sec: 2.5 }),
    });
    const res = await resp.json();
    const stunTxt = res.stun && res.stun.ok
      ? `STUN OK (${res.stun.stun_server}, ${res.stun.rtt_ms} мс) → ${res.stun.public_ip}:${res.stun.public_port}`
      : `STUN: ${res.stun ? res.stun.error : "нет ответа"}`;
    const dhtTxt = res.dht
      ? `DHT infohash=${res.dht.infohash_hex.slice(0, 12)}... • узлов=${res.dht.contacted_nodes} • пиров=${(res.dht.peers || []).length}`
      : "";
    statusEl.textContent = res.stun && res.stun.ok ? "Внешний адрес определён через Google STUN." : "Не удалось достучаться до STUN/DHT.";
    detailEl.textContent = `${stunTxt} | ${dhtTxt}`;
    detailEl.classList.remove("hidden");
  } catch (err) {
    statusEl.textContent = `Ошибка проверки: ${err.message}`;
  }
});

document.getElementById("btn-copy-api-url").addEventListener("click", async () => {
  const url = `${window.location.origin}/v1`;
  try {
    await navigator.clipboard.writeText(url);
    showToast(`Base URL скопирован: ${url}`);
  } catch (_) {
    showToast(url);
  }
});

document.getElementById("btn-lang-quick").addEventListener("click", () => {
  appSettings.lang = appSettings.lang === "ru" ? "en" : "ru";
  saveSettings();
  applyLanguage();
  if (lastStatus) renderLobby(lastStatus);
  showToast(appSettings.lang === "ru" ? "Язык: Русский" : "Language: English");
});

document.getElementById("btn-save-settings").addEventListener("click", () => {
  appSettings = {
    lang: document.getElementById("set-lang").value || "en",
    nickname: document.getElementById("set-nickname").value.trim() || "@you",
    tray: document.getElementById("set-tray").checked,
    autostart: document.getElementById("set-autostart").checked,
    device: document.getElementById("set-device").value,
    vramGb: parseInt(document.getElementById("set-vram").value, 10) || 4,
    schedule: document.getElementById("set-schedule").value,
    autoSlice: document.getElementById("set-auto-slice").checked,
    rotateChain: document.getElementById("set-rotate-chain").checked,
    defaultTee: document.getElementById("set-default-tee").checked,
    verifiedOnly: document.getElementById("set-verified-only").checked,
    dtype: document.getElementById("set-dtype").value,
    failoverMs: parseInt(document.getElementById("set-failover-ms").value, 10) || 1000,
    temp: parseFloat(document.getElementById("set-temp").value) || 0.7,
    rep: parseFloat(document.getElementById("set-rep").value) || 1.15,
    dht: document.getElementById("set-dht").checked,
    askDeleteWeights: document.getElementById("set-ask-delete-weights")
      ? document.getElementById("set-ask-delete-weights").checked
      : true,
  };
  saveSettings();
  applySettingsToUI();
  applyLanguage();
  closeModal("modal-settings");
  showToast(appSettings.lang === "ru" ? "Настройки сохранены" : "Settings saved");
});

document.getElementById("btn-reset-settings").addEventListener("click", () => {
  appSettings = { ...DEFAULT_SETTINGS };
  saveSettings();
  populateSettingsModal();
  applySettingsToUI();
  applyLanguage();
  showToast(appSettings.lang === "ru" ? "Настройки сброшены" : "Settings reset to defaults");
});

// Local AI Permissions selector (Request Review / Default / Auto / Turbo)
const PERM_MODES = [
  { id: "review", label: "Request Review", desc: "Every command requires approval.", icon: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>' },
  { id: "default", label: "Default", desc: "Ask before sensitive operations.", icon: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>' },
  { id: "auto", label: "Auto", badge: "Default", desc: "Automatically decide if commands run.", icon: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/></svg>' },
  { id: "turbo", label: "Turbo", desc: "Run all commands without restrictions.", icon: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>' },
];

function renderPermissions() {
  const curId = appSettings.permissionMode || "auto";
  const cur = PERM_MODES.find((m) => m.id === curId) || PERM_MODES[2];
  const iconEl = document.getElementById("perm-trigger-icon");
  const labelEl = document.getElementById("perm-trigger-label");
  const listEl = document.getElementById("perm-options-list");
  if (iconEl) iconEl.innerHTML = cur.icon;
  if (labelEl) labelEl.textContent = cur.label;
  if (!listEl) return;

  listEl.innerHTML = PERM_MODES.map((m) => {
    const active = m.id === cur.id;
    return `
      <button type="button" class="perm-option ${active ? "active" : ""}" data-perm-id="${m.id}">
        <span style="color:${active ? "var(--text)" : "var(--muted)"};display:inline-flex;">${m.icon}</span>
        <div class="perm-opt-body">
          <div class="perm-opt-head">
            <span>${m.label}</span>
            ${m.badge ? `<span class="perm-opt-badge">${m.badge}</span>` : ""}
          </div>
          <div class="perm-opt-desc">${m.desc}</div>
        </div>
        ${active ? '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>' : ""}
      </button>`;
  }).join("");

  listEl.querySelectorAll("[data-perm-id]").forEach((btn) => {
    btn.addEventListener("click", () => {
      appSettings.permissionMode = btn.dataset.permId;
      saveSettings();
      renderPermissions();
      const pop = document.getElementById("perm-popover");
      if (pop) pop.classList.add("hidden");
      showToast(`Local Permissions: ${PERM_MODES.find((x) => x.id === appSettings.permissionMode).label}`);
    });
  });
}

const btnPermSel = document.getElementById("btn-perm-selector");
const permPop = document.getElementById("perm-popover");
if (btnPermSel && permPop) {
  btnPermSel.addEventListener("click", (e) => {
    e.stopPropagation();
    permPop.classList.toggle("hidden");
  });
  document.addEventListener("click", (e) => {
    if (!e.target.closest("#perm-popover") && !e.target.closest("#btn-perm-selector")) {
      permPop.classList.add("hidden");
    }
  });
}

applySettingsToUI();
applyLanguage();
renderPermissions();
renderProjectsAndThreads();
renderSkills();
renderPlugins();
refreshStatus();
setInterval(refreshStatus, 2500);
