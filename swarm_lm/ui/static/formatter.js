/* Strata Rich Text Formatter (XSS-safe Markdown, offline syntax highlighting, links, file chips & CSV/file preview) */
(function () {
  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatBytes(bytes) {
    const b = Number(bytes) || 0;
    if (b < 1024) return `${b} B`;
    if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
    if (b < 1024 * 1024 * 1024) return `${(b / (1024 * 1024)).toFixed(2)} MB`;
    return `${(b / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  }

  const IMAGE_EXTS = new Set(["png", "jpg", "jpeg", "webp", "gif", "svg", "ico", "bmp", "avif"]);
  const EXT_TO_LANG = {
    py: "python",
    js: "javascript",
    mjs: "javascript",
    cjs: "javascript",
    jsx: "javascript",
    ts: "typescript",
    tsx: "typescript",
    html: "html",
    htm: "html",
    xml: "xml",
    svg: "xml",
    css: "css",
    scss: "css",
    json: "json",
    md: "markdown",
    mdx: "markdown",
    cs: "csharp",
    c: "c",
    h: "c",
    cpp: "cpp",
    hpp: "cpp",
    rs: "rust",
    go: "go",
    java: "java",
    sh: "bash",
    bash: "bash",
    zsh: "bash",
    ps1: "powershell",
    yml: "yaml",
    yaml: "yaml",
    toml: "toml",
    sql: "sql",
    csv: "csv",
    tsv: "csv",
    txt: "text",
    ini: "ini",
    iss: "ini",
    env: "bash",
    pdf: "pdf",
  };

  function detectFileMeta(filename, mime = "") {
    const name = String(filename || "file");
    const ext = name.includes(".") ? name.split(".").pop().toLowerCase() : "";
    const lowMime = String(mime || "").toLowerCase();
    if (IMAGE_EXTS.has(ext) || lowMime.startsWith("image/")) {
      return { kind: "image", lang: ext || "image", badge: ext ? ext.toUpperCase() : "IMG", ext };
    }
    if (ext === "pdf" || lowMime === "application/pdf") {
      return { kind: "pdf", lang: "pdf", badge: "PDF", ext };
    }
    if (ext === "md" || ext === "mdx") {
      return { kind: "markdown", lang: "markdown", badge: "MD", ext };
    }
    if (ext === "html" || ext === "htm") {
      return { kind: "html", lang: "html", badge: "HTML", ext };
    }
    if (ext === "json") {
      return { kind: "json", lang: "json", badge: "JSON", ext };
    }
    if (ext === "csv" || ext === "tsv") {
      return { kind: "csv", lang: "csv", badge: ext.toUpperCase(), ext };
    }
    if (EXT_TO_LANG[ext]) {
      return { kind: "code", lang: EXT_TO_LANG[ext], badge: ext.toUpperCase().slice(0, 4), ext };
    }
    return { kind: "text", lang: "text", badge: (ext || "FILE").toUpperCase().slice(0, 4), ext };
  }

  // Offline syntax highlighter (token-placeholder based so HTML spans never collide)
  const KW_SETS = {
    python: /\b(async|await|def|class|return|yield|if|elif|else|for|while|break|continue|pass|try|except|finally|raise|with|as|import|from|in|is|not|and|or|lambda|True|False|None|self|global|nonlocal|match|case)\b/g,
    javascript: /\b(async|await|function|class|const|let|var|return|if|else|for|while|do|switch|case|default|break|continue|try|catch|finally|throw|new|this|super|import|export|from|extends|typeof|instanceof|in|of|true|false|null|undefined|void|interface|type|enum|implements|private|public|protected|readonly)\b/g,
    csharp: /\b(using|namespace|class|struct|interface|enum|public|private|protected|internal|static|readonly|const|sealed|override|virtual|async|await|void|int|uint|long|ulong|short|ushort|byte|bool|string|float|double|decimal|var|new|return|if|else|for|foreach|while|switch|case|break|continue|try|catch|finally|throw|true|false|null|this|base|out|ref|in)\b/g,
    rust: /\b(fn|let|mut|pub|struct|enum|impl|trait|for|in|while|loop|if|else|match|return|use|mod|crate|self|Self|async|await|where|type|const|static|true|false|Some|None|Ok|Err|Option|Result|Vec|String)\b/g,
    go: /\b(package|import|func|type|struct|interface|map|chan|var|const|return|if|else|for|range|switch|case|default|break|continue|defer|go|select|true|false|nil|error|string|int|int64|float64|bool|byte)\b/g,
    sql: /\b(SELECT|FROM|WHERE|INSERT|INTO|VALUES|UPDATE|SET|DELETE|CREATE|TABLE|ALTER|DROP|INDEX|JOIN|LEFT|RIGHT|INNER|OUTER|ON|GROUP|BY|ORDER|ASC|DESC|LIMIT|OFFSET|AS|AND|OR|NOT|NULL|PRIMARY|KEY|FOREIGN|REFERENCES|DISTINCT|COUNT|SUM|AVG|MIN|MAX|HAVING|UNION|ALL|CASE|WHEN|THEN|ELSE|END)\b/gi,
    bash: /\b(if|then|else|elif|fi|for|in|do|done|while|case|esac|function|return|local|export|echo|cd|ls|mkdir|rm|cp|mv|cat|grep|awk|sed|curl|git|python|pip|npm|uv|param|try|catch|finally|foreach|throw)\b/g,
    css: /\b(display|flex|grid|position|color|background|border|margin|padding|width|height|font-size|font-family|font-weight|gap|align-items|justify-content|overflow|cursor|transition|transform|opacity|z-index|box-shadow|border-radius|max-width|min-width)\b/g,
  };

  function highlightCode(rawCode, langInput) {
    const code = String(rawCode ?? "");
    const lang = String(langInput || "text").toLowerCase().trim();
    if (!code || lang === "text" || lang === "txt" || lang === "plain") {
      return esc(code);
    }

    const slots = [];
    const stash = (cls, text) => {
      const id = slots.length;
      slots.push(`<span class="${cls}">${esc(text)}</span>`);
      return `\u0000TOK${id}\u0000`;
    };

    let work = code;

    if (lang === "json") {
      work = work.replace(/"(?:\\.|[^"\\])*"(?=\s*:)/g, (m) => stash("tok-prop", m));
      work = work.replace(/"(?:\\.|[^"\\])*"/g, (m) => stash("tok-str", m));
      work = work.replace(/\b(true|false|null)\b/g, (m) => stash("tok-kw", m));
      work = work.replace(/-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b/g, (m) => stash("tok-num", m));
    } else if (lang === "html" || lang === "xml" || lang === "svg") {
      work = work.replace(/<!--[\s\S]*?-->/g, (m) => stash("tok-com", m));
      work = work.replace(/"[^"]*"|'[^']*'/g, (m) => stash("tok-str", m));
      work = work.replace(/<\/?[a-zA-Z0-9_:-]+|\/?>/g, (m) => stash("tok-tag", m));
    } else if (lang === "yaml" || lang === "yml" || lang === "toml" || lang === "ini") {
      work = work.replace(/(^|\s)#[^\n]*/g, (m) => stash("tok-com", m));
      work = work.replace(/"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'/g, (m) => stash("tok-str", m));
      work = work.replace(/^(\s*\[[^\]]+\])/gm, (m) => stash("tok-tag", m));
      work = work.replace(/^(\s*[a-zA-Z0-9_.-]+)(?=\s*[:=])/gm, (m) => stash("tok-prop", m));
      work = work.replace(/\b(true|false|null)\b/gi, (m) => stash("tok-kw", m));
      work = work.replace(/\b\d+(?:\.\d+)?\b/g, (m) => stash("tok-num", m));
    } else {
      // Comments & strings first
      if (lang === "python" || lang === "py" || lang === "bash" || lang === "sh" || lang === "powershell" || lang === "ps1") {
        work = work.replace(/"""[\s\S]*?"""|'''[\s\S]*?'''/g, (m) => stash("tok-str", m));
        work = work.replace(/#[^\n]*/g, (m) => stash("tok-com", m));
      } else if (lang === "sql") {
        work = work.replace(/--[^\n]*/g, (m) => stash("tok-com", m));
        work = work.replace(/\/\*[\s\S]*?\*\//g, (m) => stash("tok-com", m));
      } else {
        work = work.replace(/\/\*[\s\S]*?\*\//g, (m) => stash("tok-com", m));
        work = work.replace(/\/\/[^\n]*/g, (m) => stash("tok-com", m));
      }
      work = work.replace(/`(?:\\.|[^`\\])*`|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'/g, (m) => stash("tok-str", m));

      let kwRe = KW_SETS.javascript;
      if (lang === "python" || lang === "py") kwRe = KW_SETS.python;
      else if (lang === "csharp" || lang === "cs" || lang === "c" || lang === "cpp" || lang === "java") kwRe = KW_SETS.csharp;
      else if (lang === "rust" || lang === "rs") kwRe = KW_SETS.rust;
      else if (lang === "go") kwRe = KW_SETS.go;
      else if (lang === "sql") kwRe = KW_SETS.sql;
      else if (lang === "bash" || lang === "sh" || lang === "powershell" || lang === "ps1") kwRe = KW_SETS.bash;
      else if (lang === "css" || lang === "scss") kwRe = KW_SETS.css;

      work = work.replace(kwRe, (m) => stash("tok-kw", m));
      work = work.replace(/\b0x[0-9a-fA-F]+\b|\b\d+(?:\.\d+)?\b/g, (m) => stash("tok-num", m));
      work = work.replace(/\b([a-zA-Z_][a-zA-Z0-9_]*)(?=\s*\()/g, (m) => stash("tok-fn", m));
    }

    let out = esc(work);
    out = out.replace(/\u0000TOK(\d+)\u0000/g, (_, idx) => slots[Number(idx)] || "");
    return out;
  }

  function looksLikeFilePath(token) {
    const s = String(token || "").trim();
    if (!s || s.length > 180 || /\s/.test(s) || /^https?:\/\//i.test(s)) return false;
    if (/^[a-zA-Z0-9_./\\-]+\.[a-zA-Z0-9]{1,7}$/.test(s)) {
      const ext = s.split(".").pop().toLowerCase();
      return Boolean(EXT_TO_LANG[ext] || IMAGE_EXTS.has(ext));
    }
    return false;
  }

  function sanitizeHref(rawUrl) {
    const u = String(rawUrl || "").trim();
    if (/^(https?:|mailto:)/i.test(u)) return u;
    return null;
  }

  function renderFileChip(label, filePath) {
    const meta = detectFileMeta(filePath || label);
    return `<button type="button" class="md-file-chip" data-preview-file="${esc(filePath)}" title="${esc(filePath)}"><span class="md-file-badge mono">${esc(meta.badge)}</span><span class="truncate">${esc(label)}</span></button>`;
  }

  function formatInline(rawLine) {
    const placeholders = [];
    const hold = (html) => {
      const idx = placeholders.length;
      placeholders.push(html);
      return `\u0001INL${idx}\u0001`;
    };

    let s = String(rawLine || "");

    // 1. Inline code (detect file paths so they become clickable file preview chips!)
    s = s.replace(/`([^`\n]+)`/g, (_, inner) => {
      if (looksLikeFilePath(inner)) {
        return hold(renderFileChip(inner, inner));
      }
      return hold(`<code>${esc(inner)}</code>`);
    });

    // 2. Images: ![alt](url) — disallow SVG data URIs and /api/ auto-requests
    s = s.replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, (_, alt, url) => {
      const safe = /^(https?:\/\/|data:image\/(?:png|jpeg|jpg|webp|gif|avif);base64,|\/static\/)/i.test(url) ? url : null;
      if (!safe) return hold(esc(alt || url));
      return hold(
        `<img src="${esc(safe)}" alt="${esc(alt)}" class="md-inline-img" loading="lazy" data-preview-img-src="${esc(safe)}" data-preview-img-name="${esc(alt || "image")}" />`
      );
    });

    // 3. Links: [label](href) — external URLs vs local file preview links
    s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, label, target) => {
      const extUrl = sanitizeHref(target);
      if (extUrl) {
        return hold(
          `<a href="${esc(extUrl)}" class="md-link" target="_blank" rel="noopener noreferrer">${esc(label)}<span class="md-link-ext">↗</span></a>`
        );
      }
      // file:/// or relative file path -> clickable preview chip
      let cleanPath = target.replace(/^file:\/\/\/?/i, "");
      try {
        cleanPath = decodeURIComponent(cleanPath);
      } catch (_) {}
      cleanPath = cleanPath.replace(/#L\d+(?:-L?\d+)?$/i, "");
      return hold(renderFileChip(label, cleanPath));
    });

    // 4. Bare autolinks https://...
    s = s.replace(/(^|[\s(])((?:https?:\/\/)[^\s<>()]+[^\s<>().,;:!?'"])/g, (_, pre, url) => {
      return `${pre}${hold(
        `<a href="${esc(url)}" class="md-link" target="_blank" rel="noopener noreferrer">${esc(url)}<span class="md-link-ext">↗</span></a>`
      )}`;
    });

    // Escape remaining text, then apply bold / italic / strike
    s = esc(s);
    s = s.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
    s = s.replace(/__([^_\n]+)__/g, "<strong>$1</strong>");
    s = s.replace(/~~([^~\n]+)~~/g, "<del>$1</del>");
    s = s.replace(/(^|[^*\w])\*([^*\n]+)\*(?=[^*\w]|$)/g, "$1<em>$2</em>");

    return s.replace(/\u0001INL(\d+)\u0001/g, (_, idx) => placeholders[Number(idx)] || "");
  }

  function renderCodeBlock(lang, content, opts = {}) {
    const cleanLang = (lang || "text").trim() || "text";
    const lines = content ? content.split("\n").length : 0;
    const highlighted = highlightCode(content, cleanLang);
    const encoded = encodeURIComponent(content);
    const copyLabel = opts.copyLabel || "Copy";
    const previewLabel = opts.previewLabel || "Preview";
    const canPreview = /^(html|htm|svg|md|markdown|json|csv|tsv)$/i.test(cleanLang);
    const previewBtn = canPreview
      ? `<button type="button" class="code-action-btn" data-preview-code="${encoded}" data-preview-lang="${esc(cleanLang)}">${esc(previewLabel)}</button>`
      : "";
    return `
      <div class="code-block-wrap">
        <div class="code-block-head">
          <span class="code-block-lang mono">${esc(cleanLang)} <span class="muted">· ${lines}L</span></span>
          <div class="code-block-actions">
            ${previewBtn}
            <button type="button" class="code-copy-btn" data-copy-code="${encoded}">${esc(copyLabel)}</button>
          </div>
        </div>
        <pre class="code-block-pre"><code>${highlighted}</code></pre>
      </div>`;
  }

  function renderBlocks(textBlock) {
    const lines = textBlock.replace(/\r\n/g, "\n").split("\n");
    const out = [];
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];
      const trimmed = line.trim();

      if (!trimmed) {
        i++;
        continue;
      }

      // Horizontal rule
      if (/^(?:---+|\*\*\*+|___+)$/.test(trimmed)) {
        out.push('<hr class="md-hr" />');
        i++;
        continue;
      }

      // Headings
      const hMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
      if (hMatch) {
        const lvl = hMatch[1].length;
        out.push(`<h${lvl} class="md-h md-h${lvl}">${formatInline(hMatch[2])}</h${lvl}>`);
        i++;
        continue;
      }

      // Blockquote
      if (/^>\s?/.test(trimmed)) {
        const qLines = [];
        while (i < lines.length && /^>\s?/.test(lines[i].trim())) {
          qLines.push(lines[i].trim().replace(/^>\s?/, ""));
          i++;
        }
        out.push(`<blockquote class="md-quote">${qLines.map(formatInline).join("<br>")}</blockquote>`);
        continue;
      }

      // Markdown table: header | row + separator |---|
      if (
        trimmed.includes("|") &&
        i + 1 < lines.length &&
        /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(lines[i + 1])
      ) {
        const splitRow = (r) =>
          r
            .trim()
            .replace(/^\|/, "")
            .replace(/\|$/, "")
            .split("|")
            .map((c) => c.trim());
        const headers = splitRow(lines[i]);
        i += 2;
        const rows = [];
        while (i < lines.length && lines[i].trim().includes("|") && lines[i].trim() !== "") {
          rows.push(splitRow(lines[i]));
          i++;
        }
        const thead = `<thead><tr>${headers.map((h) => `<th>${formatInline(h)}</th>`).join("")}</tr></thead>`;
        const tbody = `<tbody>${rows
          .map((r) => `<tr>${headers.map((_, ci) => `<td>${formatInline(r[ci] || "")}</td>`).join("")}</tr>`)
          .join("")}</tbody>`;
        out.push(`<div class="md-table-wrap"><table class="md-table">${thead}${tbody}</table></div>`);
        continue;
      }

      // Unordered list (including task checkboxes)
      if (/^\s*[-*•]\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) {
          let body = lines[i].replace(/^\s*[-*•]\s+/, "");
          const chk = body.match(/^\[( |x|X)\]\s+(.*)$/);
          if (chk) {
            const done = chk[1].toLowerCase() === "x";
            items.push(
              `<li class="md-task-item"><span class="md-task-box ${done ? "checked" : ""}">${done ? "✓" : ""}</span><span>${formatInline(chk[2])}</span></li>`
            );
          } else {
            items.push(`<li>${formatInline(body)}</li>`);
          }
          i++;
        }
        out.push(`<ul class="md-list">${items.join("")}</ul>`);
        continue;
      }

      // Ordered list
      if (/^\s*\d+[.)]\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) {
          const body = lines[i].replace(/^\s*\d+[.)]\s+/, "");
          items.push(`<li>${formatInline(body)}</li>`);
          i++;
        }
        out.push(`<ol class="md-list md-ol">${items.join("")}</ol>`);
        continue;
      }

      // Paragraph (accumulate lines until blank line or block starter)
      const pLines = [];
      while (
        i < lines.length &&
        lines[i].trim() !== "" &&
        !/^(#{1,4})\s+/.test(lines[i].trim()) &&
        !/^>\s?/.test(lines[i].trim()) &&
        !/^\s*[-*•]\s+/.test(lines[i]) &&
        !/^\s*\d+[.)]\s+/.test(lines[i]) &&
        !/^(?:---+|\*\*\*+|___+)$/.test(lines[i].trim())
      ) {
        pLines.push(formatInline(lines[i]));
        i++;
      }
      if (pLines.length) {
        out.push(`<p>${pLines.join("<br>")}</p>`);
      }
    }

    return out.join("");
  }

  function renderMarkdown(raw, opts = {}) {
    const text = String(raw || "");
    if (!text) return "";

    // Split into text and fenced code blocks (supports unclosed trailing fence while streaming!)
    const parts = [];
    const lines = text.replace(/\r\n/g, "\n").split("\n");
    let inFence = false;
    let fenceLang = "text";
    let buf = [];

    for (let idx = 0; idx < lines.length; idx++) {
      const line = lines[idx];
      const m = line.match(/^```([a-zA-Z0-9_+#.-]*)\s*$/);
      if (m) {
        if (!inFence) {
          if (buf.length) parts.push({ type: "text", content: buf.join("\n") });
          buf = [];
          inFence = true;
          fenceLang = m[1] || "text";
        } else {
          parts.push({ type: "code", lang: fenceLang, content: buf.join("\n") });
          buf = [];
          inFence = false;
          fenceLang = "text";
        }
      } else {
        buf.push(line);
      }
    }
    if (buf.length) {
      parts.push(inFence ? { type: "code", lang: fenceLang, content: buf.join("\n") } : { type: "text", content: buf.join("\n") });
    }

    return parts
      .map((part) => (part.type === "code" ? renderCodeBlock(part.lang, part.content, opts) : renderBlocks(part.content)))
      .join("");
  }

  function renderCsvTable(rawCsv) {
    const text = String(rawCsv || "").trim();
    if (!text) return '<div class="muted">Empty table</div>';
    const delim = text.includes("\t") && !text.includes(",") ? "\t" : ",";
    const rows = [];
    let cur = "";
    let row = [];
    let inQ = false;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (ch === '"') {
        if (inQ && text[i + 1] === '"') {
          cur += '"';
          i++;
        } else {
          inQ = !inQ;
        }
      } else if (ch === delim && !inQ) {
        row.push(cur);
        cur = "";
      } else if ((ch === "\n" || ch === "\r") && !inQ) {
        if (ch === "\r" && text[i + 1] === "\n") i++;
        row.push(cur);
        if (row.some((c) => c.trim() !== "")) rows.push(row);
        row = [];
        cur = "";
      } else {
        cur += ch;
      }
    }
    row.push(cur);
    if (row.some((c) => c.trim() !== "")) rows.push(row);
    if (!rows.length) return '<div class="muted">Empty table</div>';

    const limited = rows.slice(0, 200);
    const header = limited[0];
    const body = limited.slice(1);
    return `
      <div class="md-table-wrap">
        <table class="md-table mono">
          <thead><tr>${header.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
          <tbody>${body
            .map((r) => `<tr>${header.map((_, ci) => `<td>${esc(r[ci] ?? "")}</td>`).join("")}</tr>`)
            .join("")}</tbody>
        </table>
      </div>`;
  }

  function renderCodeWithLineNumbers(content, lang) {
    const lines = String(content ?? "").replace(/\r\n/g, "\n").split("\n");
    const highlighted = highlightCode(content, lang).split("\n");
    const nums = lines.map((_, i) => `<span>${i + 1}</span>`).join("");
    return `
      <div class="preview-code-grid mono">
        <div class="preview-line-nums">${nums}</div>
        <pre class="preview-code-body"><code>${highlighted.join("\n")}</code></pre>
      </div>`;
  }

  window.StrataFormatter = {
    esc,
    formatBytes,
    detectFileMeta,
    highlightCode,
    renderMarkdown,
    renderCsvTable,
    renderCodeWithLineNumbers,
    looksLikeFilePath,
  };
})();
