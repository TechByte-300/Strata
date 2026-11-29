/* Strata ComfyUI-Style Visual Node Workflow Editor & Live DAG Runner */
(function () {
  const WF_STORAGE_KEY = "strata_workflow_graph_v1";

  const PORT_COLORS = {
    text: "#F3EFE6",
    prompt: "#F3EFE6",
    a: "#F3EFE6",
    b: "#F3EFE6",
    conditioning: "#E5A94C",
    model: "#E05A3A",
    checkpoint: "#E05A3A",
    positive: "#52B788",
    negative: "#DF5D5D",
    image_b64: "#60A5FA",
  };

  const NODE_SPECS = {
    prompt: {
      group: "LLM & Dev",
      title: "Prompt / Text",
      color: "#F3EFE6",
      inputs: [],
      outputs: [{ name: "text", label: "TEXT" }],
      defaults: { text: "Explain how P2P layer sharding keeps prompts private." },
    },
    workspace_file: {
      group: "LLM & Dev",
      title: "Workspace File",
      color: "#E5A94C",
      inputs: [],
      outputs: [{ name: "text", label: "CODE" }],
      defaults: { rel_path: "README.md" },
    },
    github_skill: {
      group: "LLM & Dev",
      title: "GitHub Skill (SKILL.md)",
      color: "#E5A94C",
      inputs: [],
      outputs: [{ name: "conditioning", label: "SKILL" }],
      defaults: { skill_id: "" },
    },
    text_combine: {
      group: "LLM & Dev",
      title: "Text Combiner",
      color: "#C9C0B3",
      inputs: [
        { name: "a", label: "TEXT A" },
        { name: "b", label: "TEXT B" },
      ],
      outputs: [{ name: "text", label: "COMBINED" }],
      defaults: { template: "{{a}}\n\nContext:\n{{b}}" },
    },
    llm_sampler: {
      group: "LLM & Dev",
      title: "Swarm LLM Sampler",
      color: "#E05A3A",
      inputs: [
        { name: "prompt", label: "PROMPT" },
        { name: "conditioning", label: "SYSTEM / SKILL" },
      ],
      outputs: [{ name: "text", label: "RESPONSE" }],
      defaults: { max_tokens: 1024, temperature: 0.7, repetition_penalty: 1.15, dtype: "float16" },
    },
    output_preview: {
      group: "LLM & Dev",
      title: "Output Preview",
      color: "#52B788",
      inputs: [{ name: "text", label: "TEXT" }],
      outputs: [],
      defaults: {},
    },
    save_file: {
      group: "LLM & Dev",
      title: "Save to Workspace",
      color: "#52B788",
      inputs: [{ name: "text", label: "TEXT" }],
      outputs: [],
      defaults: { rel_path: "output.md" },
    },
    checkpoint_loader: {
      group: "Image / Diffusion",
      title: "Load Checkpoint",
      color: "#E05A3A",
      inputs: [],
      outputs: [{ name: "checkpoint", label: "MODEL" }],
      defaults: { repo: "stabilityai/sd-turbo" },
    },
    clip_encode: {
      group: "Image / Diffusion",
      title: "CLIP Text Encode",
      color: "#E5A94C",
      inputs: [],
      outputs: [
        { name: "positive", label: "POSITIVE" },
        { name: "negative", label: "NEGATIVE" },
      ],
      defaults: {
        positive: "isometric brutalist terracotta studio desk, warm dramatic lighting, ultra detailed",
        negative: "blurry, low quality, distorted",
      },
    },
    image_ksampler: {
      group: "Image / Diffusion",
      title: "KSampler (Diffusion)",
      color: "#E05A3A",
      inputs: [
        { name: "checkpoint", label: "MODEL" },
        { name: "positive", label: "POSITIVE" },
        { name: "negative", label: "NEGATIVE" },
      ],
      outputs: [{ name: "image_b64", label: "IMAGE" }],
      defaults: { steps: 4, cfg: 1.5, width: 512, height: 512, seed: -1 },
    },
    image_preview: {
      group: "Image / Diffusion",
      title: "Image Preview",
      color: "#60A5FA",
      inputs: [{ name: "image_b64", label: "IMAGE" }],
      outputs: [],
      defaults: {},
    },
  };

  const TEMPLATES = {
    llm_basic: {
      nodes: [
        { id: "n1", type: "prompt", x: 60, y: 110, data: { text: "Write a clean Python dataclass for a P2P peer record." } },
        { id: "n2", type: "llm_sampler", x: 390, y: 95, data: { max_tokens: 1024, temperature: 0.7, repetition_penalty: 1.15, dtype: "float16" } },
        { id: "n3", type: "output_preview", x: 730, y: 110, data: {} },
      ],
      edges: [
        { id: "e1", from_node: "n1", from_port: "text", to_node: "n2", to_port: "prompt" },
        { id: "e2", from_node: "n2", from_port: "text", to_node: "n3", to_port: "text" },
      ],
    },
    code_chain: {
      nodes: [
        { id: "c1", type: "workspace_file", x: 40, y: 60, data: { rel_path: "README.md" } },
        { id: "c2", type: "prompt", x: 40, y: 240, data: { text: "Summarize key architecture points in 5 bullets:" } },
        { id: "c3", type: "text_combine", x: 355, y: 110, data: { template: "{{b}}\n\nFile content:\n{{a}}" } },
        { id: "c4", type: "llm_sampler", x: 670, y: 95, data: { max_tokens: 1024, temperature: 0.4, repetition_penalty: 1.12, dtype: "float16" } },
        { id: "c5", type: "output_preview", x: 990, y: 110, data: {} },
      ],
      edges: [
        { id: "ce1", from_node: "c1", from_port: "text", to_node: "c3", to_port: "a" },
        { id: "ce2", from_node: "c2", from_port: "text", to_node: "c3", to_port: "b" },
        { id: "ce3", from_node: "c3", from_port: "text", to_node: "c4", to_port: "prompt" },
        { id: "ce4", from_node: "c4", from_port: "text", to_node: "c5", to_port: "text" },
      ],
    },
    comfy_image: {
      nodes: [
        { id: "i1", type: "checkpoint_loader", x: 50, y: 60, data: { repo: "stabilityai/sd-turbo" } },
        { id: "i2", type: "clip_encode", x: 50, y: 220, data: { positive: "architectural concrete studio in warm sunset light, 35mm photography", negative: "blurry, cartoon" } },
        { id: "i3", type: "image_ksampler", x: 390, y: 110, data: { steps: 4, cfg: 1.5, width: 512, height: 512, seed: -1 } },
        { id: "i4", type: "image_preview", x: 720, y: 110, data: {} },
      ],
      edges: [
        { id: "ie1", from_node: "i1", from_port: "checkpoint", to_node: "i3", to_port: "checkpoint" },
        { id: "ie2", from_node: "i2", from_port: "positive", to_node: "i3", to_port: "positive" },
        { id: "ie3", from_node: "i2", from_port: "negative", to_node: "i3", to_port: "negative" },
        { id: "ie4", from_node: "i3", from_port: "image_b64", to_node: "i4", to_port: "image_b64" },
      ],
    },
  };

  let wf = loadWorkflowState();
  let panX = 20;
  let panY = 20;
  let zoom = 1.0;
  let nodeRuntimeState = {}; // nodeId -> { status, preview, image_b64 }
  let pendingWire = null; // { from_node, from_port, x1, y1, x2, y2 }
  let wfAbort = null;

  const viewport = document.getElementById("wf-viewport");
  const stage = document.getElementById("wf-stage");
  const nodesLayer = document.getElementById("wf-nodes-layer");
  const edgesSvg = document.getElementById("wf-edges-svg");
  if (!viewport || !stage || !nodesLayer || !edgesSvg) return;

  const VALID_STATUS_CLS = new Set(["", "running", "done", "error"]);
  const SAFE_B64_RE = /^[A-Za-z0-9+/=]+$/;

  function sanitizeWorkflowGraph(raw) {
    if (!raw || !Array.isArray(raw.nodes) || !Array.isArray(raw.edges)) {
      throw new Error("Invalid workflow JSON");
    }
    const cleanNodes = [];
    const seenIds = new Set();
    for (const n of raw.nodes.slice(0, 128)) {
      if (!n || typeof n !== "object") continue;
      const type = String(n.type || "");
      if (!Object.prototype.hasOwnProperty.call(NODE_SPECS, type)) continue;
      const id = String(n.id || `n-${cleanNodes.length + 1}`).slice(0, 64);
      if (seenIds.has(id)) continue;
      seenIds.add(id);
      const x = Number.isFinite(Number(n.x)) ? Math.round(Number(n.x)) : 80;
      const y = Number.isFinite(Number(n.y)) ? Math.round(Number(n.y)) : 80;
      const data = n.data && typeof n.data === "object" && !Array.isArray(n.data) ? n.data : {};
      cleanNodes.push({ id, type, x, y, data });
    }
    const cleanEdges = [];
    for (const e of raw.edges.slice(0, 256)) {
      if (!e || typeof e !== "object") continue;
      const from_node = String(e.from_node || "");
      const to_node = String(e.to_node || "");
      if (!seenIds.has(from_node) || !seenIds.has(to_node) || from_node === to_node) continue;
      cleanEdges.push({
        id: String(e.id || `e-${cleanEdges.length + 1}`).slice(0, 64),
        from_node,
        from_port: String(e.from_port || "").slice(0, 48),
        to_node,
        to_port: String(e.to_port || "").slice(0, 48),
      });
    }
    return { nodes: cleanNodes, edges: cleanEdges };
  }

  function loadWorkflowState() {
    try {
      const raw = localStorage.getItem(WF_STORAGE_KEY);
      if (raw) {
        const parsed = sanitizeWorkflowGraph(JSON.parse(raw));
        if (parsed.nodes.length > 0) {
          return parsed;
        }
      }
    } catch (_) {}
    return JSON.parse(JSON.stringify(TEMPLATES.llm_basic));
  }

  function saveWorkflowState() {
    try {
      localStorage.setItem(WF_STORAGE_KEY, JSON.stringify(wf));
    } catch (_) {}
  }

  function applyTransform() {
    stage.style.transform = `translate(${panX}px, ${panY}px) scale(${zoom})`;
    const lbl = document.getElementById("wf-zoom-label");
    if (lbl) lbl.textContent = `${Math.round(zoom * 100)}%`;
  }

  function clientToStage(clientX, clientY) {
    const rect = viewport.getBoundingClientRect();
    return {
      x: (clientX - rect.left - panX) / zoom,
      y: (clientY - rect.top - panY) / zoom,
    };
  }

  function getSocketCenter(nodeId, dir, portName) {
    const el = nodesLayer.querySelector(
      `.wf-socket[data-node-id="${CSS.escape(nodeId)}"][data-dir="${dir}"][data-port="${CSS.escape(portName)}"]`
    );
    if (!el) return null;
    const sRect = stage.getBoundingClientRect();
    const r = el.getBoundingClientRect();
    return {
      x: (r.left + r.width / 2 - sRect.left) / zoom,
      y: (r.top + r.height / 2 - sRect.top) / zoom,
    };
  }

  function bezierD(x1, y1, x2, y2) {
    const dx = Math.max(48, Math.abs(x2 - x1) * 0.52);
    return `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
  }

  function renderEdges() {
    const paths = [];
    for (const edge of wf.edges) {
      const p1 = getSocketCenter(edge.from_node, "out", edge.from_port);
      const p2 = getSocketCenter(edge.to_node, "in", edge.to_port);
      if (!p1 || !p2) continue;
      const color = PORT_COLORS[edge.from_port] || "#E05A3A";
      paths.push(
        `<path class="wf-edge-path" data-edge-id="${escapeHtml(edge.id)}" d="${bezierD(p1.x, p1.y, p2.x, p2.y)}" stroke="${color}" opacity="0.82"><title>Click to disconnect</title></path>`
      );
    }
    if (pendingWire) {
      const color = PORT_COLORS[pendingWire.from_port] || "#E05A3A";
      paths.push(
        `<path d="${bezierD(pendingWire.x1, pendingWire.y1, pendingWire.x2, pendingWire.y2)}" fill="none" stroke="${color}" stroke-width="2.5" stroke-dasharray="6 4" />`
      );
    }
    edgesSvg.innerHTML = paths.join("");

    edgesSvg.querySelectorAll("[data-edge-id]").forEach((p) => {
      p.addEventListener("click", (e) => {
        e.stopPropagation();
        const eid = p.dataset.edgeId;
        wf.edges = wf.edges.filter((x) => x.id !== eid);
        saveWorkflowState();
        renderEdges();
      });
    });
  }

  function buildNodeBodyHtml(node) {
    const d = node.data || {};
    const rt = nodeRuntimeState[node.id] || {};
    switch (node.type) {
      case "prompt":
        return `<label class="wf-field"><span>Prompt</span><textarea data-wf-field="text" rows="3">${escapeHtml(d.text || "")}</textarea></label>`;
      case "workspace_file":
        return `<label class="wf-field"><span>Relative path</span><input type="text" class="mono" data-wf-field="rel_path" value="${escapeHtml(d.rel_path || "")}" placeholder="src/main.py" /></label>`;
      case "github_skill": {
        const opts = (typeof installedSkills !== "undefined" ? installedSkills : [])
          .map((s) => `<option value="${escapeHtml(s.id)}" ${d.skill_id === s.id ? "selected" : ""}>${escapeHtml(s.name)}</option>`)
          .join("");
        return `<label class="wf-field"><span>Installed SKILL.md</span><select data-wf-field="skill_id"><option value="">First installed skill</option>${opts}</select></label>`;
      }
      case "text_combine":
        return `<label class="wf-field"><span>Template ({{a}}, {{b}})</span><textarea data-wf-field="template" rows="2" class="mono">${escapeHtml(d.template || "{{a}}\n\n{{b}}")}</textarea></label>`;
      case "llm_sampler":
        return `
          <div class="wf-grid-2">
            <label class="wf-field"><span>Max tokens</span><input type="number" data-wf-field="max_tokens" value="${Number.isFinite(Number(d.max_tokens)) ? Number(d.max_tokens) : 256}" min="16" max="8192" /></label>
            <label class="wf-field"><span>Temp</span><input type="number" step="0.1" data-wf-field="temperature" value="${Number.isFinite(Number(d.temperature)) ? Number(d.temperature) : 0.7}" min="0" max="2" /></label>
          </div>
          <div class="wf-grid-2">
            <label class="wf-field"><span>Rep.Pen</span><input type="number" step="0.05" data-wf-field="repetition_penalty" value="${Number.isFinite(Number(d.repetition_penalty)) ? Number(d.repetition_penalty) : 1.15}" min="1" max="2" /></label>
            <label class="wf-field"><span>Dtype</span><select data-wf-field="dtype">
              <option value="float16" ${(d.dtype || "float16") === "float16" ? "selected" : ""}>FP16</option>
              <option value="float32" ${d.dtype === "float32" ? "selected" : ""}>FP32</option>
              <option value="int8" ${d.dtype === "int8" ? "selected" : ""}>INT8</option>
            </select></label>
          </div>
          ${rt.preview ? `<div class="wf-output-box mono">${escapeHtml(rt.preview)}</div>` : ""}`;
      case "output_preview":
        return `<div class="wf-output-box">${rt.preview ? escapeHtml(rt.preview) : '<span class="muted">Run workflow to see output...</span>'}</div>`;
      case "save_file":
        return `
          <label class="wf-field"><span>Output path</span><input type="text" class="mono" data-wf-field="rel_path" value="${escapeHtml(d.rel_path || "output.md")}" /></label>
          ${rt.preview ? `<div class="muted mono" style="font-size:11px;">${escapeHtml(rt.preview)}</div>` : ""}`;
      case "checkpoint_loader":
        return `<label class="wf-field"><span>HuggingFace Diffusers repo</span><input type="text" class="mono" data-wf-field="repo" value="${escapeHtml(d.repo || "stabilityai/sd-turbo")}" /></label>`;
      case "clip_encode":
        return `
          <label class="wf-field"><span>Positive</span><textarea data-wf-field="positive" rows="2">${escapeHtml(d.positive || "")}</textarea></label>
          <label class="wf-field"><span>Negative</span><input type="text" data-wf-field="negative" value="${escapeHtml(d.negative || "")}" /></label>`;
      case "image_ksampler":
        return `
          <div class="wf-grid-2">
            <label class="wf-field"><span>Steps</span><input type="number" data-wf-field="steps" value="${Number(d.steps ?? 4) || 4}" min="1" max="60" /></label>
            <label class="wf-field"><span>CFG</span><input type="number" step="0.5" data-wf-field="cfg" value="${Number(d.cfg ?? 1.5) || 1.5}" min="0" max="20" /></label>
          </div>
          <div class="wf-grid-2">
            <label class="wf-field"><span>Width</span><input type="number" step="64" data-wf-field="width" value="${Number(d.width ?? 512) || 512}" min="256" max="1024" /></label>
            <label class="wf-field"><span>Height</span><input type="number" step="64" data-wf-field="height" value="${Number(d.height ?? 512) || 512}" min="256" max="1024" /></label>
          </div>
          <label class="wf-field"><span>Seed (-1 = random)</span><input type="number" data-wf-field="seed" value="${Number(d.seed ?? -1)}" /></label>`;
      case "image_preview":
        if (typeof rt.image_b64 === "string" && SAFE_B64_RE.test(rt.image_b64)) {
          return `
            <img class="wf-img-preview" src="data:image/png;base64,${rt.image_b64}" alt="Generated output" />
            <a class="btn secondary xs" download="strata-output.png" href="data:image/png;base64,${rt.image_b64}">Download PNG</a>`;
        }
        return `<div class="wf-output-box muted" style="text-align:center;padding:22px 10px;">Image preview</div>`;
      default:
        return "";
    }
  }

  function renderNodes() {
    nodesLayer.innerHTML = wf.nodes
      .map((node) => {
        const spec = NODE_SPECS[node.type] || { title: String(node.type || "Node"), color: "#E05A3A", inputs: [], outputs: [] };
        const rt = nodeRuntimeState[node.id] || {};
        const statusCls = VALID_STATUS_CLS.has(rt.status || "") ? (rt.status || "") : "";
        const safeX = Number.isFinite(Number(node.x)) ? Math.round(Number(node.x)) : 0;
        const safeY = Number.isFinite(Number(node.y)) ? Math.round(Number(node.y)) : 0;
        const safeColor = /^#[0-9a-fA-F]{3,8}$/.test(spec.color || "") ? spec.color : "#E05A3A";

        const inHtml = (spec.inputs || [])
          .map(
            (p) => `
            <div class="wf-port-row in">
              <span class="wf-socket" data-node-id="${escapeHtml(node.id)}" data-dir="in" data-port="${escapeHtml(p.name)}" style="background:${PORT_COLORS[p.name] || "#F3EFE6"}" title="${escapeHtml(p.label)}"></span>
              <span>${escapeHtml(p.label)}</span>
            </div>`
          )
          .join("");

        const outHtml = (spec.outputs || [])
          .map(
            (p) => `
            <div class="wf-port-row out">
              <span>${escapeHtml(p.label)}</span>
              <span class="wf-socket" data-node-id="${escapeHtml(node.id)}" data-dir="out" data-port="${escapeHtml(p.name)}" style="background:${PORT_COLORS[p.name] || "#E05A3A"}" title="${escapeHtml(p.label)}"></span>
            </div>`
          )
          .join("");

        return `
          <div class="wf-node ${statusCls}" data-wf-node="${escapeHtml(node.id)}" style="left:${safeX}px;top:${safeY}px;">
            <div class="wf-node-head" data-drag-node="${escapeHtml(node.id)}">
              <div class="wf-node-title-wrap">
                <span class="wf-node-dot" style="background:${safeColor}"></span>
                <span class="wf-node-title truncate">${escapeHtml(spec.title)}</span>
              </div>
              <button type="button" class="wf-node-del" data-del-node="${escapeHtml(node.id)}" title="Delete node">×</button>
            </div>
            <div class="wf-node-ports">
              <div class="wf-ports-col">${inHtml}</div>
              <div class="wf-ports-col">${outHtml}</div>
            </div>
            <div class="wf-node-body">${buildNodeBodyHtml(node)}</div>
          </div>`;
      })
      .join("");

    // Bind node drag, delete, fields, and sockets
    nodesLayer.querySelectorAll("[data-drag-node]").forEach((head) => {
      head.addEventListener("mousedown", (e) => {
        if (e.target.closest("button")) return;
        e.stopPropagation();
        const nid = head.dataset.dragNode;
        const node = wf.nodes.find((n) => n.id === nid);
        if (!node) return;
        const startPt = clientToStage(e.clientX, e.clientY);
        const origX = node.x;
        const origY = node.y;
        const el = nodesLayer.querySelector(`.wf-node[data-wf-node="${CSS.escape(nid)}"]`);

        const onMove = (ev) => {
          const cur = clientToStage(ev.clientX, ev.clientY);
          node.x = Math.round(origX + (cur.x - startPt.x));
          node.y = Math.round(origY + (cur.y - startPt.y));
          if (el) {
            el.style.left = `${node.x}px`;
            el.style.top = `${node.y}px`;
          }
          renderEdges();
        };
        const onUp = () => {
          window.removeEventListener("mousemove", onMove);
          window.removeEventListener("mouseup", onUp);
          saveWorkflowState();
        };
        window.addEventListener("mousemove", onMove);
        window.addEventListener("mouseup", onUp);
      });
    });

    nodesLayer.querySelectorAll("[data-del-node]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const nid = btn.dataset.delNode;
        wf.nodes = wf.nodes.filter((n) => n.id !== nid);
        wf.edges = wf.edges.filter((ed) => ed.from_node !== nid && ed.to_node !== nid);
        delete nodeRuntimeState[nid];
        saveWorkflowState();
        renderAll();
      });
    });

    nodesLayer.querySelectorAll(".wf-node").forEach((nodeEl) => {
      const nid = nodeEl.dataset.wfNode;
      const node = wf.nodes.find((n) => n.id === nid);
      if (!node) return;
      nodeEl.querySelectorAll("[data-wf-field]").forEach((inp) => {
        inp.addEventListener("mousedown", (e) => e.stopPropagation());
        const handler = () => {
          const key = inp.dataset.wfField;
          node.data = node.data || {};
          node.data[key] = inp.type === "number" ? Number(inp.value) : inp.value;
          saveWorkflowState();
        };
        inp.addEventListener("input", handler);
        inp.addEventListener("change", handler);
      });
    });

    nodesLayer.querySelectorAll('.wf-socket[data-dir="out"]').forEach((sock) => {
      sock.addEventListener("mousedown", (e) => {
        e.stopPropagation();
        const from_node = sock.dataset.nodeId;
        const from_port = sock.dataset.port;
        const c = getSocketCenter(from_node, "out", from_port);
        if (!c) return;
        pendingWire = { from_node, from_port, x1: c.x, y1: c.y, x2: c.x, y2: c.y };

        const onMove = (ev) => {
          const pt = clientToStage(ev.clientX, ev.clientY);
          pendingWire.x2 = pt.x;
          pendingWire.y2 = pt.y;
          renderEdges();
        };
        const onUp = (ev) => {
          window.removeEventListener("mousemove", onMove);
          window.removeEventListener("mouseup", onUp);
          const target = document.elementFromPoint(ev.clientX, ev.clientY)?.closest('.wf-socket[data-dir="in"]');
          if (target) {
            const to_node = target.dataset.nodeId;
            const to_port = target.dataset.port;
            if (to_node !== from_node) {
              // Replace any existing connection on the same input socket
              wf.edges = wf.edges.filter((ed) => !(ed.to_node === to_node && ed.to_port === to_port));
              wf.edges.push({ id: `e-${Date.now()}`, from_node, from_port, to_node, to_port });
              saveWorkflowState();
            }
          }
          pendingWire = null;
          renderEdges();
        };
        window.addEventListener("mousemove", onMove);
        window.addEventListener("mouseup", onUp);
      });
    });

    // Double-click input socket to disconnect
    nodesLayer.querySelectorAll('.wf-socket[data-dir="in"]').forEach((sock) => {
      sock.addEventListener("dblclick", (e) => {
        e.stopPropagation();
        wf.edges = wf.edges.filter(
          (ed) => !(ed.to_node === sock.dataset.nodeId && ed.to_port === sock.dataset.port)
        );
        saveWorkflowState();
        renderEdges();
      });
    });

    requestAnimationFrame(renderEdges);
  }

  function renderAll() {
    applyTransform();
    renderNodes();
  }

  // Panning & zooming
  viewport.addEventListener("mousedown", (e) => {
    if (e.target.closest(".wf-node")) return;
    viewport.classList.add("panning");
    const sx = e.clientX;
    const sy = e.clientY;
    const ox = panX;
    const oy = panY;
    const onMove = (ev) => {
      panX = ox + (ev.clientX - sx);
      panY = oy + (ev.clientY - sy);
      applyTransform();
    };
    const onUp = () => {
      viewport.classList.remove("panning");
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  });

  viewport.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      const delta = e.deltaY < 0 ? 0.08 : -0.08;
      zoom = Math.max(0.45, Math.min(1.65, Math.round((zoom + delta) * 100) / 100));
      applyTransform();
    },
    { passive: false }
  );

  document.getElementById("btn-wf-zoom-in")?.addEventListener("click", () => {
    zoom = Math.min(1.65, Math.round((zoom + 0.1) * 100) / 100);
    applyTransform();
  });
  document.getElementById("btn-wf-zoom-out")?.addEventListener("click", () => {
    zoom = Math.max(0.45, Math.round((zoom - 0.1) * 100) / 100);
    applyTransform();
  });
  document.getElementById("btn-wf-fit")?.addEventListener("click", () => {
    panX = 20;
    panY = 20;
    zoom = 1.0;
    applyTransform();
  });

  // Add Node palette
  const addMenu = document.getElementById("wf-add-menu");
  const btnAddNode = document.getElementById("btn-wf-add-node");
  function populateAddMenu() {
    if (!addMenu) return;
    const groups = {};
    Object.entries(NODE_SPECS).forEach(([type, spec]) => {
      groups[spec.group] = groups[spec.group] || [];
      groups[spec.group].push({ type, spec });
    });
    addMenu.innerHTML = Object.entries(groups)
      .map(
        ([grp, list]) =>
          `<div class="wf-add-group">${escapeHtml(grp)}</div>` +
          list
            .map(
              ({ type, spec }) =>
                `<button type="button" class="wf-add-item" data-spawn-node="${type}"><span>${escapeHtml(spec.title)}</span><span class="wf-node-dot" style="background:${spec.color}"></span></button>`
            )
            .join("")
      )
      .join("");
    addMenu.querySelectorAll("[data-spawn-node]").forEach((b) => {
      b.addEventListener("click", () => {
        const type = b.dataset.spawnNode;
        const spec = NODE_SPECS[type];
        const nid = `n-${Date.now().toString(36)}`;
        wf.nodes.push({
          id: nid,
          type,
          x: Math.round((120 - panX) / zoom + (wf.nodes.length % 5) * 32),
          y: Math.round((100 - panY) / zoom + (wf.nodes.length % 4) * 32),
          data: JSON.parse(JSON.stringify(spec.defaults || {})),
        });
        saveWorkflowState();
        addMenu.classList.add("hidden");
        renderAll();
      });
    });
  }
  populateAddMenu();

  btnAddNode?.addEventListener("click", (e) => {
    e.stopPropagation();
    addMenu?.classList.toggle("hidden");
  });
  document.addEventListener("click", (e) => {
    if (!e.target.closest("#wf-add-menu") && !e.target.closest("#btn-wf-add-node")) {
      addMenu?.classList.add("hidden");
    }
  });

  // Templates
  document.getElementById("wf-template-select")?.addEventListener("change", (e) => {
    const key = e.target.value;
    if (!TEMPLATES[key]) return;
    wf = JSON.parse(JSON.stringify(TEMPLATES[key]));
    nodeRuntimeState = {};
    panX = 20;
    panY = 20;
    zoom = 1.0;
    saveWorkflowState();
    renderAll();
  });

  // Export & Import JSON
  document.getElementById("btn-wf-export")?.addEventListener("click", () => {
    const blob = new Blob([JSON.stringify(wf, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "strata-workflow.json";
    a.click();
    URL.revokeObjectURL(a.href);
    showToast("Exported strata-workflow.json");
  });

  const importInput = document.getElementById("wf-import-file");
  document.getElementById("btn-wf-import")?.addEventListener("click", () => importInput?.click());
  importInput?.addEventListener("change", async (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    try {
      const parsed = sanitizeWorkflowGraph(JSON.parse(await f.text()));
      if (!parsed.nodes.length) {
        throw new Error("Workflow JSON contains no valid nodes");
      }
      wf = parsed;
      nodeRuntimeState = {};
      saveWorkflowState();
      renderAll();
      showToast("Workflow imported");
    } catch (err) {
      showWfError(err.message);
    }
    e.target.value = "";
  });

  function showWfError(msg) {
    const b = document.getElementById("wf-error-banner");
    const tEl = document.getElementById("wf-error-text");
    if (!b || !tEl) return;
    if (!msg) {
      b.classList.add("hidden");
      return;
    }
    tEl.textContent = msg;
    b.classList.remove("hidden");
  }
  document.getElementById("btn-dismiss-wf-err")?.addEventListener("click", () => showWfError(""));

  // Execute workflow DAG via SSE
  document.getElementById("btn-wf-run")?.addEventListener("click", async () => {
    const btn = document.getElementById("btn-wf-run");
    if (wfAbort) {
      wfAbort.abort();
      return;
    }
    showWfError("");
    nodeRuntimeState = {};
    renderNodes();

    const activeProj = typeof getActiveProject === "function" ? getActiveProject() : null;
    const workspaceRoot = activeProj?.path || (typeof serverCwd !== "undefined" ? serverCwd : null);

    wfAbort = new AbortController();
    if (btn) btn.textContent = "■ Stop";

    try {
      const resp = await fetch("/api/workflows/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          nodes: wf.nodes,
          edges: wf.edges,
          workspace_root: workspaceRoot,
        }),
        signal: wfAbort.signal,
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);

      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const parts = buf.split("\n\n");
        buf = parts.pop();

        for (const line of parts) {
          if (!line.startsWith("data: ")) continue;
          const ev = JSON.parse(line.slice(6));
          if (ev.event === "node_start") {
            nodeRuntimeState[ev.node_id] = { status: "running" };
            renderNodes();
          } else if (ev.event === "node_token") {
            nodeRuntimeState[ev.node_id] = { status: "running", preview: ev.full_text };
            const box = nodesLayer.querySelector(`.wf-node[data-wf-node="${CSS.escape(ev.node_id)}"] .wf-output-box`);
            if (box) {
              box.textContent = ev.full_text;
              box.scrollTop = box.scrollHeight;
            } else {
              renderNodes();
            }
          } else if (ev.event === "node_done") {
            nodeRuntimeState[ev.node_id] = {
              status: "done",
              preview: ev.preview || "",
              image_b64: ev.image_b64 || null,
            };
            renderNodes();
          } else if (ev.event === "node_error" || ev.event === "workflow_error") {
            if (ev.node_id) nodeRuntimeState[ev.node_id] = { status: "error" };
            renderNodes();
            showWfError(ev.message || "Workflow execution error");
          } else if (ev.event === "workflow_done") {
            showToast(typeof isRu === "function" && isRu() ? "Граф выполнен" : "Workflow completed");
          }
        }
      }
    } catch (err) {
      if (err.name !== "AbortError") showWfError(err.message || String(err));
    } finally {
      wfAbort = null;
      if (btn) btn.innerHTML = `▶ <span data-i18n="wf_run">${escapeHtml(t("wf_run"))}</span>`;
    }
  });

  // Re-render edges cleanly whenever user switches to Workflows tab
  document.querySelectorAll('.side-item[data-tab="workflows"]').forEach((b) => {
    b.addEventListener("click", () => setTimeout(renderAll, 30));
  });

  renderAll();
})();
