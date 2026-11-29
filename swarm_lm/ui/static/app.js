/* Strata Desktop v1.0 — P2P Distributed LLM Swarm + Local IDE Workspace + GitHub Skills Library */

let lastStatus = null;
let chatHistory = [];
let activeTab = "lobby";
let lobbyFilter = "all";
let lastRecommendCmd = "";
let activeAbortController = null;
let installedSkills = [];
let skillsView = "discover";
let wsOpen = false;
let wsCurrentFileRel = null;
let serverCwd = "";

const SETTINGS_STORAGE_KEY = "strata_settings_v2";
const PROJECTS_KEY = "strata_projects_v2";

const DEFAULT_SETTINGS = {
  lang: "en",
  nickname: "@you",
  device: "auto",
  vramGb: 4,
  autoSlice: true,
  rotateChain: true,
  defaultTee: false,
  dtype: "float16",
  temp: 0.7,
  rep: 1.15,
  maxTokens: 256,
  dht: true,
  askDeleteWeights: true,
  permissionMode: "auto",
};

const I18N = {
  en: {
    invite: "Invite",
    sec_workspace: "Workspace",
    sec_extensions: "Extensions",
    sec_system: "P2P Node",
    nav_models: "Models",
    nav_chat: "Studio & Chat",
    nav_workflows: "Workflows",
    nav_skills: "Skills Library",
    nav_plugins: "Integrations",
    nav_node: "My Node",
    new_chat: "New chat",
    projects: "Projects",
    settings: "Settings",
    retry: "Retry",
    sum_peers: "Peers online",
    sum_ready: "Ready models",
    sum_waiting: "Waiting for peers",
    models_title: "Models in this network",
    models_sub: "Pick a ready model to chat or contribute layers to launch a waiting one.",
    launch_model: "+ Launch model",
    filter_all: "All",
    filter_ready: "Ready",
    filter_waiting: "Waiting",
    ready_badge: "Ready to chat",
    waiting_badge: "Waiting for peers",
    open_chat: "Open Studio",
    help_launch: "Contribute layers",
    ide_files: "Files",
    chat_params: "Parameters",
    route_label: "Route:",
    route_pending: "Will build on first message",
    tee_only: "TEE only",
    tokens_label: "Tokens",
    chat_empty_title: "Private Distributed Studio",
    chat_empty_sub: "Prompts and code stay on your PC. Swarm peers only process encrypted intermediate layers.",
    chat_placeholder: "Ask anything or attach files from your workspace...",
    send: "Send",
    stop: "Stop generation",
    local_permissions: "Workspace Permissions",
    ws_explorer: "Workspace",
    ws_folder: "Folder",
    ws_attach: "+ Context",
    save: "Save",
    skills_title: "Skills Library",
    skills_sub: "Search and install real SKILL.md packs directly from GitHub repositories into ~/.strata/skills.",
    skills_tab_discover: "GitHub Library",
    skills_tab_installed: "Installed",
    new_local_skill: "+ Local SKILL.md",
    search: "Search",
    connect_github: "Import from GitHub",
    skills_curated_heading: "Featured Skill Repositories",
    skills_github_heading: "GitHub Search Results",
    skills_search_ph: "Search GitHub skills (e.g. react, python, rust, testing, docker)...",
    skills_import_ph: "owner/repo or https://github.com/owner/repo/.../SKILL.md",
    browse_skills: "Browse skills",
    install: "Install",
    installed: "Installed",
    uninstall: "Uninstall",
    update: "Update",
    view_md: "View SKILL.md",
    enabled_in_chat: "Active in chat",
    disabled_in_chat: "Disabled",
    plugins_title: "Developer Integrations",
    plugins_sub: "Connect IDEs, verify NAT traversal, and inspect active security guards.",
    node_title: "My Node & Contribution",
    node_sub: "Share spare compute layers with the swarm and earn priority quotas for steady uptime.",
    leave_node: "Stop / Leave Node",
    resume_node: "Start / Rejoin Node",
    nodes_online: "Nodes online",
    total_quota: "Total quota",
    spot_checks: "Spot-Checks",
    resource_limits: "Resource Limits",
    power_limit_label: "GPU / CPU Power Limit",
    apply: "Apply",
    network_peers: "Network Peers",
    col_node: "Node",
    col_layers: "Layers",
    col_ping: "Ping",
    col_uptime: "Uptime",
    col_quota: "Quota",
    col_status: "Status",
    audit_title: "Integrity Verification Log",
    audit_empty: "No Spot-Check verifications recorded yet.",
    set_nav_general: "General",
    set_nav_resources: "Resources",
    set_nav_security: "Privacy & Safety",
    set_nav_network: "Network & P2P",
    set_nav_api: "Local API",
    set_general_title: "Profile & System",
    set_lang_label: "Language",
    set_nick_label: "Display name in lobby",
    ask_delete_weights_title: "Ask to delete weights when leaving node",
    ask_delete_weights_desc: "Show a checkbox to free downloaded layer shards when stopping My Node",
    cache_title: "Model Weights Cache",
    clear_cache: "Clear cache",
    set_res_title: "Resources & Seeding",
    set_device_label: "Compute device",
    set_vram_title: "Memory budget (VRAM / RAM)",
    set_vram_desc: "Maximum memory allocated for model layers",
    set_auto_slice_title: "Auto-pick scarce layers",
    set_auto_slice_desc: "Prioritize scarce layers for the 1.5x scarcity bonus",
    set_sec_title: "Privacy & Model Safety",
    set_safe_title: "Safe formats only (safetensors)",
    set_safe_desc: "Executable pickle files and trust_remote_code are always blocked",
    set_rotate_title: "Rotate onion route per chat",
    set_rotate_desc: "Reduces cross-session correlation across peers",
    set_tee_title: "Require TEE enclaves by default",
    set_tee_desc: "Route only through hardware-attested confidential nodes",
    set_net_title: "Zero-Server P2P & Generation Defaults",
    set_dtype_label: "Activation transport",
    set_temp_label: "Default temperature",
    set_rep_label: "Repetition penalty",
    set_max_tokens_label: "Default max tokens",
    probe_hint: "Probe external IP:port via Google STUN & DHT",
    run_probe: "Run Probe",
    set_api_title: "Local OpenAI-Compatible API",
    set_api_active: "Local API server active",
    set_api_desc: "Connect Cursor, VS Code, or Python OpenAI SDK to your swarm",
    enabled: "Enabled",
    copy_base_url: "Copy Base URL",
    reset_defaults: "Reset defaults",
    cancel: "Cancel",
    save_changes: "Save Changes",
    modal_server_title: "New Network Tab",
    srv_tab_join: "Join by link",
    srv_tab_create: "Create P2P (no server)",
    srv_create_hint: "Creates a private room via Google STUN + Mainline DHT with no server or port forwarding. The invite link is copied automatically.",
    srv_name_label: "Network name",
    srv_url_label: "Invite link or tracker URL",
    srv_secret_label: "Secret key (optional)",
    connect: "Connect",
    create_p2p: "Create P2P Room",
    modal_launch_title: "Launch Model in Network",
    modal_launch_sub: "The model will appear as Waiting for peers so others can contribute the remaining layers.",
    model_name_label: "HuggingFace model repo",
    arch_label: "Architecture",
    layers_label: "Layers",
    launched_by_label: "Launched by",
    publish: "Publish",
    modal_rec_title: "Help Launch Model",
    rec_run_hint: "Run this command to contribute the missing layers:",
    close: "Close",
    copy_cmd: "Copy command",
    modal_skill_title: "Create Local SKILL.md",
    name_label: "Name",
    desc_label: "Description",
    tags_label: "Tags (comma-separated)",
    proj_name_label: "Project name",
    proj_path_label: "Local folder path (for IDE explorer)",
    leave_node_title: "Stop Seed Node?",
    leave_node_sub: "Your node will go offline and stop serving model layers to the swarm.",
    delete_weights_chk: "Also delete downloaded layer weights from disk",
    cache_free_hint: "Currently cached:",
    confirm_leave_node: "Stop Node",
    online: "online",
    offline: "offline",
    banned: "Banned",
    quota_prefix: "Quota",
    cr_unit: "cr",
    gb_unit: "GB",
    ms_unit: "ms",
    toks_unit: "tok/s",
    layers_word: "layers",
    peers_word: "peers",
    copy: "Copy",
    copied: "Copied",
    catalog_title: "Download & Load a Model on Demand",
    catalog_sub: "Nothing downloads automatically at startup. Pick a model below or enter any HuggingFace safetensors repo.",
    load_btn: "Download & Start",
    load_cached_btn: "Load from cache",
    loading_btn: "Loading...",
    cached_badge: "Cached",
    chat_no_model_hint: "No model is loaded yet. Pick a model in Models to download or start it on demand.",
    pick_model_btn: "Choose model",
    hf_results_heading: "HuggingFace Hub Results",
    wf_title: "Workflow Graph",
    wf_add_node: "Add Node",
    wf_fit: "Reset",
    wf_import: "Import JSON",
    wf_export: "Export JSON",
    wf_run: "Run Queue",
    wf_hint: "Drag nodes · Drag port-to-port to connect · Click cable to disconnect · Drag canvas to pan",
  },
  ru: {
    invite: "Пригласить",
    sec_workspace: "Среда",
    sec_extensions: "Расширения",
    sec_system: "P2P-узел",
    nav_models: "Модели",
    nav_chat: "Студия и чат",
    nav_workflows: "Граф моделей",
    nav_skills: "Библиотека скиллов",
    nav_plugins: "Интеграции",
    nav_node: "Мой узел",
    new_chat: "Новый чат",
    projects: "Проекты",
    settings: "Настройки",
    retry: "Повторить",
    sum_peers: "Участников онлайн",
    sum_ready: "Готовых моделей",
    sum_waiting: "Ждут участников",
    models_title: "Модели в этой сети",
    models_sub: "Выберите готовую модель для работы или помогите раздать слои ожидающей.",
    launch_model: "+ Запустить модель",
    filter_all: "Все",
    filter_ready: "Готовы",
    filter_waiting: "Ждут пиров",
    ready_badge: "Готова к работе",
    waiting_badge: "Ждёт участников",
    open_chat: "Открыть студию",
    help_launch: "Раздать слои",
    ide_files: "Файлы",
    chat_params: "Параметры",
    route_label: "Маршрут:",
    route_pending: "Построится при первом запросе",
    tee_only: "Только TEE",
    tokens_label: "Токены",
    chat_empty_title: "Приватная распределённая студия",
    chat_empty_sub: "Промпты и исходный код остаются на вашем ПК. Пиры сети обрабатывают только зашифрованные промежуточные слои.",
    chat_placeholder: "Напишите запрос или прикрепите файлы из проекта...",
    send: "Отправить",
    stop: "Остановить генерацию",
    local_permissions: "Права доступа",
    ws_explorer: "Проект",
    ws_folder: "Папка",
    ws_attach: "+ В контекст",
    save: "Сохранить",
    skills_title: "Библиотека скиллов",
    skills_sub: "Ищите и устанавливайте SKILL.md напрямую из репозиториев GitHub в ~/.strata/skills.",
    skills_tab_discover: "Каталог GitHub",
    skills_tab_installed: "Установленные",
    new_local_skill: "+ Локальный SKILL.md",
    search: "Найти",
    connect_github: "Подключить с GitHub",
    skills_curated_heading: "Популярные репозитории скиллов",
    skills_github_heading: "Результаты поиска на GitHub",
    skills_search_ph: "Поиск скиллов на GitHub (react, python, rust, testing, docker)...",
    skills_import_ph: "owner/repo или https://github.com/owner/repo/.../SKILL.md",
    browse_skills: "Открыть скиллы",
    install: "Установить",
    installed: "Установлен",
    uninstall: "Удалить",
    update: "Обновить",
    view_md: "Открыть SKILL.md",
    enabled_in_chat: "Активен в чате",
    disabled_in_chat: "Выключен",
    plugins_title: "Интеграции разработчика",
    plugins_sub: "Подключение IDE по OpenAI API, диагностика NAT/DHT и проверка целостности весов.",
    node_title: "Мой узел и раздача слоёв",
    node_sub: "Делитесь частью ресурсов в P2P-рое и получайте приоритетные квоты за стабильный аптайм.",
    leave_node: "Остановить узел",
    resume_node: "Запустить узел",
    nodes_online: "Узлов онлайн",
    total_quota: "Суммарная квота",
    spot_checks: "Проверки Spot-Check",
    resource_limits: "Ограничение ресурсов",
    power_limit_label: "Лимит нагрузки GPU / CPU",
    apply: "Применить",
    network_peers: "Участники сети",
    col_node: "Узел",
    col_layers: "Слои",
    col_ping: "Пинг",
    col_uptime: "Аптайм",
    col_quota: "Квота",
    col_status: "Статус",
    audit_title: "Журнал проверок целостности",
    audit_empty: "Проверок Spot-Check пока не зафиксировано.",
    set_nav_general: "Основные",
    set_nav_resources: "Ресурсы",
    set_nav_security: "Приватность",
    set_nav_network: "Сеть и P2P",
    set_nav_api: "Локальный API",
    set_general_title: "Профиль и система",
    set_lang_label: "Язык интерфейса",
    set_nick_label: "Имя в лобби",
    ask_delete_weights_title: "Предлагать удалять веса при остановке узла",
    ask_delete_weights_desc: "Показывать опцию очистки скачанных шардов при выходе из раздачи",
    cache_title: "Кэш весов моделей",
    clear_cache: "Очистить кэш",
    set_res_title: "Ресурсы и раздача",
    set_device_label: "Вычислительное устройство",
    set_vram_title: "Лимит памяти (VRAM / RAM)",
    set_vram_desc: "Максимум памяти, выделяемой под слои модели",
    set_auto_slice_title: "Автовыбор дефицитных слоёв",
    set_auto_slice_desc: "Приоритет редких слоёв для бонуса квоты 1.5x",
    set_sec_title: "Приватность и безопасность",
    set_safe_title: "Только безопасные форматы (safetensors)",
    set_safe_desc: "Исполняемые pickle-файлы и trust_remote_code всегда заблокированы",
    set_rotate_title: "Менять onion-маршрут для каждого чата",
    set_rotate_desc: "Снижает связность сессий между промежуточными узлами",
    set_tee_title: "Требовать TEE по умолчанию",
    set_tee_desc: "Маршрутизация только через узлы с аппаратной аттестацией",
    set_net_title: "P2P без сервера и параметры генерации",
    set_dtype_label: "Точность передачи активаций",
    set_temp_label: "Температура по умолчанию",
    set_rep_label: "Штраф за повторы",
    set_max_tokens_label: "Лимит токенов ответа",
    probe_hint: "Проверить внешний IP:порт через Google STUN и DHT",
    run_probe: "Проверить",
    set_api_title: "Локальный OpenAI-совместимый API",
    set_api_active: "Локальный API-сервер активен",
    set_api_desc: "Подключите Cursor, VS Code или Python OpenAI SDK к вашему рою",
    enabled: "Активен",
    copy_base_url: "Копировать Base URL",
    reset_defaults: "Сбросить",
    cancel: "Отмена",
    save_changes: "Сохранить",
    modal_server_title: "Новая вкладка сети",
    srv_tab_join: "Войти по ссылке",
    srv_tab_create: "Создать P2P (без сервера)",
    srv_create_hint: "Создаёт приватную комнату через Google STUN + Mainline DHT без сервера и проброса портов. Ссылка копируется автоматически.",
    srv_name_label: "Название сети",
    srv_url_label: "Ссылка-приглашение или URL трекера",
    srv_secret_label: "Секретный ключ (необязательно)",
    connect: "Подключиться",
    create_p2p: "Создать P2P-комнату",
    modal_launch_title: "Запустить модель в сети",
    modal_launch_sub: "Модель появится в списке ожидания, чтобы участники могли добрать недостающие слои.",
    model_name_label: "Репозиторий модели HuggingFace",
    arch_label: "Архитектура",
    layers_label: "Число слоёв",
    launched_by_label: "Инициатор",
    publish: "Опубликовать",
    modal_rec_title: "Помочь запустить модель",
    rec_run_hint: "Выполните команду, чтобы раздать недостающие слои:",
    close: "Закрыть",
    copy_cmd: "Копировать команду",
    modal_skill_title: "Создать локальный SKILL.md",
    name_label: "Название",
    desc_label: "Описание",
    tags_label: "Теги (через запятую)",
    proj_name_label: "Название проекта",
    proj_path_label: "Путь к локальной папке (для проводника IDE)",
    leave_node_title: "Остановить сид-узел?",
    leave_node_sub: "Ваш узел перейдёт в офлайн и перестанет раздавать слои модели в сеть.",
    delete_weights_chk: "Также удалить скачанные веса слоёв с диска",
    cache_free_hint: "Сейчас в кэше:",
    confirm_leave_node: "Остановить узел",
    online: "онлайн",
    offline: "офлайн",
    banned: "Заблокирован",
    quota_prefix: "Квота",
    cr_unit: "кр.",
    gb_unit: "ГБ",
    ms_unit: "мс",
    toks_unit: "ток/с",
    layers_word: "слоёв",
    peers_word: "пиров",
    copy: "Копировать",
    copied: "Скопировано",
    catalog_title: "Загрузка моделей по требованию",
    catalog_sub: "При запуске ничего не скачивается само. Выберите модель ниже или укажите любой safetensors-репозиторий HuggingFace.",
    load_btn: "Скачать и запустить",
    load_cached_btn: "Загрузить из кэша",
    loading_btn: "Загрузка...",
    cached_badge: "В кэше",
    chat_no_model_hint: "Модель ещё не загружена. Выберите нужную модель во вкладке «Модели», чтобы запустить её.",
    pick_model_btn: "Выбрать модель",
    hf_results_heading: "Результаты поиска на HuggingFace",
    wf_title: "Граф моделей",
    wf_add_node: "Добавить ноду",
    wf_fit: "Сброс",
    wf_import: "Импорт JSON",
    wf_export: "Экспорт JSON",
    wf_run: "Запустить",
    wf_hint: "Тащите ноды · Соединяйте порты проводами · Клик по проводу удаляет связь · Перетаскивайте фон для панорамирования",
  },
};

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

function t(key) {
  const lang = appSettings.lang === "ru" ? "ru" : "en";
  return (I18N[lang] && I18N[lang][key]) || I18N.en[key] || key;
}

function isRu() {
  return appSettings.lang === "ru";
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showToast(msg) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.classList.add("hidden"), 2800);
}

// ============================================================
// I18N — Never overwrites icon-only buttons!
// ============================================================

function applyLanguage() {
  const lang = appSettings.lang === "ru" ? "ru" : "en";
  document.documentElement.lang = lang;

  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const k = el.getAttribute("data-i18n");
    if (k) el.textContent = t(k);
  });

  const quickBtn = document.getElementById("btn-lang-quick");
  if (quickBtn) quickBtn.textContent = lang.toUpperCase();

  // Icon-only send button: update title & aria-label ONLY (never overwrite SVG!)
  const sendBtn = document.getElementById("btn-send");
  if (sendBtn) {
    const lbl = activeAbortController ? t("stop") : t("send");
    sendBtn.title = lbl;
    sendBtn.setAttribute("aria-label", lbl);
  }

  const promptInp = document.getElementById("prompt-input");
  if (promptInp) promptInp.placeholder = t("chat_placeholder");

  const searchInp = document.getElementById("inp-skills-search");
  if (searchInp) searchInp.placeholder = t("skills_search_ph");

  const importInp = document.getElementById("inp-github-url");
  if (importInp) importInp.placeholder = t("skills_import_ph");

  const modelSearchInp = document.getElementById("inp-model-search");
  if (modelSearchInp) {
    modelSearchInp.placeholder = isRu()
      ? "Поиск моделей (qwen, llama, mistral) или owner/repo..."
      : "Search models (qwen, llama, mistral) or paste owner/repo...";
  }

  document.querySelectorAll(".suggestion-btn").forEach((btn) => {
    const txt = lang === "ru" ? btn.dataset.suggestRu : btn.dataset.suggestEn;
    if (txt) {
      btn.dataset.suggest = txt;
      btn.textContent = txt.length > 44 ? txt.slice(0, 44) + "…" : txt;
    }
  });

  const submitSrv = document.getElementById("btn-submit-server");
  if (submitSrv) {
    submitSrv.textContent = serverModalMode === "create_p2p" ? t("create_p2p") : t("connect");
  }

  renderPermissions();
  renderIntegrations();
  renderInstalledSkills();
  renderModelCatalog();
  if (lastStatus) {
    renderLobby(lastStatus);
    renderNodeTable(lastStatus);
  }
}

function applySettingsToUI() {
  const hostInp = document.getElementById("inp-model-host");
  if (hostInp) hostInp.value = appSettings.nickname;
  const chkTee = document.getElementById("chk-tee");
  if (chkTee) chkTee.checked = !!appSettings.defaultTee;
  const selDtype = document.getElementById("sel-dtype");
  if (selDtype) selDtype.value = appSettings.dtype || "float16";
  const numTemp = document.getElementById("num-temp");
  if (numTemp) numTemp.value = appSettings.temp;
  const numRep = document.getElementById("num-rep");
  if (numRep) numRep.value = appSettings.rep;
  const numTok = document.getElementById("num-tokens");
  if (numTok) numTok.value = appSettings.maxTokens || 256;
  const apiUrlEl = document.getElementById("set-api-url");
  if (apiUrlEl) apiUrlEl.textContent = `${window.location.origin}/v1`;
}

function populateSettingsModal() {
  document.getElementById("set-lang").value = appSettings.lang || "en";
  document.getElementById("set-nickname").value = appSettings.nickname || "@you";
  document.getElementById("set-device").value = appSettings.device || "auto";
  document.getElementById("set-vram").value = appSettings.vramGb || 4;
  document.getElementById("set-vram-val").textContent = `${appSettings.vramGb || 4} ${t("gb_unit")}`;
  document.getElementById("set-auto-slice").checked = !!appSettings.autoSlice;
  document.getElementById("set-rotate-chain").checked = !!appSettings.rotateChain;
  document.getElementById("set-default-tee").checked = !!appSettings.defaultTee;
  document.getElementById("set-dtype").value = appSettings.dtype || "float16";
  document.getElementById("set-temp").value = appSettings.temp;
  document.getElementById("set-rep").value = appSettings.rep;
  document.getElementById("set-max-tokens").value = appSettings.maxTokens || 256;
  document.getElementById("set-dht").checked = !!appSettings.dht;
  const askDel = document.getElementById("set-ask-delete-weights");
  if (askDel) askDel.checked = appSettings.askDeleteWeights !== false;
}

// ============================================================
// NAVIGATION & MODALS
// ============================================================

function switchTab(tabName) {
  activeTab = tabName;
  document.querySelectorAll(".side-item").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tabName);
  });
  document.querySelectorAll(".panel").forEach((p) => {
    p.classList.toggle("active", p.id === `tab-${tabName}`);
  });
  if (tabName === "skills" && !skillsLibraryLoaded) {
    searchGitHubSkills("");
  }
  if (tabName === "plugins") {
    renderIntegrations();
  }
}

document.querySelectorAll(".side-item").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

function openModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.remove("hidden");
}
function closeModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.add("hidden");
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

// ============================================================
// MARKDOWN & CODE BLOCK RENDERER (XSS-safe)
// ============================================================

function renderMarkdownSafe(raw) {
  const text = String(raw || "");
  if (!text) return "";

  const parts = [];
  const fenceRe = /```([a-zA-Z0-9_+-]*)\n([\s\S]*?)```/g;
  let lastIdx = 0;
  let match;

  while ((match = fenceRe.exec(text)) !== null) {
    if (match.index > lastIdx) {
      parts.push({ type: "text", content: text.slice(lastIdx, match.index) });
    }
    parts.push({ type: "code", lang: match[1] || "text", content: match[2].replace(/\n$/, "") });
    lastIdx = fenceRe.lastIndex;
  }
  if (lastIdx < text.length) {
    parts.push({ type: "text", content: text.slice(lastIdx) });
  }

  return parts
    .map((part) => {
      if (part.type === "code") {
        const escaped = escapeHtml(part.content);
        const encoded = encodeURIComponent(part.content);
        return `
          <div class="code-block-wrap">
            <div class="code-block-head">
              <span class="mono">${escapeHtml(part.lang)}</span>
              <button type="button" class="code-copy-btn" data-copy-code="${encoded}">${escapeHtml(t("copy"))}</button>
            </div>
            <pre class="code-block-pre"><code>${escaped}</code></pre>
          </div>`;
      }
      const html = escapeHtml(part.content)
        .replace(/`([^`\n]+)`/g, "<code>$1</code>")
        .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
        .replace(/\n\n+/g, "</p><p>")
        .replace(/\n/g, "<br>");
      return `<p>${html}</p>`;
    })
    .join("");
}

function bindCodeCopyButtons(container) {
  container.querySelectorAll("[data-copy-code]").forEach((btn) => {
    if (btn._bound) return;
    btn._bound = true;
    btn.addEventListener("click", async () => {
      const code = decodeURIComponent(btn.dataset.copyCode || "");
      try {
        await navigator.clipboard.writeText(code);
        btn.textContent = t("copied");
        setTimeout(() => { btn.textContent = t("copy"); }, 1400);
      } catch (_) {}
    });
  });
}

// ============================================================
// REUSABLE CONFIRMATION MODAL (No native window.confirm!)
// ============================================================

let confirmCallback = null;
function openConfirmDialog({ title, message, confirmLabel, onConfirm }) {
  document.getElementById("confirm-modal-title").textContent = title;
  document.getElementById("confirm-modal-msg").textContent = message;
  const okBtn = document.getElementById("btn-confirm-ok");
  okBtn.textContent = confirmLabel || (isRu() ? "Удалить" : "Confirm");
  confirmCallback = onConfirm;
  openModal("modal-confirm");
}

document.getElementById("btn-confirm-ok").addEventListener("click", async () => {
  closeModal("modal-confirm");
  const cb = confirmCallback;
  confirmCallback = null;
  if (cb) await cb();
});

// ============================================================
// MODEL LOGOS (Crisp, Geometrically Accurate Brand SVGs)
// ============================================================

function getModelLogoHtml(modelName, size = 28) {
  const n = (modelName || "").toLowerCase();
  const iconSz = Math.round(size * 0.68);
  const wrap = (title, svgHtml) =>
    `<span class="model-logo-badge" style="width:${size}px;height:${size}px;" title="${escapeHtml(title)}">${svgHtml}</span>`;

  if (n.includes("qwen")) {
    return wrap(
      "Qwen",
      `<svg width="${iconSz}" height="${iconSz}" viewBox="0 0 24 24" fill="none"><path fill-rule="evenodd" clip-rule="evenodd" d="M12.604 1.34c.393.69.784 1.382 1.174 2.075a.18.18 0 00.157.091h5.552c.174 0 .322.11.446.327l1.454 2.57c.19.337.24.478.024.837-.26.43-.513.864-.76 1.3l-.367.658c-.106.196-.223.28-.04.512l2.652 4.637c.172.301.111.494-.043.77-.437.785-.882 1.564-1.335 2.34-.159.272-.352.375-.68.37-.777-.016-1.552-.01-2.327.016a.099.099 0 00-.081.05l-2.705 4.74c-.169.293-.38.363-.725.364-.997.003-2.002.004-3.017.002a.537.537 0 01-.465-.271l-1.335-2.323a.09.09 0 00-.083-.049H4.982c-.285.03-.553-.001-.805-.092l-1.603-2.77a.543.543 0 01-.002-.54l1.207-2.12a.198.198 0 000-.197L1.904 11.44l-.79-1.395c-.16-.31-.173-.496.095-.965.465-.813.927-1.625 1.387-2.436.132-.234.304-.334.584-.335h2.589a.124.124 0 00.107-.063l2.806-4.895a.488.488 0 01.422-.246c.524-.001 1.053 0 1.583-.006L11.704 1c.341-.003.724.032.9.34zm-3.432.403a.06.06 0 00-.052.03L6.254 6.788a.157.157 0 01-.135.078H3.253c-.056 0-.07.025-.041.074l5.81 10.156c.025.042.013.062-.034.063l-2.795.015a.218.218 0 00-.2.116l-1.32 2.31c-.044.078-.021.118.068.118l5.716.008c.046 0 .08.02.104.061l1.403 2.454c.046.081.092.082.139 0l5.006-8.76.783-1.382a.055.055 0 01.096 0l1.424 2.53a.122.122 0 00.107.062l2.763-.02a.04.04 0 00.035-.02.041.041 0 000-.04l-2.9-5.086a.108.108 0 010-.113l.293-.507 1.12-1.977c.024-.041.012-.062-.035-.062H9.2c-.059 0-.073-.026-.043-.077l1.434-2.505a.107.107 0 000-.114L9.225 1.774a.06.06 0 00-.053-.031zm6.29 8.02c.046 0 .058.02.034.06l-.832 1.465-2.613 4.585a.056.056 0 01-.05.029.058.058 0 01-.05-.029L8.498 9.841c-.02-.034-.01-.052.028-.054l.216-.012 6.722-.012z" fill="#7C74FF"/></svg>`
    );
  }
  if (n.includes("deepseek")) {
    return wrap(
      "DeepSeek",
      `<svg width="${iconSz}" height="${iconSz}" viewBox="0 0 24 24" fill="none"><path d="M22.34 5.93c-.45-.3-.82-.12-1.17.16-.45.35-.88.72-1.43.89-.86.26-1.64-.04-2.34-.54-.55-.39-1.08-.8-1.71-1.05-1.05-.42-2.12-.36-3.15.08-.44.19-.85.44-1.26.67-.31.18-.62.3-.99.21-.39-.1-.76-.27-1.15-.35-1.19-.24-2.18.23-2.97 1.07-.32.34-.59.73-.89 1.09-.24.28-.53.47-.91.47-.42 0-.77-.19-1.08-.44-.41-.32-.81-.66-1.25-.95-.38-.25-.78-.24-1.03.11-.24.33-.19.72-.06 1.08.28.76.62 1.49.94 2.23.22.52.27 1.04.06 1.57-.32.8-.49 1.63-.44 2.51.12 2.25 1.38 3.93 3.45 4.86 1.56.7 3.22.86 4.91.7 2.59-.24 4.84-1.25 6.76-3.02 1.67-1.54 2.81-3.42 3.35-5.64.26-1.07.37-2.16.21-3.26-.08-.54-.21-1.06-.86-1.39zM16.1 11.4c-.52 0-.94-.42-.94-.94 0-.52.42-.94.94-.94.52 0 .94.42.94.94 0 .52-.42.94-.94.94z" fill="#5A78FF"/></svg>`
    );
  }
  if (n.includes("llama") || n.includes("meta")) {
    return wrap(
      "Meta Llama",
      `<svg width="${iconSz}" height="${iconSz}" viewBox="0 0 24 24" fill="none"><path d="M6.897 4h-.024l-.031 2.615h.022c1.715 0 3.046 1.357 5.94 6.246l.175.297.012.02 1.62-2.438-.012-.019a48.763 48.763 0 00-1.098-1.716 28.01 28.01 0 00-1.175-1.629C10.413 4.932 8.812 4 6.896 4z" fill="#2196FF"/><path d="M6.873 4C4.95 4.01 3.247 5.258 2.02 7.17l-.01.017 2.254 1.231.011-.017c.718-1.083 1.61-1.774 2.568-1.785h.021L6.896 4h-.023z" fill="#2196FF"/><path d="M2.019 7.17l-.011.017C1.2 8.447.598 9.995.274 11.664l-.005.022 2.534.6.004-.022c.27-1.467.786-2.828 1.456-3.845l.011-.017L2.02 7.17z" fill="#2196FF"/><path d="M2.807 12.264l-2.533-.6-.005.022c-.177.918-.267 1.851-.269 2.786v.023l2.598.233v-.023a12.591 12.591 0 01.21-2.44z" fill="#2196FF"/><path d="M3.27 16.89c-.284-.31-.484-.756-.589-1.328l-.004-.021-2.535.585.004.021c.192 1.01.568 1.85 1.106 2.487l.014.017 2.018-1.745z" fill="#2196FF"/><path d="M10.78 9.654c-1.528 2.35-2.454 3.825-2.454 3.825-2.035 3.2-2.739 3.917-3.871 3.917a1.545 1.545 0 01-1.186-.508l-2.017 1.744.014.017C2.01 19.518 3.058 20 4.356 20c1.963 0 3.374-.928 5.884-5.33l1.766-3.13a41.283 41.283 0 00-1.227-1.886z" fill="#2196FF"/><path d="M20.918 5.713C19.853 4.633 18.583 4 17.225 4c-1.432 0-2.637.787-3.723 1.944l-.016.016 1.382 1.24.016-.017c.715-.747 1.408-1.12 2.176-1.12.826 0 1.6.39 2.27 1.075l.015.016 1.589-1.425-.016-.016z" fill="#2196FF"/><path d="M23.998 14.125c-.06-3.467-1.27-6.566-3.064-8.396l-.016-.016-1.588 1.424.015.016c1.35 1.392 2.277 3.98 2.361 6.971v.023h2.292v-.022z" fill="#2196FF"/><path d="M18.308 16.517c-.456-.562-.99-1.365-1.698-2.528l-2.002-3.255-.012-.02-1.62 2.438.012.02 1.44 2.423c.682 1.132 1.36 2.133 2.047 2.848l.016.016 1.832-1.916-.015-.026z" fill="#0B74E5"/></svg>`
    );
  }
  if (n.includes("mistral") || n.includes("mixtral")) {
    return wrap(
      "Mistral AI",
      `<svg width="${iconSz}" height="${iconSz}" viewBox="0 0 24 24" fill="none"><path d="M3 4h3.6v3.2H3V4zm14.4 0H21v3.2h-3.6V4z" fill="#FFD800"/><path d="M3 7.2h7.2v3.2H3V7.2zm10.8 0H21v3.2h-7.2V7.2z" fill="#FFAF00"/><path d="M3 10.4h18v3.2H3v-3.2z" fill="#FF8205"/><path d="M3 13.6h3.6v3.2H3v-3.2zm7.2 0h3.6v3.2h-3.6v-3.2zm7.2 0H21v3.2h-3.6v-3.2z" fill="#FA500F"/><path d="M1.2 16.8h7.2V20H1.2v-3.2zm14.4 0h7.2V20h-7.2v-3.2z" fill="#E10500"/></svg>`
    );
  }
  if (n.includes("smol") || n.includes("hugging")) {
    return wrap(
      "HuggingFace SmolLM",
      `<svg width="${iconSz}" height="${iconSz}" viewBox="0 0 24 24" fill="none"><circle cx="12" cy="12" r="9.5" fill="#FFD21E"/><circle cx="9" cy="10" r="1.4" fill="#1A1714"/><circle cx="15" cy="10" r="1.4" fill="#1A1714"/><path d="M8.5 14c1 1.6 2.2 2.2 3.5 2.2s2.5-.6 3.5-2.2" stroke="#1A1714" stroke-width="1.8" stroke-linecap="round"/></svg>`
    );
  }
  if (n.includes("gemma") || n.includes("google")) {
    return wrap(
      "Google Gemma",
      `<svg width="${iconSz}" height="${iconSz}" viewBox="0 0 24 24" fill="none"><path d="M12 2L14.8 9.2L22 12L14.8 14.8L12 22L9.2 14.8L2 12L9.2 9.2L12 2Z" fill="#60A5FA"/></svg>`
    );
  }
  if (n.includes("phi") || n.includes("microsoft")) {
    return wrap(
      "Microsoft Phi",
      `<svg width="${iconSz}" height="${iconSz}" viewBox="0 0 24 24" fill="none"><rect x="3" y="3" width="8.5" height="8.5" rx="1.2" fill="#F25022"/><rect x="12.5" y="3" width="8.5" height="8.5" rx="1.2" fill="#7FBA00"/><rect x="3" y="12.5" width="8.5" height="8.5" rx="1.2" fill="#00A4EF"/><rect x="12.5" y="12.5" width="8.5" height="8.5" rx="1.2" fill="#FFB900"/></svg>`
    );
  }
  if (n.includes("sd") || n.includes("stable") || n.includes("flux") || n.includes("diffusion")) {
    return wrap(
      "Diffusion Model",
      `<svg width="${iconSz}" height="${iconSz}" viewBox="0 0 24 24" fill="none"><polygon points="12,2.5 21,19.5 3,19.5" stroke="#E05A3A" stroke-width="2" fill="rgba(224,90,58,0.18)"/><circle cx="12" cy="13.5" r="2.4" fill="#F3EFE6"/></svg>`
    );
  }
  return wrap(
    modelName || "Strata Model",
    `<img src="/static/strata-icon.svg" width="${iconSz}" height="${iconSz}" alt="" style="border-radius:4px;display:block;" />`
  );
}

// ============================================================
// GITHUB SKILLS LIBRARY
// ============================================================

let skillsLibraryLoaded = false;

async function refreshInstalledSkills() {
  try {
    const resp = await fetch("/api/skills/installed");
    if (!resp.ok) return;
    const data = await resp.json();
    installedSkills = data.skills || [];
    renderInstalledSkills();
    updateActiveSkillsIndicator();
  } catch (_) {}
}

function buildActiveSystemPrompt() {
  const active = installedSkills.filter((s) => s.enabled && s.body);
  if (!active.length) return null;
  return active.map((s) => `# Skill: ${s.name}\n${s.body}`).join("\n\n---\n\n");
}

function updateActiveSkillsIndicator() {
  const active = installedSkills.filter((s) => s.enabled);
  const badge = document.getElementById("badge-skills-count");
  if (badge) badge.textContent = String(installedSkills.length);

  const pill = document.getElementById("btn-active-skills-pill");
  if (pill) {
    if (active.length > 0) {
      pill.textContent = isRu() ? `Скиллы: ${active.length}` : `Skills: ${active.length}`;
      pill.classList.remove("hidden");
    } else {
      pill.classList.add("hidden");
    }
  }
}

function setSkillsView(view) {
  skillsView = view;
  document.querySelectorAll("[data-skills-view]").forEach((b) => {
    b.classList.toggle("active", b.dataset.skillsView === view);
  });
  document.getElementById("skills-discover-view").classList.toggle("hidden", view !== "discover");
  document.getElementById("skills-installed-view").classList.toggle("hidden", view !== "installed");
}

document.querySelectorAll("[data-skills-view]").forEach((btn) => {
  btn.addEventListener("click", () => setSkillsView(btn.dataset.skillsView));
});

const btnActiveSkillsPill = document.getElementById("btn-active-skills-pill");
if (btnActiveSkillsPill) {
  btnActiveSkillsPill.addEventListener("click", () => {
    switchTab("skills");
    setSkillsView("installed");
  });
}

function renderRepoCard(repo) {
  const starsHtml = typeof repo.stars === "number" ? `<span class="badge">★ ${repo.stars.toLocaleString()}</span>` : "";
  const tagsHtml = (repo.tags || [])
    .slice(0, 4)
    .map((tg) => `<span class="badge">${escapeHtml(tg)}</span>`)
    .join("");
  return `
    <div class="skill-card">
      <div>
        <div class="skill-card-top">
          <div>
            <div class="skill-name">${escapeHtml(repo.name || repo.repo)}</div>
            <div class="muted mono" style="font-size:11px;margin-top:2px;">${escapeHtml(repo.repo)}</div>
          </div>
          ${starsHtml}
        </div>
        <p class="skill-prompt">${escapeHtml(repo.description || "")}</p>
        ${tagsHtml ? `<div class="skill-tags">${tagsHtml}</div>` : ""}
      </div>
      <div class="skill-card-foot">
        <a href="${escapeHtml(repo.url)}" target="_blank" rel="noopener" class="muted" style="text-decoration:none;">GitHub ↗</a>
        <button type="button" class="btn primary xs" data-browse-repo="${escapeHtml(repo.repo)}">${escapeHtml(t("browse_skills"))}</button>
      </div>
    </div>
  `;
}

async function searchGitHubSkills(query) {
  skillsLibraryLoaded = true;
  const curatedGrid = document.getElementById("skills-curated-grid");
  const ghHeading = document.getElementById("skills-github-heading");
  const ghGrid = document.getElementById("skills-github-grid");
  if (!curatedGrid || !ghGrid) return;

  curatedGrid.innerHTML = `<div class="muted" style="padding:12px 0;">${isRu() ? "Поиск репозиториев на GitHub..." : "Searching GitHub repositories..."}</div>`;
  ghGrid.innerHTML = "";

  try {
    const resp = await fetch(`/api/skills/search?q=${encodeURIComponent(query || "")}`);
    const data = await resp.json();
    const curated = data.curated || [];
    const github = data.github || [];

    curatedGrid.innerHTML = curated.length
      ? curated.map(renderRepoCard).join("")
      : `<div class="muted">${isRu() ? "В избранном совпадений нет." : "No featured matches."}</div>`;

    if (github.length > 0) {
      ghHeading.classList.remove("hidden");
      ghGrid.innerHTML = github.map(renderRepoCard).join("");
    } else {
      ghHeading.classList.add("hidden");
      if (data.error) {
        ghGrid.innerHTML = `<div class="info-box">${escapeHtml(data.error)}</div>`;
      }
    }

    document.querySelectorAll("[data-browse-repo]").forEach((btn) => {
      btn.addEventListener("click", () => inspectGitHubRepo(btn.dataset.browseRepo));
    });
  } catch (err) {
    curatedGrid.innerHTML = `<div class="info-box">${escapeHtml(err.message)}</div>`;
  }
}

async function inspectGitHubRepo(source) {
  const inspector = document.getElementById("skills-repo-inspector");
  const listEl = document.getElementById("inspector-skills-list");
  const nameEl = document.getElementById("inspector-repo-name");
  const starsEl = document.getElementById("inspector-repo-stars");
  const descEl = document.getElementById("inspector-repo-desc");
  const linkEl = document.getElementById("inspector-repo-link");

  setSkillsView("discover");
  inspector.classList.remove("hidden");
  nameEl.textContent = source;
  starsEl.textContent = "";
  descEl.textContent = isRu() ? "Сканирую SKILL.md в репозитории..." : "Scanning repository for SKILL.md files...";
  listEl.innerHTML = "";

  try {
    const resp = await fetch("/api/skills/inspect_github", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || "Inspect failed");

    const repo = data.repo || {};
    nameEl.textContent = repo.repo || source;
    starsEl.textContent = typeof repo.stars === "number" ? `★ ${repo.stars.toLocaleString()}` : "";
    starsEl.classList.toggle("hidden", typeof repo.stars !== "number");
    descEl.textContent = repo.description || "";
    linkEl.href = repo.url || "#";

    const found = data.skills || [];
    const installedSet = new Set(installedSkills.map((s) => `${s.source_repo}:${s.source_path}`));

    listEl.innerHTML = found
      .map((sk, idx) => {
        const key = `${repo.repo}:${sk.path}`;
        const isInst = installedSet.has(key);
        return `
          <div class="skill-card">
            <div>
              <div class="skill-card-top">
                <span class="skill-name">${escapeHtml(sk.name)}</span>
                <span class="badge">${escapeHtml(sk.branch || "main")}</span>
              </div>
              <p class="skill-prompt mono" style="font-size:11px;">${escapeHtml(sk.path)}</p>
            </div>
            <div class="skill-card-foot">
              <a href="${escapeHtml(sk.source_url)}" target="_blank" rel="noopener" class="muted" style="text-decoration:none;">SKILL.md ↗</a>
              <button type="button" class="btn ${isInst ? "secondary" : "primary"} xs" data-install-idx="${idx}">
                ${escapeHtml(isInst ? t("update") : t("install"))}
              </button>
            </div>
          </div>`;
      })
      .join("");

    listEl.querySelectorAll("[data-install-idx]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const sk = found[Number(btn.dataset.installIdx)];
        if (!sk) return;
        btn.disabled = true;
        try {
          const ir = await fetch("/api/skills/install", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              source_repo: repo.repo,
              source_path: sk.path,
              branch: sk.branch || repo.default_branch || "main",
              raw_url: sk.raw_url,
              stars: repo.stars,
            }),
          });
          const res = await ir.json();
          if (!ir.ok) throw new Error(res.detail || "Install failed");
          await refreshInstalledSkills();
          btn.textContent = t("installed");
          btn.className = "btn secondary xs";
          showToast(isRu() ? `Установлен скилл «${res.skill.name}»` : `Installed skill "${res.skill.name}"`);
        } catch (err) {
          showToast(err.message);
        } finally {
          btn.disabled = false;
        }
      });
    });
  } catch (err) {
    descEl.textContent = err.message;
  }
}

function renderInstalledSkills() {
  const grid = document.getElementById("skills-installed-grid");
  if (!grid) return;
  updateActiveSkillsIndicator();

  if (!installedSkills.length) {
    grid.innerHTML = `
      <div class="empty-lobby-card" style="grid-column:1 / -1;">
        <div class="empty-title">${isRu() ? "Скиллы ещё не установлены" : "No skills installed yet"}</div>
        <p class="subtitle">${isRu()
          ? "Откройте вкладку «Каталог GitHub» или вставьте ссылку на любой репозиторий с SKILL.md."
          : "Browse the GitHub Library tab or paste any GitHub repository URL containing SKILL.md files."}</p>
        <button type="button" class="btn primary" id="btn-empty-go-discover">${escapeHtml(t("skills_tab_discover"))}</button>
      </div>`;
    const b = document.getElementById("btn-empty-go-discover");
    if (b) b.addEventListener("click", () => setSkillsView("discover"));
    return;
  }

  grid.innerHTML = installedSkills
    .map(
      (s) => `
      <div class="skill-card">
        <div>
          <div class="skill-card-top">
            <div>
              <div class="skill-name">${escapeHtml(s.name)}</div>
              <div class="muted mono" style="font-size:11px;margin-top:2px;">${escapeHtml(s.source_repo || "local SKILL.md")}</div>
            </div>
            <label class="switch">
              <input type="checkbox" ${s.enabled ? "checked" : ""} data-toggle-skill="${escapeHtml(s.id)}" />
              <span class="switch-slider"></span>
            </label>
          </div>
          <p class="skill-prompt">${escapeHtml(s.description || "")}</p>
        </div>
        <div class="skill-card-foot">
          <span class="${s.enabled ? "status-ok" : "muted"}">${escapeHtml(s.enabled ? t("enabled_in_chat") : t("disabled_in_chat"))}</span>
          <div style="display:flex;gap:6px;">
            <button type="button" class="btn ghost xs" data-view-skill="${escapeHtml(s.id)}">${escapeHtml(t("view_md"))}</button>
            ${s.raw_url ? `<button type="button" class="btn secondary xs" data-update-skill="${escapeHtml(s.id)}">${escapeHtml(t("update"))}</button>` : ""}
            <button type="button" class="btn ghost xs danger-text" data-del-skill="${escapeHtml(s.id)}">${escapeHtml(t("uninstall"))}</button>
          </div>
        </div>
      </div>`
    )
    .join("");

  grid.querySelectorAll("[data-toggle-skill]").forEach((inp) => {
    inp.addEventListener("change", async () => {
      const id = inp.dataset.toggleSkill;
      await fetch(`/api/skills/${encodeURIComponent(id)}/toggle`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: inp.checked }),
      });
      await refreshInstalledSkills();
    });
  });

  grid.querySelectorAll("[data-view-skill]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sk = installedSkills.find((x) => x.id === btn.dataset.viewSkill);
      if (!sk) return;
      document.getElementById("view-skill-title").textContent = sk.name;
      document.getElementById("view-skill-meta").textContent = sk.local_path || sk.source_repo || "";
      document.getElementById("view-skill-content").textContent = sk.content || sk.body || "";
      const ghLink = document.getElementById("view-skill-github");
      if (sk.source_url) {
        ghLink.href = sk.source_url;
        ghLink.classList.remove("hidden");
      } else {
        ghLink.classList.add("hidden");
      }
      openModal("modal-skill-view");
    });
  });

  grid.querySelectorAll("[data-update-skill]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.dataset.updateSkill;
      btn.disabled = true;
      try {
        const r = await fetch(`/api/skills/${encodeURIComponent(id)}/update`, { method: "POST" });
        if (!r.ok) throw new Error(await r.text());
        await refreshInstalledSkills();
        showToast(isRu() ? "Скилл обновлён с GitHub" : "Skill updated from GitHub");
      } catch (err) {
        showToast(err.message);
      } finally {
        btn.disabled = false;
      }
    });
  });

  grid.querySelectorAll("[data-del-skill]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.dataset.delSkill;
      await fetch(`/api/skills/${encodeURIComponent(id)}`, { method: "DELETE" });
      await refreshInstalledSkills();
      showToast(isRu() ? "Скилл удалён" : "Skill uninstalled");
    });
  });
}

document.getElementById("form-skills-search").addEventListener("submit", (e) => {
  e.preventDefault();
  setSkillsView("discover");
  searchGitHubSkills(document.getElementById("inp-skills-search").value);
});

document.getElementById("form-github-import").addEventListener("submit", (e) => {
  e.preventDefault();
  const src = document.getElementById("inp-github-url").value.trim();
  if (src) inspectGitHubRepo(src);
});

document.getElementById("btn-close-inspector").addEventListener("click", () => {
  document.getElementById("skills-repo-inspector").classList.add("hidden");
});

document.getElementById("btn-open-skill-modal").addEventListener("click", () => openModal("modal-skill"));
document.getElementById("form-skill").addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = document.getElementById("inp-skill-name").value.trim();
  const description = document.getElementById("inp-skill-desc").value.trim();
  const tags = document.getElementById("inp-skill-tags").value
    .split(",")
    .map((x) => x.trim())
    .filter(Boolean);
  const content = document.getElementById("inp-skill-prompt").value.trim();
  if (!name || !content) return;
  try {
    const resp = await fetch("/api/skills/create", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, description, content, tags }),
    });
    if (!resp.ok) throw new Error(await resp.text());
    closeModal("modal-skill");
    document.getElementById("form-skill").reset();
    await refreshInstalledSkills();
    setSkillsView("installed");
    showToast(isRu() ? `Создан SKILL.md «${name}»` : `Created SKILL.md "${name}"`);
  } catch (err) {
    showToast(err.message);
  }
});

// ============================================================
// INTEGRATIONS TAB (Real live capabilities, zero fake toggles)
// ============================================================

function renderIntegrations() {
  const grid = document.getElementById("plugins-grid");
  if (!grid) return;
  const baseUrl = `${window.location.origin}/v1`;
  const modelName = lastStatus?.active_model?.name || "Qwen/Qwen2.5-0.5B-Instruct";

  const cards = [
    {
      name: "OpenAI-Compatible Local API",
      tag: "IDE / SDK",
      desc: isRu()
        ? `Подключите Cursor, VS Code, Continue или Python OpenAI SDK к ${baseUrl} (модель: ${modelName}).`
        : `Point Cursor, VS Code, Continue, or Python OpenAI SDK to ${baseUrl} (model: ${modelName}).`,
      status: t("enabled"),
      actionLabel: t("copy_base_url"),
      actionId: "copy-api",
    },
    {
      name: "Google STUN + Mainline DHT",
      tag: "P2P",
      desc: isRu()
        ? "Прямое обнаружение участников без центрального сервера через RFC 5389 STUN и BitTorrent BEP-05 DHT."
        : "Zero-server NAT traversal and private room discovery via RFC 5389 STUN and BitTorrent BEP-05 DHT.",
      status: appSettings.dht ? t("enabled") : t("disabled_in_chat"),
      actionLabel: t("run_probe"),
      actionId: "probe-p2p",
    },
    {
      name: "Safetensors Integrity Guard",
      tag: "Security",
      desc: isRu()
        ? "Исполняемые pickle-веса и trust_remote_code заблокированы. Каждый шард проверяется по SHA-256 манифесту."
        : "Executable pickle weights and trust_remote_code are blocked. Every layer shard is verified by SHA-256 manifest.",
      status: t("enabled"),
      actionLabel: t("cache_title"),
      actionId: "open-cache",
    },
    {
      name: "GitHub Skills Hub",
      tag: "SKILL.md",
      desc: isRu()
        ? `Установлено скиллов: ${installedSkills.length}. Локальное хранилище: ~/.strata/skills`
        : `Installed skills: ${installedSkills.length}. Stored locally in ~/.strata/skills`,
      status: `${installedSkills.length}`,
      actionLabel: t("nav_skills"),
      actionId: "open-skills",
    },
  ];

  grid.innerHTML = cards
    .map(
      (c) => `
      <div class="skill-card">
        <div>
          <div class="skill-card-top">
            <span class="skill-name">${escapeHtml(c.name)}</span>
            <span class="badge">${escapeHtml(c.tag)}</span>
          </div>
          <p class="skill-prompt">${escapeHtml(c.desc)}</p>
        </div>
        <div class="skill-card-foot">
          <span class="status-ok">${escapeHtml(c.status)}</span>
          <button type="button" class="btn secondary xs" data-int-action="${c.actionId}">${escapeHtml(c.actionLabel)}</button>
        </div>
      </div>`
    )
    .join("");

  grid.querySelectorAll("[data-int-action]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const act = btn.dataset.intAction;
      if (act === "copy-api") {
        try { await navigator.clipboard.writeText(baseUrl); } catch (_) {}
        showToast(`${t("copied")}: ${baseUrl}`);
      } else if (act === "probe-p2p") {
        populateSettingsModal();
        openModal("modal-settings");
        document.querySelector('[data-settings-sec="inference"]')?.click();
        document.getElementById("btn-probe-p2p")?.click();
      } else if (act === "open-cache") {
        populateSettingsModal();
        refreshCacheStats();
        openModal("modal-settings");
        document.querySelector('[data-settings-sec="general"]')?.click();
      } else if (act === "open-skills") {
        switchTab("skills");
      }
    });
  });
}

// ============================================================
// ON-DEMAND MODEL SEARCH & CATALOG (Zero auto-downloads at startup)
// ============================================================

let modelCatalogCache = [];
let modelHfResults = [];
let activeModelSearchQuery = "";

async function refreshModelCatalog() {
  try {
    const resp = await fetch("/api/models/catalog");
    if (!resp.ok) return;
    const data = await resp.json();
    modelCatalogCache = data.models || [];
    if (!activeModelSearchQuery) {
      renderModelCatalog();
    }
  } catch (_) {}
}

function showModelSearchError(msg) {
  const box = document.getElementById("model-search-error");
  const txt = document.getElementById("model-search-error-text");
  if (!box || !txt) return;
  if (!msg) {
    box.classList.add("hidden");
    return;
  }
  txt.textContent = msg;
  box.classList.remove("hidden");
}

document.getElementById("btn-dismiss-model-err")?.addEventListener("click", () => {
  showModelSearchError("");
});

async function searchModelsHub(query) {
  activeModelSearchQuery = (query || "").trim();
  const clearBtn = document.getElementById("btn-model-search-clear");
  if (clearBtn) clearBtn.classList.toggle("hidden", !activeModelSearchQuery);

  showModelSearchError("");
  if (!activeModelSearchQuery) {
    modelHfResults = [];
    await refreshModelCatalog();
    renderModelCatalog();
    return;
  }

  const grid = document.getElementById("model-catalog-grid");
  const hfGrid = document.getElementById("model-hf-grid");
  const hfHead = document.getElementById("model-hf-heading");
  if (hfHead) hfHead.classList.remove("hidden");
  if (hfGrid) hfGrid.innerHTML = `<div class="muted" style="padding:10px 0;">${isRu() ? "Ищу safetensors-модели на HuggingFace..." : "Searching HuggingFace safetensors models..."}</div>`;

  try {
    const resp = await fetch(`/api/models/search?q=${encodeURIComponent(activeModelSearchQuery)}`);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    const curated = data.curated || [];
    modelHfResults = data.huggingface || [];

    if (data.error) {
      showModelSearchError(data.error);
    }

    renderModelCardsInto(grid, curated);

    // If user typed an exact owner/repo not in results, offer a direct load card
    const exactRepo = activeModelSearchQuery.includes("/") ? activeModelSearchQuery : null;
    const existsInLists =
      exactRepo &&
      ([...curated, ...modelHfResults].some((m) => m.repo.toLowerCase() === exactRepo.toLowerCase()));
    const hfCards = existsInLists || !exactRepo
      ? modelHfResults
      : [
          {
            repo: exactRepo,
            title: exactRepo.split("/").pop(),
            params: "Custom",
            size_hint: "safetensors",
            layers: 0,
            tags: ["HuggingFace"],
            desc_en: "Load this exact HuggingFace repository directly.",
            desc_ru: "Загрузить этот репозиторий HuggingFace напрямую.",
            cached: false,
          },
          ...modelHfResults,
        ];

    if (hfCards.length > 0) {
      if (hfHead) hfHead.classList.remove("hidden");
      renderModelCardsInto(hfGrid, hfCards);
    } else {
      if (hfHead) hfHead.classList.add("hidden");
      if (hfGrid) hfGrid.innerHTML = "";
      if (!curated.length && !data.error) {
        if (grid) {
          grid.innerHTML = `<div class="muted" style="padding:10px 0;">${isRu() ? "По запросу ничего не найдено." : "No matching models found."}</div>`;
        }
      }
    }
  } catch (err) {
    showModelSearchError(err.message || String(err));
    if (hfGrid) hfGrid.innerHTML = "";
  }
}

async function triggerLoadModel(modelName) {
  const clean = (modelName || "").trim();
  if (!clean) return;
  dismissedLoadingErrKey = "";
  try {
    const resp = await fetch("/api/models/load", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model_name: clean, dtype: appSettings.dtype || "float16" }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || "Failed to start model load");
    showToast(isRu() ? `Запускаю ${clean}...` : `Loading ${clean}...`);
    await refreshStatus();
    await refreshModelCatalog();
  } catch (err) {
    showModelSearchError(err.message);
  }
}

function renderModelCardsInto(grid, list) {
  if (!grid) return;
  const isLoadingNow = lastStatus?.loading?.status === "loading";
  const loadingRepo = isLoadingNow ? (lastStatus?.loading?.model_name || "") : "";
  const activeName = lastStatus?.active_model?.name || "";

  grid.innerHTML = list
    .map((m) => {
      const desc = isRu() ? m.desc_ru : m.desc_en;
      const isActive = Boolean(activeName && activeName.toLowerCase() === m.repo.toLowerCase());
      const isThisLoading = isLoadingNow && loadingRepo.toLowerCase() === m.repo.toLowerCase();
      const tags = (m.tags || []).map((tg) => `<span class="badge">${escapeHtml(tg)}</span>`).join("");
      const cacheBadge = m.cached
        ? `<span class="badge accent">${escapeHtml(t("cached_badge"))} · ${escapeHtml(m.cached_human || m.size_hint)}</span>`
        : `<span class="badge">${escapeHtml(m.size_hint)}</span>`;

      let actionBtn;
      if (isActive && !isThisLoading) {
        actionBtn = `<button type="button" class="btn secondary xs" data-cat-open-chat="1">${escapeHtml(t("open_chat"))}</button>`;
      } else if (isThisLoading) {
        actionBtn = `<button type="button" class="btn secondary xs" disabled>${escapeHtml(t("loading_btn"))}</button>`;
      } else {
        actionBtn = `<button type="button" class="btn ${m.cached ? "secondary" : "primary"} xs" data-load-model="${escapeHtml(m.repo)}" ${isLoadingNow ? "disabled" : ""}>${escapeHtml(m.cached ? t("load_cached_btn") : t("load_btn"))}</button>`;
      }

      return `
        <div class="skill-card">
          <div>
            <div class="skill-card-top">
              <div style="display:flex;align-items:center;gap:10px;min-width:0;">
                ${getModelLogoHtml(m.repo, 30)}
                <div style="min-width:0;">
                  <div class="skill-name truncate">${escapeHtml(m.title)}</div>
                  <div class="muted mono truncate" style="font-size:11px;">${escapeHtml(m.repo)}</div>
                </div>
              </div>
              ${cacheBadge}
            </div>
            <p class="skill-prompt">${escapeHtml(desc || "")}</p>
            ${tags ? `<div class="skill-tags">${tags}</div>` : ""}
          </div>
          <div class="skill-card-foot">
            <span class="muted mono">${escapeHtml(m.params)}${m.layers ? ` · ${m.layers}L` : ""}</span>
            ${actionBtn}
          </div>
        </div>`;
    })
    .join("");

  grid.querySelectorAll("[data-load-model]").forEach((btn) => {
    btn.addEventListener("click", () => triggerLoadModel(btn.dataset.loadModel));
  });
  grid.querySelectorAll("[data-cat-open-chat]").forEach((btn) => {
    btn.addEventListener("click", () => switchTab("chat"));
  });
}

function renderModelCatalog() {
  const grid = document.getElementById("model-catalog-grid");
  const hfHead = document.getElementById("model-hf-heading");
  const hfGrid = document.getElementById("model-hf-grid");
  renderModelCardsInto(grid, modelCatalogCache);
  if (!activeModelSearchQuery) {
    if (hfHead) hfHead.classList.add("hidden");
    if (hfGrid) hfGrid.innerHTML = "";
  }
}

document.getElementById("form-model-search")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const q = document.getElementById("inp-model-search")?.value || "";
  await searchModelsHub(q);
});

document.getElementById("btn-model-search-clear")?.addEventListener("click", async () => {
  const inp = document.getElementById("inp-model-search");
  if (inp) inp.value = "";
  await searchModelsHub("");
});

document.getElementById("btn-go-pick-model")?.addEventListener("click", () => switchTab("lobby"));

// ============================================================
// NETWORK TABS & LOBBY
// ============================================================

document.querySelectorAll("[data-filter]").forEach((btn) => {
  btn.addEventListener("click", () => {
    lobbyFilter = btn.dataset.filter;
    document.querySelectorAll("[data-filter]").forEach((b) => {
      b.classList.toggle("active", b.dataset.filter === lobbyFilter);
    });
    if (lastStatus) renderLobby(lastStatus);
  });
});

let serverModalMode = "join";
document.getElementById("btn-open-server-modal").addEventListener("click", () => openModal("modal-server"));
document.getElementById("srv-tab-join").addEventListener("click", () => {
  serverModalMode = "join";
  document.getElementById("srv-tab-join").classList.add("active");
  document.getElementById("srv-tab-create").classList.remove("active");
  document.getElementById("srv-create-hint").classList.add("hidden");
  document.getElementById("field-srv-url").classList.remove("hidden");
  document.getElementById("inp-srv-url").required = true;
  document.getElementById("btn-submit-server").textContent = t("connect");
});
document.getElementById("srv-tab-create").addEventListener("click", () => {
  serverModalMode = "create_p2p";
  document.getElementById("srv-tab-create").classList.add("active");
  document.getElementById("srv-tab-join").classList.remove("active");
  document.getElementById("srv-create-hint").classList.remove("hidden");
  document.getElementById("field-srv-url").classList.add("hidden");
  document.getElementById("inp-srv-url").required = false;
  document.getElementById("btn-submit-server").textContent = t("create_p2p");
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
      try { await navigator.clipboard.writeText(res.room.invite); } catch (_) {}
      showToast(`${t("copied")}: ${res.room.invite}`);
      await refreshStatus();
    } catch (err) {
      showToast(err.message);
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
    showToast(isRu() ? `Подключено: ${name}` : `Connected: ${name}`);
    await refreshStatus();
  } catch (err) {
    showToast(err.message);
  }
});

document.getElementById("btn-open-announce-modal").addEventListener("click", () => openModal("modal-announce"));
document.getElementById("form-announce").addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    name: document.getElementById("inp-model-name").value.trim(),
    architecture: document.getElementById("inp-model-arch").value.trim(),
    num_layers: parseInt(document.getElementById("inp-model-layers").value, 10) || 28,
    host_label: document.getElementById("inp-model-host").value.trim() || appSettings.nickname || "@you",
  };
  try {
    const resp = await fetch("/api/lobby/announce", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!resp.ok) throw new Error(await resp.text());
    closeModal("modal-announce");
    showToast(isRu() ? `Опубликована модель ${payload.name}` : `Published ${payload.name}`);
    await refreshStatus();
  } catch (err) {
    showToast(err.message);
  }
});

document.getElementById("btn-copy-invite").addEventListener("click", async () => {
  if (!lastStatus?.active_server) return;
  const invite = lastStatus.active_server.invite || `strata://${lastStatus.active_server.tracker_url}`;
  try { await navigator.clipboard.writeText(invite); } catch (_) {}
  showToast(`${t("copied")}: ${invite}`);
});

document.getElementById("btn-copy-rec").addEventListener("click", async () => {
  if (!lastRecommendCmd) return;
  try { await navigator.clipboard.writeText(lastRecommendCmd); } catch (_) {}
  showToast(t("copied"));
});

document.getElementById("btn-retry-status").addEventListener("click", refreshStatus);

function renderServerTabs(data) {
  const container = document.getElementById("server-tabs");
  const servers = data.servers || [];
  container.innerHTML = servers
    .map((s) => {
      const dotCls = s.active && data.online ? "online" : "";
      return `
        <div class="server-tab ${s.active ? "active" : ""}" data-select-server="${escapeHtml(s.id)}" title="${escapeHtml(s.tracker_url)}">
          <span class="tab-dot ${dotCls}"></span>
          <span class="truncate">${escapeHtml(s.name)}</span>
          ${s.has_secret ? '<span class="tab-lock">●</span>' : ""}
          ${!s.builtin ? `<button class="tab-close" data-close-server="${escapeHtml(s.id)}" title="Close">×</button>` : ""}
        </div>`;
    })
    .join("");

  container.querySelectorAll("[data-select-server]").forEach((tab) => {
    tab.addEventListener("click", async (e) => {
      if (e.target.closest("[data-close-server]")) return;
      await fetch("/api/servers/select", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ server_id: tab.dataset.selectServer }),
      });
      await refreshStatus();
    });
  });

  container.querySelectorAll("[data-close-server]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const serverId = btn.dataset.closeServer;
      const srv = servers.find((x) => x.id === serverId);
      const srvName = srv ? srv.name : serverId;
      openConfirmDialog({
        title: isRu() ? "Удалить вкладку сети?" : "Close network tab?",
        message: isRu()
          ? `Вы уверены, что хотите закрыть и удалить вкладку «${srvName}»?`
          : `Are you sure you want to remove the network tab "${srvName}"?`,
        confirmLabel: isRu() ? "Удалить вкладку" : "Close tab",
        onConfirm: async () => {
          await fetch(`/api/servers/${encodeURIComponent(serverId)}`, { method: "DELETE" });
          showToast(isRu() ? `Вкладка «${srvName}» закрыта` : `Closed "${srvName}"`);
          await refreshStatus();
        },
      });
    });
  });
}

function renderLobby(data) {
  const list = document.getElementById("lobby-list");
  const models = data.models || [];
  const readyCount = models.filter((m) => m.status === "ready").length;
  const waitingCount = models.length - readyCount;
  const aliveSeeds = (data.seeds || []).filter((s) => s.alive).length;

  document.getElementById("badge-waiting").textContent = String(models.length);
  document.getElementById("sum-peers").textContent = String(aliveSeeds);
  document.getElementById("sum-ready").textContent = String(readyCount);
  document.getElementById("sum-waiting").textContent = String(waitingCount);

  // Sync chat model dropdown & empty-state notice
  const selModel = document.getElementById("sel-chat-model");
  const noModelNotice = document.getElementById("chat-no-model-notice");
  const hasReadyModel = readyCount > 0 || Boolean(data.active_model?.name);
  if (noModelNotice) {
    noModelNotice.classList.toggle("hidden", hasReadyModel);
  }
  if (selModel) {
    const readyModels = models.filter((m) => m.status === "ready");
    if (readyModels.length > 0) {
      selModel.innerHTML = readyModels
        .map((m) => {
          const sn = m.manifest.name.split("/").pop();
          return `<option value="${escapeHtml(m.manifest.model_id)}">${escapeHtml(sn)}</option>`;
        })
        .join("");
    } else if (data.loading?.status === "loading") {
      selModel.innerHTML = `<option value="loading">${escapeHtml(t("loading_btn"))}</option>`;
    } else {
      selModel.innerHTML = `<option value="none">${escapeHtml(isRu() ? "Модель не выбрана" : "No model loaded")}</option>`;
    }
  }

  const filtered = models.filter((m) => {
    if (lobbyFilter === "waiting") return m.status !== "ready";
    if (lobbyFilter === "ready") return m.status === "ready";
    return true;
  });

  if (filtered.length === 0) {
    const loading = data.loading && data.loading.status === "loading";
    const isDht = data.active_server && data.active_server.transport === "dht+stun";
    list.innerHTML = `
      <div class="empty-lobby-card">
        <div class="empty-title">${
          loading
            ? escapeHtml(data.loading.message || (isRu() ? "Загрузка шардов модели..." : "Loading model shards..."))
            : isDht
            ? (isRu() ? "Приватная P2P-комната готова" : "Private P2P room ready")
            : (isRu() ? "Активных моделей пока нет" : "No active models running")
        }</div>
        <p class="subtitle" style="max-width:500px;">${
          loading
            ? (isRu() ? "Шарды скачиваются в локальный кэш. Интерфейс и проекты доступны сразу." : "Shards are being cached locally. Studio and Skills remain responsive.")
            : isDht
            ? (isRu() ? "Отправьте приглашение друзьям или выберите модель ниже для запуска." : "Share the invite link with peers or pick a model below to start.")
            : (isRu() ? "Strata не скачивает модели автоматически. Выберите нужную модель в каталоге ниже или опубликуйте свою в сеть." : "Strata never downloads models automatically. Choose any model from the on-demand catalog below or announce one to the swarm.")
        }</p>
      </div>`;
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
          return `<div class="health-seg ${cls}" title="Layer ${idx}: ${cnt} ${t("peers_word")}"></div>`;
        })
        .join("");

      const metaText = isRu()
        ? `${manifest.name} · Пиров: ${m.active_seeds ?? 0} · ${total} слоёв · SHA-256`
        : `${manifest.name} · Peers: ${m.active_seeds ?? 0} · ${total} layers · SHA-256`;

      const progLeft = isRu()
        ? `Покрытие ${pct}% (${covered} из ${total} слоёв)`
        : `Coverage ${pct}% (${covered} / ${total} layers)`;
      const progRight = isReady
        ? (isRu() ? "Цепочка собрана" : "Full chain active")
        : (isRu() ? `Не хватает ${missingCount} слоёв` : `${missingCount} layers needed`);

      return `
        <div class="card">
          <div class="model-card-head">
            <div style="display:flex;align-items:center;gap:12px;">
              ${getModelLogoHtml(manifest.name, 32)}
              <div>
                <div class="model-title-row">
                  <span class="model-title">${escapeHtml(shortTitle)}</span>
                  <span class="status-badge ${isReady ? "ready" : "waiting"}">${escapeHtml(isReady ? t("ready_badge") : t("waiting_badge"))}</span>
                </div>
                <div class="model-meta mono">${escapeHtml(metaText)}</div>
              </div>
            </div>
            <div class="model-actions">
              ${
                isReady
                  ? `<button class="btn primary" data-open-chat="1">${escapeHtml(t("open_chat"))}</button>`
                  : `<button class="btn secondary" data-rec-model="${escapeHtml(manifest.model_id)}">${escapeHtml(t("help_launch"))}</button>`
              }
            </div>
          </div>
          <div class="health-wrap">
            <div class="health-meta">
              <span>${escapeHtml(progLeft)}</span>
              <span>${escapeHtml(progRight)}</span>
            </div>
            <div class="health-bar">${segs}</div>
          </div>
        </div>`;
    })
    .join("");

  list.querySelectorAll("[data-open-chat]").forEach((btn) => {
    btn.addEventListener("click", () => switchTab("chat"));
  });

  list.querySelectorAll("[data-rec-model]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        const resp = await fetch("/api/lobby/recommend", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ model_id: btn.dataset.recModel, slice_size: 8 }),
        });
        if (!resp.ok) throw new Error(await resp.text());
        const rec = await resp.json();
        lastRecommendCmd = rec.join_command;
        document.getElementById("rec-summary").textContent = isRu()
          ? `Рекомендованный дефицитный отрезок: слои [${rec.layer_start}..${rec.layer_end}).`
          : `Recommended scarce slice for your node: layers [${rec.layer_start}..${rec.layer_end}).`;
        document.getElementById("rec-command").textContent = rec.join_command;
        openModal("modal-recommend");
      } catch (err) {
        showToast(err.message);
      }
    });
  });
}

// ============================================================
// PROJECTS, THREADS & LOCAL IDE WORKSPACE EXPLORER
// ============================================================

const DEFAULT_PROJECTS = [
  { id: "proj-default", name: "workspace", path: "", open: true, threads: [{ id: "t-1", title: "New chat", messages: [] }] },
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

// In-app Project / Rename modal (zero browser window.prompt calls!)
let projModalCallback = null;
function openProjectDialog({ title, nameVal = "", pathVal = "", showPath = true, onSubmit }) {
  document.getElementById("modal-project-title").textContent = title;
  document.getElementById("inp-proj-name").value = nameVal;
  document.getElementById("inp-proj-path").value = pathVal;
  document.getElementById("field-proj-path").classList.toggle("hidden", !showPath);
  projModalCallback = onSubmit;
  openModal("modal-project");
  setTimeout(() => document.getElementById("inp-proj-name").focus(), 40);
}

document.getElementById("form-project").addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = document.getElementById("inp-proj-name").value.trim();
  const path = document.getElementById("inp-proj-path").value.trim();
  if (!name) return;
  if (projModalCallback) {
    await projModalCallback({ name, path });
  }
  closeModal("modal-project");
});

async function refreshWorkspaceTree() {
  const proj = getActiveProject();
  const rootPath = proj.path || serverCwd;
  const labelEl = document.getElementById("ws-root-label");
  const treeEl = document.getElementById("ws-tree");
  if (!treeEl) return;

  if (!rootPath) {
    if (labelEl) labelEl.textContent = isRu() ? "Папка не выбрана" : "No folder bound";
    treeEl.innerHTML = `<div class="muted" style="padding:12px;font-size:12px;">${isRu() ? "Укажите путь к папке проекта, чтобы просматривать и прикреплять код." : "Set a local folder path for this project to browse, edit, and attach code."}</div>`;
    return;
  }

  if (labelEl) labelEl.textContent = rootPath;
  try {
    const resp = await fetch(`/api/workspace/tree?path=${encodeURIComponent(rootPath)}`);
    if (!resp.ok) throw new Error(await resp.text());
    const data = await resp.json();
    const entries = data.entries || [];
    if (!entries.length) {
      treeEl.innerHTML = `<div class="muted" style="padding:12px;font-size:12px;">${isRu() ? "Папка пуста." : "Directory is empty."}</div>`;
      return;
    }

    treeEl.innerHTML = entries
      .map((ent) => {
        const pad = 8 + ent.depth * 14;
        if (ent.type === "dir") {
          return `<div class="ws-tree-item ws-tree-dir" style="padding-left:${pad}px;">▸ ${escapeHtml(ent.name)}/</div>`;
        }
        const active = wsCurrentFileRel === ent.rel ? "active" : "";
        return `<button type="button" class="ws-tree-item ${active}" style="padding-left:${pad}px;" data-ws-file="${escapeHtml(ent.rel)}"><span class="truncate">${escapeHtml(ent.name)}</span></button>`;
      })
      .join("");

    treeEl.querySelectorAll("[data-ws-file]").forEach((btn) => {
      btn.addEventListener("click", () => openWorkspaceFile(rootPath, btn.dataset.wsFile));
    });
  } catch (err) {
    treeEl.innerHTML = `<div class="muted" style="padding:12px;font-size:12px;">${escapeHtml(err.message)}</div>`;
  }
}

async function openWorkspaceFile(rootPath, rel) {
  try {
    const resp = await fetch(`/api/workspace/file?root=${encodeURIComponent(rootPath)}&rel=${encodeURIComponent(rel)}`);
    if (!resp.ok) throw new Error((await resp.json()).detail || "Could not read file");
    const data = await resp.json();
    wsCurrentFileRel = data.rel;
    document.getElementById("ws-editor-filename").textContent = data.rel;
    document.getElementById("ws-editor-textarea").value = data.content;
    document.getElementById("ws-editor-wrap").classList.remove("hidden");
    refreshWorkspaceTree();
  } catch (err) {
    showToast(err.message);
  }
}

document.getElementById("btn-toggle-workspace").addEventListener("click", () => {
  wsOpen = !wsOpen;
  document.getElementById("workspace-pane").classList.toggle("hidden", !wsOpen);
  if (wsOpen) refreshWorkspaceTree();
});

document.getElementById("btn-ws-refresh").addEventListener("click", refreshWorkspaceTree);

document.getElementById("btn-ws-open-os").addEventListener("click", async () => {
  const proj = getActiveProject();
  const target = proj.path || serverCwd;
  if (!target) return showToast(isRu() ? "Сначала укажите папку проекта" : "Bind a project folder first");
  const r = await fetch("/api/workspace/open_folder", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path: target }),
  });
  if (!r.ok) showToast(isRu() ? "Не удалось открыть папку" : "Could not open folder");
});

function promptBindProjectFolder() {
  const proj = getActiveProject();
  openProjectDialog({
    title: isRu() ? "Настроить папку проекта" : "Configure Project Folder",
    nameVal: proj.name,
    pathVal: proj.path || serverCwd || "",
    showPath: true,
    onSubmit: async ({ name, path }) => {
      if (path) {
        const r = await fetch("/api/workspace/validate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path }),
        });
        if (!r.ok) {
          showToast((await r.json()).detail || "Invalid folder");
          return;
        }
        const v = await r.json();
        proj.path = v.path;
      } else {
        proj.path = "";
      }
      proj.name = name;
      saveProjects();
      renderProjectsAndThreads();
      if (wsOpen) refreshWorkspaceTree();
    },
  });
}

document.getElementById("btn-ws-change-dir").addEventListener("click", promptBindProjectFolder);
document.getElementById("btn-bind-project-folder").addEventListener("click", promptBindProjectFolder);

document.getElementById("btn-ws-save-file").addEventListener("click", async () => {
  const proj = getActiveProject();
  const root = proj.path || serverCwd;
  if (!root || !wsCurrentFileRel) return;
  const content = document.getElementById("ws-editor-textarea").value;
  const r = await fetch("/api/workspace/save_file", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ root, rel: wsCurrentFileRel, content }),
  });
  if (r.ok) {
    showToast(isRu() ? `Сохранено: ${wsCurrentFileRel}` : `Saved: ${wsCurrentFileRel}`);
  } else {
    showToast(isRu() ? "Ошибка сохранения файла" : "Failed to save file");
  }
});

document.getElementById("btn-ws-attach-file").addEventListener("click", () => {
  if (!wsCurrentFileRel) return;
  const content = document.getElementById("ws-editor-textarea").value.slice(0, 8000);
  attachedFiles.push({ name: wsCurrentFileRel, content });
  renderAttachments();
  syncComposerHeight();
  showToast(isRu() ? `Добавлено в контекст: ${wsCurrentFileRel}` : `Attached to chat: ${wsCurrentFileRel}`);
});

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
      return `<button type="button" class="ctx-menu-item ${it.danger ? "danger" : ""}" data-ctx-idx="${idx}">${escapeHtml(it.label)}</button>`;
    })
    .join("");
  ctxMenuEl.classList.remove("hidden");
  const rect = anchorEl ? anchorEl.getBoundingClientRect() : null;
  const x = coords ? coords.x : Math.min(window.innerWidth - 210, rect.left);
  const y = coords ? coords.y : Math.min(window.innerHeight - 240, rect.bottom + 4);
  ctxMenuEl.style.left = `${Math.max(8, x)}px`;
  ctxMenuEl.style.top = `${Math.max(8, y)}px`;
  ctxMenuEl.querySelectorAll("[data-ctx-idx]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const item = items[Number(btn.dataset.ctxIdx)];
      closeCtxMenu();
      if (item?.action) item.action();
    });
  });
}

function getProjectMenuItems(p) {
  return [
    {
      label: isRu() ? "Настроить папку / имя" : "Edit name & folder",
      action: () => {
        activeProjectId = p.id;
        promptBindProjectFolder();
      },
    },
    {
      label: isRu() ? "Открыть в проводнике" : "Open in Explorer",
      action: async () => {
        const target = p.path || serverCwd;
        if (!target) return showToast(isRu() ? "Папка не привязана" : "No folder bound");
        await fetch("/api/workspace/open_folder", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: target }),
        });
      },
    },
    { divider: true },
    {
      label: isRu() ? "Удалить проект" : "Delete project",
      danger: true,
      action: () => {
        if (projects.length <= 1) return showToast(isRu() ? "Должен остаться хотя бы один проект" : "Keep at least one project");
        projects = projects.filter((x) => x.id !== p.id);
        activeProjectId = projects[0].id;
        activeThreadId = projects[0].threads[0].id;
        saveProjects();
        loadActiveThreadToChat();
        renderProjectsAndThreads();
      },
    },
  ];
}

function getThreadMenuItems(p, th) {
  return [
    {
      label: isRu() ? "Переименовать чат" : "Rename chat",
      action: () => {
        openProjectDialog({
          title: isRu() ? "Переименовать чат" : "Rename Chat",
          nameVal: th.title,
          showPath: false,
          onSubmit: async ({ name }) => {
            th.title = name;
            saveProjects();
            renderProjectsAndThreads();
          },
        });
      },
    },
    { divider: true },
    {
      label: isRu() ? "Удалить чат" : "Delete chat",
      danger: true,
      action: () => {
        p.threads = p.threads.filter((x) => x.id !== th.id);
        if (!p.threads.length) p.threads.push({ id: `t-${Date.now()}`, title: t("new_chat"), messages: [] });
        activeThreadId = p.threads[0].id;
        saveProjects();
        loadActiveThreadToChat();
        renderProjectsAndThreads();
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
  const pathHintEl = document.getElementById("chat-proj-path-hint");
  if (pathHintEl) {
    const p = activeProj.path || serverCwd || "";
    pathHintEl.textContent = p ? `· ${p}` : "";
  }

  list.innerHTML = projects
    .map((p) => {
      const isOpen = p.open !== false;
      const threadsHtml = isOpen
        ? p.threads
            .map((th) => {
              const isAct = p.id === activeProjectId && th.id === activeThreadId;
              return `
                <div class="proj-thread-wrap ${isAct ? "active" : ""}" data-proj-id="${escapeHtml(p.id)}" data-thread-id="${escapeHtml(th.id)}">
                  <span class="truncate">${escapeHtml(th.title)}</span>
                  <span class="proj-row-actions">
                    <button type="button" class="sub-ghost-icon" style="width:20px;height:20px;" data-menu-trigger="thread" data-proj-id="${escapeHtml(p.id)}" data-thread-id="${escapeHtml(th.id)}">⋯</button>
                  </span>
                </div>`;
            })
            .join("")
        : "";
      return `
        <div>
          <div class="proj-folder-row ${p.id === activeProjectId ? "active" : ""}" data-toggle-proj="${escapeHtml(p.id)}">
            <span class="proj-folder-left">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="transform:${isOpen ? "rotate(0deg)" : "rotate(-90deg)"};transition:transform 0.14s;"><polyline points="6 9 12 15 18 9"/></svg>
              <span class="truncate">${escapeHtml(p.name)}</span>
            </span>
            <span class="proj-row-actions">
              <button type="button" class="sub-ghost-icon" style="width:20px;height:20px;" data-menu-trigger="proj" data-proj-id="${escapeHtml(p.id)}">⋯</button>
            </span>
          </div>
          ${threadsHtml}
        </div>`;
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
        if (wsOpen) refreshWorkspaceTree();
      }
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
      if (wsOpen) refreshWorkspaceTree();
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
      const th = p?.threads.find((x) => x.id === btn.dataset.threadId);
      if (p && th) openActionMenu(btn, getThreadMenuItems(p, th));
    });
  });
}

document.getElementById("btn-chat-proj-menu").addEventListener("click", (e) => {
  e.stopPropagation();
  openActionMenu(e.currentTarget, getProjectMenuItems(getActiveProject()));
});

const chatChev = document.getElementById("chat-chevron");
const chatSubmenu = document.getElementById("chat-submenu");
if (chatChev && chatSubmenu) {
  chatChev.addEventListener("click", (e) => {
    e.stopPropagation();
    chatSubmenu.classList.toggle("hidden");
    chatChev.classList.toggle("collapsed");
  });
}

document.getElementById("btn-filter-projects").addEventListener("click", () => {
  const anyClosed = projects.some((p) => p.open === false);
  projects.forEach((p) => { p.open = anyClosed; });
  saveProjects();
  renderProjectsAndThreads();
});

document.getElementById("btn-new-project").addEventListener("click", () => {
  openProjectDialog({
    title: isRu() ? "Новый проект" : "New Project",
    nameVal: "",
    pathVal: serverCwd || "",
    showPath: true,
    onSubmit: async ({ name, path }) => {
      let resolvedPath = "";
      if (path) {
        const r = await fetch("/api/workspace/validate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path }),
        });
        if (r.ok) {
          resolvedPath = (await r.json()).path;
        } else {
          showToast((await r.json()).detail || "Folder not found");
          return;
        }
      }
      const proj = {
        id: `proj-${Date.now()}`,
        name,
        path: resolvedPath,
        open: true,
        threads: [{ id: `t-${Date.now()}`, title: t("new_chat"), messages: [] }],
      };
      projects.unshift(proj);
      activeProjectId = proj.id;
      activeThreadId = proj.threads[0].id;
      saveProjects();
      loadActiveThreadToChat();
      renderProjectsAndThreads();
      if (wsOpen) refreshWorkspaceTree();
    },
  });
});

document.getElementById("btn-new-chat").addEventListener("click", () => {
  const proj = getActiveProject();
  const th = { id: `t-${Date.now()}`, title: t("new_chat"), messages: [] };
  proj.threads.unshift(th);
  activeThreadId = th.id;
  saveProjects();
  switchTab("chat");
  loadActiveThreadToChat();
  renderProjectsAndThreads();
});

// ============================================================
// CHAT STREAMING, ATTACHMENTS & STOP BUTTON
// ============================================================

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
      syncComposerHeight();
    });
  });
}

document.getElementById("btn-attach-ctx").addEventListener("click", () => {
  document.getElementById("file-attach-input")?.click();
});

document.getElementById("file-attach-input").addEventListener("change", async (e) => {
  for (const file of Array.from(e.target.files || [])) {
    try {
      const text = (await file.text()).slice(0, 8000);
      attachedFiles.push({ name: file.name, content: text });
    } catch (_) {}
  }
  e.target.value = "";
  renderAttachments();
  syncComposerHeight();
});

function appendMsg(cls, text) {
  const empty = document.getElementById("chat-empty-state");
  if (empty) empty.classList.add("hidden");
  const log = document.getElementById("chat-log");
  const div = document.createElement("div");
  div.className = `msg ${cls}`;
  if (cls === "assistant") {
    div.innerHTML = renderMarkdownSafe(text);
    bindCodeCopyButtons(div);
  } else if (cls === "danger") {
    const span = document.createElement("span");
    span.textContent = text;
    const xBtn = document.createElement("button");
    xBtn.type = "button";
    xBtn.className = "banner-dismiss-btn";
    xBtn.title = isRu() ? "Скрыть ошибку" : "Hide error";
    xBtn.textContent = "×";
    xBtn.addEventListener("click", () => div.remove());
    div.appendChild(span);
    div.appendChild(xBtn);
  } else {
    div.textContent = text;
  }
  log.appendChild(div);
  log.scrollTop = log.scrollHeight;
  return div;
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

  addChip("Local (embed)", "local");
  hops.forEach((h) => {
    addArrow();
    const label = typeof h === "string" ? h : `${h.node_id} [${h.layer_start}-${h.layer_end}]${h.tee_enabled ? " TEE" : ""}`;
    addChip(label, swapped ? "swap" : "");
  });
  addArrow();
  addChip("Local (lm_head)", "local");
}

function setStreamingUI(streaming) {
  const btn = document.getElementById("btn-send");
  const arrow = document.getElementById("icon-send-arrow");
  const stop = document.getElementById("icon-send-stop");
  if (!btn || !arrow || !stop) return;
  btn.classList.toggle("streaming", streaming);
  arrow.classList.toggle("hidden", streaming);
  stop.classList.toggle("hidden", !streaming);
  btn.title = streaming ? t("stop") : t("send");
  btn.setAttribute("aria-label", streaming ? t("stop") : t("send"));
}

async function sendPrompt() {
  if (activeAbortController) {
    activeAbortController.abort();
    return;
  }

  const input = document.getElementById("prompt-input");
  const rawPrompt = input.value.trim();
  if (!rawPrompt && !attachedFiles.length) return;

  const filePrefix = attachedFiles.length
    ? attachedFiles.map((f) => `[File: ${f.name}]\n\`\`\`\n${f.content}\n\`\`\``).join("\n\n") + "\n\n"
    : "";
  const prompt = filePrefix + rawPrompt;
  const displayPrompt = attachedFiles.length
    ? `${attachedFiles.map((f) => `[${f.name}]`).join("  ")}\n${rawPrompt}`
    : rawPrompt;

  attachedFiles = [];
  renderAttachments();
  input.value = "";
  syncComposerHeight();

  appendMsg("user", displayPrompt);
  chatHistory.push({ role: "user", content: prompt });
  const assistantEl = appendMsg("assistant", "");

  const controller = new AbortController();
  activeAbortController = controller;
  setStreamingUI(true);

  const payload = {
    messages: chatHistory,
    system_prompt: buildActiveSystemPrompt(),
    max_new_tokens: parseInt(document.getElementById("num-tokens").value, 10) || 256,
    require_tee: document.getElementById("chk-tee").checked,
    spot_check_rate: document.getElementById("chk-spot").checked ? 0.35 : 0.0,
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
      signal: controller.signal,
    });
    if (!resp.ok) {
      let msg = `HTTP ${resp.status}`;
      try { msg = (await resp.json()).detail || msg; } catch (_) {}
      throw new Error(msg);
    }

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
            `${ev.tensor_dtype.toUpperCase()} · ~${ev.estimated_latency_ms} ${t("ms_unit")} · ${ev.priority_tier}`;
        } else if (ev.event === "token") {
          if (typeof ev.full_text === "string") {
            finalAssistantText = ev.full_text;
          } else {
            finalAssistantText += ev.text;
          }
          assistantEl.innerHTML = renderMarkdownSafe(finalAssistantText);
          bindCodeCopyButtons(assistantEl);
          document.getElementById("chain-metrics").textContent =
            `${ev.tok_per_sec} ${t("toks_unit")} · #${ev.step} · ${ev.hop_elapsed_ms} ${t("ms_unit")}`;
          const log = document.getElementById("chat-log");
          log.scrollTop = log.scrollHeight;
        } else if (ev.event === "done") {
          finalAssistantText = ev.full_text || finalAssistantText;
          assistantEl.innerHTML = renderMarkdownSafe(finalAssistantText);
          bindCodeCopyButtons(assistantEl);
        } else if (ev.event === "hot_swap") {
          renderChain(ev.new_hops, true);
          appendMsg("event", isRu()
            ? `Горячая подмена: узел ${ev.failed_node} выпал — переключение на резерв`
            : `Hot-swap failover: peer ${ev.failed_node} dropped — switched to backup`);
        } else if (ev.event === "spot_check") {
          const ok = ev.cosine_similarity >= 0.98;
          appendMsg(
            ok ? "event" : "danger",
            `Spot-Check (${ev.target} vs ${ev.reference}): cos_sim=${ev.cosine_similarity} → ${ev.action}`
          );
        } else if (ev.event === "error") {
          appendMsg("danger", ev.message);
        }
      }
    }

    if (finalAssistantText) {
      chatHistory.push({ role: "assistant", content: finalAssistantText });
    }
    const curThread = getActiveThread();
    if (curThread) {
      curThread.messages = chatHistory.slice();
      if ((curThread.title === "New chat" || curThread.title === "Новый чат") && rawPrompt) {
        curThread.title = rawPrompt.slice(0, 32);
      }
      saveProjects();
      renderProjectsAndThreads();
    }
  } catch (err) {
    if (err.name === "AbortError") {
      if (finalAssistantText) {
        chatHistory.push({ role: "assistant", content: finalAssistantText });
      }
    } else {
      appendMsg("danger", String(err.message || err));
    }
  } finally {
    activeAbortController = null;
    setStreamingUI(false);
    syncComposerHeight();
    refreshStatus();
  }
}

const promptTextarea = document.getElementById("prompt-input");
const sendBtnEl = document.getElementById("btn-send");
function syncComposerHeight() {
  if (!promptTextarea) return;
  promptTextarea.style.height = "auto";
  promptTextarea.style.height = `${Math.min(150, promptTextarea.scrollHeight)}px`;
  if (sendBtnEl && !activeAbortController) {
    const hasInput = Boolean(promptTextarea.value.trim() || attachedFiles.length);
    sendBtnEl.style.opacity = hasInput ? "1" : "0.4";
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
    document.getElementById("prompt-input").value = btn.dataset.suggest || btn.textContent;
    sendPrompt();
  });
});

// ============================================================
// NODE MANAGEMENT, CACHE & POLLING
// ============================================================

function renderNodeTable(data) {
  const seeds = data.seeds || [];
  const aliveCount = seeds.filter((s) => s.alive).length;
  const totalSeeds = seeds.length;
  const totalCredits = seeds.reduce((acc, s) => acc + (Number(s.credits) || 0), 0);

  document.getElementById("node-sum-online").textContent = `${aliveCount} / ${totalSeeds}`;
  document.getElementById("node-sum-credits").textContent = `${Math.round(totalCredits)} ${t("cr_unit")}`;
  document.getElementById("node-sum-audits").textContent = String((data.audit_log || []).length);

  // Show Resume button if all local seeds are offline
  const btnResume = document.getElementById("btn-resume-node");
  const btnLeave = document.getElementById("btn-leave-node");
  if (btnResume && btnLeave && totalSeeds > 0) {
    const allOff = aliveCount === 0;
    btnResume.classList.toggle("hidden", !allOff);
    btnLeave.classList.toggle("hidden", allOff);
  }

  const tbody = document.getElementById("seeds-tbody");
  tbody.innerHTML = "";
  seeds.forEach((s) => {
    const tr = document.createElement("tr");
    const statusText = s.banned ? t("banned") : s.alive ? t("online") : t("offline");
    const statusCls = s.banned || !s.alive ? "status-bad" : "status-ok";
    tr.innerHTML = `
      <td><strong>${escapeHtml(s.node_id)}</strong>${s.tee_enabled ? ' <span class="badge">TEE</span>' : ""}</td>
      <td class="mono">[${s.layer_start}..${s.layer_end})</td>
      <td class="mono">${s.latency_ms} ${t("ms_unit")}</td>
      <td class="mono">${Math.floor(s.uptime_sec)}s (${s.uptime_multiplier}x)</td>
      <td class="mono">${s.credits} ${t("cr_unit")}</td>
      <td class="${statusCls}"><strong>${escapeHtml(statusText)}</strong></td>
    `;
    tbody.appendChild(tr);
  });

  const audit = document.getElementById("audit-log");
  const logs = data.audit_log || [];
  if (logs.length === 0) {
    audit.textContent = t("audit_empty");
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
}

let dismissedOfflineKey = "";
let dismissedLoadingErrKey = "";

document.getElementById("btn-dismiss-offline")?.addEventListener("click", () => {
  const srv = lastStatus?.active_server;
  dismissedOfflineKey = `${srv?.id || ""}:${lastStatus?.error || "offline"}`;
  document.getElementById("offline-banner")?.classList.add("hidden");
});

document.getElementById("btn-dismiss-loading")?.addEventListener("click", () => {
  dismissedLoadingErrKey = String(lastStatus?.loading?.error || lastStatus?.loading?.message || "err");
  document.getElementById("loading-banner")?.classList.add("hidden");
});

document.getElementById("btn-retry-status").addEventListener("click", () => {
  dismissedOfflineKey = "";
  refreshStatus();
});

async function refreshStatus() {
  try {
    const r = await fetch("/api/status");
    const data = await r.json();
    lastStatus = data;
    if (data.cwd && !serverCwd) {
      serverCwd = data.cwd;
      renderProjectsAndThreads();
    }

    renderServerTabs(data);

    // Loading progress banner (dismissible on error)
    const loadBanner = document.getElementById("loading-banner");
    const btnDismissLoad = document.getElementById("btn-dismiss-loading");
    if (data.loading && data.loading.status === "loading") {
      dismissedLoadingErrKey = "";
      loadBanner.classList.remove("hidden");
      if (btnDismissLoad) btnDismissLoad.classList.add("hidden");
      document.getElementById("loading-banner-text").textContent = data.loading.message || "Loading model...";
      const pct = Math.max(0, Math.min(100, Number(data.loading.progress || 0)));
      document.getElementById("loading-banner-pct").textContent = `${pct}%`;
      document.getElementById("loading-bar-fill").style.width = `${pct}%`;
    } else if (data.loading && data.loading.status === "error") {
      const errKey = String(data.loading.error || data.loading.message || "err");
      if (dismissedLoadingErrKey !== errKey) {
        loadBanner.classList.remove("hidden");
        if (btnDismissLoad) btnDismissLoad.classList.remove("hidden");
        document.getElementById("loading-banner-text").textContent = data.loading.message || data.loading.error;
        document.getElementById("loading-banner-pct").textContent = "ERR";
        document.getElementById("loading-bar-fill").style.width = "100%";
      }
    } else {
      loadBanner.classList.add("hidden");
    }

    const srv = data.active_server || { name: "Main Swarm", tracker_url: "" };
    const sbNetName = document.getElementById("sb-net-name");
    if (sbNetName) sbNetName.textContent = srv.name;

    const aliveCount = (data.seeds || []).filter((s) => s.alive).length;
    const totalSeeds = (data.seeds || []).length;
    document.getElementById("server-meta").textContent = data.online
      ? `${aliveCount} ${t("online")} · ${srv.tracker_url.replace(/^https?:\/\//, "")}`
      : `${t("offline")} · ${srv.tracker_url.replace(/^https?:\/\//, "")}`;
    document.getElementById("badge-seeds-online").textContent = `${aliveCount}/${totalSeeds}`;
    document.getElementById("mode-badge").textContent = `v${data.version || "1.0.2"}`;

    document.getElementById("sb-dot").className = `tab-dot ${data.online ? "online" : ""}`;
    document.getElementById("sb-node").textContent = data.online
      ? `${srv.name}: ${aliveCount}/${totalSeeds}`
      : `${srv.name}: ${t("offline")}`;

    const totalCredits = (data.seeds || []).reduce((acc, s) => acc + (Number(s.credits) || 0), 0);
    document.getElementById("sb-quota").textContent = `${t("quota_prefix")}: ${Math.round(totalCredits)} ${t("cr_unit")}`;

    const banner = document.getElementById("offline-banner");
    const offKey = `${srv.id || ""}:${data.error || "offline"}`;
    if (data.online === false) {
      if (dismissedOfflineKey !== offKey) {
        document.getElementById("offline-banner-text").textContent = `${srv.tracker_url}: ${data.error || t("offline")}`;
        banner.classList.remove("hidden");
      }
    } else {
      dismissedOfflineKey = "";
      banner.classList.add("hidden");
    }

    renderLobby(data);
    renderNodeTable(data);
    if (modelCatalogCache.length > 0 && !activeModelSearchQuery) renderModelCatalog();
  } catch (_) {}
}

document.getElementById("rng-power").addEventListener("input", (e) => {
  document.getElementById("lbl-power").textContent = `${e.target.value}%`;
});

document.getElementById("btn-apply-limits").addEventListener("click", async () => {
  if (!lastStatus) return;
  const power = parseInt(document.getElementById("rng-power").value, 10);
  for (const s of lastStatus.seeds || []) {
    await fetch("/api/seed/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: s.url, power_limit_pct: power }),
    });
  }
  showToast(isRu() ? `Лимит нагрузки ${power}% применён` : `Power limit ${power}% applied`);
  refreshStatus();
});

async function refreshCacheStats() {
  try {
    const resp = await fetch("/api/cache");
    if (!resp.ok) return null;
    const data = await resp.json();
    const pathEl = document.getElementById("cache-dir-path");
    const sizeEl = document.getElementById("cache-total-size");
    const leaveSizeEl = document.getElementById("leave-node-cache-size");
    const listEl = document.getElementById("cache-models-list");
    if (pathEl) pathEl.textContent = data.cache_dir || "~/.cache/strata/models";
    if (sizeEl) sizeEl.textContent = data.total_human || "0 B";
    if (leaveSizeEl) leaveSizeEl.textContent = data.total_human || "0 B";
    if (listEl) {
      if (!data.models?.length) {
        listEl.innerHTML = `<span class="muted">${isRu() ? "Кэш пуст — веса моделей не скачаны." : "Cache is empty — no model shards stored."}</span>`;
      } else {
        listEl.innerHTML = data.models
          .map(
            (m) => `
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:4px 8px;border-radius:7px;background:rgba(255,255,255,0.03);">
            <span class="mono truncate">${escapeHtml(m.name)}</span>
            <span style="display:flex;align-items:center;gap:8px;flex-shrink:0;">
              <span class="muted mono">${escapeHtml(m.human)} (${m.shard_count})</span>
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
            showToast(isRu() ? `Удалён кэш ${name} (${res.freed_human})` : `Deleted ${name} (${res.freed_human})`);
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
  const seedUrls = (lastStatus?.seeds || []).map((s) => s.url);
  const resp = await fetch("/api/node/stop", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ delete_weights: !!deleteWeights, seed_urls: seedUrls }),
  });
  const res = await resp.json();
  await refreshCacheStats();
  await refreshStatus();
  showToast(
    res.deleted_weights
      ? (isRu() ? `Узел остановлен, кэш очищен (${res.freed_human})` : `Node stopped and weights deleted (${res.freed_human})`)
      : (isRu() ? "Узел остановлен (веса сохранены)" : "Node stopped (weights kept)")
  );
}

document.getElementById("btn-resume-node").addEventListener("click", async () => {
  const seedUrls = (lastStatus?.seeds || []).map((s) => s.url);
  await fetch("/api/node/resume", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ seed_urls: seedUrls }),
  });
  await refreshStatus();
  showToast(isRu() ? "Узел возвращён в сеть" : "Node rejoined swarm");
});

document.getElementById("btn-clear-cache").addEventListener("click", async () => {
  const resp = await fetch("/api/cache/clear", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({}),
  });
  const res = await resp.json();
  await refreshCacheStats();
  showToast(isRu() ? `Кэш очищен (${res.freed_human})` : `Cache cleared (${res.freed_human})`);
});

document.getElementById("btn-leave-node").addEventListener("click", async () => {
  if (appSettings.askDeleteWeights === false) {
    await stopLocalNode(false);
    return;
  }
  await refreshCacheStats();
  const chk = document.getElementById("chk-delete-weights-on-leave");
  if (chk) chk.checked = false;
  openModal("modal-leave-node");
});

document.getElementById("btn-confirm-leave-node").addEventListener("click", async () => {
  const del = !!document.getElementById("chk-delete-weights-on-leave")?.checked;
  closeModal("modal-leave-node");
  await stopLocalNode(del);
});

// ============================================================
// SETTINGS MODAL & PERMISSIONS POPOVER
// ============================================================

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
  document.getElementById("set-vram-val").textContent = `${e.target.value} ${t("gb_unit")}`;
});

document.getElementById("btn-probe-p2p").addEventListener("click", async () => {
  const statusEl = document.getElementById("p2p-probe-status");
  const detailEl = document.getElementById("p2p-probe-detail");
  statusEl.textContent = isRu() ? "Проверяю Google STUN и BitTorrent DHT..." : "Probing Google STUN and BitTorrent DHT...";
  detailEl.classList.add("hidden");
  try {
    const resp = await fetch("/api/p2p/probe", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ timeout_sec: 2.5 }),
    });
    const res = await resp.json();
    const stunTxt = res.stun?.ok
      ? `STUN OK (${res.stun.stun_server}, ${res.stun.rtt_ms} ${t("ms_unit")}) → ${res.stun.public_ip}:${res.stun.public_port}`
      : `STUN: ${res.stun ? res.stun.error : "no response"}`;
    const dhtTxt = res.dht
      ? `DHT infohash=${res.dht.infohash_hex.slice(0, 12)}… · nodes=${res.dht.contacted_nodes} · peers=${(res.dht.peers || []).length}`
      : "";
    statusEl.textContent = res.stun?.ok
      ? (isRu() ? "Внешний адрес определён через Google STUN." : "Public endpoint discovered via Google STUN.")
      : (isRu() ? "Не удалось достучаться до STUN/DHT." : "Could not reach STUN/DHT.");
    detailEl.textContent = `${stunTxt} | ${dhtTxt}`;
    detailEl.classList.remove("hidden");
  } catch (err) {
    statusEl.textContent = err.message;
  }
});

document.getElementById("btn-copy-api-url").addEventListener("click", async () => {
  const url = `${window.location.origin}/v1`;
  try { await navigator.clipboard.writeText(url); } catch (_) {}
  showToast(`${t("copied")}: ${url}`);
});

document.getElementById("btn-lang-quick").addEventListener("click", () => {
  appSettings.lang = appSettings.lang === "ru" ? "en" : "ru";
  saveSettings();
  applyLanguage();
  showToast(appSettings.lang === "ru" ? "Язык: Русский" : "Language: English");
});

document.getElementById("btn-save-settings").addEventListener("click", () => {
  appSettings = {
    ...appSettings,
    lang: document.getElementById("set-lang").value || "en",
    nickname: document.getElementById("set-nickname").value.trim() || "@you",
    device: document.getElementById("set-device").value,
    vramGb: parseInt(document.getElementById("set-vram").value, 10) || 4,
    autoSlice: document.getElementById("set-auto-slice").checked,
    rotateChain: document.getElementById("set-rotate-chain").checked,
    defaultTee: document.getElementById("set-default-tee").checked,
    dtype: document.getElementById("set-dtype").value,
    temp: parseFloat(document.getElementById("set-temp").value) || 0.7,
    rep: parseFloat(document.getElementById("set-rep").value) || 1.15,
    maxTokens: parseInt(document.getElementById("set-max-tokens").value, 10) || 256,
    dht: document.getElementById("set-dht").checked,
    askDeleteWeights: !!document.getElementById("set-ask-delete-weights")?.checked,
  };
  saveSettings();
  applySettingsToUI();
  applyLanguage();
  closeModal("modal-settings");
  showToast(isRu() ? "Настройки сохранены" : "Settings saved");
});

document.getElementById("btn-reset-settings").addEventListener("click", () => {
  appSettings = { ...DEFAULT_SETTINGS };
  saveSettings();
  populateSettingsModal();
  applySettingsToUI();
  applyLanguage();
  showToast(isRu() ? "Настройки сброшены" : "Settings reset to defaults");
});

const PERM_MODES = [
  { id: "review", labelEn: "Review", labelRu: "Проверка", descEn: "Ask before saving workspace edits.", descRu: "Запрашивать подтверждение на правки.", icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>' },
  { id: "auto", labelEn: "Auto", labelRu: "Авто", badge: "Default", descEn: "Read workspace files & assist automatically.", descRu: "Чтение файлов проекта и помощь в коде.", icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/></svg>' },
  { id: "readonly", labelEn: "Read-only", labelRu: "Только чтение", descEn: "Chat without modifying workspace files.", descRu: "Только чат без изменения файлов.", icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>' },
];

function renderPermissions() {
  const curId = appSettings.permissionMode || "auto";
  const cur = PERM_MODES.find((m) => m.id === curId) || PERM_MODES[1];
  const iconEl = document.getElementById("perm-trigger-icon");
  const labelEl = document.getElementById("perm-trigger-label");
  const listEl = document.getElementById("perm-options-list");
  if (iconEl) iconEl.innerHTML = cur.icon;
  if (labelEl) labelEl.textContent = isRu() ? cur.labelRu : cur.labelEn;
  if (!listEl) return;

  listEl.innerHTML = PERM_MODES.map((m) => {
    const active = m.id === cur.id;
    const lbl = isRu() ? m.labelRu : m.labelEn;
    const desc = isRu() ? m.descRu : m.descEn;
    return `
      <button type="button" class="perm-option ${active ? "active" : ""}" data-perm-id="${m.id}">
        <span style="color:${active ? "var(--text)" : "var(--muted)"};display:inline-flex;">${m.icon}</span>
        <div class="perm-opt-body">
          <div class="perm-opt-head"><span>${escapeHtml(lbl)}</span></div>
          <div class="perm-opt-desc">${escapeHtml(desc)}</div>
        </div>
        ${active ? '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><polyline points="20 6 9 17 4 12"/></svg>' : ""}
      </button>`;
  }).join("");

  listEl.querySelectorAll("[data-perm-id]").forEach((btn) => {
    btn.addEventListener("click", () => {
      appSettings.permissionMode = btn.dataset.permId;
      saveSettings();
      renderPermissions();
      document.getElementById("perm-popover")?.classList.add("hidden");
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

// ============================================================
// BOOT
// ============================================================

applySettingsToUI();
applyLanguage();
renderProjectsAndThreads();
loadActiveThreadToChat();
refreshInstalledSkills();
refreshModelCatalog();
refreshStatus();
setInterval(refreshStatus, 2500);
