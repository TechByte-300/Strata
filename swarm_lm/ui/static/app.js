/* Strata Desktop v1.0 — P2P Distributed LLM Swarm + Local IDE Workspace + GitHub Skills Library */

// Extract per-session local API token from the launch URL fragment (#strata_token=...),
// immediately strip it from window.location.hash, attach X-Strata-Token to /api/ & /v1/ calls,
// and establish an HttpOnly SameSite=Strict cookie via POST /api/auth/session for subresources.
(function () {
  let strataToken = "";
  const rawHash = window.location.hash || "";
  if (rawHash.length > 1) {
    const params = new URLSearchParams(rawHash.slice(1));
    const tok = params.get("strata_token");
    if (tok) {
      strataToken = tok;
      params.delete("strata_token");
      const remaining = params.toString();
      const cleanUrl = window.location.pathname + window.location.search + (remaining ? `#${remaining}` : "");
      try {
        window.history.replaceState(null, "", cleanUrl);
      } catch (_) {}
    }
  }
  if (strataToken && typeof window.fetch === "function") {
    const origFetch = window.fetch.bind(window);
    window.fetch = function (input, init) {
      const url = typeof input === "string" ? input : input?.url || "";
      if (url.startsWith("/api/") || url.startsWith("/v1/")) {
        const nextInit = { ...(init || {}) };
        const hdrs = new Headers(nextInit.headers || (typeof input !== "string" ? input?.headers : undefined));
        hdrs.set("X-Strata-Token", strataToken);
        nextInit.headers = hdrs;
        return origFetch(input, nextInit);
      }
      return origFetch(input, init);
    };
    // Bind HttpOnly cookie for same-origin <img> / <iframe> subresources (e.g. /api/workspace/raw)
    window.fetch("/api/auth/session", { method: "POST", credentials: "same-origin" }).catch(() => {});
  }
})();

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
let wsCurrentFile = null;
let wsViewMode = "preview";
let serverCwd = "";
let lastHardware = null;
let hwUserDirty = false;
let currentPreviewFile = null;
let currentPreviewMode = "rendered";

const SETTINGS_STORAGE_KEY = "strata_settings_v2";
const PROJECTS_KEY = "strata_projects_v2";

const DEFAULT_SETTINGS = {
  lang: "en",
  nickname: "@you",
  device: "auto",
  vramGb: 0,
  ramGb: 8,
  cpuThreads: 4,
  autoSlice: true,
  rotateChain: true,
  defaultTee: false,
  secretSharing: true,
  secretSharingMode: "full",
  maxShares: 4,
  relayPrivacy: true,
  strictPrivacy: false,
  dtype: "float16",
  temp: 0.7,
  rep: 1.15,
  maxTokens: 2048,
  tokensMigratedV2: true,
  dht: true,
  askDeleteWeights: true,
  autoUpdateCheck: true,
  permissionMode: "readonly",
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
    relay_ip: "Relay IP",
    strict_mode: "Strict",
    fallback_warn: "⚠ 1-peer fallback (no split)",
    secret_sharing: "Secret Sharing (2..N)",
    max_shares_label: "Max shares",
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
    preview_label: "Preview",
    edit_label: "Edit",
    source_label: "Source",
    hw_res_title: "Hardware & Resource Allocation",
    hw_res_sub: "Detected GPU, CPU, and RAM with live usage and configurable limits.",
    refresh: "Refresh",
    vram_alloc_label: "VRAM Allocation",
    ram_alloc_label: "RAM Allocation",
    cpu_alloc_label: "CPU Threads",
    power_limit_hint: "Share of compute contributed to P2P peers",
    seed_map_title: "How the Model Is Split Across Peers",
    seed_map_sub: "Your prompt stays on your PC, passes through encrypted layer blocks held by peers, and returns as the answer.",
    legend_safe: "Backed up (2+)",
    legend_single: "1 peer",
    legend_missing: "Missing / offline",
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
    relay_ip: "Релей IP",
    strict_mode: "Строгий",
    fallback_warn: "⚠ 1 сид (без деления долей)",
    secret_sharing: "Secret Sharing (2..N)",
    max_shares_label: "Макс. долей",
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
    preview_label: "Превью",
    edit_label: "Редактор",
    source_label: "Исходник",
    hw_res_title: "Оборудование и выделение ресурсов",
    hw_res_sub: "Автоопределение видеокарты, процессора и памяти с текущей загрузкой и лимитами.",
    refresh: "Обновить",
    vram_alloc_label: "Выделение VRAM (Видеопамять)",
    ram_alloc_label: "Выделение RAM (ОЗУ)",
    cpu_alloc_label: "Потоки CPU (Процессор)",
    power_limit_hint: "Доля вычислительной мощности для раздачи слоёв в P2P",
    seed_map_title: "Как модель разделена между участниками (сидами)",
    seed_map_sub: "Запрос остаётся у вас на ПК, проходит по цепочке зашифрованных блоков у участников и возвращается готовым ответом.",
    legend_safe: "С резервом (2+)",
    legend_single: "1 участник",
    legend_missing: "Нет сидов / офлайн",
  },
};

function loadSettings() {
  try {
    const raw = localStorage.getItem(SETTINGS_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      const merged = { ...DEFAULT_SETTINGS, ...parsed };
      if (!parsed.tokensMigratedV2 && (!parsed.maxTokens || parsed.maxTokens <= 256)) {
        merged.maxTokens = 2048;
      }
      merged.tokensMigratedV2 = true;
      return merged;
    }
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
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function safeExternalUrl(rawUrl) {
  const u = String(rawUrl || "").trim();
  if (/^https?:\/\//i.test(u)) return u;
  return "#";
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
  if (lastHardware) syncHardwareUI(lastHardware, false);
  if (lastStatus) {
    renderLobby(lastStatus);
    renderNodeTable(lastStatus);
    if (lastStatus.update) renderUpdateUI(lastStatus.update);
  }
}

function syncTokenPresetButtons(val) {
  const n = Number(val) || 2048;
  document.querySelectorAll("[data-tok-preset]").forEach((btn) => {
    btn.classList.toggle("active", Number(btn.dataset.tokPreset) === n);
  });
}

function applySettingsToUI() {
  const hostInp = document.getElementById("inp-model-host");
  if (hostInp) hostInp.value = appSettings.nickname;
  const chkTee = document.getElementById("chk-tee");
  if (chkTee) chkTee.checked = !!appSettings.defaultTee;
  const selSS = document.getElementById("sel-secret-sharing");
  if (selSS) selSS.value = appSettings.secretSharingMode || (appSettings.secretSharing === false ? "off" : "full");
  const numMaxShares = document.getElementById("num-max-shares");
  if (numMaxShares) numMaxShares.value = Number(appSettings.maxShares ?? 4);
  const chkRelay = document.getElementById("chk-relay");
  if (chkRelay) chkRelay.checked = appSettings.relayPrivacy !== false;
  const chkStrict = document.getElementById("chk-strict");
  if (chkStrict) chkStrict.checked = !!appSettings.strictPrivacy;
  const selDtype = document.getElementById("sel-dtype");
  if (selDtype) selDtype.value = appSettings.dtype || "float16";
  const numTemp = document.getElementById("num-temp");
  if (numTemp) numTemp.value = appSettings.temp;
  const numRep = document.getElementById("num-rep");
  if (numRep) numRep.value = appSettings.rep;
  const numTok = document.getElementById("num-tokens");
  const tokVal = appSettings.maxTokens || 2048;
  if (numTok) numTok.value = tokVal;
  syncTokenPresetButtons(tokVal);
  const apiUrlEl = document.getElementById("set-api-url");
  if (apiUrlEl) apiUrlEl.textContent = `${window.location.origin}/v1`;
}

function populateSettingsModal() {
  document.getElementById("set-lang").value = appSettings.lang || "en";
  document.getElementById("set-nickname").value = appSettings.nickname || "@you";
  const lim = lastHardware?.limits || {};
  document.getElementById("set-device").value = lim.device || appSettings.device || "auto";
  const vramVal = lim.vram_limit_gb ?? appSettings.vramGb ?? 0;
  const ramVal = lim.ram_limit_gb ?? appSettings.ramGb ?? 8;
  const cpuVal = lim.cpu_threads ?? appSettings.cpuThreads ?? 4;
  const setVram = document.getElementById("set-vram");
  const setRam = document.getElementById("set-ram");
  const setCpu = document.getElementById("set-cpu");
  if (setVram) setVram.value = vramVal;
  if (setRam) setRam.value = ramVal;
  if (setCpu) setCpu.value = cpuVal;
  const vramLbl = document.getElementById("set-vram-val");
  if (vramLbl) vramLbl.textContent = `${vramVal} ${t("gb_unit")}`;
  const ramLbl = document.getElementById("set-ram-val");
  if (ramLbl) ramLbl.textContent = `${ramVal} ${t("gb_unit")}`;
  const cpuLbl = document.getElementById("set-cpu-val");
  if (cpuLbl) cpuLbl.textContent = `${cpuVal}`;
  document.getElementById("set-auto-slice").checked = !!appSettings.autoSlice;
  document.getElementById("set-rotate-chain").checked = !!appSettings.rotateChain;
  document.getElementById("set-default-tee").checked = !!appSettings.defaultTee;
  document.getElementById("set-dtype").value = appSettings.dtype || "float16";
  document.getElementById("set-temp").value = appSettings.temp;
  document.getElementById("set-rep").value = appSettings.rep;
  document.getElementById("set-max-tokens").value = appSettings.maxTokens || 2048;
  document.getElementById("set-dht").checked = !!appSettings.dht;
  const askDel = document.getElementById("set-ask-delete-weights");
  if (askDel) askDel.checked = appSettings.askDeleteWeights !== false;
  const autoUpd = document.getElementById("set-auto-update");
  if (autoUpd) autoUpd.checked = appSettings.autoUpdateCheck !== false;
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
// RICH MARKDOWN, SYNTAX HIGHLIGHTING & UNIVERSAL FILE PREVIEW
// ============================================================

function renderMarkdownSafe(raw) {
  if (window.StrataFormatter) {
    return window.StrataFormatter.renderMarkdown(raw, {
      copyLabel: t("copy"),
      previewLabel: t("preview_label"),
    });
  }
  return `<p>${escapeHtml(raw || "").replace(/\n/g, "<br>")}</p>`;
}

function renderFileContentInto(container, fileObj, mode = "rendered") {
  if (!container || !fileObj) return;
  const fmt = window.StrataFormatter;
  const kind = fileObj.kind || (fmt ? fmt.detectFileMeta(fileObj.name, fileObj.mime).kind : "text");
  const lang = fileObj.lang || (fmt ? fmt.detectFileMeta(fileObj.name, fileObj.mime).lang : "text");

  if (kind === "image" && mode !== "source") {
    const src = fileObj.dataUrl || fileObj.raw_url || "";
    container.innerHTML = src
      ? `<div class="preview-img-stage">
           <img src="${escapeHtml(src)}" alt="${escapeHtml(fileObj.name)}" />
           <div class="muted mono" style="font-size:11px;">${escapeHtml(fileObj.name)}${fileObj.size ? " · " + fmt.formatBytes(fileObj.size) : ""}</div>
         </div>`
      : `<div class="muted">${isRu() ? "Нет данных изображения" : "Image source unavailable"}</div>`;
    return;
  }

  if (kind === "pdf" && mode !== "source") {
    const src = fileObj.dataUrl || fileObj.raw_url || "";
    container.innerHTML = src
      ? `<iframe class="preview-iframe" sandbox="allow-same-origin" src="${escapeHtml(src)}" title="${escapeHtml(fileObj.name)}"></iframe>`
      : `<div class="muted">PDF preview unavailable</div>`;
    return;
  }

  if (kind === "binary") {
    container.innerHTML = `
      <div class="empty-lobby-card">
        <div class="empty-title">${escapeHtml(fileObj.name)}</div>
        <p class="subtitle">${isRu() ? "Бинарный файл" : "Binary file"} · ${fmt ? fmt.formatBytes(fileObj.size) : ""}</p>
      </div>`;
    return;
  }

  const content = String(fileObj.content ?? "");

  if (kind === "markdown" && mode !== "source") {
    container.innerHTML = `<div class="md-preview-body">${renderMarkdownSafe(content)}</div>`;
    bindCodeCopyButtons(container);
    return;
  }

  if (kind === "html" && mode !== "source") {
    container.innerHTML = `<iframe class="preview-iframe" sandbox="" srcdoc="${escapeHtml(content)}" title="${escapeHtml(fileObj.name)}"></iframe>`;
    return;
  }

  if (kind === "csv" && mode !== "source" && fmt) {
    container.innerHTML = fmt.renderCsvTable(content);
    return;
  }

  if (kind === "json" && mode !== "source" && fmt) {
    let pretty = content;
    try {
      pretty = JSON.stringify(JSON.parse(content), null, 2);
    } catch (_) {}
    container.innerHTML = fmt.renderCodeWithLineNumbers(pretty, "json");
    return;
  }

  if (fmt) {
    container.innerHTML = fmt.renderCodeWithLineNumbers(content, lang);
  } else {
    container.innerHTML = `<pre class="code-block-pre"><code>${escapeHtml(content)}</code></pre>`;
  }
}

function openFilePreviewModal(fileObj) {
  if (!fileObj) return;
  const fmt = window.StrataFormatter;
  const meta = fmt ? fmt.detectFileMeta(fileObj.name, fileObj.mime) : { kind: "text", lang: "text", badge: "FILE" };
  currentPreviewFile = {
    ...fileObj,
    kind: fileObj.kind || meta.kind,
    lang: fileObj.lang || meta.lang,
    badge: meta.badge,
  };
  currentPreviewMode = "rendered";

  document.getElementById("fp-badge").textContent = currentPreviewFile.badge || "FILE";
  document.getElementById("fp-title").textContent = currentPreviewFile.name || "Preview";
  const metaParts = [];
  if (currentPreviewFile.size) metaParts.push(fmt ? fmt.formatBytes(currentPreviewFile.size) : `${currentPreviewFile.size} B`);
  if (currentPreviewFile.lines) metaParts.push(`${currentPreviewFile.lines}L`);
  document.getElementById("fp-meta").textContent = metaParts.join(" · ");

  const hasToggle = ["markdown", "html", "csv", "json"].includes(currentPreviewFile.kind) || (currentPreviewFile.kind === "image" && Boolean(currentPreviewFile.content));
  const tabsEl = document.getElementById("fp-mode-tabs");
  if (tabsEl) tabsEl.classList.toggle("hidden", !hasToggle);
  document.getElementById("btn-fp-rendered")?.classList.add("active");
  document.getElementById("btn-fp-source")?.classList.remove("active");

  const copyBtn = document.getElementById("btn-fp-copy");
  if (copyBtn) copyBtn.classList.toggle("hidden", !currentPreviewFile.content);
  const attachBtn = document.getElementById("btn-fp-attach");
  if (attachBtn) attachBtn.classList.toggle("hidden", !currentPreviewFile.content && !currentPreviewFile.dataUrl);

  renderFileContentInto(document.getElementById("fp-body"), currentPreviewFile, "rendered");
  openModal("modal-file-preview");
}

document.getElementById("btn-fp-rendered")?.addEventListener("click", () => {
  if (!currentPreviewFile) return;
  currentPreviewMode = "rendered";
  document.getElementById("btn-fp-rendered")?.classList.add("active");
  document.getElementById("btn-fp-source")?.classList.remove("active");
  renderFileContentInto(document.getElementById("fp-body"), currentPreviewFile, "rendered");
});

document.getElementById("btn-fp-source")?.addEventListener("click", () => {
  if (!currentPreviewFile) return;
  currentPreviewMode = "source";
  document.getElementById("btn-fp-source")?.classList.add("active");
  document.getElementById("btn-fp-rendered")?.classList.remove("active");
  renderFileContentInto(document.getElementById("fp-body"), currentPreviewFile, "source");
});

document.getElementById("btn-fp-copy")?.addEventListener("click", async () => {
  if (!currentPreviewFile?.content) return;
  try {
    await navigator.clipboard.writeText(currentPreviewFile.content);
    showToast(t("copied"));
  } catch (_) {}
});

document.getElementById("btn-fp-attach")?.addEventListener("click", () => {
  if (!currentPreviewFile) return;
  attachedFiles.push({
    name: currentPreviewFile.name,
    content: String(currentPreviewFile.content || "").slice(0, 24000),
    kind: currentPreviewFile.kind,
    size: currentPreviewFile.size || String(currentPreviewFile.content || "").length,
    dataUrl: currentPreviewFile.dataUrl || null,
  });
  renderAttachments();
  syncComposerHeight();
  closeModal("modal-file-preview");
  showToast(isRu() ? `Добавлено в контекст: ${currentPreviewFile.name}` : `Attached: ${currentPreviewFile.name}`);
});

async function openWorkspaceFilePreviewByPath(filePath) {
  const clean = String(filePath || "").trim().replace(/^[/\\]+/, "");
  if (!clean) return;
  const proj = getActiveProject();
  const rootPath = proj.path || serverCwd;
  if (!rootPath) {
    showToast(isRu() ? "Укажите папку проекта для предпросмотра файлов" : "Bind a project folder to preview files");
    return;
  }
  // If absolute path under rootPath, convert to relative
  let rel = clean;
  const normRoot = rootPath.replace(/\\/g, "/").replace(/\/$/, "");
  const normClean = clean.replace(/\\/g, "/");
  if (normClean.toLowerCase().startsWith(normRoot.toLowerCase() + "/")) {
    rel = normClean.slice(normRoot.length + 1);
  }
  try {
    const resp = await fetch(`/api/workspace/file?root=${encodeURIComponent(rootPath)}&rel=${encodeURIComponent(rel)}`);
    if (!resp.ok) throw new Error((await resp.json()).detail || "File not found");
    const data = await resp.json();
    openFilePreviewModal(data);
  } catch (err) {
    showToast(`${clean}: ${err.message}`);
  }
}

function bindCodeCopyButtons(container) {
  if (!container) return;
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

  container.querySelectorAll("[data-preview-code]").forEach((btn) => {
    if (btn._bound) return;
    btn._bound = true;
    btn.addEventListener("click", () => {
      const code = decodeURIComponent(btn.dataset.previewCode || "");
      const lang = (btn.dataset.previewLang || "text").toLowerCase();
      const extMap = { html: "preview.html", htm: "preview.html", svg: "preview.svg", md: "preview.md", markdown: "preview.md", json: "data.json", csv: "table.csv", tsv: "table.tsv" };
      const name = extMap[lang] || `snippet.${lang}`;
      const isSvg = lang === "svg";
      openFilePreviewModal({
        name,
        content: code,
        kind: isSvg ? "image" : undefined,
        dataUrl: isSvg ? `data:image/svg+xml;charset=utf-8,${encodeURIComponent(code)}` : null,
        size: code.length,
        lines: code.split("\n").length,
      });
    });
  });

  container.querySelectorAll("[data-preview-file]").forEach((btn) => {
    if (btn._bound) return;
    btn._bound = true;
    btn.addEventListener("click", () => {
      const target = btn.dataset.previewFile || "";
      const att = attachedFiles.find((f) => f.name === target);
      if (att) {
        openFilePreviewModal(att);
      } else {
        openWorkspaceFilePreviewByPath(target);
      }
    });
  });

  container.querySelectorAll("[data-preview-img-src]").forEach((img) => {
    if (img._bound) return;
    img._bound = true;
    img.addEventListener("click", () => {
      openFilePreviewModal({
        name: img.dataset.previewImgName || "image",
        kind: "image",
        dataUrl: img.dataset.previewImgSrc,
      });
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
// OFFICIAL AI BRAND SVG LOGOS (64 companies & model families) + HF Avatar Fallback
// ============================================================

function getModelLogoSrc(modelName) {
  const raw = String(modelName || "").trim();
  const n = raw.toLowerCase();
  const repoPart = raw.includes("/") ? raw.split("/").slice(1).join("/").toLowerCase() : n;
  const ownerPart = raw.includes("/") ? raw.split("/")[0].trim() : "";
  const ownerLow = ownerPart.toLowerCase();

  // 1. Match by actual model family first (so e.g. nvidia/Qwen3 gets Qwen logo, unsloth/Gemma-3 gets Gemma logo!)
  if (repoPart.includes("qwen") || ownerLow === "qwen") return "/static/logos/qwen.svg";
  if (repoPart.includes("gemma")) return "/static/logos/gemma.svg";
  if (repoPart.includes("gemini")) return "/static/logos/gemini.svg";
  if (repoPart.includes("deepseek") || ownerLow === "deepseek-ai") return "/static/logos/deepseek.svg";
  if (repoPart.includes("nemotron")) return "/static/logos/nvidia.svg";
  if (repoPart.includes("llama") || ownerLow === "meta-llama") return "/static/logos/meta.svg";
  if (repoPart.includes("mistral") || repoPart.includes("mixtral") || repoPart.includes("codestral") || repoPart.includes("pixtral") || repoPart.includes("ministral") || repoPart.includes("devstral") || ownerLow === "mistralai") {
    return "/static/logos/mistral.svg";
  }
  if (/\bphi[-_0-9]/.test(repoPart) || ownerLow === "microsoft") return "/static/logos/microsoft.svg";
  if (repoPart.includes("flux")) return "/static/logos/flux.svg";
  if (ownerLow === "black-forest-labs") return "/static/logos/bfl.svg";
  if (repoPart.includes("stable-diffusion") || repoPart.includes("sdxl") || repoPart.includes("sd3") || repoPart.includes("sd-turbo") || ownerLow === "stabilityai") {
    return "/static/logos/stability.svg";
  }
  if (repoPart.includes("kandinsky") || ownerLow === "kandinskylab" || ownerLow === "kandinsky-community" || ownerLow === "ai-forever") {
    return "/static/logos/kandinsky.webp";
  }
  if (repoPart.includes("yandex") || ownerLow === "yandex") {
    return "/static/logos/yandex.svg";
  }
  if (repoPart.includes("smollm") || repoPart.includes("smolvlm") || ownerLow === "huggingfacetb" || ownerLow === "huggingfaceh4") {
    return "/static/logos/huggingface.svg";
  }
  if (repoPart.includes("gpt") || repoPart.includes("whisper") || ownerLow === "openai") return "/static/logos/openai.svg";
  if (repoPart.includes("claude")) return "/static/logos/claude.svg";
  if (ownerLow === "anthropic") return "/static/logos/anthropic.svg";
  if (repoPart.includes("grok")) return "/static/logos/grok.svg";
  if (ownerLow === "xai-org") return "/static/logos/xai.svg";
  if (repoPart.includes("aya")) return "/static/logos/aya.svg";
  if (repoPart.includes("command") || ownerLow.includes("cohere")) return "/static/logos/cohere.svg";
  if (repoPart.includes("kimi")) return "/static/logos/kimi.svg";
  if (ownerLow.includes("moonshot")) return "/static/logos/moonshot.svg";
  if (repoPart.includes("chatglm") || repoPart.includes("glm-") || repoPart.includes("glm4") || repoPart.includes("cogvlm")) {
    return "/static/logos/chatglm.svg";
  }
  if (ownerLow === "zai-org") return "/static/logos/zai.svg";
  if (ownerLow === "thudm" || ownerLow.includes("zhipu")) return "/static/logos/zhipu.svg";
  if (repoPart.includes("minimax") || ownerLow.includes("minimax")) return "/static/logos/minimax.svg";
  if (repoPart.includes("internlm") || repoPart.includes("internvl") || ownerLow.includes("internlm")) return "/static/logos/internlm.svg";
  if (repoPart.includes("baichuan") || ownerLow.includes("baichuan")) return "/static/logos/baichuan.svg";
  if (repoPart.includes("step-") || ownerLow.includes("stepfun")) return "/static/logos/stepfun.svg";
  if (/\byi[-_0-9]/.test(repoPart) || ownerLow === "01-ai") return "/static/logos/yi.svg";
  if (repoPart.includes("hunyuan") || ownerLow === "tencent") return "/static/logos/hunyuan.svg";
  if (repoPart.includes("doubao") || repoPart.includes("seed-") || ownerLow.includes("bytedance")) return "/static/logos/bytedance.svg";
  if (repoPart.includes("ernie") || repoPart.includes("wenxin") || ownerLow.includes("baidu")) return "/static/logos/baidu.svg";
  if (repoPart.includes("pangu") || ownerLow.includes("huawei")) return "/static/logos/huawei.svg";
  if (repoPart.includes("granite") || ownerLow.includes("ibm")) return "/static/logos/ibm.svg";
  if (repoPart.includes("openelm") || repoPart.includes("fastvlm") || ownerLow === "apple" || ownerLow === "mlx-community") return "/static/logos/apple.svg";
  if (repoPart.includes("nova")) return "/static/logos/nova.svg";
  if (ownerLow.includes("amazon") || ownerLow === "aws") return "/static/logos/aws.svg";
  if (repoPart.includes("jamba") || ownerLow.includes("ai21")) return "/static/logos/ai21.svg";
  if (repoPart.includes("solar") || ownerLow.includes("upstage")) return "/static/logos/upstage.svg";
  if (repoPart.includes("lfm") || ownerLow.includes("liquid")) return "/static/logos/liquid.svg";
  if (repoPart.includes("reka") || ownerLow.includes("reka")) return "/static/logos/reka.svg";
  if (repoPart.includes("falcon") || ownerLow.includes("tiiuae")) return "/static/logos/tii.svg";
  if (repoPart.includes("arctic") || ownerLow.includes("snowflake")) return "/static/logos/snowflake.svg";
  if (repoPart.includes("skywork") || ownerLow.includes("skywork")) return "/static/logos/skywork.svg";
  if (repoPart.includes("spark") || ownerLow.includes("iflytek")) return "/static/logos/spark.svg";
  if (repoPart.includes("sensenova") || ownerLow.includes("sensetime")) return "/static/logos/sensenova.svg";
  if (repoPart.includes("sonar") || ownerLow.includes("perplexity")) return "/static/logos/perplexity.svg";
  if (ownerLow.includes("inflection")) return "/static/logos/inflection.svg";
  if (ownerLow.includes("deepmind")) return "/static/logos/deepmind.svg";
  if (ownerLow.includes("azure")) return "/static/logos/azure.svg";
  if (ownerLow.includes("groq")) return "/static/logos/groq.svg";
  if (ownerLow.includes("together")) return "/static/logos/together.svg";
  if (ownerLow.includes("fireworks")) return "/static/logos/fireworks.svg";
  if (ownerLow.includes("cerebras")) return "/static/logos/cerebras.svg";
  if (ownerLow.includes("sambanova")) return "/static/logos/sambanova.svg";
  if (ownerLow === "unsloth") return "/static/logos/unsloth.svg";
  if (ownerLow === "comfy-org" || ownerLow.includes("comfy")) return "/static/logos/comfyui.svg";
  if (ownerLow.includes("ollama")) return "/static/logos/ollama.svg";
  if (ownerLow.includes("openrouter")) return "/static/logos/openrouter.svg";
  if (ownerLow === "nvidia") return "/static/logos/nvidia.svg";
  if (ownerLow === "google") return "/static/logos/google.svg";
  if (ownerLow.includes("alibaba")) return "/static/logos/alibaba.svg";

  // 2. Fallback to live HuggingFace organization/user avatar
  if (ownerPart) return `/api/models/avatar/${encodeURIComponent(ownerPart)}`;
  return "/static/strata-icon.svg";
}

document.addEventListener("error", (e) => {
  const img = e.target;
  if (img && img.tagName === "IMG" && img.classList.contains("model-logo-img") && !img.dataset.fallbackApplied) {
    img.dataset.fallbackApplied = "1";
    img.src = "/static/strata-icon.svg";
  }
}, true);

function getModelLogoHtml(modelName, size = 38) {
  const src = escapeHtml(getModelLogoSrc(modelName));
  return `<span class="model-logo-badge" style="width:${size}px;height:${size}px;" title="${escapeHtml(modelName || "Model")}"><img src="${src}" width="${size}" height="${size}" alt="" class="model-logo-img" loading="lazy" /></span>`;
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
        <a href="${escapeHtml(safeExternalUrl(repo.url))}" target="_blank" rel="noopener noreferrer" class="muted" style="text-decoration:none;">GitHub ↗</a>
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
    linkEl.href = safeExternalUrl(repo.url);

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
              <a href="${escapeHtml(safeExternalUrl(sk.source_url))}" target="_blank" rel="noopener noreferrer" class="muted" style="text-decoration:none;">SKILL.md ↗</a>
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
        ghLink.href = safeExternalUrl(sk.source_url);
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
  if (hfGrid) hfGrid.innerHTML = `<div class="muted" style="padding:10px 0;">${isRu() ? "Ищу модели на HuggingFace Hub..." : "Searching HuggingFace Hub..."}</div>`;

  try {
    const resp = await fetch(`/api/models/search?q=${encodeURIComponent(activeModelSearchQuery)}&limit=30`);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    const curated = data.curated || [];
    modelHfResults = data.huggingface || [];

    if (data.error) {
      showModelSearchError(data.error);
    }

    renderModelCardsInto(grid, curated);

    const exactRepo = data.parsed_repo || (activeModelSearchQuery.includes("/") && !activeModelSearchQuery.includes(" ") ? activeModelSearchQuery : null);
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
            size_hint: "HuggingFace",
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
        actionBtn = `
          <div style="display:flex;align-items:center;gap:6px;">
            <button type="button" class="btn secondary xs" data-cat-open-chat="1">${escapeHtml(t("open_chat"))}</button>
            <button type="button" class="btn danger-outline xs" data-unload-model-name="${escapeHtml(m.repo)}" title="${escapeHtml(isRu() ? "Убрать модель из работы и освободить память" : "Unload model from memory")}">${escapeHtml(isRu() ? "Убрать" : "Unload")}</button>
          </div>`;
      } else if (isThisLoading) {
        actionBtn = `
          <div style="display:flex;align-items:center;gap:6px;">
            <button type="button" class="btn secondary xs" disabled>${escapeHtml(t("loading_btn"))}</button>
            <button type="button" class="btn danger-outline xs" data-unload-model-name="${escapeHtml(m.repo)}">${escapeHtml(isRu() ? "Отмена" : "Cancel")}</button>
          </div>`;
      } else {
        actionBtn = `<button type="button" class="btn ${m.cached ? "secondary" : "primary"} xs" data-load-model="${escapeHtml(m.repo)}" ${isLoadingNow ? "disabled" : ""}>${escapeHtml(m.cached ? t("load_cached_btn") : t("load_btn"))}</button>`;
      }

      const weightsTxt = m.cached_human || m.weights_human || m.size_hint || "safetensors";
      const precisionTxt = m.precision || "BF16";
      const vramTxt = m.vram_hint || "—";
      const ctxPart = m.context_len ? `${m.context_len} ctx` : "";
      const layersPart = m.layers ? `${m.layers}L` : "";
      const archPart = m.arch
        ? m.arch
            .replace(/ForCausalLM$/i, "")
            .replace(/ForConditionalGeneration$/i, "")
            .replace(/_/g, ".")
        : "";
      const footMeta = [layersPart, ctxPart, archPart].filter(Boolean).join(" · ") || "safetensors";

      const specsRow = `
        <div class="model-specs-grid mono">
          <div class="spec-pill"><span>${isRu() ? "Веса" : "Weights"}</span><strong>${escapeHtml(weightsTxt)}</strong></div>
          <div class="spec-pill"><span>${isRu() ? "Параметры" : "Params"}</span><strong>${escapeHtml(m.params || "LLM")}</strong></div>
          <div class="spec-pill"><span>${isRu() ? "Точность" : "Precision"}</span><strong>${escapeHtml(precisionTxt)}</strong></div>
          <div class="spec-pill"><span>RAM/VRAM</span><strong>${escapeHtml(vramTxt)}</strong></div>
        </div>`;

      return `
        <div class="skill-card">
          <div style="min-width:0;">
            <div class="skill-card-top">
              <div style="display:flex;align-items:center;gap:11px;min-width:0;flex:1;">
                ${getModelLogoHtml(m.repo, 38)}
                <div style="min-width:0;flex:1;">
                  <div class="skill-name truncate" title="${escapeHtml(m.title)}">${escapeHtml(m.title)}</div>
                  <a class="repo-link mono truncate" href="https://huggingface.co/${escapeHtml(encodeURI(m.repo))}" target="_blank" rel="noopener noreferrer" title="https://huggingface.co/${escapeHtml(m.repo)}">${escapeHtml(m.repo)} ↗</a>
                </div>
              </div>
              ${cacheBadge}
            </div>
            <p class="skill-prompt">${escapeHtml(desc || "")}</p>
            ${specsRow}
            ${tags ? `<div class="skill-tags">${tags}</div>` : ""}
          </div>
          <div class="skill-card-foot">
            <span class="card-foot-meta muted mono" title="${escapeHtml(footMeta)}">${escapeHtml(footMeta)}</span>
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
  grid.querySelectorAll("[data-unload-model-name]").forEach((btn) => {
    btn.addEventListener("click", () => unloadModelFromWork(null, btn.dataset.unloadModelName));
  });
}

async function unloadModelFromWork(modelId, modelName) {
  try {
    const resp = await fetch("/api/models/unload", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model_id: modelId || null, model_name: modelName || null }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || "Failed to unload model");
    showToast(isRu() ? "Модель убрана из работы" : "Model removed from active work");
    await refreshStatus();
    await refreshModelCatalog();
  } catch (err) {
    showToast(err.message || String(err));
  }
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

let modelSearchDebounce = null;
document.getElementById("inp-model-search")?.addEventListener("input", (e) => {
  const val = e.target.value || "";
  clearTimeout(modelSearchDebounce);
  if (!val.trim()) {
    searchModelsHub("");
    return;
  }
  modelSearchDebounce = setTimeout(() => {
    searchModelsHub(val);
  }, 380);
});

document.getElementById("form-model-search")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  clearTimeout(modelSearchDebounce);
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

// ============================================================
// SMART LAUNCH MODEL MODAL (HF Links + Live Autocomplete Search)
// ============================================================

let launchSearchTimer = null;
let launchSearchSeq = 0;
let launchSelectedModel = null;

function parseHfRepoClient(raw) {
  const s = String(raw || "").trim();
  const m = s.match(/^(?:https?:\/\/)?(?:www\.)?(?:huggingface\.co|hf\.co)\/([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+)(?:[/?#].*)?$/i);
  if (m) return m[1].replace(/\/+$/, "");
  if (/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(s)) return s;
  return null;
}

function renderLaunchSelectedPreview(model) {
  const box = document.getElementById("launch-selected-preview");
  if (!box) return;
  if (!model) {
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  const bits = [
    model.weights_human || model.size_hint,
    model.params,
    model.layers ? `${model.layers} ${t("layers_word")}` : "",
    model.vram_hint && model.vram_hint !== "—" ? `RAM/VRAM ${model.vram_hint}` : "",
  ].filter(Boolean);
  box.innerHTML = `
    <div style="display:flex;align-items:center;gap:10px;min-width:0;flex:1;">
      ${getModelLogoHtml(model.repo, 36)}
      <div style="min-width:0;flex:1;">
        <div class="launch-sug-title truncate">${escapeHtml(model.title || model.repo.split("/").pop())}</div>
        <div class="launch-sug-sub mono truncate">${escapeHtml(model.repo)}</div>
        <div class="muted mono" style="font-size:10.5px;margin-top:2px;">${escapeHtml(bits.join(" · "))}</div>
      </div>
    </div>
    <span class="badge accent">${escapeHtml(model.precision || "HF")}</span>
  `;
  box.classList.remove("hidden");
}

function applySelectedLaunchModel(model) {
  launchSelectedModel = model;
  const inp = document.getElementById("inp-model-name");
  const archInp = document.getElementById("inp-model-arch");
  const layersInp = document.getElementById("inp-model-layers");
  if (inp && model.repo) inp.value = model.repo;
  if (archInp && model.arch) archInp.value = model.arch;
  if (layersInp && model.layers && Number(model.layers) > 0) layersInp.value = Number(model.layers);
  renderLaunchSelectedPreview(model);
  document.getElementById("launch-suggestions")?.classList.add("hidden");
}

async function inspectLaunchModelRepo(source) {
  const repo = parseHfRepoClient(source);
  if (!repo) return;
  try {
    const resp = await fetch(`/api/models/inspect?source=${encodeURIComponent(source)}`);
    if (!resp.ok) return;
    const data = await resp.json();
    if (data.model) {
      applySelectedLaunchModel(data.model);
    }
  } catch (_) {}
}

async function runLaunchLiveSearch(query) {
  const sugBox = document.getElementById("launch-suggestions");
  if (!sugBox) return;
  const clean = String(query || "").trim();
  if (!clean) {
    sugBox.classList.add("hidden");
    sugBox.innerHTML = "";
    return;
  }

  const seq = ++launchSearchSeq;
  sugBox.classList.remove("hidden");
  sugBox.innerHTML = `<div class="muted" style="padding:8px 10px;font-size:12px;">${isRu() ? "Ищу на HuggingFace..." : "Searching HuggingFace..."}</div>`;

  // If user pasted a direct HuggingFace URL, inspect it right away
  const isUrl = /^(?:https?:\/\/)?(?:www\.)?(?:huggingface\.co|hf\.co)\//i.test(clean);
  if (isUrl) {
    await inspectLaunchModelRepo(clean);
  }

  try {
    const resp = await fetch(`/api/models/search?q=${encodeURIComponent(clean)}&limit=10`);
    if (seq !== launchSearchSeq) return;
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    const combined = [...(data.curated || []), ...(data.huggingface || [])];
    const seen = new Set();
    const unique = combined.filter((m) => {
      const k = (m.repo || "").toLowerCase();
      if (!k || seen.has(k)) return false;
      seen.add(k);
      return true;
    }).slice(0, 10);

    if (!unique.length) {
      sugBox.innerHTML = `<div class="muted" style="padding:8px 10px;font-size:12px;">${isRu() ? "Ничего не найдено. Вставьте ссылку https://huggingface.co/owner/repo." : "No matches found. Paste a full https://huggingface.co/owner/repo link."}</div>`;
      return;
    }

    sugBox.innerHTML = unique
      .map((m, idx) => {
        const w = m.weights_human || m.size_hint || "";
        const l = m.layers ? `${m.layers}L` : "";
        return `
          <button type="button" class="launch-sug-item" data-launch-sug="${idx}">
            <div class="launch-sug-left">
              ${getModelLogoHtml(m.repo, 30)}
              <div style="min-width:0;flex:1;">
                <div class="launch-sug-title truncate">${escapeHtml(m.title || m.repo.split("/").pop())}</div>
                <div class="launch-sug-sub mono truncate">${escapeHtml(m.repo)}</div>
              </div>
            </div>
            <div class="launch-sug-meta">
              ${w ? `<span class="badge">${escapeHtml(w)}</span>` : ""}
              ${l ? `<span class="badge">${escapeHtml(l)}</span>` : ""}
            </div>
          </button>`;
      })
      .join("");

    sugBox.querySelectorAll("[data-launch-sug]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const chosen = unique[Number(btn.dataset.launchSug)];
        if (!chosen) return;
        applySelectedLaunchModel(chosen);
        if (!chosen.layers || !chosen.arch) {
          await inspectLaunchModelRepo(chosen.repo);
        }
      });
    });
  } catch (err) {
    if (seq !== launchSearchSeq) return;
    sugBox.innerHTML = `<div class="muted" style="padding:8px 10px;font-size:12px;">${escapeHtml(err.message)}</div>`;
  }
}

document.getElementById("btn-open-announce-modal").addEventListener("click", () => {
  launchSelectedModel = null;
  renderLaunchSelectedPreview(null);
  document.getElementById("launch-suggestions")?.classList.add("hidden");
  openModal("modal-announce");
  setTimeout(() => document.getElementById("inp-model-name")?.focus(), 40);
});

document.getElementById("inp-model-name")?.addEventListener("input", (e) => {
  const val = e.target.value || "";
  clearTimeout(launchSearchTimer);
  launchSearchTimer = setTimeout(() => runLaunchLiveSearch(val), 260);
});

document.getElementById("inp-model-name")?.addEventListener("focus", (e) => {
  const val = (e.target.value || "").trim();
  const sugBox = document.getElementById("launch-suggestions");
  if (val && sugBox && sugBox.innerHTML.trim()) {
    sugBox.classList.remove("hidden");
  }
});

document.addEventListener("click", (e) => {
  if (!e.target.closest(".launch-search-wrap")) {
    document.getElementById("launch-suggestions")?.classList.add("hidden");
  }
});

document.getElementById("btn-launch-load-now")?.addEventListener("click", async () => {
  const raw = document.getElementById("inp-model-name")?.value || "";
  const repo = parseHfRepoClient(raw) || launchSelectedModel?.repo || raw.trim();
  if (!repo || !repo.includes("/")) {
    showToast(isRu() ? "Выберите модель из списка или вставьте ссылку HuggingFace" : "Pick a model from suggestions or paste a HuggingFace link");
    return;
  }
  closeModal("modal-announce");
  await triggerLoadModel(repo);
});

document.getElementById("form-announce").addEventListener("submit", async (e) => {
  e.preventDefault();
  const raw = document.getElementById("inp-model-name").value.trim();
  const cleanName = parseHfRepoClient(raw) || launchSelectedModel?.repo || raw;
  const payload = {
    name: cleanName,
    architecture: document.getElementById("inp-model-arch").value.trim() || launchSelectedModel?.arch || "CausalLM",
    num_layers: parseInt(document.getElementById("inp-model-layers").value, 10) || launchSelectedModel?.layers || 28,
    hidden_size: launchSelectedModel?.hidden_size || 896,
    vocab_size: launchSelectedModel?.vocab_size || 151936,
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

// (#btn-retry-status listener registered below with dismissedOfflineKey reset)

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
    let nextHtml = "";
    if (readyModels.length > 0) {
      nextHtml = readyModels
        .map((m) => {
          const sn = m.manifest.name.split("/").pop();
          return `<option value="${escapeHtml(m.manifest.model_id)}">${escapeHtml(sn)}</option>`;
        })
        .join("");
    } else if (data.active_model?.name) {
      const sn = data.active_model.name.split("/").pop();
      nextHtml = `<option value="${escapeHtml(data.active_model.model_id || "active")}">${escapeHtml(sn)}</option>`;
    } else if (data.loading?.status === "loading") {
      nextHtml = `<option value="loading">${escapeHtml(t("loading_btn"))}</option>`;
    } else {
      nextHtml = `<option value="none">${escapeHtml(isRu() ? "Модель не выбрана" : "No model loaded")}</option>`;
    }
    if (selModel._lastHtml !== nextHtml) {
      selModel._lastHtml = nextHtml;
      selModel.innerHTML = nextHtml;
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
        ? `${manifest.name} · ${manifest.architecture} · ${total} слоёв · d=${manifest.hidden_size} · Пиров: ${m.active_seeds ?? 0} · SHA-256`
        : `${manifest.name} · ${manifest.architecture} · ${total} layers · d=${manifest.hidden_size} · Peers: ${m.active_seeds ?? 0} · SHA-256`;

      const catHit = (modelCatalogCache || []).find(
        (c) => c.repo && manifest.name && c.repo.toLowerCase() === manifest.name.toLowerCase()
      );
      const estParamsNum =
        total > 0 && manifest.hidden_size > 0
          ? (manifest.vocab_size || 32000) * manifest.hidden_size * 2 + total * (16 * manifest.hidden_size * manifest.hidden_size)
          : 0;
      const fmtParams = (n) =>
        n >= 1e9 ? `~${(n / 1e9).toFixed(n >= 1e10 ? 1 : 2)}B` : n >= 1e6 ? `~${Math.round(n / 1e6)}M` : "LLM";
      const fmtGb = (b) => (b >= 1024 ** 3 ? `${(b / 1024 ** 3).toFixed(2)} GB` : `${Math.max(1, Math.round(b / 1024 ** 2))} MB`);
      const lobbyParams = catHit?.params || (estParamsNum > 0 ? fmtParams(estParamsNum) : "LLM");
      const lobbyWeights =
        catHit?.cached_human ||
        catHit?.weights_human ||
        catHit?.size_hint ||
        (estParamsNum > 0 ? `~${fmtGb(estParamsNum * 2)}` : "safetensors");
      const lobbyPrecision = catHit?.precision || (lastStatus?.default_dtype || "FP16").toUpperCase();
      const lobbyVram =
        catHit?.vram_hint || (estParamsNum > 0 ? `~${fmtGb(estParamsNum * 2 * 1.25)}` : "—");
      const lobbySpecsRow = `
        <div class="model-specs-grid mono" style="margin-top:10px;">
          <div class="spec-pill"><span>${isRu() ? "Веса" : "Weights"}</span><strong>${escapeHtml(lobbyWeights)}</strong></div>
          <div class="spec-pill"><span>${isRu() ? "Параметры" : "Params"}</span><strong>${escapeHtml(lobbyParams)}</strong></div>
          <div class="spec-pill"><span>${isRu() ? "Точность" : "Precision"}</span><strong>${escapeHtml(lobbyPrecision)}</strong></div>
          <div class="spec-pill"><span>RAM/VRAM</span><strong>${escapeHtml(lobbyVram)}</strong></div>
        </div>`;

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
              <button type="button" class="btn danger-outline xs" data-lobby-unload-id="${escapeHtml(manifest.model_id)}" data-lobby-unload-name="${escapeHtml(manifest.name)}" title="${escapeHtml(isRu() ? "Убрать модель из работы" : "Remove model from active work")}">${escapeHtml(isRu() ? "Убрать" : "Remove")}</button>
            </div>
          </div>
          ${lobbySpecsRow}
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
  list.querySelectorAll("[data-lobby-unload-id]").forEach((btn) => {
    btn.addEventListener("click", () =>
      unloadModelFromWork(btn.dataset.lobbyUnloadId, btn.dataset.lobbyUnloadName)
    );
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
  const rootPath = proj.path || "";
  const labelEl = document.getElementById("ws-root-label");
  const treeEl = document.getElementById("ws-tree");
  if (!treeEl) return;

  if (!rootPath) {
    if (labelEl) labelEl.textContent = isRu() ? "Папка не выбрана" : "No folder bound";
    treeEl.innerHTML = `<div class="muted" style="padding:12px;font-size:12px;display:flex;flex-direction:column;gap:8px;"><span>${isRu() ? "Укажите путь к папке проекта, чтобы просматривать и прикреплять код." : "Bind a local folder for this project to browse, edit, and attach code."}</span><button type="button" class="btn secondary xs" id="btn-ws-bind-empty" style="align-self:flex-start;">${escapeHtml(t("ws_folder"))}</button></div>`;
    document.getElementById("btn-ws-bind-empty")?.addEventListener("click", promptBindProjectFolder);
    return;
  }

  if (labelEl) labelEl.textContent = rootPath;
  try {
    let resp = await fetch(`/api/workspace/tree?path=${encodeURIComponent(rootPath)}`);
    if (resp.status === 403) {
      const valResp = await fetch("/api/workspace/validate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: rootPath }),
      });
      if (valResp.ok) {
        resp = await fetch(`/api/workspace/tree?path=${encodeURIComponent(rootPath)}`);
      }
    }
    if (!resp.ok) {
      let msg = `HTTP ${resp.status}`;
      try { msg = (await resp.json()).detail || msg; } catch (_) {}
      throw new Error(msg);
    }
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
        const badge = window.StrataFormatter ? window.StrataFormatter.detectFileMeta(ent.name).badge : "";
        return `<button type="button" class="ws-tree-item ${active}" style="padding-left:${pad}px;" data-ws-file="${escapeHtml(ent.rel)}"><span class="ws-file-badge mono">${escapeHtml(badge)}</span><span class="truncate">${escapeHtml(ent.name)}</span></button>`;
      })
      .join("");

    treeEl.querySelectorAll("[data-ws-file]").forEach((btn) => {
      btn.addEventListener("click", () => openWorkspaceFile(rootPath, btn.dataset.wsFile));
    });
  } catch (err) {
    treeEl.innerHTML = `<div class="muted" style="padding:12px;font-size:12px;">${escapeHtml(err.message)}</div>`;
  }
}

function applyWorkspaceViewMode(mode) {
  const previewPane = document.getElementById("ws-preview-pane");
  const editorTa = document.getElementById("ws-editor-textarea");
  const btnPrev = document.getElementById("btn-ws-mode-preview");
  const btnEdit = document.getElementById("btn-ws-mode-edit");
  const btnSave = document.getElementById("btn-ws-save-file");
  const isReadOnly = appSettings.permissionMode === "readonly";
  const editable = Boolean(wsCurrentFile && wsCurrentFile.editable !== false && !isReadOnly);

  wsViewMode = !editable ? "preview" : mode;
  if (btnEdit) btnEdit.disabled = !editable;
  if (btnSave) btnSave.classList.toggle("hidden", !editable || wsViewMode !== "edit");
  if (btnPrev) btnPrev.classList.toggle("active", wsViewMode === "preview");
  if (btnEdit) btnEdit.classList.toggle("active", wsViewMode === "edit");

  if (previewPane) previewPane.classList.toggle("hidden", wsViewMode !== "preview");
  if (editorTa) editorTa.classList.toggle("hidden", wsViewMode !== "edit");

  if (wsViewMode === "preview" && previewPane && wsCurrentFile) {
    const fileForRender = {
      ...wsCurrentFile,
      content: editable && editorTa ? editorTa.value : wsCurrentFile.content,
    };
    renderFileContentInto(previewPane, fileForRender, "rendered");
  }
}

async function openWorkspaceFile(rootPath, rel) {
  try {
    const resp = await fetch(`/api/workspace/file?root=${encodeURIComponent(rootPath)}&rel=${encodeURIComponent(rel)}`);
    if (!resp.ok) throw new Error((await resp.json()).detail || "Could not read file");
    const data = await resp.json();
    wsCurrentFileRel = data.rel;
    wsCurrentFile = data;
    document.getElementById("ws-editor-filename").textContent = data.rel;
    document.getElementById("ws-editor-textarea").value = data.content || "";
    document.getElementById("ws-editor-wrap").classList.remove("hidden");
    applyWorkspaceViewMode("preview");
    refreshWorkspaceTree();
  } catch (err) {
    showToast(err.message);
  }
}

document.getElementById("btn-ws-mode-preview")?.addEventListener("click", () => applyWorkspaceViewMode("preview"));
document.getElementById("btn-ws-mode-edit")?.addEventListener("click", () => applyWorkspaceViewMode("edit"));
document.getElementById("btn-ws-expand-preview")?.addEventListener("click", () => {
  if (!wsCurrentFile) return;
  const ta = document.getElementById("ws-editor-textarea");
  openFilePreviewModal({
    ...wsCurrentFile,
    content: wsCurrentFile.editable !== false && ta ? ta.value : wsCurrentFile.content,
  });
});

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

const EXEC_SCRIPT_EXTS = new Set([
  ".exe", ".dll", ".bat", ".cmd", ".ps1", ".psm1", ".psd1",
  ".vbs", ".vbe", ".js", ".mjs", ".cjs", ".jse", ".wsf", ".wsh",
  ".lnk", ".py", ".pyw", ".pth", ".scr", ".msi", ".sh", ".reg", ".hta",
]);

function isExecutableScriptPath(relPath) {
  const name = String(relPath || "").trim().toLowerCase();
  const dot = name.lastIndexOf(".");
  return dot >= 0 && EXEC_SCRIPT_EXTS.has(name.slice(dot));
}

document.getElementById("btn-ws-save-file").addEventListener("click", async () => {
  const proj = getActiveProject();
  const root = proj.path || serverCwd;
  if (!root || !wsCurrentFileRel) return;
  const isExec = isExecutableScriptPath(wsCurrentFileRel);
  const doSave = async (confirmExecutable = false) => {
    const content = document.getElementById("ws-editor-textarea").value;
    const r = await fetch("/api/workspace/save_file", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        root,
        rel: wsCurrentFileRel,
        content,
        confirm_executable: confirmExecutable,
      }),
    });
    if (r.ok) {
      showToast(isRu() ? `Сохранено: ${wsCurrentFileRel}` : `Saved: ${wsCurrentFileRel}`);
    } else {
      const errData = await r.json().catch(() => ({}));
      showToast(errData.detail || (isRu() ? "Ошибка сохранения файла" : "Failed to save file"));
    }
  };
  if (appSettings.permissionMode === "readonly") {
    openConfirmDialog({
      title: isRu() ? "Разрешить запись в эту папку?" : "Allow writing to this folder?",
      message: isRu()
        ? `Рабочая область открыта в режиме «Только чтение». Включить режим «Проверка» и сохранить «${wsCurrentFileRel}»?`
        : `Workspace is in read-only mode. Switch to Review mode and save "${wsCurrentFileRel}"?`,
      confirmLabel: isRu() ? "Разрешить и сохранить" : "Allow & Save",
      onConfirm: async () => {
        appSettings.permissionMode = "review";
        saveSettings();
        await syncPermissionModeToServer("review");
        renderPermissions();
        await doSave(isExec);
      },
    });
    return;
  }
  if (isExec) {
    openConfirmDialog({
      title: isRu() ? "Сохранить исполняемый файл или скрипт?" : "Save executable or script file?",
      message: isRu()
        ? `Файл «${wsCurrentFileRel}» является скриптом или исполняемым файлом. Подтвердите запись.`
        : `"${wsCurrentFileRel}" is an executable or script file. Confirm that you want to write it.`,
      confirmLabel: t("save"),
      onConfirm: () => doSave(true),
    });
    return;
  }
  if (appSettings.permissionMode === "review") {
    openConfirmDialog({
      title: isRu() ? "Подтвердить сохранение файла?" : "Confirm file save?",
      message: isRu() ? `Сохранить изменения в «${wsCurrentFileRel}»?` : `Save changes to "${wsCurrentFileRel}"?`,
      confirmLabel: t("save"),
      onConfirm: () => doSave(false),
    });
    return;
  }
  await doSave(false);
});

document.getElementById("btn-ws-attach-file").addEventListener("click", () => {
  if (!wsCurrentFileRel || !wsCurrentFile) return;
  const content = wsCurrentFile.editable !== false ? document.getElementById("ws-editor-textarea").value.slice(0, 24000) : "";
  attachedFiles.push({
    name: wsCurrentFileRel,
    content,
    kind: wsCurrentFile.kind,
    size: wsCurrentFile.size || content.length,
    raw_url: wsCurrentFile.raw_url || null,
  });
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
        const changedProj = activeProjectId !== p.id;
        p.open = p.open === false ? true : false;
        activeProjectId = p.id;
        if (changedProj) {
          wsCurrentFileRel = null;
          wsCurrentFile = null;
          document.getElementById("ws-editor-wrap")?.classList.add("hidden");
        }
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
      const changedProj = activeProjectId !== row.dataset.projId;
      activeProjectId = row.dataset.projId;
      activeThreadId = row.dataset.threadId;
      if (changedProj) {
        wsCurrentFileRel = null;
        wsCurrentFile = null;
        document.getElementById("ws-editor-wrap")?.classList.add("hidden");
      }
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

function readFileAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

async function addLocalFilesToAttachments(fileList) {
  const fmt = window.StrataFormatter;
  for (const file of Array.from(fileList || [])) {
    try {
      const meta = fmt ? fmt.detectFileMeta(file.name, file.type) : { kind: "text", lang: "text" };
      if (meta.kind === "image" || meta.kind === "pdf") {
        const dataUrl = await readFileAsDataUrl(file);
        attachedFiles.push({
          name: file.name,
          kind: meta.kind,
          lang: meta.lang,
          mime: file.type,
          size: file.size,
          dataUrl,
          content: "",
        });
      } else {
        const text = (await file.text()).slice(0, 24000);
        attachedFiles.push({
          name: file.name,
          kind: meta.kind,
          lang: meta.lang,
          mime: file.type,
          size: file.size,
          content: text,
          lines: text.split("\n").length,
        });
      }
    } catch (_) {}
  }
  renderAttachments();
  syncComposerHeight();
}

function renderAttachments() {
  const wrap = document.getElementById("chat-attachments");
  if (!wrap) return;
  if (!attachedFiles.length) {
    wrap.classList.add("hidden");
    wrap.innerHTML = "";
    return;
  }
  const fmt = window.StrataFormatter;
  wrap.classList.remove("hidden");
  wrap.innerHTML = attachedFiles
    .map((f, idx) => {
      const meta = fmt ? fmt.detectFileMeta(f.name, f.mime) : { kind: "text", badge: "FILE" };
      const thumbSrc = f.dataUrl || f.raw_url || "";
      const leftIcon =
        (f.kind === "image" || meta.kind === "image") && thumbSrc
          ? `<img src="${escapeHtml(thumbSrc)}" alt="" class="att-thumb" />`
          : `<span class="md-file-badge mono">${escapeHtml(meta.badge)}</span>`;
      const sizeStr = f.size && fmt ? `<span class="muted mono" style="font-size:10px;">${fmt.formatBytes(f.size)}</span>` : "";
      return `<span class="att-chip" data-preview-att="${idx}" title="${isRu() ? "Нажмите для предпросмотра" : "Click to preview"}">${leftIcon}<span class="truncate" style="max-width:160px;">${escapeHtml(f.name)}</span>${sizeStr}<button type="button" data-rm-file="${idx}" title="Remove">×</button></span>`;
    })
    .join("");

  wrap.querySelectorAll("[data-preview-att]").forEach((chip) => {
    chip.addEventListener("click", (e) => {
      if (e.target.closest("[data-rm-file]")) return;
      const item = attachedFiles[Number(chip.dataset.previewAtt)];
      if (item) openFilePreviewModal(item);
    });
  });

  wrap.querySelectorAll("[data-rm-file]").forEach((b) => {
    b.addEventListener("click", (e) => {
      e.stopPropagation();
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
  await addLocalFilesToAttachments(e.target.files);
  e.target.value = "";
});

// Drag & Drop files onto chat composer
const composerCardEl = document.querySelector(".composer-card");
if (composerCardEl) {
  ["dragenter", "dragover"].forEach((evName) => {
    composerCardEl.addEventListener(evName, (e) => {
      e.preventDefault();
      composerCardEl.classList.add("drag-over");
    });
  });
  ["dragleave", "drop"].forEach((evName) => {
    composerCardEl.addEventListener(evName, (e) => {
      e.preventDefault();
      composerCardEl.classList.remove("drag-over");
    });
  });
  composerCardEl.addEventListener("drop", async (e) => {
    if (e.dataTransfer?.files?.length) {
      await addLocalFilesToAttachments(e.dataTransfer.files);
    }
  });
}

let chatAutoScroll = true;

function isChatNearBottom(log) {
  if (!log) return true;
  return log.scrollHeight - log.scrollTop - log.clientHeight < 68;
}

function updateScrollBottomBtn() {
  const log = document.getElementById("chat-log");
  const btn = document.getElementById("btn-scroll-bottom");
  if (!log || !btn) return;
  const scrollable = log.scrollHeight - log.clientHeight > 80;
  btn.classList.toggle("hidden", !scrollable || isChatNearBottom(log));
}

function scrollChatToBottom(force = false) {
  const log = document.getElementById("chat-log");
  if (!log) return;
  if (force) {
    chatAutoScroll = true;
  }
  if (chatAutoScroll) {
    log.scrollTop = log.scrollHeight;
  }
  updateScrollBottomBtn();
}

const chatLogEl = document.getElementById("chat-log");
if (chatLogEl) {
  chatLogEl.addEventListener("scroll", () => {
    chatAutoScroll = isChatNearBottom(chatLogEl);
    updateScrollBottomBtn();
  }, { passive: true });
  chatLogEl.addEventListener("wheel", (e) => {
    if (e.deltaY < 0) {
      chatAutoScroll = false;
      updateScrollBottomBtn();
    }
  }, { passive: true });
}

document.getElementById("btn-scroll-bottom")?.addEventListener("click", () => {
  scrollChatToBottom(true);
});

function buildMsgActionsBar(role, rawText, historyIdx, msgEl, wrapEl) {
  const bar = document.createElement("div");
  bar.className = "msg-actions";

  // Copy button (for both user prompt and assistant response)
  const copyBtn = document.createElement("button");
  copyBtn.type = "button";
  copyBtn.className = "msg-act-btn";
  copyBtn.innerHTML = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg><span>${escapeHtml(t("copy"))}</span>`;
  copyBtn.addEventListener("click", async () => {
    const currentText = wrapEl.dataset.rawText ?? rawText ?? "";
    try {
      await navigator.clipboard.writeText(currentText);
      const sp = copyBtn.querySelector("span");
      if (sp) sp.textContent = t("copied");
      setTimeout(() => { if (sp) sp.textContent = t("copy"); }, 1400);
    } catch (_) {}
  });
  bar.appendChild(copyBtn);

  if (role === "user") {
    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "msg-act-btn";
    editBtn.innerHTML = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg><span>${isRu() ? "Изменить" : "Edit"}</span>`;
    editBtn.addEventListener("click", () => {
      openInlinePromptEditor(wrapEl, msgEl, historyIdx);
    });
    bar.appendChild(editBtn);
  } else if (role === "assistant") {
    const regenBtn = document.createElement("button");
    regenBtn.type = "button";
    regenBtn.className = "msg-act-btn";
    regenBtn.innerHTML = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg><span>${isRu() ? "Повторить" : "Regenerate"}</span>`;
    regenBtn.addEventListener("click", () => {
      regenerateFromIndex(historyIdx);
    });
    bar.appendChild(regenBtn);
  }

  return bar;
}

function openInlinePromptEditor(wrapEl, msgEl, historyIdx) {
  if (msgEl.querySelector(".msg-edit-box")) return;
  const origText = wrapEl.dataset.rawText || "";
  const origHtml = msgEl.innerHTML;

  const box = document.createElement("div");
  box.className = "msg-edit-box";
  const ta = document.createElement("textarea");
  ta.className = "msg-edit-ta";
  ta.value = origText;

  const btns = document.createElement("div");
  btns.className = "msg-edit-actions";

  const cancelBtn = document.createElement("button");
  cancelBtn.type = "button";
  cancelBtn.className = "btn secondary xs";
  cancelBtn.textContent = t("cancel");
  cancelBtn.addEventListener("click", () => {
    msgEl.innerHTML = origHtml;
    bindCodeCopyButtons(msgEl);
  });

  const saveBtn = document.createElement("button");
  saveBtn.type = "button";
  saveBtn.className = "btn primary xs";
  saveBtn.textContent = isRu() ? "Сохранить и отправить" : "Save & Send";
  saveBtn.addEventListener("click", () => {
    const edited = ta.value.trim();
    if (!edited) return;
    editAndResendPrompt(historyIdx, edited);
  });

  ta.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      saveBtn.click();
    } else if (e.key === "Escape") {
      cancelBtn.click();
    }
  });

  btns.appendChild(cancelBtn);
  btns.appendChild(saveBtn);
  box.appendChild(ta);
  box.appendChild(btns);
  msgEl.innerHTML = "";
  msgEl.appendChild(box);
  ta.focus();
  ta.setSelectionRange(ta.value.length, ta.value.length);
}

async function editAndResendPrompt(historyIdx, newText) {
  if (activeAbortController) {
    activeAbortController.abort();
    await new Promise((r) => setTimeout(r, 60));
  }
  const idx = typeof historyIdx === "number" && historyIdx >= 0 ? historyIdx : chatHistory.length - 1;
  chatHistory = chatHistory.slice(0, idx);
  const curThread = getActiveThread();
  if (curThread) {
    curThread.messages = chatHistory.slice();
    saveProjects();
  }
  loadActiveThreadToChat();
  const inp = document.getElementById("prompt-input");
  if (inp) inp.value = newText;
  await sendPrompt();
}

async function regenerateFromIndex(assistantIdx) {
  if (activeAbortController) {
    activeAbortController.abort();
    await new Promise((r) => setTimeout(r, 60));
  }
  let userIdx = -1;
  const start = typeof assistantIdx === "number" && assistantIdx >= 0 ? Math.min(assistantIdx, chatHistory.length - 1) : chatHistory.length - 1;
  for (let i = start; i >= 0; i--) {
    if (chatHistory[i]?.role === "user") {
      userIdx = i;
      break;
    }
  }
  if (userIdx < 0) return;
  const userText = chatHistory[userIdx].content;
  await editAndResendPrompt(userIdx, userText);
}

function appendMsg(cls, text, attachments = null, historyIdx = -1) {
  const empty = document.getElementById("chat-empty-state");
  if (empty) empty.classList.add("hidden");
  const log = document.getElementById("chat-log");

  if (cls === "user" || cls === "assistant") {
    const wrap = document.createElement("div");
    wrap.className = `msg-wrap ${cls}`;
    wrap.dataset.rawText = text || "";

    const div = document.createElement("div");
    div.className = `msg ${cls}`;

    if (cls === "assistant") {
      div.innerHTML = renderMarkdownSafe(text);
      bindCodeCopyButtons(div);
    } else {
      const fmt = window.StrataFormatter;
      let attHtml = "";
      if (Array.isArray(attachments) && attachments.length > 0) {
        const cards = attachments
          .map((f, idx) => {
            const meta = fmt ? fmt.detectFileMeta(f.name, f.mime) : { kind: "text", badge: "FILE" };
            const thumbSrc = f.dataUrl || f.raw_url || "";
            const visual =
              (f.kind === "image" || meta.kind === "image") && thumbSrc
                ? `<img src="${escapeHtml(thumbSrc)}" alt="" class="msg-att-thumb" />`
                : `<span class="md-file-badge mono">${escapeHtml(meta.badge)}</span>`;
            const sz = f.size && fmt ? `<div class="muted mono" style="font-size:10px;">${fmt.formatBytes(f.size)}</div>` : "";
            return `<button type="button" class="msg-att-card" data-msg-att="${idx}">${visual}<div style="min-width:0;text-align:left;"><div class="truncate">${escapeHtml(f.name)}</div>${sz}</div></button>`;
          })
          .join("");
        attHtml = `<div class="msg-attachments">${cards}</div>`;
      }
      const bodyHtml = text ? `<div class="msg-user-body">${renderMarkdownSafe(text)}</div>` : "";
      div.innerHTML = attHtml + bodyHtml;
      bindCodeCopyButtons(div);
      if (Array.isArray(attachments) && attachments.length > 0) {
        div.querySelectorAll("[data-msg-att]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const f = attachments[Number(btn.dataset.msgAtt)];
            if (f) openFilePreviewModal(f);
          });
        });
      }
    }

    const actionsBar = buildMsgActionsBar(cls, text, historyIdx, div, wrap);
    wrap.appendChild(div);
    wrap.appendChild(actionsBar);
    log.appendChild(wrap);
    scrollChatToBottom(cls === "user");
    return div;
  }

  const div = document.createElement("div");
  div.className = `msg ${cls}`;
  if (cls === "danger") {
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
  scrollChatToBottom(false);
  return div;
}

function loadActiveThreadToChat() {
  const th = getActiveThread();
  chatHistory = (th.messages || []).slice();
  const log = document.getElementById("chat-log");
  log.querySelectorAll(".msg, .msg-wrap").forEach((m) => m.remove());
  const empty = document.getElementById("chat-empty-state");
  if (chatHistory.length === 0) {
    if (empty) empty.classList.remove("hidden");
  } else {
    if (empty) empty.classList.add("hidden");
    chatHistory.forEach((m, idx) => appendMsg(m.role === "user" ? "user" : "assistant", m.content, null, idx));
  }
  scrollChatToBottom(true);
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

  const sentAttachments = attachedFiles.slice();
  const textAttachments = sentAttachments.filter((f) => f.content);
  const filePrefix = textAttachments.length
    ? textAttachments.map((f) => `[File: ${f.name}]\n\`\`\`${f.lang || ""}\n${f.content}\n\`\`\``).join("\n\n") + "\n\n"
    : "";
  const mediaNote = sentAttachments
    .filter((f) => !f.content)
    .map((f) => `[Attached ${f.kind || "file"}: ${f.name}]`)
    .join(" ");
  const prompt = (filePrefix + (mediaNote ? mediaNote + "\n" : "") + rawPrompt).trim();

  attachedFiles = [];
  renderAttachments();
  input.value = "";
  syncComposerHeight();

  const userHistoryIdx = chatHistory.length;
  chatAutoScroll = true;
  appendMsg("user", rawPrompt, sentAttachments, userHistoryIdx);
  chatHistory.push({ role: "user", content: prompt });
  const assistantHistoryIdx = chatHistory.length;
  const assistantEl = appendMsg("assistant", "", null, assistantHistoryIdx);
  const assistantWrap = assistantEl.closest(".msg-wrap");

  const controller = new AbortController();
  activeAbortController = controller;
  setStreamingUI(true);

  const payload = {
    messages: chatHistory,
    system_prompt: buildActiveSystemPrompt(),
    max_new_tokens: parseInt(document.getElementById("num-tokens").value, 10) || 2048,
    require_tee: document.getElementById("chk-tee").checked,
    spot_check_rate: document.getElementById("chk-spot").checked ? 0.35 : 0.0,
    temperature: Number.isFinite(parseFloat(document.getElementById("num-temp").value)) ? parseFloat(document.getElementById("num-temp").value) : 0.7,
    top_p: 0.9,
    repetition_penalty: Number.isFinite(parseFloat(document.getElementById("num-rep").value)) ? parseFloat(document.getElementById("num-rep").value) : 1.15,
    tensor_dtype: document.getElementById("sel-dtype").value,
    secret_sharing: (document.getElementById("sel-secret-sharing")?.value || "full") !== "off",
    secret_sharing_mode: document.getElementById("sel-secret-sharing")?.value || "full",
    edge_layers: 2,
    min_shares: 2,
    max_shares: (() => {
      const v = parseInt(document.getElementById("num-max-shares")?.value || "4", 10);
      return Number.isFinite(v) && v >= 2 ? v : null;
    })(),
    relay_privacy: document.getElementById("chk-relay") ? document.getElementById("chk-relay").checked : true,
    strict_privacy: document.getElementById("chk-strict") ? document.getElementById("chk-strict").checked : false,
    speculative_steps: document.getElementById("sel-secret-sharing")?.value === "full" ? 4 : 0,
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
          const ss = ev.secret_sharing;
          const ssModeLbl = ss?.mode === "full" ? "SS-Full" : "SS-Edge";
          const ssTag = ss?.enabled && ss.active_segments > 0
            ? ` · ${ssModeLbl} (${ss.min_shares}..${ss.max_shares || "N"})`
            : (ss?.enabled && ss.degraded_fallback ? ` · ${t("fallback_warn")}` : "");
          document.getElementById("chain-metrics").textContent =
            `${ev.tensor_dtype.toUpperCase()} · ~${ev.estimated_latency_ms} ${t("ms_unit")} · ${ev.priority_tier}${ssTag}`;
        } else if (ev.event === "privacy_warning") {
          const cm = document.getElementById("chain-metrics");
          if (cm && !cm.textContent.includes("⚠")) {
            cm.textContent += ` · ${t("fallback_warn")}`;
          }
        } else if (ev.event === "token") {
          if (typeof ev.full_text === "string") {
            finalAssistantText = ev.full_text;
          } else {
            finalAssistantText += ev.text;
          }
          if (assistantWrap) assistantWrap.dataset.rawText = finalAssistantText;
          assistantEl.innerHTML = renderMarkdownSafe(finalAssistantText);
          bindCodeCopyButtons(assistantEl);
          document.getElementById("chain-metrics").textContent =
            `${ev.tok_per_sec} ${t("toks_unit")} · #${ev.step} · ${ev.hop_elapsed_ms} ${t("ms_unit")}`;
          scrollChatToBottom(false);
        } else if (ev.event === "done") {
          finalAssistantText = ev.full_text || finalAssistantText;
          if (assistantWrap) assistantWrap.dataset.rawText = finalAssistantText;
          assistantEl.innerHTML = renderMarkdownSafe(finalAssistantText);
          bindCodeCopyButtons(assistantEl);
          scrollChatToBottom(false);
        } else if (ev.event === "hot_swap") {
          renderChain(ev.new_hops, true);
          appendMsg("event", isRu()
            ? `Горячая подмена: узел ${ev.failed_node} выпал — переключение на резерв`
            : `Hot-swap failover: peer ${ev.failed_node} dropped — switched to backup`);
        } else if (ev.event === "spot_check") {
          const ok = ev.cosine_similarity >= 0.98;
          const shareSuffix = ev.secret_share ? ` [Share 1/${ev.shares_used} · L${ev.layer_idx}.${ev.proj}]` : "";
          appendMsg(
            ok ? "event" : "danger",
            `Spot-Check${shareSuffix} (${ev.target} vs ${ev.reference}): cos_sim=${ev.cosine_similarity} → ${ev.action}`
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
      } else if (assistantWrap) {
        assistantWrap.remove();
      }
    } else {
      if (!finalAssistantText) {
        if (assistantWrap) assistantWrap.remove();
        if (chatHistory.length > userHistoryIdx && chatHistory[userHistoryIdx]?.role === "user") {
          chatHistory.splice(userHistoryIdx, 1);
        }
        if (input && !input.value && rawPrompt) input.value = rawPrompt;
      }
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

function formatUptimeHuman(sec) {
  const s = Math.max(0, Math.floor(Number(sec) || 0));
  if (s < 60) return `${s}${isRu() ? "с" : "s"}`;
  const m = Math.floor(s / 60);
  const remS = s % 60;
  if (m < 60) return `${m}${isRu() ? "м" : "m"} ${remS}${isRu() ? "с" : "s"}`;
  const h = Math.floor(m / 60);
  return `${h}${isRu() ? "ч" : "h"} ${m % 60}${isRu() ? "м" : "m"}`;
}

let highlightedSeedSpan = null;

function renderSeedPipelineMap(data) {
  const wrap = document.getElementById("seed-pipeline-map");
  if (!wrap) return;
  const seeds = data.seeds || [];
  const activeModel = data.active_model || (data.models || [])[0]?.manifest || null;
  const totalLayers = Math.max(
    Number(activeModel?.num_layers || 0),
    seeds.reduce((mx, s) => Math.max(mx, Number(s.layer_end || 0)), 0)
  );

  if (!seeds.length && totalLayers === 0) {
    wrap.innerHTML = `
      <div class="empty-lobby-card" style="width:100%;padding:20px;">
        <div class="empty-title" style="font-size:14px;">${isRu() ? "Модель ещё не запущена" : "No model running yet"}</div>
        <p class="subtitle">${isRu()
          ? "Когда вы загрузите модель во вкладке «Модели», здесь наглядно отобразится цепочка её частей (слоёв) и все раздающие участники."
          : "Once you load a model in the Models tab, this map will show each model slice and every peer serving it."}</p>
      </div>`;
    return;
  }

  // Group seeds into contiguous visual blocks across [0..totalLayers)
  const boundarySet = new Set([0, totalLayers]);
  seeds.forEach((s) => {
    boundarySet.add(Math.max(0, Number(s.layer_start || 0)));
    boundarySet.add(Math.min(totalLayers, Number(s.layer_end || 0)));
  });
  const cuts = Array.from(boundarySet).filter((x) => x >= 0 && x <= totalLayers).sort((a, b) => a - b);

  const blocks = [];
  for (let i = 0; i < cuts.length - 1; i++) {
    const start = cuts[i];
    const end = cuts[i + 1];
    if (end <= start) continue;
    const holders = seeds.filter((s) => Number(s.layer_start) <= start && Number(s.layer_end) >= end);
    const aliveHolders = holders.filter((s) => s.alive && !s.banned);
    blocks.push({ start, end, holders, aliveHolders });
  }

  const entryHtml = `
    <div class="pipe-endpoint">
      <div class="pipe-endpoint-icon">PC</div>
      <div class="pipe-endpoint-title">${isRu() ? "Ваш ПК" : "Your PC"}</div>
      <div class="pipe-endpoint-sub">${isRu() ? "Запрос и шифрование" : "Prompt & Encrypt"}</div>
    </div>`;

  const exitHtml = `
    <div class="pipe-endpoint">
      <div class="pipe-endpoint-icon">AI</div>
      <div class="pipe-endpoint-title">${isRu() ? "Ваш ПК" : "Your PC"}</div>
      <div class="pipe-endpoint-sub">${isRu() ? "Готовый ответ" : "Final Answer"}</div>
    </div>`;

  const stagesHtml = blocks
    .map((blk, idx) => {
      const aliveCount = blk.aliveHolders.length;
      const isOnlyLocal = blocks.length === 1 && aliveCount === 1 && String(blk.aliveHolders[0]?.url || "").includes("127.0.0.1");
      const stateCls = aliveCount >= 2 || isOnlyLocal ? "safe" : aliveCount === 1 ? "single" : "missing";
      const footText =
        isOnlyLocal
          ? (isRu() ? "Работает на вашем ПК · ждёт друзей для раздачи" : "Running on your PC · invite peers to share load")
          : aliveCount >= 2
          ? (isRu() ? `Защищён резервом · ${aliveCount} онлайн` : `Backed up · ${aliveCount} online`)
          : aliveCount === 1
          ? (isRu() ? "Работает · нужен резерв" : "Active · no backup yet")
          : (isRu() ? "Нет сидов — часть пуста" : "No peers — slice missing");

      const peersHtml = blk.holders.length
        ? blk.holders
            .map((s) => {
              const online = s.alive && !s.banned;
              const isBackup = s.node_id.toLowerCase().includes("backup");
              const isLocal = String(s.url || "").includes("127.0.0.1") || String(s.url || "").includes("localhost");
              const safeLat = Number.isFinite(Number(s.latency_ms)) ? Number(s.latency_ms) : 0;
              const tag = isBackup
                ? (isRu() ? "резерв" : "backup")
                : isLocal
                ? (isRu() ? "ваш ПК" : "this PC")
                : `${safeLat}${t("ms_unit")}`;
              return `
                <div class="pipe-peer-pill ${online ? "" : "offline"}">
                  <span class="pipe-peer-left">
                    <span class="tab-dot ${online ? "online" : ""}"></span>
                    <span class="truncate mono">${escapeHtml(s.node_id)}</span>
                  </span>
                  <span class="muted mono" style="font-size:10px;flex-shrink:0;">${escapeHtml(tag)}</span>
                </div>`;
            })
            .join("")
        : `<div class="muted" style="font-size:11px;padding:6px 2px;">${isRu() ? "Никто не держит эти слои" : "Nobody is holding these layers"}</div>`;

      const spanKey = `${blk.start}-${blk.end}`;
      return `
        <div class="pipe-arrow">→</div>
        <div class="pipe-stage ${stateCls}" data-pipe-span="${spanKey}" title="${isRu() ? "Нажмите, чтобы подсветить эти узлы в таблице" : "Click to highlight matching peers below"}">
          <div class="pipe-stage-head">
            <span class="pipe-stage-title">${isRu() ? `Часть ${idx + 1}` : `Block ${idx + 1}`}</span>
            <span class="pipe-stage-layers mono">${isRu() ? "Слои" : "Layers"} ${blk.start}–${blk.end - 1}</span>
          </div>
          <div class="pipe-stage-peers">${peersHtml}</div>
          <div class="pipe-stage-foot">${escapeHtml(footText)}</div>
        </div>`;
    })
    .join("");

  wrap.innerHTML = `${entryHtml}${stagesHtml}<div class="pipe-arrow">→</div>${exitHtml}`;

  wrap.querySelectorAll("[data-pipe-span]").forEach((card) => {
    card.addEventListener("click", () => {
      const key = card.dataset.pipeSpan;
      highlightedSeedSpan = highlightedSeedSpan === key ? null : key;
      if (lastStatus) renderNodeTable(lastStatus);
    });
  });
}

function renderNodeTable(data) {
  const seeds = data.seeds || [];
  const aliveCount = seeds.filter((s) => s.alive).length;
  const totalSeeds = seeds.length;
  const totalCredits = seeds.reduce((acc, s) => acc + (Number(s.credits) || 0), 0);

  document.getElementById("node-sum-online").textContent = `${aliveCount} / ${totalSeeds}`;
  document.getElementById("node-sum-credits").textContent = `${Math.round(totalCredits)} ${t("cr_unit")}`;
  document.getElementById("node-sum-audits").textContent = String((data.audit_log || []).length);

  renderSeedPipelineMap(data);

  // Show Resume button if all local seeds are offline
  const btnResume = document.getElementById("btn-resume-node");
  const btnLeave = document.getElementById("btn-leave-node");
  if (btnResume && btnLeave && totalSeeds > 0) {
    const allOff = aliveCount === 0;
    btnResume.classList.toggle("hidden", !allOff);
    btnLeave.classList.toggle("hidden", allOff);
  }

  const activeModel = data.active_model || (data.models || [])[0]?.manifest || null;
  const totalLayers = Math.max(
    1,
    Number(activeModel?.num_layers || 0),
    seeds.reduce((mx, s) => Math.max(mx, Number(s.layer_end || 0)), 0)
  );

  const tbody = document.getElementById("seeds-tbody");
  tbody.innerHTML = "";
  if (!seeds.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="muted" style="text-align:center;padding:16px;">${isRu() ? "Активных сидов пока нет — загрузите модель во вкладке «Модели»." : "No active peers yet — load a model in the Models tab."}</td></tr>`;
  } else {
    let hlStart = -1;
    let hlEnd = -1;
    if (highlightedSeedSpan) {
      const parts = highlightedSeedSpan.split("-").map(Number);
      if (parts.length === 2) { hlStart = parts[0]; hlEnd = parts[1]; }
    }

    seeds.forEach((s) => {
      const tr = document.createElement("tr");
      const ls = Number(s.layer_start || 0);
      const le = Number(s.layer_end || 0);
      const isHl = hlStart >= 0 && ls <= hlStart && le >= hlEnd;
      if (isHl) tr.className = "seed-row-highlight";

      const leftPct = Math.max(0, Math.min(100, (ls / totalLayers) * 100));
      const widthPct = Math.max(6, Math.min(100 - leftPct, ((le - ls) / totalLayers) * 100));
      const isBackup = s.node_id.toLowerCase().includes("backup");
      const statusText = s.banned
        ? t("banned")
        : s.alive
        ? (isBackup ? (isRu() ? "Резерв (онлайн)" : "Backup (online)") : (isRu() ? "Раздаёт" : "Serving"))
        : (isRu() ? "Офлайн" : "Offline");
      const statusCls = s.banned || !s.alive ? "status-bad" : "status-ok";
      const ping = Number(s.latency_ms || 0);
      const pingCls = ping <= 50 ? "ping-good" : ping <= 150 ? "ping-mid" : "ping-bad";

      const isLocal = String(s.url || "").includes("127.0.0.1") || String(s.url || "").includes("localhost");
      tr.innerHTML = `
        <td><strong>${escapeHtml(s.node_id)}</strong>${isLocal ? ` <span class="badge accent">${isRu() ? "Ваш ПК" : "This PC"}</span>` : ""}${s.tee_enabled ? ' <span class="badge">TEE</span>' : ""}</td>
        <td>
          <div class="seed-span-wrap">
            <div class="seed-span-track" title="${isRu() ? "Слои" : "Layers"} ${ls}–${Math.max(ls, le - 1)} ${isRu() ? "из" : "of"} ${totalLayers}">
              <div class="seed-span-fill ${s.alive && !s.banned ? "online" : "offline"}" style="left:${leftPct}%;width:${widthPct}%;"></div>
            </div>
            <span class="mono muted" style="font-size:10.5px;">${isRu() ? "Слои" : "Layers"} ${ls}–${Math.max(ls, le - 1)} (${Math.round(((le - ls) / totalLayers) * 100)}%)</span>
          </div>
        </td>
        <td class="mono ${pingCls}">${escapeHtml(ping)} ${escapeHtml(t("ms_unit"))}</td>
        <td class="mono">${escapeHtml(formatUptimeHuman(s.uptime_sec))} (${escapeHtml(Number(s.uptime_multiplier || 1))}x)</td>
        <td class="mono">${escapeHtml(Number(s.credits || 0))} ${escapeHtml(t("cr_unit"))}</td>
        <td class="${statusCls}"><strong>${escapeHtml(statusText)}</strong></td>
      `;
      tbody.appendChild(tr);
    });
  }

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
          `<div class="audit-item"><strong>${escapeHtml(a.target)}</strong> vs ${escapeHtml(a.reference)} (${escapeHtml(a.layers)}) → cos=${escapeHtml(Number(a.cosine_similarity ?? 0))} [${escapeHtml(a.action)}]</div>`
      )
      .join("");
  }
}

let dismissedOfflineKey = "";
let dismissedLoadingErrKey = "";
let prevLoadingStatus = "";
let prevActiveModelName = "";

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

    // Loading progress banner (click to toggle live logs; dismissible on error)
    const loadBanner = document.getElementById("loading-banner");
    const btnDismissLoad = document.getElementById("btn-dismiss-loading");
    const btnCancelLoad = document.getElementById("btn-cancel-loading");
    const logsPre = document.getElementById("loading-logs-pre");
    const logsChip = document.getElementById("loading-logs-chip");
    const logsPanel = document.getElementById("loading-logs-panel");
    const loadLogs = Array.isArray(data.loading?.logs) ? data.loading.logs : [];
    if (logsPre) {
      const nextLogTxt =
        loadLogs.length > 0
          ? loadLogs.join("\n")
          : (data.loading?.message || (isRu() ? "Ожидание логов загрузки..." : "Waiting for loading logs..."));
      if (logsPre.textContent !== nextLogTxt) {
        logsPre.textContent = nextLogTxt;
        logsPre.scrollTop = logsPre.scrollHeight;
      }
    }
    if (logsChip && logsPanel) {
      const open = !logsPanel.classList.contains("hidden");
      logsChip.textContent = isRu() ? (open ? "Логи ▴" : "Логи ▾") : (open ? "Logs ▴" : "Logs ▾");
    }
    if (btnCancelLoad) {
      btnCancelLoad.textContent = isRu() ? "Отмена" : "Cancel";
    }
    if (data.loading && data.loading.status === "loading") {
      dismissedLoadingErrKey = "";
      loadBanner.classList.remove("hidden");
      if (btnDismissLoad) btnDismissLoad.classList.add("hidden");
      if (btnCancelLoad) btnCancelLoad.classList.remove("hidden");
      document.getElementById("loading-banner-text").textContent = data.loading.message || "Loading model...";
      const pct = Math.max(0, Math.min(100, Number(data.loading.progress || 0)));
      document.getElementById("loading-banner-pct").textContent = `${pct}%`;
      document.getElementById("loading-bar-fill").style.width = `${pct}%`;
    } else if (data.loading && data.loading.status === "error") {
      const errKey = String(data.loading.error || data.loading.message || "err");
      if (btnCancelLoad) btnCancelLoad.classList.add("hidden");
      if (dismissedLoadingErrKey !== errKey) {
        loadBanner.classList.remove("hidden");
        if (btnDismissLoad) btnDismissLoad.classList.remove("hidden");
        document.getElementById("loading-banner-text").textContent = data.loading.message || data.loading.error;
        document.getElementById("loading-banner-pct").textContent = "ERR";
        document.getElementById("loading-bar-fill").style.width = "100%";
      }
    } else {
      if (btnCancelLoad) btnCancelLoad.classList.add("hidden");
      loadBanner.classList.add("hidden");
    }

    const srv = data.active_server || { name: "Main Swarm", tracker_url: "" };
    const sbNetName = document.getElementById("sb-net-name");
    if (sbNetName) sbNetName.textContent = srv.name;

    const seedAlive = (data.seeds || []).filter((s) => s.alive).length;
    const seedTotal = (data.seeds || []).length;
    const aliveCount = seedTotal > 0 ? seedAlive : Number(data.server_info?.online_seeds || 0);
    const totalSeeds = seedTotal > 0 ? seedTotal : Number(data.server_info?.total_seeds || 0);
    document.getElementById("server-meta").textContent = data.online
      ? `${aliveCount} ${t("online")} · ${srv.tracker_url.replace(/^https?:\/\//, "")}`
      : `${t("offline")} · ${srv.tracker_url.replace(/^https?:\/\//, "")}`;
    document.getElementById("badge-seeds-online").textContent = `${aliveCount}/${totalSeeds}`;
    const appVer = `v${data.version || "1.1.5"}`;
    document.getElementById("mode-badge").textContent = appVer;
    const brandChip = document.querySelector(".brand-chip");
    if (brandChip) brandChip.title = `Strata ${appVer}`;
    const updCur = document.getElementById("upd-current-ver");
    if (updCur) updCur.textContent = appVer;
    if (data.update) renderUpdateUI(data.update);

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
    const curLoadSt = data.loading?.status || "idle";
    const curActName = data.active_model?.name || "";
    const stateChanged = curLoadSt !== prevLoadingStatus || curActName !== prevActiveModelName;
    prevLoadingStatus = curLoadSt;
    prevActiveModelName = curActName;
    if (stateChanged) {
      refreshModelCatalog();
      if (activeModelSearchQuery && modelHfResults.length > 0) {
        renderModelCardsInto(document.getElementById("model-hf-grid"), modelHfResults);
      }
    } else if (modelCatalogCache.length > 0 && !activeModelSearchQuery) {
      renderModelCatalog();
    }
  } catch (_) {}
}

// ============================================================
// HARDWARE MONITOR (GPU / CPU / RAM) & RESOURCE LIMITS (VRAM / RAM / CPU)
// ============================================================

function renderHardwareCardsHtml(hw) {
  if (!hw) return "";
  const cpu = hw.cpu || {};
  const ram = hw.ram || {};
  const gpu = hw.primary_gpu || null;
  const lim = hw.limits || {};
  const gb = t("gb_unit");

  // 1. GPU / VRAM card
  const gpuName = gpu ? gpu.name : (isRu() ? "Дискретная GPU не найдена" : "No discrete GPU detected");
  const vramTotal = gpu ? Number(gpu.total_vram_gb || 0) : 0;
  const vramUsed = gpu && gpu.used_vram_gb !== null && gpu.used_vram_gb !== undefined ? Number(gpu.used_vram_gb) : null;
  const vramPct = vramTotal > 0 && vramUsed !== null ? Math.min(100, Math.round((vramUsed / vramTotal) * 100)) : 0;
  const vramLimPct = vramTotal > 0 ? Math.min(100, Math.round(((lim.vram_limit_gb || 0) / vramTotal) * 100)) : 0;
  const gpuTag = gpu
    ? (hw.cuda_available ? "CUDA" : (gpu.vendor || "GPU"))
    : "CPU";
  const gpuStatsLeft = vramTotal > 0
    ? (vramUsed !== null
      ? `${isRu() ? "Занято" : "Used"} ${vramUsed.toFixed(1)} / ${vramTotal.toFixed(1)} ${gb}`
      : `${isRu() ? "Всего" : "Total"} ${vramTotal.toFixed(1)} ${gb}`)
    : (isRu() ? "Нет VRAM" : "No VRAM");
  const gpuStatsRight = gpu && gpu.utilization_pct !== null && gpu.utilization_pct !== undefined
    ? `${Math.round(gpu.utilization_pct)}%`
    : (vramTotal > 0 ? `${isRu() ? "Лимит" : "Limit"} ${lim.vram_limit_gb ?? 0} ${gb}` : "");

  // 2. RAM card
  const ramTotal = Number(ram.total_gb || 0);
  const ramUsed = Number(ram.used_gb || 0);
  const ramPct = ramTotal > 0 ? Math.min(100, Math.round((ramUsed / ramTotal) * 100)) : 0;
  const ramLimPct = ramTotal > 0 ? Math.min(100, Math.round(((lim.ram_limit_gb || 0) / ramTotal) * 100)) : 0;
  const procRam = Number(ram.process_gb || 0);
  const ramName = `${ramTotal.toFixed(1)} ${gb} RAM${procRam > 0 ? ` · Strata ${procRam.toFixed(2)} ${gb}` : ""}`;

  // 3. CPU card
  const cpuName = cpu.name || "CPU";
  const cpuCores = Number(cpu.logical_cores || 1);
  const cpuUsage = Number(cpu.usage_pct || 0);
  const cpuThreads = Number(lim.cpu_threads || cpu.torch_threads || 1);
  const cpuLimPct = Math.min(100, Math.round((cpuThreads / cpuCores) * 100));

  return `
    <div class="hw-meter-card">
      <div class="hw-meter-top">
        <span class="hw-meter-label">GPU · VRAM</span>
        <span class="badge ${hw.cuda_available ? "accent" : ""}">${escapeHtml(gpuTag)}</span>
      </div>
      <div class="hw-meter-name" title="${escapeHtml(gpuName)}">${escapeHtml(gpuName)}</div>
      <div class="hw-bar-track">
        <div class="hw-bar-used" style="width:${vramPct}%"></div>
        ${vramTotal > 0 ? `<div class="hw-bar-limit-marker" style="left:${vramLimPct}%" title="Limit: ${lim.vram_limit_gb} GB"></div>` : ""}
      </div>
      <div class="hw-meter-stats mono">
        <span>${escapeHtml(gpuStatsLeft)}</span>
        <span>${escapeHtml(gpuStatsRight)}</span>
      </div>
    </div>

    <div class="hw-meter-card">
      <div class="hw-meter-top">
        <span class="hw-meter-label">RAM</span>
        <span class="badge">${ramPct}%</span>
      </div>
      <div class="hw-meter-name" title="${escapeHtml(ramName)}">${escapeHtml(ramName)}</div>
      <div class="hw-bar-track">
        <div class="hw-bar-used ram" style="width:${ramPct}%"></div>
        <div class="hw-bar-limit-marker" style="left:${ramLimPct}%" title="Limit: ${lim.ram_limit_gb} GB"></div>
      </div>
      <div class="hw-meter-stats mono">
        <span>${isRu() ? "Занято" : "Used"} ${ramUsed.toFixed(1)} / ${ramTotal.toFixed(1)} ${gb}</span>
        <span>${isRu() ? "Лимит" : "Limit"} ${lim.ram_limit_gb ?? 0} ${gb}</span>
      </div>
    </div>

    <div class="hw-meter-card">
      <div class="hw-meter-top">
        <span class="hw-meter-label">CPU</span>
        <span class="badge">${cpuCores}T</span>
      </div>
      <div class="hw-meter-name" title="${escapeHtml(cpuName)}">${escapeHtml(cpuName)}</div>
      <div class="hw-bar-track">
        <div class="hw-bar-used cpu" style="width:${Math.min(100, Math.round(cpuUsage))}%"></div>
        <div class="hw-bar-limit-marker" style="left:${cpuLimPct}%" title="Threads: ${cpuThreads}"></div>
      </div>
      <div class="hw-meter-stats mono">
        <span>${isRu() ? "Загрузка" : "Load"} ${cpuUsage.toFixed(1)}%</span>
        <span>Strata: ${cpuThreads}/${cpuCores}</span>
      </div>
    </div>`;
}

function syncHardwareUI(hw, forceSliders = false) {
  if (!hw) return;
  const gb = t("gb_unit");
  const cpu = hw.cpu || {};
  const ram = hw.ram || {};
  const gpu = hw.primary_gpu || null;
  const lim = hw.limits || {};

  const cardsHtml = renderHardwareCardsHtml(hw);
  const nodeCards = document.getElementById("node-hw-cards");
  const setCards = document.getElementById("set-hw-cards");
  if (nodeCards) nodeCards.innerHTML = cardsHtml;
  if (setCards) setCards.innerHTML = cardsHtml;

  // Sidebar compact hardware line
  const sbHw = document.getElementById("sb-hw-text");
  if (sbHw) {
    const gpuPart = gpu && gpu.total_vram_gb > 0
      ? (gpu.used_vram_gb !== null && gpu.used_vram_gb !== undefined
        ? `GPU ${Number(gpu.used_vram_gb).toFixed(1)}/${Number(gpu.total_vram_gb).toFixed(0)}G`
        : `GPU ${Number(gpu.total_vram_gb).toFixed(0)}G`)
      : "GPU —";
    const ramPart = `RAM ${Number(ram.used_gb || 0).toFixed(1)}/${Number(ram.total_gb || 0).toFixed(0)}G`;
    const cpuPart = `CPU ${Math.round(cpu.usage_pct || 0)}%`;
    sbHw.textContent = `${gpuPart} · ${ramPart} · ${cpuPart}`;
  }

  // Configure real hardware ranges for sliders
  const maxVram = gpu && gpu.total_vram_gb > 0 ? Math.max(0.5, Number(gpu.total_vram_gb)) : 0;
  const maxRam = Math.max(2, Math.floor(Number(ram.total_gb || 8) * 2) / 2);
  const maxCpu = Math.max(1, Number(cpu.logical_cores || 4));

  const setRange = (el, min, max, step, val, disabled = false) => {
    if (!el) return;
    el.min = String(min);
    el.max = String(max);
    el.step = String(step);
    el.disabled = disabled;
    if (forceSliders || !hwUserDirty) {
      el.value = String(val);
    }
  };

  setRange(document.getElementById("rng-node-vram"), 0, maxVram || 0, 0.5, lim.vram_limit_gb ?? 0, maxVram === 0);
  setRange(document.getElementById("rng-node-ram"), 1, maxRam, 0.5, lim.ram_limit_gb ?? Math.min(8, maxRam));
  setRange(document.getElementById("rng-node-cpu"), 1, maxCpu, 1, lim.cpu_threads ?? Math.max(1, Math.floor(maxCpu * 0.75)));
  setRange(document.getElementById("rng-power"), 5, 100, 5, lim.power_limit_pct ?? 50);

  setRange(document.getElementById("set-vram"), 0, maxVram || 0, 0.5, lim.vram_limit_gb ?? 0, maxVram === 0);
  setRange(document.getElementById("set-ram"), 1, maxRam, 0.5, lim.ram_limit_gb ?? Math.min(8, maxRam));
  setRange(document.getElementById("set-cpu"), 1, maxCpu, 1, lim.cpu_threads ?? Math.max(1, Math.floor(maxCpu * 0.75)));

  if (forceSliders || !hwUserDirty) {
    const vVal = Number(document.getElementById("rng-node-vram")?.value || 0);
    const rVal = Number(document.getElementById("rng-node-ram")?.value || 8);
    const cVal = Number(document.getElementById("rng-node-cpu")?.value || 4);
    const pVal = Number(document.getElementById("rng-power")?.value || 50);

    const lblNodeVram = document.getElementById("lbl-node-vram");
    if (lblNodeVram) lblNodeVram.textContent = maxVram > 0 ? `${vVal} / ${maxVram} ${gb}` : (isRu() ? "Нет GPU" : "No GPU");
    const lblNodeRam = document.getElementById("lbl-node-ram");
    if (lblNodeRam) lblNodeRam.textContent = `${rVal} / ${maxRam} ${gb}`;
    const lblNodeCpu = document.getElementById("lbl-node-cpu");
    if (lblNodeCpu) lblNodeCpu.textContent = `${cVal} / ${maxCpu}`;
    const lblPow = document.getElementById("lbl-power");
    if (lblPow) lblPow.textContent = `${pVal}%`;

    const setVramVal = document.getElementById("set-vram-val");
    if (setVramVal) setVramVal.textContent = maxVram > 0 ? `${vVal} ${gb}` : "0";
    const setRamVal = document.getElementById("set-ram-val");
    if (setRamVal) setRamVal.textContent = `${rVal} ${gb}`;
    const setCpuVal = document.getElementById("set-cpu-val");
    if (setCpuVal) setCpuVal.textContent = `${cVal}/${maxCpu}`;
  }

  const hintVram = document.getElementById("hint-node-vram");
  if (hintVram) {
    hintVram.textContent = gpu
      ? `${gpu.name}${gpu.used_vram_gb !== null && gpu.used_vram_gb !== undefined ? ` · ${isRu() ? "занято" : "used"} ${gpu.used_vram_gb} ${gb}` : ""}`
      : (isRu() ? "Видеокарта не обнаружена" : "No GPU detected");
  }
  const hintRam = document.getElementById("hint-node-ram");
  if (hintRam) {
    hintRam.textContent = `${isRu() ? "Занято системой" : "System used"}: ${ram.used_gb} ${gb} · ${isRu() ? "Свободно" : "Free"}: ${ram.free_gb} ${gb}`;
  }
  const hintCpu = document.getElementById("hint-node-cpu");
  if (hintCpu) {
    hintCpu.textContent = `${cpu.name || "CPU"} · ${isRu() ? "активно потоков PyTorch" : "active PyTorch threads"}: ${cpu.torch_threads || 1}`;
  }
}

async function refreshHardware(force = false, forceSliders = false) {
  try {
    const r = await fetch(`/api/system/hardware${force ? "?refresh=true" : ""}`);
    if (!r.ok) return null;
    const hw = await r.json();
    lastHardware = hw;
    syncHardwareUI(hw, forceSliders);
    return hw;
  } catch (_) {
    return null;
  }
}

async function saveHardwareResourceLimits(payload) {
  const resp = await fetch("/api/system/resources", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) throw new Error(await resp.text());
  const data = await resp.json();
  hwUserDirty = false;
  lastHardware = { ...data.hardware, limits: data.limits };
  syncHardwareUI(lastHardware, true);
  return data;
}

document.getElementById("rng-node-vram")?.addEventListener("input", (e) => {
  hwUserDirty = true;
  const max = e.target.max || "0";
  document.getElementById("lbl-node-vram").textContent = `${e.target.value} / ${max} ${t("gb_unit")}`;
});
document.getElementById("rng-node-ram")?.addEventListener("input", (e) => {
  hwUserDirty = true;
  const max = e.target.max || "8";
  document.getElementById("lbl-node-ram").textContent = `${e.target.value} / ${max} ${t("gb_unit")}`;
});
document.getElementById("rng-node-cpu")?.addEventListener("input", (e) => {
  hwUserDirty = true;
  const max = e.target.max || "4";
  document.getElementById("lbl-node-cpu").textContent = `${e.target.value} / ${max}`;
});
document.getElementById("rng-power")?.addEventListener("input", (e) => {
  hwUserDirty = true;
  document.getElementById("lbl-power").textContent = `${e.target.value}%`;
});

document.getElementById("btn-hw-refresh-node")?.addEventListener("click", () => refreshHardware(true, false));
document.getElementById("btn-hw-refresh-set")?.addEventListener("click", () => refreshHardware(true, false));

document.getElementById("sb-hw-mini")?.addEventListener("click", async () => {
  await refreshHardware(true, true);
  populateSettingsModal();
  openModal("modal-settings");
  document.querySelector('[data-settings-sec="resources"]')?.click();
});

// Token presets & live input sync in chat drawer
document.querySelectorAll("[data-tok-preset]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const val = parseInt(btn.dataset.tokPreset, 10) || 2048;
    const numTok = document.getElementById("num-tokens");
    if (numTok) numTok.value = val;
    appSettings.maxTokens = val;
    saveSettings();
    syncTokenPresetButtons(val);
  });
});

document.getElementById("num-tokens")?.addEventListener("change", (e) => {
  const val = Math.max(64, Math.min(8192, parseInt(e.target.value, 10) || 2048));
  e.target.value = val;
  appSettings.maxTokens = val;
  saveSettings();
  syncTokenPresetButtons(val);
});

document.getElementById("btn-apply-limits").addEventListener("click", async () => {
  const vram = parseFloat(document.getElementById("rng-node-vram")?.value || "0");
  const ram = parseFloat(document.getElementById("rng-node-ram")?.value || "8");
  const cpu = parseInt(document.getElementById("rng-node-cpu")?.value || "4", 10);
  const power = parseInt(document.getElementById("rng-power")?.value || "50", 10);
  try {
    await saveHardwareResourceLimits({
      vram_limit_gb: vram,
      ram_limit_gb: ram,
      cpu_threads: cpu,
      power_limit_pct: power,
    });
    for (const s of lastStatus?.seeds || []) {
      await fetch("/api/seed/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: s.url, power_limit_pct: power }),
      });
    }
    showToast(
      isRu()
        ? `Применено: VRAM ${vram} ГБ · RAM ${ram} ГБ · CPU ${cpu} пот.`
        : `Applied: VRAM ${vram} GB · RAM ${ram} GB · CPU ${cpu}T`
    );
    refreshStatus();
  } catch (err) {
    showToast(err.message || String(err));
  }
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

document.getElementById("btn-open-settings").addEventListener("click", async () => {
  await refreshHardware(true, true);
  populateSettingsModal();
  refreshCacheStats();
  openModal("modal-settings");
});

document.querySelectorAll(".settings-nav-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const sec = btn.dataset.settingsSec;
    document.querySelectorAll(".settings-nav-btn").forEach((b) => b.classList.toggle("active", b === btn));
    document.querySelectorAll(".settings-section").forEach((s) => s.classList.toggle("active", s.id === `set-sec-${sec}`));
    if (sec === "resources") refreshHardware(true, false);
  });
});

document.getElementById("set-vram")?.addEventListener("input", (e) => {
  hwUserDirty = true;
  document.getElementById("set-vram-val").textContent = `${e.target.value} ${t("gb_unit")}`;
});
document.getElementById("set-ram")?.addEventListener("input", (e) => {
  hwUserDirty = true;
  document.getElementById("set-ram-val").textContent = `${e.target.value} ${t("gb_unit")}`;
});
document.getElementById("set-cpu")?.addEventListener("input", (e) => {
  hwUserDirty = true;
  const max = e.target.max || "";
  document.getElementById("set-cpu-val").textContent = max ? `${e.target.value}/${max}` : `${e.target.value}`;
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

document.getElementById("btn-save-settings").addEventListener("click", async () => {
  const vramGb = parseFloat(document.getElementById("set-vram")?.value || "0");
  const ramGb = parseFloat(document.getElementById("set-ram")?.value || "8");
  const cpuThreads = parseInt(document.getElementById("set-cpu")?.value || "4", 10);
  const device = document.getElementById("set-device").value;
  appSettings = {
    ...appSettings,
    lang: document.getElementById("set-lang").value || "en",
    nickname: document.getElementById("set-nickname").value.trim() || "@you",
    device,
    vramGb,
    ramGb,
    cpuThreads,
    autoSlice: document.getElementById("set-auto-slice").checked,
    rotateChain: document.getElementById("set-rotate-chain").checked,
    defaultTee: document.getElementById("set-default-tee").checked,
    dtype: document.getElementById("set-dtype").value,
    temp: Number.isFinite(parseFloat(document.getElementById("set-temp").value)) ? parseFloat(document.getElementById("set-temp").value) : 0.7,
    rep: Number.isFinite(parseFloat(document.getElementById("set-rep").value)) ? parseFloat(document.getElementById("set-rep").value) : 1.15,
    maxTokens: parseInt(document.getElementById("set-max-tokens").value, 10) || 2048,
    dht: document.getElementById("set-dht").checked,
    askDeleteWeights: !!document.getElementById("set-ask-delete-weights")?.checked,
    autoUpdateCheck: !!document.getElementById("set-auto-update")?.checked,
  };
  saveSettings();
  try {
    await saveHardwareResourceLimits({
      device,
      vram_limit_gb: vramGb,
      ram_limit_gb: ramGb,
      cpu_threads: cpuThreads,
    });
  } catch (_) {}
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
  { id: "auto", labelEn: "Auto", labelRu: "Авто", descEn: "Read workspace files & assist automatically.", descRu: "Чтение файлов проекта и помощь в коде.", icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/></svg>' },
  { id: "readonly", labelEn: "Read-only", labelRu: "Только чтение", badge: "Default", descEn: "Chat without modifying workspace files.", descRu: "Только чат без изменения файлов.", icon: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>' },
];

async function syncPermissionModeToServer(mode) {
  try {
    await fetch("/api/workspace/permissions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: mode || "readonly" }),
    });
  } catch (_) {}
}

function renderPermissions() {
  const curId = appSettings.permissionMode || "readonly";
  const cur = PERM_MODES.find((m) => m.id === curId) || PERM_MODES[2];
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
      syncPermissionModeToServer(appSettings.permissionMode);
      renderPermissions();
      if (wsCurrentFile) applyWorkspaceViewMode(wsViewMode);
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
// GITHUB RELEASES AUTO-UPDATER
// ============================================================

let dismissedUpdateVersion = "";

function renderUpdateUI(u) {
  if (!u) return;
  const banner = document.getElementById("update-banner");
  const bannerText = document.getElementById("update-banner-text");
  const bannerLink = document.getElementById("update-banner-link");
  const btnNow = document.getElementById("btn-update-now");
  const barWrap = document.getElementById("update-bar-wrap");
  const barFill = document.getElementById("update-bar-fill");

  const statusText = document.getElementById("upd-status-text");
  const btnSettingsInstall = document.getElementById("btn-install-update-settings");
  const btnSettingsCheck = document.getElementById("btn-check-update");
  const updTitle = document.getElementById("upd-box-title");
  const updAutoLbl = document.getElementById("upd-auto-label");

  if (updTitle) updTitle.textContent = isRu() ? "Обновления приложения (GitHub Releases)" : "App Updates (GitHub Releases)";
  if (updAutoLbl) updAutoLbl.textContent = isRu() ? "Автоматически проверять обновления при запуске" : "Automatically check for updates on startup";
  if (btnSettingsCheck) btnSettingsCheck.textContent = isRu() ? "Проверить обновления" : "Check for updates";

  const st = u.status || "idle";
  const latest = u.latest_version || u.current_version || "1.1.5";
  const cur = u.current_version || "1.1.5";

  if (statusText) {
    if (st === "checking") {
      statusText.textContent = isRu() ? "Проверяю новые релизы на GitHub..." : "Checking GitHub Releases...";
    } else if (st === "available") {
      statusText.textContent = isRu()
        ? `Доступна новая версия v${latest} (у вас v${cur}). Установщик будет проверен по SHA-256.`
        : `Strata v${latest} is available (current v${cur}). Installer will be SHA-256 verified.`;
    } else if (st === "downloading") {
      statusText.textContent = isRu()
        ? `Скачивание обновления v${latest}... ${u.progress || 0}%`
        : `Downloading update v${latest}... ${u.progress || 0}%`;
    } else if (st === "installing") {
      statusText.textContent = isRu()
        ? `Установщик v${latest} запущен${u.sha256_verified ? " (SHA-256 подтверждён)" : ""}.`
        : `Installer v${latest} launched${u.sha256_verified ? " (SHA-256 verified)" : ""}.`;
    } else if (st === "up_to_date") {
      statusText.textContent = isRu()
        ? `Установлена актуальная версия Strata v${cur}.`
        : `You are running the latest version (Strata v${cur}).`;
    } else if (st === "error") {
      statusText.textContent = isRu() ? `Ошибка обновления: ${u.error || ""}` : `Update error: ${u.error || ""}`;
    }
  }

  if (btnSettingsInstall) {
    const canInstall = (u.update_available || st === "available") && st !== "downloading" && st !== "installing";
    btnSettingsInstall.classList.toggle("hidden", !canInstall);
    btnSettingsInstall.textContent = isRu() ? `Установить v${latest}` : `Install v${latest}`;
  }

  if (!banner) return;
  const shouldShow =
    (u.update_available && dismissedUpdateVersion !== latest) ||
    st === "downloading" ||
    st === "installing" ||
    (st === "error" && dismissedUpdateVersion !== `err:${u.error || latest}`);

  banner.classList.toggle("hidden", !shouldShow);
  if (!shouldShow) return;

  if (bannerLink && u.release_url) {
    bannerLink.href = safeExternalUrl(u.release_url);
    bannerLink.textContent = isRu() ? "Что нового" : "Release notes";
  }

  if (st === "error") {
    if (bannerText) {
      bannerText.textContent = isRu()
        ? `Ошибка автообновления: ${u.error || "неизвестная ошибка"}`
        : `Auto-update failed: ${u.error || "unknown error"}`;
    }
    if (btnNow) {
      btnNow.disabled = false;
      btnNow.textContent = isRu() ? "Повторить" : "Retry";
    }
    if (barWrap) barWrap.classList.add("hidden");
  } else if (st === "downloading") {
    if (bannerText) {
      bannerText.textContent = isRu()
        ? `Скачивание Strata v${latest}... ${u.progress || 0}%`
        : `Downloading Strata v${latest}... ${u.progress || 0}%`;
    }
    if (btnNow) {
      btnNow.disabled = true;
      btnNow.textContent = `${u.progress || 0}%`;
    }
    if (barWrap) barWrap.classList.remove("hidden");
    if (barFill) barFill.style.width = `${Math.max(5, u.progress || 0)}%`;
  } else if (st === "installing") {
    const verBadges = [u.sha256_verified ? "SHA-256 OK" : "", u.sigstore_verified ? "Sigstore OK" : ""].filter(Boolean).join(" · ");
    if (bannerText) {
      bannerText.textContent = isRu()
        ? `Запущен установщик Strata v${latest}${verBadges ? " · " + verBadges : ""}`
        : `Launching Strata v${latest} installer${verBadges ? " · " + verBadges : ""}`;
    }
    if (btnNow) {
      btnNow.disabled = true;
      btnNow.textContent = isRu() ? "Установка..." : "Installing...";
    }
    if (barWrap) barWrap.classList.remove("hidden");
    if (barFill) barFill.style.width = "100%";
  } else {
    if (bannerText) {
      bannerText.textContent = isRu()
        ? `Доступно обновление Strata v${latest} (текущая v${cur})`
        : `Strata v${latest} is available (current v${cur})`;
    }
    if (btnNow) {
      btnNow.disabled = false;
      btnNow.textContent = isRu() ? "Обновить сейчас" : "Update now";
    }
    if (barWrap) barWrap.classList.add("hidden");
  }
}

async function checkForUpdates(silent = false) {
  try {
    const resp = await fetch("/api/update/check", { method: "POST" });
    const data = await resp.json();
    renderUpdateUI(data);
    if (!silent) {
      if (data.update_available) {
        dismissedUpdateVersion = "";
        renderUpdateUI(data);
        showToast(isRu() ? `Доступна Strata v${data.latest_version}` : `Strata v${data.latest_version} available`);
      } else if (data.error) {
        showToast(isRu() ? `Не удалось проверить обновления` : `Update check failed`);
      } else {
        showToast(isRu() ? `Установлена последняя версия v${data.current_version}` : `Already up to date (v${data.current_version})`);
      }
    }
  } catch (_) {
    if (!silent) showToast(isRu() ? "Ошибка проверки обновлений" : "Update check failed");
  }
}

async function installAvailableUpdate() {
  try {
    const resp = await fetch("/api/update/install", { method: "POST" });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || "Update install failed");
    renderUpdateUI(data);
    showToast(isRu() ? "Скачиваю обновление с GitHub..." : "Downloading update from GitHub...");
  } catch (err) {
    showToast(err.message || String(err));
  }
}

document.getElementById("btn-update-now")?.addEventListener("click", () => installAvailableUpdate());
document.getElementById("btn-install-update-settings")?.addEventListener("click", () => installAvailableUpdate());
document.getElementById("btn-check-update")?.addEventListener("click", () => checkForUpdates(false));
document.getElementById("btn-dismiss-update")?.addEventListener("click", () => {
  const u = lastStatus?.update;
  dismissedUpdateVersion = u?.status === "error" ? `err:${u.error || u.latest_version || "dismissed"}` : (u?.latest_version || "dismissed");
  document.getElementById("update-banner")?.classList.add("hidden");
});

// Toggle live loading logs on clicking the loading bar
document.getElementById("loading-banner-top")?.addEventListener("click", (e) => {
  if (e.target.closest("button")) return;
  const panel = document.getElementById("loading-logs-panel");
  const chip = document.getElementById("loading-logs-chip");
  if (!panel) return;
  panel.classList.toggle("hidden");
  const open = !panel.classList.contains("hidden");
  if (chip) chip.textContent = isRu() ? (open ? "Логи ▴" : "Логи ▾") : (open ? "Logs ▴" : "Logs ▾");
  const pre = document.getElementById("loading-logs-pre");
  if (open && pre) pre.scrollTop = pre.scrollHeight;
});

document.getElementById("btn-cancel-loading")?.addEventListener("click", (e) => {
  e.stopPropagation();
  unloadModelFromWork(null, lastStatus?.loading?.model_name || null);
});

document.getElementById("btn-copy-load-logs")?.addEventListener("click", (e) => {
  e.stopPropagation();
  const txt = document.getElementById("loading-logs-pre")?.textContent || "";
  if (txt) {
    navigator.clipboard.writeText(txt).then(() => showToast(t("copied")));
  }
});

// ============================================================
// BOOT
// ============================================================

applySettingsToUI();
applyLanguage();
syncPermissionModeToServer(appSettings.permissionMode || "readonly");
renderProjectsAndThreads();
loadActiveThreadToChat();
refreshInstalledSkills();
refreshModelCatalog();
refreshHardware(true, true);
refreshStatus();
setInterval(refreshStatus, 2500);
setInterval(() => refreshHardware(false, false), 4000);
if (appSettings.autoUpdateCheck !== false) {
  setTimeout(() => checkForUpdates(true), 2500);
}
