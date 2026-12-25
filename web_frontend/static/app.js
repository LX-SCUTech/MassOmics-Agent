const modelSelect = document.getElementById("modelSelect");
const llmSettingsBtn = document.getElementById("llmSettingsBtn");
const llmSettingsModal = document.getElementById("llmSettingsModal");
const llmSettingsBackdrop = document.getElementById("llmSettingsBackdrop");
const llmSettingsClose = document.getElementById("llmSettingsClose");
const llmSettingsCancel = document.getElementById("llmSettingsCancel");
const llmSettingsSave = document.getElementById("llmSettingsSave");
const llmSettingsReset = document.getElementById("llmSettingsReset");
const llmSettingsProbe = document.getElementById("llmSettingsProbe");
const llmSettingsStatus = document.getElementById("llmSettingsStatus");
const llmSettingsMode = document.getElementById("llmSettingsMode");
const llmProviderSelect = document.getElementById("llmProviderSelect");
const llmBaseUrlInput = document.getElementById("llmBaseUrlInput");
const llmApiKeyInput = document.getElementById("llmApiKeyInput");
const llmApiKeyToggle = document.getElementById("llmApiKeyToggle");
const llmModelInput = document.getElementById("llmModelInput");
const llmModelSuggestions = document.getElementById("llmModelSuggestions");
const tempInput = document.getElementById("tempInput");
const messagesEl = document.getElementById("messages");
const jumpToLatestBtn = document.getElementById("jumpToLatestBtn");
const form = document.getElementById("chatForm");
const promptInput = document.getElementById("promptInput");
const chatColorBtn = document.getElementById("chatColorBtn");
const chatColorBtnSwatch = document.getElementById("chatColorBtnSwatch");
const chatColorPopover = document.getElementById("chatColorPopover");
const chatColorNative = document.getElementById("chatColorNative");
const chatColorHexPreview = document.getElementById("chatColorHexPreview");
const chatColorPresets = document.getElementById("chatColorPresets");
const chatColorConfirm = document.getElementById("chatColorConfirm");
const chatColorCancel = document.getElementById("chatColorCancel");
const chatColorClose = document.getElementById("chatColorClose");
const sendButton = document.getElementById("sendButton");
const stopButton = document.getElementById("stopButton");
const homeBtn = document.getElementById("homeBtn");
const newSessionBtn = document.getElementById("newSessionBtn");
const clearSessionBtn = document.getElementById("clearSessionBtn");
const sessionListEl = document.getElementById("sessionList");
const workflowStatusEl = document.getElementById("workflowStatus");
const workflowStepper = document.getElementById("workflowStepper");
const toolbarStageBadge = document.getElementById("toolbarStageBadge");
const stageActionBar = document.getElementById("stageActionBar");
const stageActionTitle = document.getElementById("stageActionTitle");
const stageActionHint = document.getElementById("stageActionHint");
const resumePlanBtn = document.getElementById("resumePlanBtn");
const restartPlanBtn = document.getElementById("restartPlanBtn");
const confirmPlanBtn = document.getElementById("confirmPlanBtn");
const revisePlanBtn = document.getElementById("revisePlanBtn");
const stageStopBtn = document.getElementById("stageStopBtn");
const stageReportBtn = document.getElementById("stageReportBtn");
const devSettingsBtn = document.getElementById("devSettingsBtn");
const devSettingsPanel = document.getElementById("devSettingsPanel");
const runtimeCard = document.getElementById("runtimeCard");
const runtimeToggle = document.getElementById("runtimeToggle");
const mcpToolsBtn = document.getElementById("mcpToolsBtn");
const mcpDrawer = document.getElementById("mcpDrawer");
const mcpDrawerBackdrop = document.getElementById("mcpDrawerBackdrop");
const mcpDrawerClose = document.getElementById("mcpDrawerClose");
const mcpRefreshBtn = document.getElementById("mcpRefreshBtn");
const mcpConnectionState = document.getElementById("mcpConnectionState");
const mcpObservedAt = document.getElementById("mcpObservedAt");
const mcpSearch = document.getElementById("mcpSearch");
const mcpSortSelect = document.getElementById("mcpSortSelect");
const mcpToolCount = document.getElementById("mcpToolCount");
const mcpCapabilityState = document.getElementById("mcpCapabilityState");
const mcpServerList = document.getElementById("mcpServerList");
const mcpToolDetail = document.getElementById("mcpToolDetail");
const statusText = document.getElementById("statusText");
const fileInput = document.getElementById("fileInput");
const attachBtn = document.getElementById("attachBtn");
const attachmentBar = document.getElementById("attachmentBar");
const attachmentList = document.getElementById("attachmentList");
const attachmentToggle = document.getElementById("attachmentToggle");
const attachmentSummary = document.getElementById("attachmentSummary");
const composer = document.getElementById("composer");
const shareBtn = document.getElementById("shareBtn");
const shareDialog = document.getElementById("shareDialog");
const shareList = document.getElementById("shareList");
const shareForm = document.getElementById("shareForm");
const shareRecipient = document.getElementById("shareRecipient");
const shareFeedback = document.getElementById("shareFeedback");
const shareLink = document.getElementById("shareLink");
const sharedBanner = document.getElementById("sharedBanner");
const exitShareViewBtn = document.getElementById("exitShareViewBtn");
const welcomePanel = document.getElementById("welcomePanel");
const runtimeInfo = document.getElementById("runtimeInfo");
const filesPanel = document.getElementById("filesPanel");
const refreshFilesBtn = document.getElementById("refreshFilesBtn");
const editMetadataBtn = document.getElementById("editMetadataBtn");
const metadataEditor = document.getElementById("metadataEditor");
const metadataEditorBackdrop = document.getElementById("metadataEditorBackdrop");
const metadataEditorClose = document.getElementById("metadataEditorClose");
const metadataEditorCancel = document.getElementById("metadataEditorCancel");
const metadataEditorSave = document.getElementById("metadataEditorSave");
const metadataEditorHint = document.getElementById("metadataEditorHint");
const metadataEditorMeta = document.getElementById("metadataEditorMeta");
const metadataEditorStatus = document.getElementById("metadataEditorStatus");
const metadataTableHead = document.getElementById("metadataTableHead");
const metadataTableBody = document.getElementById("metadataTableBody");
const metadataAddRowBtn = document.getElementById("metadataAddRowBtn");
const metadataAddColBtn = document.getElementById("metadataAddColBtn");
const metadataInferBtn = document.getElementById("metadataInferBtn");
const inputFilesList = document.getElementById("inputFilesList");
const outputFilesList = document.getElementById("outputFilesList");
const inputFilesDir = document.getElementById("inputFilesDir");
const outputFilesDir = document.getElementById("outputFilesDir");
const filesPanelHint = document.getElementById("filesPanelHint");
const outputImageGallery = document.getElementById("outputImageGallery");
const imageLightbox = document.getElementById("imageLightbox");
const lightboxBackdrop = document.getElementById("lightboxBackdrop");
const lightboxImg = document.getElementById("lightboxImg");
const lightboxTitle = document.getElementById("lightboxTitle");
const lightboxClose = document.getElementById("lightboxClose");
const imageEditor = document.getElementById("imageEditor");
const editorBackdrop = document.getElementById("editorBackdrop");
const editorClose = document.getElementById("editorClose");
const editorTitle = document.getElementById("editorTitle");
const editorStage = document.getElementById("editorStage");
const editorTextInput = document.getElementById("editorTextInput");
const editorColorInput = document.getElementById("editorColorInput");
const editorFontSizeInput = document.getElementById("editorFontSizeInput");
const editorStageScaler = document.getElementById("editorStageScaler");
const editorAddTitle = document.getElementById("editorAddTitle");
const editorAddText = document.getElementById("editorAddText");
const editorAddArrow = document.getElementById("editorAddArrow");
const editorAddColorBlock = document.getElementById("editorAddColorBlock");
const editorDelete = document.getElementById("editorDelete");
const editorSave = document.getElementById("editorSave");
const editorCancel = document.getElementById("editorCancel");
const editorStatus = document.getElementById("editorStatus");
const editorEyedropper = document.getElementById("editorEyedropper");
const editorSourceColorSwatch = document.getElementById("editorSourceColorSwatch");
const editorRasterTargetColor = document.getElementById("editorRasterTargetColor");
const editorRasterTolerance = document.getElementById("editorRasterTolerance");
const editorRasterToleranceVal = document.getElementById("editorRasterToleranceVal");
const editorReplaceAllColors = document.getElementById("editorReplaceAllColors");
const editorUndo = document.getElementById("editorUndo");
const outputImageGalleryWrap = document.getElementById("outputImageGalleryWrap");
const semanticEditor = document.getElementById("semanticEditor");
const semanticEditorBackdrop = document.getElementById("semanticEditorBackdrop");
const semanticEditorClose = document.getElementById("semanticEditorClose");
const semanticEditorTitle = document.getElementById("semanticEditorTitle");
const semanticChart = document.getElementById("semanticChart");
const semanticTitleInput = document.getElementById("semanticTitleInput");
const semanticXTitle = document.getElementById("semanticXTitle");
const semanticYTitle = document.getElementById("semanticYTitle");
const semanticXMin = document.getElementById("semanticXMin");
const semanticXMax = document.getElementById("semanticXMax");
const semanticYMin = document.getElementById("semanticYMin");
const semanticYMax = document.getElementById("semanticYMax");
const semanticTitleSize = document.getElementById("semanticTitleSize");
const semanticAxisSize = document.getElementById("semanticAxisSize");
const semanticMarkSize = document.getElementById("semanticMarkSize");
const semanticOpacity = document.getElementById("semanticOpacity");
const semanticLegendPosition = document.getElementById("semanticLegendPosition");
const semanticBins = document.getElementById("semanticBins");
const semanticColorBy = document.getElementById("semanticColorBy");
const semanticColorByField = document.getElementById("semanticColorByField");
const semanticClusterN = document.getElementById("semanticClusterN");
const semanticClusterNField = document.getElementById("semanticClusterNField");
const semanticVolcanoThresholds = document.getElementById("semanticVolcanoThresholds");
const semanticThreshP = document.getElementById("semanticThreshP");
const semanticThreshFc = document.getElementById("semanticThreshFc");
const semanticLegendShow = document.getElementById("semanticLegendShow");
const semanticLabelsShow = document.getElementById("semanticLabelsShow");
const semanticPalette = document.getElementById("semanticPalette");
const semanticEditorSave = document.getElementById("semanticEditorSave");
const semanticEditorCancel = document.getElementById("semanticEditorCancel");
const semanticEditorStatus = document.getElementById("semanticEditorStatus");
const plotlyEditor = document.getElementById("plotlyEditor");
const plotlyEditorBackdrop = document.getElementById("plotlyEditorBackdrop");
const plotlyEditorClose = document.getElementById("plotlyEditorClose");
const plotlyEditorTitle = document.getElementById("plotlyEditorTitle");
const plotlyEditorHint = document.getElementById("plotlyEditorHint");
const plotlyChart = document.getElementById("plotlyChart");
const plotlyLegendColorInput = document.getElementById("plotlyLegendColorInput");
const plotlyLegendColorRow = document.getElementById("plotlyLegendColorRow");
const plotlyTraceSelect = document.getElementById("plotlyTraceSelect");
const plotlyEditorSave = document.getElementById("plotlyEditorSave");
const plotlyEditorCancel = document.getElementById("plotlyEditorCancel");
const plotlyEditorStatus = document.getElementById("plotlyEditorStatus");
const plotlyEditorUndo = document.getElementById("plotlyEditorUndo");
const plotlyTitleFontSizeInput = document.getElementById("plotlyTitleFontSize");
const plotlyAxisFontSizeInput = document.getElementById("plotlyAxisFontSize");
const editorFontSizeLabel = document.getElementById("editorFontSizeLabel");
const plotAgentEditor = document.getElementById("plotAgentEditor");
const plotAgentEditorBackdrop = document.getElementById("plotAgentEditorBackdrop");
const plotAgentEditorClose = document.getElementById("plotAgentEditorClose");
const plotAgentEditorTitle = document.getElementById("plotAgentEditorTitle");
const plotAgentEditorHint = document.getElementById("plotAgentEditorHint");
const plotAgentInstruction = document.getElementById("plotAgentInstruction");
const plotAgentPreviewWrap = document.getElementById("plotAgentPreviewWrap");
const plotAgentEcharts = document.getElementById("plotAgentEcharts");
const plotAgentPreviewImg = document.getElementById("plotAgentPreviewImg");
const plotAgentEditorCancel = document.getElementById("plotAgentEditorCancel");
const plotAgentEditorApply = document.getElementById("plotAgentEditorApply");
const plotAgentEditorStatus = document.getElementById("plotAgentEditorStatus");
const mergeAgentEditor = document.getElementById("mergeAgentEditor");
const openAgentCReportBtn = document.getElementById("openAgentCReportBtn");
const openLegacyReportBtn = document.getElementById("openLegacyReportBtn");
const agentCReportHistory = document.getElementById("agentCReportHistory");
const agentCReportVersions = document.getElementById("agentCReportVersions");
const agentCReportOriginal = document.getElementById("agentCReportOriginal");
const agentCReportNotice = document.getElementById("agentCReportNotice");
const agentCReportEdits = document.getElementById("agentCReportEdits");
const agentCReportViewer = document.getElementById("agentCReportViewer");
const agentCReportBackdrop = document.getElementById("agentCReportBackdrop");
const agentCReportClose = document.getElementById("agentCReportClose");
const agentCReportCloseBtn = document.getElementById("agentCReportCloseBtn");
const agentCReportSummary = document.getElementById("agentCReportSummary");
const agentCReportBody = document.getElementById("agentCReportBody");
const agentCReportPdfLink = document.getElementById("agentCReportPdfLink");
const agentCReportRegenPdfBtn = document.getElementById("agentCReportRegenPdfBtn");
const mergeAgentEditorBackdrop = document.getElementById("mergeAgentEditorBackdrop");
const mergeAgentEditorClose = document.getElementById("mergeAgentEditorClose");
const mergeAgentEditorTitle = document.getElementById("mergeAgentEditorTitle");
const mergeAgentEditorHint = document.getElementById("mergeAgentEditorHint");
const mergeAgentInstruction = document.getElementById("mergeAgentInstruction");
const mergeAgentPreviewWrap = document.getElementById("mergeAgentPreviewWrap");
const mergeAgentPreviewImg = document.getElementById("mergeAgentPreviewImg");
const mergeAgentEditorCancel = document.getElementById("mergeAgentEditorCancel");
const mergeAgentEditorApply = document.getElementById("mergeAgentEditorApply");
const mergeAgentEditorStatus = document.getElementById("mergeAgentEditorStatus");

const IMAGE_EXT_RE = /\.(png|jpe?g|gif|webp|svg)$/i;
const CHAT_COLOR_PRESETS = [
  "#E64B35",
  "#4DBBD5",
  "#00A087",
  "#3C5488",
  "#F39B7F",
  "#8491B4",
  "#D62728",
  "#2CA02C",
  "#FF7F0E",
  "#9467BD",
  "#111827",
  "#B0B0B0",
];
let chatColorState = {
  open: false,
  replaceHash: false,
  hashIndex: -1,
  selected: "#4DBBD5",
};
const KONVA_UNDO_LIMIT = 40;
const PLOTLY_UNDO_LIMIT = 40;

const t = (key, params) => window.MassI18n.t(key, params);

function normalizePath(path) {
  if (!path) return "";
  return String(path).replace(/\\/g, "/");
}

function isImagePath(path) {
  return IMAGE_EXT_RE.test(normalizePath(path));
}

function outputImageParentDir(rel) {
  const parts = String(rel || "").split("/");
  if (parts.length <= 1) return "";
  return parts.slice(0, -1).join("/");
}

function toWorkspaceRel(path) {
  const norm = normalizePath(path);
  const match = norm.match(/(?:outputspace|inputspace)\/[^/]+\/(.+)$/i);
  return match ? match[1] : null;
}

// Markdown and report HTML can contain previously generated workspace links.
function scopedLink(raw, report = false) {
  if (!raw) return "";
  let url;
  try { url = new URL(raw, location.href); } catch { return ""; }
  if (url.origin !== location.origin || !url.pathname.startsWith("/api/sessions/")) return raw;
  if (!activeView || isSharedView || url.pathname.split("/")[3] !== activeView.id) return "";
  if (url.searchParams.has("run") && url.searchParams.get("run") !== activeView.slug) return "";
  if (report && url.pathname.endsWith("/workspace-file")) url.searchParams.set("source_kind", "output");
  url.searchParams.set("run", activeView.slug);
  return url.href;
}

function workspaceFileUrl(sessionId, relOrAbs, version, source = "output") {
  if (!sessionId || sessionId !== activeView?.id) return null;
  const rel = relOrAbs.includes("/") && !relOrAbs.startsWith("outputspace")
    ? toWorkspaceRel(relOrAbs) || relOrAbs.replace(/^\/+/, "")
    : relOrAbs;
  if (!rel || rel.includes("..")) return null;
  const base = `/api/sessions/${sessionId}/workspace-file?rel=${encodeURIComponent(rel)}&source_kind=${source}&run=${encodeURIComponent(activeView.slug)}`;
  if (version == null || version === "") return base;
  return `${base}&v=${encodeURIComponent(String(version))}`;
}

const agentCFigureCardByRel = new Map();

function escapeHtml(text) {
  return String(text ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

let chatMarkdown = null;
const mdRenderTimers = new WeakMap();

function getChatMarkdown() {
  if (chatMarkdown) return chatMarkdown;
  const factory = window.markdownit;
  if (typeof factory !== "function") return null;
  const md = factory({
    html: false,
    linkify: true,
    breaks: true,
  });
  try {
    md.enable(["table", "strikethrough"]);
  } catch {
    /* preset already includes these */
  }
  md.validateLink = (url) => {
    const value = String(url || "").trim();
    return /^(https?:|mailto:)/i.test(value) || value.startsWith("#");
  };
  const defaultLinkOpen =
    md.renderer.rules.link_open ||
    function (tokens, idx, options, env, self) {
      return self.renderToken(tokens, idx, options);
    };
  md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
    tokens[idx].attrSet("href", scopedLink(tokens[idx].attrGet("href")));
    tokens[idx].attrSet("target", "_blank");
    tokens[idx].attrSet("rel", "noopener noreferrer");
    return defaultLinkOpen(tokens, idx, options, env, self);
  };
  md.renderer.rules.image = (tokens, idx) => {
    const token = tokens[idx];
    const src = scopedLink(token.attrGet("src"));
    const alt = token.content || "";
    if (!/^(https?:)/i.test(src) && !src.startsWith("/api/sessions/")) {
      return `<code>${escapeHtml(`[${alt}](${src})`)}</code>`;
    }
    return `<img src="${escapeHtml(src)}" alt="${escapeHtml(alt)}" />`;
  };
  chatMarkdown = md;
  return chatMarkdown;
}

function renderMarkdownSafe(src) {
  const text = String(src ?? "");
  if (!text) return "";
  const parser = getChatMarkdown();
  if (!parser) return `<pre class="md-fallback">${escapeHtml(text)}</pre>`;
  try {
    return parser.render(text);
  } catch {
    return `<pre class="md-fallback">${escapeHtml(text)}</pre>`;
  }
}

function setMessageContent(contentEl, text, { markdown = false, immediate = true, scroll = true } = {}) {
  if (!contentEl) return;
  const raw = String(text ?? "");
  contentEl.dataset.raw = raw;
  const apply = () => {
    mdRenderTimers.delete(contentEl);
    if (!markdown) {
      contentEl.classList.remove("markdown-body");
      contentEl.textContent = raw;
      return;
    }
    contentEl.classList.add("markdown-body");
    contentEl.innerHTML = renderMarkdownSafe(raw);
    if (scroll) scrollMessagesIfPinned();
  };
  if (immediate) {
    const timer = mdRenderTimers.get(contentEl);
    if (timer) clearTimeout(timer);
    apply();
    return;
  }
  const prev = mdRenderTimers.get(contentEl);
  if (prev) clearTimeout(prev);
  mdRenderTimers.set(contentEl, setTimeout(apply, 40));
}

function cacheAgentCFigureCards(cards) {
  agentCFigureCardByRel.clear();
  (cards || []).forEach((fig) => {
    const rel = String(fig?.rel || "").trim();
    if (rel) agentCFigureCardByRel.set(rel, fig);
  });
}

function lookupAgentCFigureCard(rel) {
  const key = String(rel || "").trim();
  return agentCFigureCardByRel.get(key) || null;
}

function buildFigureEcbBlockElements(blocks) {
  const container = document.createElement("div");
  container.className = "report-figure-ecb-grid";
  ["e", "c", "b"].forEach((key) => {
    const block = blocks?.[key];
    if (!block) return;
    const section = document.createElement("div");
    const isPlaceholder = block.status === "placeholder";
    const isPlanFallback = block.status === "plan_fallback";
    section.className = `figure-ecb-block${isPlaceholder ? " figure-ecb-block-placeholder" : ""}${isPlanFallback ? " figure-ecb-block-plan" : ""}`;
    section.dataset.block = key;
    const head = document.createElement("div");
    head.className = "figure-ecb-block-title";
    head.textContent =
      block.title ||
      (key === "e" ? t("report.blockE") : key === "c" ? t("report.blockC") : t("report.blockB"));
    section.appendChild(head);
    const body = document.createElement("div");
    body.className = "figure-ecb-block-body";
    if (isPlaceholder && block.placeholder_reason) {
      const p = document.createElement("p");
      p.className = "figure-ecb-placeholder-text";
      p.textContent = block.placeholder_reason;
      body.appendChild(p);
    } else if (key === "e" && block.bullets?.length) {
      const ul = document.createElement("ul");
      block.bullets.slice(0, 20).forEach((item) => {
        const li = document.createElement("li");
        li.textContent = item;
        ul.appendChild(li);
      });
      body.appendChild(ul);
    } else if (key === "c") {
      const lines = [];
      (block.patterns || []).slice(0, 10).forEach((p) => lines.push(p));
      if (block.group_separation && block.group_separation.toUpperCase() !== "N/A") {
        lines.push(block.group_separation);
      }
      if (lines.length) {
        const ul = document.createElement("ul");
        lines.forEach((line) => {
          const li = document.createElement("li");
          li.textContent = line;
          ul.appendChild(li);
        });
        body.appendChild(ul);
      }
    } else if (key === "b") {
      const parts = [];
      if (block.what_it_shows) parts.push(block.what_it_shows);
      if (block.link_to_objective) parts.push(block.link_to_objective);
      if (block.caveats) parts.push(block.caveats);
      parts.slice(0, 5).forEach((line) => {
        const p = document.createElement("p");
        p.textContent = line;
        body.appendChild(p);
      });
    }
    if (!body.childNodes.length && block.markdown) {
      const p = document.createElement("p");
      p.className = "figure-ecb-placeholder-text";
      p.textContent = String(block.markdown).replace(/^#+\s*/gm, "").trim().slice(0, 400);
      body.appendChild(p);
    }
    if (body.childNodes.length) {
      section.appendChild(body);
      container.appendChild(section);
    }
  });
  return container;
}

function renderReportFigureCard(sessionId, fig) {
  const card = document.createElement("article");
  card.className = "report-figure-card";
  const fid = fig.figure_id || "Figure";
  card.id = `report-fig-${String(fid).replace(/\s+/g, "-")}`;

  const head = document.createElement("div");
  head.className = "report-figure-card-head";
  const idEl = document.createElement("div");
  idEl.className = "report-figure-card-id";
  idEl.textContent = fid;
  head.appendChild(idEl);
  if (fig.plot_type) {
    const meta = document.createElement("div");
    meta.className = "report-figure-card-meta";
    meta.textContent = fig.plot_type;
    head.appendChild(meta);
  }
  card.appendChild(head);

  const imgUrl = fig.rel ? workspaceFileUrl(sessionId, fig.rel) : scopedLink(fig.image_url, true);
  if (imgUrl) {
    const imgWrap = document.createElement("div");
    imgWrap.className = "report-figure-card-image-wrap";
    const img = document.createElement("img");
    img.loading = "lazy";
    img.alt = fid;
    img.onerror = () => { imgWrap.textContent = t("report.imageMissing"); };
    img.src = imgUrl;
    img.addEventListener("click", () => openImageLightbox({ url: img.src, title: img.alt }));
    imgWrap.appendChild(img);
    card.appendChild(imgWrap);
  } else card.append(t("report.imageMissing"));

  if (fig.caption) {
    const cap = document.createElement("div");
    cap.className = "report-figure-card-caption";
    cap.innerHTML = escapeHtml(fig.caption).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    card.appendChild(cap);
  }

  if (fig.blocks && Object.keys(fig.blocks).length) {
    card.appendChild(buildFigureEcbBlockElements(fig.blocks));
  }
  return card;
}

function setReportHtml(container, html) {
  const template = document.createElement("template");
  template.innerHTML = html;
  template.content.querySelectorAll("img[src], a[href]").forEach(el => {
    const attr = el.tagName === "IMG" ? "src" : "href";
    const link = scopedLink(el.getAttribute(attr), true);
    if (link) el.setAttribute(attr, link);
    else el.removeAttribute(attr);
  });
  container.replaceChildren(template.content);
}

function attachReportPages(sessionId, container, figures) {
  const sources = new Map();
  for (const fig of figures || []) {
    if (!Array.isArray(fig.pages) || fig.pages.length < 2 || fig.pages[0].rel !== fig.rel) continue;
    const urls = fig.pages.map(page => workspaceFileUrl(sessionId, page.rel));
    if (urls.every(Boolean)) sources.set(fig.rel, { pages: fig.pages, urls });
  }
  if (!sources.size) return;
  for (const img of container.querySelectorAll("img[src]")) {
    const url = new URL(img.src, location.href);
    if (url.origin !== location.origin || url.pathname !== '/api/sessions/' + sessionId + '/workspace-file') continue;
    const source = sources.get(url.searchParams.get("rel"));
    if (!source) continue;
    const { pages, urls } = source;
    const link = img.closest("a");
    const pager = document.createElement("span");
    pager.className = "report-page-controls";
    const previous = document.createElement("button");
    const next = document.createElement("button");
    previous.type = next.type = "button";
    previous.textContent = t("report.previousPage");
    next.textContent = t("report.nextPage");
    const status = document.createElement("span");
    status.setAttribute("aria-live", "polite");
    const title = img.alt;
    let index = 0;
    function show(i) {
      if (!pages[i]) return;
      index = i;
      previous.disabled = i === 0;
      next.disabled = i === pages.length - 1;
      const key = pages[i].n_rows === 1 ? "report.pageOneRow" : "report.pageRows";
      status.textContent = t(key, { page: i + 1, total: pages.length, rows: pages[i].n_rows });
      img.alt = [title, status.textContent].filter(Boolean).join(" · ");
      img.hidden = false;
      img.src = urls[i];
      if (link) link.href = urls[i];
    }
    img.onerror = () => {
      img.hidden = true;
      status.textContent = t("report.imageMissing");
    };
    previous.onclick = () => show(index - 1);
    next.onclick = () => show(index + 1);
    pager.append(previous, status, next);
    (link || img).after(pager);
    show(0);
  }
}

function renderAgentCReportBody(sessionId, data) {
  const wrap = document.createElement("div");
  wrap.className = "agent-c-report-layout";
  const useFigureFirst =
    data.layout === "figure_first" && Array.isArray(data.figure_cards) && data.figure_cards.length;

  if (useFigureFirst) {
    const title = document.createElement("h2");
    title.className = "report-figure-first-section-title";
    title.textContent = t("report.figureFirstTitle");
    wrap.appendChild(title);

    const grid = document.createElement("div");
    grid.className = "report-figure-first-grid";
    data.figure_cards.forEach((fig) => grid.appendChild(renderReportFigureCard(sessionId, fig)));
    wrap.appendChild(grid);

    const proseHtml = data.prose_html || data.html;
    if (proseHtml) {
      const proseTitle = document.createElement("h2");
      proseTitle.className = "report-figure-first-section-title";
      proseTitle.textContent = t("report.proseSection");
      wrap.appendChild(proseTitle);
      const prose = document.createElement("div");
      prose.className = "report-prose markdown-body agent-c-report-body";
      setReportHtml(prose, proseHtml);
      wrap.appendChild(prose);
    }
  } else {
    const fallback = document.createElement("div");
    fallback.className = "agent-c-report-body";
    setReportHtml(fallback, data.html || `<pre>${escapeHtml(data.markdown || "")}</pre>`);
    wrap.appendChild(fallback);
  }
  attachReportPages(sessionId, wrap, data.figures);
  return wrap;
}

async function syncAgentCReportButton(sessionId) {
  const view = activeView;
  if (sessionId && sessionId !== view?.id) return;
  const seq = Symbol();
  if (view) view.reportRequest = seq;
  openLegacyReportBtn?.classList.add("hidden");
  if (!openAgentCReportBtn || !sessionId || isSharedView) {
    openAgentCReportBtn?.classList.add("hidden");
    hasAgentCReport = false;
    stageReportBtn?.classList.add("hidden");
    return;
  }
  try {
    const res = await sessionFetch(`/api/sessions/${sessionId}/agent-c/report`);
    const report = res.ok ? await res.json() : null;
    if (view !== activeView || view?.reportRequest !== seq) return;
    const current = Boolean(report && !report.historical);
    if (sessionId !== currentSessionId) return;
    hasAgentCReport = current;
    openAgentCReportBtn.classList.toggle("hidden", !current);
    cacheAgentCFigureCards(current ? report.figure_cards : []);
    const extra = current ? "" : "?include_versions=true";
    const options = await sessionFetch(`/api/sessions/${sessionId}/agent-c/report-options${extra}`).catch(() => null);
    const info = options?.ok ? await options.json().catch(() => ({})) : {};
    if (view !== activeView || view?.reportRequest !== seq) return;
    if (sessionId === currentSessionId && !isSharedView) {
      const onlyHistory = !current && info.versions?.length;
      openAgentCReportBtn.dataset.i18n = onlyHistory ? "report.past" : "report.open";
      openAgentCReportBtn.textContent = t(openAgentCReportBtn.dataset.i18n);
      openAgentCReportBtn.classList.toggle("hidden", !current && !onlyHistory);
      openLegacyReportBtn?.classList.toggle("hidden", !info.has_history);
    }
  } catch {
    if (view !== activeView || view?.reportRequest !== seq) return;
    hasAgentCReport = false;
    openAgentCReportBtn.classList.add("hidden");
  }
  if (stageReportBtn && ["COMPLETED", "PARTIAL"].includes(currentWorkflowStatus)) {
    stageReportBtn.classList.toggle("hidden", !hasAgentCReport);
  }
}

function attachAgentCReportButton(messageEl, sessionId) {
  if (!messageEl?.div || !sessionId) return;
  if (messageEl.div.querySelector(".agent-c-report-open-btn")) return;
  const wrap = document.createElement("div");
  wrap.className = "agent-c-report-actions";
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "agent-c-report-open-btn";
  btn.textContent = t("report.open");
  btn.addEventListener("click", () => openAgentCReportViewer(sessionId));
  wrap.appendChild(btn);
  messageEl.div.appendChild(wrap);
}

let reportViewRequest = 0;

async function showReportEdits(sessionId, snapshotId, request) {
  const view = activeView;
  const response = await sessionFetch(`/api/sessions/${sessionId}/agent-c/report-options?snapshot_id=${encodeURIComponent(snapshotId)}`);
  const data = await response.json();
  if (view !== activeView) return;
  if (request !== reportViewRequest || isSharedView) return;
  if (!response.ok) throw new Error(data.detail || response.statusText);
  const notices = (data.unavailable_edits || []).map(item => {
    const note = document.createElement("div");
    note.textContent = `${item.figure_id} · ${item.file} — ${t(item.reason === "groups" ? "report.editGroups" : "report.editSources")}`;
    return note;
  });
  if (!data.edits?.length) {
    agentCReportEdits.replaceChildren(...notices);
    agentCReportEdits.classList.toggle("hidden", !notices.length);
    return;
  }
  const select = document.createElement("select");
  select.style.maxWidth = "100%";
  select.setAttribute("aria-label", t("report.chooseEdit"));
  select.add(new Option(t("report.chooseEdit"), ""));
  data.edits.forEach((item, i) => select.add(new Option(`${item.figure_id} · ${item.file.split("/").pop()}`, String(i))));
  const preview = document.createElement("a");
  preview.textContent = t("report.previewEdit");
  preview.target = "_blank";
  preview.rel = "noopener";
  preview.hidden = true;
  const apply = document.createElement("button");
  apply.type = "button";
  apply.className = "secondary-btn";
  apply.textContent = t("report.applyEdit");
  apply.disabled = true;
  const status = document.createElement("span");
  status.setAttribute("role", "status");
  select.onchange = () => {
    const edit = data.edits[select.value];
    apply.disabled = preview.hidden = !edit;
    if (edit) preview.href = workspaceFileUrl(sessionId, edit.file) + "&edit=" + edit.digest;
    status.textContent = "";
  };
  apply.onclick = async () => {
    if (currentSessionId !== sessionId || isSharedView || request !== reportViewRequest) return;
    select.disabled = apply.disabled = true;
    status.textContent = t("report.reviewing");
    try {
      const res = await sessionFetch(`/api/sessions/${sessionId}/agent-c/run`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          report_only: true, edit: data.edits[select.value],
          model: getEffectiveModelId(), ...getClientLlmPayload(),
        }),
      });
      const result = await res.json().catch(() => ({}));
      if (view !== activeView) return;
      if (!res.ok || !["ok", "partial"].includes(result.status))
        throw new Error(result.detail || result.error || t("report.editFailed"));
      if (sessionId !== currentSessionId) return;
      if (request === reportViewRequest) await openAgentCReportViewer(sessionId);
      if (view !== activeView) return;
      await loadWorkspaceFiles(sessionId);
    } catch (err) {
      if (view !== activeView) return;
      status.textContent = err.message;
      select.disabled = apply.disabled = false;
    }
  };
  agentCReportEdits.replaceChildren(select, " ", preview, " ", apply, " ", status, ...notices);
  agentCReportEdits.classList.remove("hidden");
}

function reportDate(version) {
  return version.replace(/^(....)(..)(..)_(..)(..)(..)_.+$/, "$1-$2-$3  $4:$5:$6");
}

function showReportVersions(sessionId, data) {
  agentCReportHistory.classList.toggle("hidden", !data.versions?.length);
  agentCReportVersions.replaceChildren();
  for (const entry of data.versions || []) {
    const button = document.createElement("button");
    button.type = "button";
    button.title = entry.version;
    button.setAttribute("aria-pressed", String(entry.version === data.version));
    const date = document.createElement("strong");
    date.textContent = reportDate(entry.version);
    const status = document.createElement("span");
    status.className = entry.status === "ok" ? "complete" : "partial";
    status.textContent = t(entry.status === "ok" ? "report.complete" : "report.partial");
    button.append(date, status);
    if (entry.current) {
      const badge = document.createElement("span");
      badge.textContent = t("report.active");
      button.append(badge);
    }
    button.onclick = () => openAgentCReportViewer(sessionId, false, entry);
    agentCReportVersions.append(button);
  }
}

function showReportPdf(sessionId, pdf, original) {
  const copied = pdf && pdf !== original;
  agentCReportOriginal.classList.toggle("hidden", !copied || !original);
  if (copied && original) agentCReportOriginal.href = workspaceFileUrl(sessionId, original);
  agentCReportPdfLink.classList.toggle("hidden", !pdf);
  agentCReportPdfLink.dataset.i18n = copied ? "report.copy" : "report.openPdf";
  agentCReportPdfLink.textContent = t(agentCReportPdfLink.dataset.i18n);
  if (pdf) agentCReportPdfLink.href = workspaceFileUrl(sessionId, pdf);
}

async function openAgentCReportViewer(sessionId, history = false, selected = null) {
  if (!agentCReportViewer || !sessionId || sessionId !== currentSessionId) return;
  const view = activeView;
  const request = ++reportViewRequest;
  if (!selected) showReportVersions(sessionId, {});
  agentCReportNotice.classList.add("hidden");
  agentCReportOriginal.classList.add("hidden");
  agentCReportRegenPdfBtn.disabled = false;
  agentCReportEdits.classList.add("hidden");
  agentCReportEdits.replaceChildren();
  agentCReportBody.innerHTML = `<p class="muted">${t("report.loading")}</p>`;
  agentCReportSummary.textContent = "";
  const downloads = { pdf: "agentCBook", zip: "agentCZip", manifest: "agentCManifest" };
  for (const id of Object.values(downloads)) document.getElementById(id).classList.add("hidden");
  agentCReportPdfLink.classList.add("hidden");
  agentCReportRegenPdfBtn?.classList.add("hidden");
  agentCReportViewer.classList.remove("hidden");
  agentCReportViewer.setAttribute("aria-hidden", "false");
  try {
    const query = selected ? "?" + new URLSearchParams({
      version: selected.version, snapshot_id: selected.snapshot_id
    }) : history ? "?history=true" : "";
    const res = await sessionFetch(`/api/sessions/${sessionId}/agent-c/report${query}`);
    const data = await res.json().catch(() => ({}));
    if (request !== reportViewRequest || activeView !== view) return;
    if (!res.ok) {
      if (!history && !selected) {
        const choices = await sessionFetch(`/api/sessions/${sessionId}/agent-c/report-options?include_versions=true`);
        const options = choices.ok ? await choices.json() : {};
        if (request !== reportViewRequest || activeView !== view) return;
        if (options.versions?.length) {
          showReportVersions(sessionId, options);
          agentCReportBody.textContent = t("report.selectPrevious");
          agentCReportNotice.textContent = data.detail || res.statusText;
          agentCReportNotice.classList.remove("hidden");
          return;
        }
      }
      throw new Error(data.detail || res.statusText);
    }
    showReportVersions(sessionId, data);
    if (!data.historical) cacheAgentCFigureCards(data.figure_cards);
    const label = data.historical ? (data.version ? "report.past" : "report.history") : "report.current";
    const summaryParts = [t(label), data.version ? reportDate(data.version) + " " + t("report.zone") : data.output_dir_rel];
    const notices = [data.facts_error, data.copy_error, data.regenerate_error].filter(Boolean);
    agentCReportNotice.textContent = notices.join(" · ");
    agentCReportNotice.classList.toggle("hidden", !notices.length);
    if (data.manifest_status === "partial") {
      summaryParts.push(t("stage.partialTitle"));
      if (data.warnings?.length) summaryParts.push(data.warnings[0]);
    }
    for (const [key, id] of Object.entries(downloads)) {
      const rel = data.publication?.[key];
      if (!rel) continue;
      const link = document.getElementById(id);
      link.href = workspaceFileUrl(sessionId, rel);
      link.classList.remove("hidden");
    }
    if (data.layout !== "manuscript" && data.insights_summary) summaryParts.push(data.insights_summary);
    const nFig = data.figure_cards?.length || (data.figures?.length || 0) + (data.existing_figures?.length || 0);
    if (nFig) summaryParts.push(t("report.figureCount", { n: nFig }));
    agentCReportSummary.textContent = summaryParts.join(" · ");
    agentCReportBody.innerHTML = "";
    agentCReportBody.appendChild(renderAgentCReportBody(sessionId, data));
    if (!data.historical && !data.facts_error && data.snapshot_id && !isSharedView && !activeView.readOnly) {
      showReportEdits(sessionId, data.snapshot_id, request).catch(err => {
        if (request === reportViewRequest) agentCReportSummary.textContent += " · " + err.message;
      });
    }
    agentCReportRegenPdfBtn?.classList.toggle("hidden", !data.can_regenerate || activeView.readOnly || isSharedView);
    agentCReportRegenPdfBtn?.setAttribute("data-session-id", sessionId);
    agentCReportRegenPdfBtn.dataset.snapshot = data.snapshot_id || "";
    agentCReportRegenPdfBtn.dataset.original = data.original_pdf_rel || "";
    showReportPdf(sessionId, data.pdf_rel, data.original_pdf_rel);
    agentCReportBody.scrollTop = 0;
  } catch (err) {
    if (request !== reportViewRequest) return;
    agentCReportBody.textContent = t("report.loadFailed") + " · " + (err.message || err);
  }
}

function closeAgentCReportViewer() {
  reportViewRequest++;
  if (!agentCReportViewer) return;
  agentCReportViewer.classList.add("hidden");
  agentCReportViewer.setAttribute("aria-hidden", "true");
}

let sessions = [];
let currentSessionId = null;
let activeView = null;
let navigation = 0;
let listRequest = 0;
const drafts = new Map();
const draftFields = ["goalObjectiveInput", "goalDataDescInput", "goalLiteratureInput",
  "welcomeServerPath", "metadataServerPath"];

function sessionFetch(url, options = {}) {
  const view = activeView;
  const path = new URL(url, location.href).pathname;
  if (!view || (path !== "/api/chat/stream" && path.split("/")[3] !== view.id) ||
      (view.readOnly && options.method && options.method !== "GET")) {
    throw new Error(t("session.unavailable"));
  }
  const headers = new Headers(options.headers);
  headers.set("X-MOA-Run", encodeURIComponent(view.slug));
  return fetch(url, { ...options, headers, cache: "no-store" });
}

function saveDraft() {
  if (!activeView || activeView.readOnly) return;
  const fields = draftFields.map(id => document.getElementById(id)?.value || "");
  const papers = Array.from(document.getElementById("goalReferenceFiles").files);
  if (pendingFiles.length || importedServerFiles.length || promptInput.value || papers.length || fields.some(Boolean)) {
    drafts.set(activeView.key, { fields, papers, pendingFiles, importedServerFiles, text: promptInput.value });
  } else {
    drafts.delete(activeView.key);
  }
}

function switchSession(session, { home = false, discard = false } = {}) {
  if (!session?.id || !session.storage_slug) throw new Error(t("err.loadMessages"));
  ++navigation;
  if (discard && activeView) drafts.delete(activeView.key);
  else saveDraft();
  currentSessionId = session.id;
  const key = JSON.stringify([session.id, session.storage_slug]);
  activeView = { key, id: session.id, slug: session.storage_slug, ready: false, review: null };
  forceStopStreamingUI();
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  document.getElementById("scoreStyleModalCancel")?.click();
  closeMetadataEditor();
  for (const button of [semanticEditorSave, plotAgentEditorApply, mergeAgentEditorApply,
    plotlyEditorSave, editorSave, agentCReportRegenPdfBtn]) {
    if (button) button.disabled = false;
  }
  closeAgentCReportViewer();
  closeImageLightbox();
  closeSemanticEditor();
  closeImageEditor();
  closePlotlyEditor();
  closePlotAgentEditor();
  closeMergeAgentEditor();
  clearTimeout(plotlyFontEditTimer);
  agentCReportBody?.replaceChildren();
  agentCReportEdits?.replaceChildren();
  agentCFigureCardByRel.clear();
  hasAgentCReport = false;
  openAgentCReportBtn?.classList.add("hidden");
  openLegacyReportBtn?.classList.add("hidden");
  metadataPreviewInProgress = serverImportInProgress = false;
  metadataEditorSessionId = attachmentOpen = null;
  metadataEditorState = { columns: ["Sample", "Group"], rows: [], source: "empty", confirmed: false };
  metadataTableBody?.replaceChildren();
  document.getElementById("metadataSourceSelect").replaceChildren();
  document.getElementById("metadataSourceLabel").hidden = true;
  if (metadataEditorMeta) metadataEditorMeta.textContent = "";
  document.getElementById("metadataValidation").textContent = "";
  const summary = document.getElementById("metadataSummary");
  if (summary) summary.textContent = "";
  for (const id of ["metadataUploadInput", "metadataEditorServerPath", "metadataBatchGroup",
    "plotAgentInstruction", "mergeAgentInstruction", "fileInput", "goalReferenceFiles"]) {
    const el = document.getElementById(id);
    if (el) el.value = "";
  }
  const role = document.getElementById("metadataBatchRole");
  if (role) role.selectedIndex = 0;
  const draft = drafts.get(key);
  draftFields.forEach((id, i) => {
    const el = document.getElementById(id);
    if (el) el.value = draft?.fields[i] || "";
  });
  if (draft?.papers.length) {
    const references = new DataTransfer();
    for (const file of draft.papers) references.items.add(file);
    document.getElementById("goalReferenceFiles").files = references.files;
  }
  promptInput.value = draft?.text || "";
  promptInput.style.height = "auto";
  pendingFiles = draft?.pendingFiles || [];
  importedServerFiles = draft?.importedServerFiles || [];
  renderAttachments();
  messagesEl.replaceChildren();
  toggleWelcomePanel(false);
  filesPanelHint.textContent = "";
  paperSourceFiles = [];
  galleryInfo.clear();
  void loadWorkspaceFiles(null);
  updateWorkflowStatus("WAITING_INPUT");
  setStatus("");
  updateBrowserUrl(home ? null : session.id);
  renderSessionList();
  return loadSessionView(session.id);
}

let currentWorkflowStatus = "WAITING_INPUT";
let hasAgentCReport = false;
let isSharedView = false;
let metadataEditorSessionId = null;
let metadataPreviewInProgress = false;
let metadataEditorState = {
  columns: ["Sample", "Group"],
  rows: [],
  user_locked: false,
  source: "empty",
};

function setMetadataEditorStatus(text, kind = "") {
  if (!metadataEditorStatus) return;
  metadataEditorStatus.textContent = text || "";
  metadataEditorStatus.classList.toggle("error", kind === "error");
  metadataEditorStatus.classList.toggle("ok", kind === "ok");
}

function formatMetadataSourceKey(source) {
  const key = `metadata.source.${source || "empty"}`;
  const translated = t(key);
  return translated === key ? String(source || "") : translated;
}

function updateMetadataEditorMeta() {
  if (!metadataEditorMeta) return;
  const groups = [
    ...new Set(
      (metadataEditorState.rows || [])
        .map((row) => String(row.Group || row.group || "").trim())
        .filter(Boolean)
    ),
  ];
  const counts = {};
  (metadataEditorState.rows || []).forEach((row) => {
    const group = String(row.Group || row.group || "").trim();
    if (group) counts[group] = (counts[group] || 0) + 1;
  });
  const groupText = groups.length
    ? groups.map((group) => `${group}×${counts[group]}`).join(", ")
    : "-";
  const parts = [
    t("metadata.meta", {
      n: (metadataEditorState.rows || []).length,
      groups: groupText,
      source: formatMetadataSourceKey(metadataEditorState.source),
    }),
  ];
  parts.push(t(metadataEditorState.confirmed ? "metadata.confirmed" : "metadata.notConfirmed"));
  const validation = metadataEditorState.validation;
  if (validation?.role_counts) {
    parts.push(t("metadata.roleSummary", validation.role_counts));
  }
  metadataEditorMeta.textContent = parts.join(" · ");
  const messages = validation?.errors || [];
  const validationEl = document.getElementById("metadataValidation");
  if (validationEl) {
    validationEl.textContent = messages.slice(0, 12).join("；") + (messages.length > 12 ? ` … (${messages.length})` : "");
  }
}

function suggestGroupLabel(sample) {
  let stem = String(sample || "").trim().split(/[/\\]/).pop() || "";
  stem = stem.replace(/\.(mzml|raw|mzxml|cdf|wiff)$/i, "");
  if (/(^|[^A-Za-z0-9])QC([^A-Za-z0-9]|$)/i.test(stem) || stem.toUpperCase().startsWith("QC")) return "QC";
  if (/(^|[^A-Za-z0-9])BLANK([^A-Za-z0-9]|$)/i.test(stem) || stem.toUpperCase().startsWith("BLANK")) return "Blank";
  const tokens = stem.split(/[_-]+/).filter(Boolean);
  if (tokens.length >= 3 && /^\d+$/.test(tokens.at(-1)) && /^\d+$/.test(tokens.at(-2))) {
    return tokens.slice(0, -1).join("-");
  }
  if (tokens.length >= 2 && (/^\d+$/.test(tokens.at(-1)) || /^[A-Za-z]?\d+$/.test(tokens.at(-1)))) {
    for (const candidate of [tokens.at(-2), tokens[0]]) {
      if (candidate && !/^\d+$/.test(candidate) && !/^[A-Za-z]?\d+$/.test(candidate)) return candidate;
    }
  }
  return tokens[0] || stem;
}

function refreshMetadataGroupList() {
  const list = document.getElementById("metadataGroupList");
  if (!list) return;
  const groups = [...new Set((metadataEditorState.rows || [])
    .map((row) => String(row.Group || "").trim())
    .filter(Boolean))].sort();
  list.innerHTML = "";
  groups.forEach((group) => {
    const option = document.createElement("option");
    option.value = group;
    list.appendChild(option);
  });
}

function selectedMetadataRows() {
  if (!metadataTableBody) return [];
  return [...metadataTableBody.querySelectorAll("input[data-row-check]:checked")]
    .map((input) => Number(input.dataset.rowCheck))
    .filter((index) => Number.isInteger(index));
}

function markMetadataEdited() {
  metadataEditorState.confirmed = false;
  metadataEditorState.validation = null;
  metadataEditorState.source = "manual";
}

function renderMetadataEditorTable() {
  if (!metadataTableHead || !metadataTableBody) return;
  const columns = (metadataEditorState.columns || ["Sample", "Group", "SampleType"]).slice();
  if (!columns.includes("Sample")) columns.unshift("Sample");
  if (!columns.includes("Group")) columns.splice(1, 0, "Group");
  if (!columns.includes("SampleType")) columns.splice(2, 0, "SampleType");
  metadataEditorState.columns = columns;
  refreshMetadataGroupList();

  metadataTableHead.innerHTML = "";
  const headRow = document.createElement("tr");
  const checkTh = document.createElement("th");
  const checkAll = document.createElement("input");
  checkAll.type = "checkbox";
  checkAll.addEventListener("change", () => {
    metadataTableBody.querySelectorAll("input[data-row-check]").forEach((input) => {
      input.checked = checkAll.checked;
    });
  });
  checkTh.appendChild(checkAll);
  headRow.appendChild(checkTh);
  columns.forEach((col) => {
    const th = document.createElement("th");
    th.textContent = col;
    headRow.appendChild(th);
  });
  const actionTh = document.createElement("th");
  actionTh.className = "metadata-row-actions";
  headRow.appendChild(actionTh);
  metadataTableHead.appendChild(headRow);

  metadataTableBody.innerHTML = "";
  const rows = metadataEditorState.rows || [];
  if (!rows.length) {
    metadataEditorState.rows = [{ Sample: "", Group: "", SampleType: "sample" }];
  }
  metadataEditorState.rows.forEach((row, rowIndex) => {
    const tr = document.createElement("tr");
    const checkTd = document.createElement("td");
    const check = document.createElement("input");
    check.type = "checkbox";
    check.dataset.rowCheck = String(rowIndex);
    checkTd.appendChild(check);
    tr.appendChild(checkTd);
    columns.forEach((col) => {
      const td = document.createElement("td");
      const input = document.createElement(col === "SampleType" ? "select" : "input");
      if (col === "SampleType") {
        ["", "sample", "qc", "blank"].forEach((value) => {
          const option = document.createElement("option");
          option.value = value;
          option.textContent = value || t("metadata.chooseRole");
          input.appendChild(option);
        });
      } else {
        input.type = "text";
        if (col === "Group") input.setAttribute("list", "metadataGroupList");
      }
      input.value = row[col] != null ? String(row[col]) : "";
      input.dataset.row = String(rowIndex);
      input.dataset.col = col;
      const write = () => {
        if (!metadataEditorState.rows[rowIndex]) metadataEditorState.rows[rowIndex] = {};
        metadataEditorState.rows[rowIndex][col] = input.value;
        markMetadataEdited();
        updateMetadataEditorMeta();
        if (col === "Group") refreshMetadataGroupList();
      };
      input.addEventListener("input", write);
      input.addEventListener("change", write);
      td.appendChild(input);
      tr.appendChild(td);
    });
    const actionTd = document.createElement("td");
    actionTd.className = "metadata-row-actions";
    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "secondary-btn metadata-delete-row";
    delBtn.textContent = "×";
    delBtn.title = t("attach.remove");
    delBtn.addEventListener("click", () => {
      metadataEditorState.rows.splice(rowIndex, 1);
      markMetadataEdited();
      renderMetadataEditorTable();
      updateMetadataEditorMeta();
    });
    actionTd.appendChild(delBtn);
    tr.appendChild(actionTd);
    metadataTableBody.appendChild(tr);
  });
}

function collectMetadataRowsFromTable() {
  if (!metadataTableBody) return [];
  const columns = metadataEditorState.columns || ["Sample", "Group"];
  const rows = [];
  metadataTableBody.querySelectorAll("tr").forEach((tr) => {
    const row = {};
    tr.querySelectorAll("[data-col]").forEach((input) => {
      row[input.dataset.col] = input.value;
    });
    const sample = String(row.Sample || "").trim();
    if (!sample && columns.every((col) => !String(row[col] || "").trim())) {
      return;
    }
    rows.push(row);
  });
  return rows;
}

function applyMetadataPreview(data) {
  const select = document.getElementById("metadataSourceSelect");
  const candidates = data.candidates || [];
  document.getElementById("metadataSourceLabel").hidden = candidates.length < 2;
  select.replaceChildren(...candidates.map(name => new Option(name, name)));
  if (!data.selected) select.prepend(new Option(t("metadata.chooseTable"), ""));
  select.value = data.selected || "";
  metadataEditorState = { ...data, columns: data.columns || ["Sample", "Group", "SampleType"],
    rows: data.rows || [], confirmed: Boolean(data.confirmed), source: data.source || "manual" };
  renderMetadataEditorTable();
  updateMetadataEditorMeta();
}

async function refreshMetadataSummary(sessionId) {
  const view = activeView;
  if (sessionId && sessionId !== view?.id) return;
  const seq = Symbol();
  if (view) view.summaryRequest = seq;
  if (!view || view.readOnly) return;
  view.confirmedGroups = false;
  const summary = document.getElementById("metadataSummary");
  if (!summary || isSharedView) return;
  try {
    const res = await sessionFetch(`/api/sessions/${sessionId}/metadata`);
    const data = await res.json();
    if (view !== activeView || view?.summaryRequest !== seq) return;
    if (!res.ok || currentSessionId !== sessionId) return;
    activeView.confirmedGroups = data.confirmed;
    const validation = data.validation || {};
    summary.textContent = [t(data.confirmed ? "metadata.confirmed" : "metadata.notConfirmed"),
      t("metadata.roleSummary", validation.role_counts || { sample: 0, qc: 0, blank: 0 }),
      (validation.biological_groups || []).join(", ")].filter(Boolean).join(" · ");
  } catch {
    if (view !== activeView || view?.summaryRequest !== seq) return;
    summary.textContent = t("metadata.summaryUnavailable");
  }
}

function setMetadataControls() {
  const busy = (workflowIsBusy() || sessionLocked())
    || isSharedView || serverImportInProgress;
  ["editMetadataBtn", "metadataQuickEditBtn", "metadataReadPathBtn", "metadataUploadBtn", "welcomeEditMetadataBtn",
    "metadataServerPath", "metadataEditorServerPath", "metadataEditorReadPathBtn", "metadataEditorUploadBtn",
    "metadataSourceSelect", "metadataEditorSave", "metadataInferBtn", "metadataSplitGroupBtn", "metadataApplyGroupBtn",
    "metadataApplyRoleBtn", "metadataBatchGroup", "metadataBatchRole"].forEach(id => {
      const control = document.getElementById(id);
      if (control) control.disabled = busy || metadataPreviewInProgress;
    });
}

async function prepareMetadataSession() {
  const view = activeView;
  if (isSharedView || (workflowIsBusy() || sessionLocked())
      || serverImportInProgress) {
    setStatus(t("metadata.busy"));
    return false;
  }
  try {
    if (!activeView?.ready || activeView.readOnly) return false;
    if (pendingFiles.length) {
      await uploadPendingFiles(currentSessionId);
      if (view !== activeView) return;
      await loadWorkspaceFiles(currentSessionId);
      if (view !== activeView) return;
    }
    return true;
  } catch (err) {
    if (view !== activeView) return;
    setStatus(t("metadata.loadFail", { msg: err.message }));
    return false;
  }
}

async function previewMetadataInput(file = null, serverPath = null) {
  const view = activeView;
  if (metadataPreviewInProgress) return;
  metadataPreviewInProgress = true;
  setMetadataControls();
  try {
    if (!(await prepareMetadataSession())) return;
    if (view !== activeView) return;
    const sessionId = currentSessionId;
    const path = serverPath ?? document.getElementById("metadataServerPath")?.value.trim();
    if (!file && !path) { setStatus(t("metadata.pathNeeded")); return; }
    let res;
    if (file) {
      const form = new FormData();
      form.append("file", file, file.name);
      res = await sessionFetch(`/api/sessions/${sessionId}/metadata/preview-upload`, { method: "POST", body: form });
    } else {
      res = await sessionFetch(`/api/sessions/${sessionId}/metadata/preview`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path }),
      });
    }
    const data = await res.json();
    if (view !== activeView) return;
    if (!res.ok) throw new Error(data.detail?.message || data.detail || t("metadata.pathNeeded"));
    if (currentSessionId !== sessionId) return;
    metadataEditorSessionId = sessionId;
    metadataEditor.classList.remove("hidden");
    metadataEditor.setAttribute("aria-hidden", "false");
    applyMetadataPreview(data);
    setMetadataEditorStatus(t("metadata.previewOnly"));
  } catch (err) {
    if (view !== activeView) return;
    setStatus(t("metadata.loadFail", { msg: err.message }));
  } finally {
    if (view === activeView) {
      metadataPreviewInProgress = false;
      setMetadataControls();
    }
  }
}

document.getElementById("metadataSourceSelect").addEventListener("change", async (event) => {
  const view = activeView;
  const select = event.target;
  if (!select.value || metadataPreviewInProgress || metadataEditorSessionId !== currentSessionId) {
    select.value = metadataEditorState.selected || "";
    return;
  }
  metadataPreviewInProgress = true;
  setMetadataControls();
  try {
    setMetadataEditorStatus(t("files.refreshing"));
    await loadMetadataEditorState(currentSessionId, select.value);
    if (view === activeView) setMetadataEditorStatus("");
  } catch (err) {
    if (view !== activeView) return;
    select.value = metadataEditorState.selected || "";
    setMetadataEditorStatus(t("metadata.loadFail", { msg: err.message }), "error");
  } finally {
    if (view === activeView) {
      metadataPreviewInProgress = false;
      setMetadataControls();
    }
  }
});

async function loadMetadataEditorState(sessionId, selection = "") {
  const view = activeView;
  const query = selection ? "?selection=" + encodeURIComponent(selection) : "";
  const res = await sessionFetch(`/api/sessions/${sessionId}/metadata${query}`);
  const data = await res.json().catch(() => ({}));
  if (view !== activeView) return;
  if (!res.ok) throw new Error(data.detail || t("metadata.loadFail", { msg: "" }));
  if (sessionId !== currentSessionId) return;
  metadataEditorSessionId = sessionId;
  applyMetadataPreview(data);
  if (!metadataEditorState.rows.length) {
    metadataEditorState.rows = [{ Sample: "", Group: "" }];
  }
  renderMetadataEditorTable();
  updateMetadataEditorMeta();
}

function closeMetadataEditor() {
  if (!metadataEditor) return;
  metadataEditor.classList.add("hidden");
  metadataEditor.setAttribute("aria-hidden", "true");
  setMetadataEditorStatus("");
}

async function openMetadataEditor() {
  const view = activeView;
  if (metadataPreviewInProgress) return;
  metadataPreviewInProgress = true;
  setMetadataControls();
  try {
    if (!(await prepareMetadataSession())) return;
    if (view !== activeView) return;
    if (!metadataEditor || !currentSessionId || isSharedView) return;
    applyMetadataPreview({ rows: [], source: "empty" });
    setMetadataEditorStatus(t("files.refreshing"));
    metadataEditor.classList.remove("hidden");
    metadataEditor.setAttribute("aria-hidden", "false");
    await loadMetadataEditorState(currentSessionId);
    if (view !== activeView) return;
    setMetadataEditorStatus("");
  } catch (err) {
    if (view !== activeView) return;
    setMetadataEditorStatus(t("metadata.loadFail", { msg: err.message }), "error");
  } finally {
    if (view === activeView) {
      metadataPreviewInProgress = false;
      setMetadataControls();
    }
  }
}

function addMetadataRow() {
  metadataEditorState.confirmed = false;
  metadataEditorState.validation = null;
  metadataEditorState.source = "manual";
  metadataEditorState.rows = metadataEditorState.rows || [];
  metadataEditorState.rows.push({ Sample: "", Group: "" });
  renderMetadataEditorTable();
  updateMetadataEditorMeta();
}

function addMetadataColumn() {
  const name = window.prompt(t("metadata.colPrompt"));
  if (!name) return;
  const col = String(name).trim();
  if (!col) return;
  if ((metadataEditorState.columns || []).includes(col)) return;
  metadataEditorState.confirmed = false;
  metadataEditorState.validation = null;
  metadataEditorState.source = "manual";
  metadataEditorState.columns = [...(metadataEditorState.columns || ["Sample", "Group"]), col];
  metadataEditorState.rows = (metadataEditorState.rows || []).map((row) => ({ ...row, [col]: row[col] || "" }));
  renderMetadataEditorTable();
}

async function saveMetadataEditor() {
  const view = activeView;
  const sessionId = metadataEditorSessionId;
  if (!sessionId || sessionId !== currentSessionId || isSharedView || metadataPreviewInProgress) return;
  const rows = collectMetadataRowsFromTable();
  if (!rows.length) {
    setMetadataEditorStatus(t("metadata.saveFail", { msg: "empty rows" }), "error");
    return;
  }
  metadataPreviewInProgress = true;
  setMetadataControls();
  const tableControls = [...metadataTableBody.querySelectorAll("input, select, button")];
  tableControls.forEach(control => { control.disabled = true; });
  setMetadataEditorStatus("");
  try {
    const res = await sessionFetch(`/api/sessions/${sessionId}/metadata`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rows,
        source: ["server", "upload"].includes(metadataEditorState.source) ? metadataEditorState.source : "manual",
        source_path: metadataEditorState.source_path || null }),
    });
    const data = await res.json().catch(() => ({}));
    if (view !== activeView) return;
    if (!res.ok) throw new Error(data.detail || t("metadata.saveFail", { msg: "" }));
    if (currentSessionId !== sessionId) return;
    applyMetadataPreview(data);
    setMetadataEditorStatus(t("metadata.saveOk"), "ok");
    if (data.workflow_status === "AWAITING_APPROVAL") {
      await loadSessionView(sessionId);
    } else {
      if (data.workflow_status) updateWorkflowStatus(data.workflow_status);
      await loadWorkspaceFiles(sessionId);
    }
    if (view !== activeView) return;
  } catch (err) {
    if (view !== activeView) return;
    setMetadataEditorStatus(t("metadata.saveFail", { msg: err.message }), "error");
  } finally {
    if (view === activeView) {
      metadataPreviewInProgress = false;
      tableControls.forEach(control => { control.disabled = false; });
      setMetadataControls();
    }
  }
}

async function inferMetadataFromFiles() {
  const view = activeView;
  if (!currentSessionId || isSharedView) return;
  if (!window.confirm(t("metadata.inferConfirm"))) return;
  if (metadataInferBtn) metadataInferBtn.disabled = true;
  setMetadataEditorStatus("");
  try {
    const res = await sessionFetch(`/api/sessions/${currentSessionId}/metadata/infer`, { method: "POST" });
    const data = await res.json().catch(() => ({}));
    if (view !== activeView) return;
    if (!res.ok) throw new Error(data.detail || t("metadata.inferFail", { msg: "" }));
    applyMetadataPreview(data);
    setMetadataEditorStatus(t("metadata.inferOk"), "ok");
    await loadWorkspaceFiles(currentSessionId);
    if (view !== activeView) return;
  } catch (err) {
    if (view !== activeView) return;
    setMetadataEditorStatus(t("metadata.inferFail", { msg: err.message }), "error");
  } finally {
    if (view === activeView) {
      if (metadataInferBtn) metadataInferBtn.disabled = false;
    }
  }
}

let pendingFiles = [];
let importedServerFiles = [];
let serverImportInProgress = false;
let attachmentOpen = null;
let isStreaming = false;
let activeStreamAbort = null;
const stoppingSessions = new Set();
const resettingSessions = new Set();
const watchingStops = new Set();

function sessionLocked() {
  return !activeView?.ready || activeView.readOnly || currentWorkflowStatus === "CANCELLING" ||
    stoppingSessions.has(currentSessionId) || resettingSessions.has(currentSessionId);
}
let messagesPinToBottom = true;
let messagesScrollLock = 0;
let messagesFollowRaf = 0;
let messagesSizeObserver = null;
let appRuntime = null;
let runtimeMessageKey = "runtime.detecting";
let serverLlmDefaults = {
  model: "",
  base_url: "",
  providers: [],
  has_server_key: false,
};
const LLM_CONFIG_STORAGE_KEY = "massagent_llm_config_v1";

function getLlmProviders() {
  return serverLlmDefaults.providers || [];
}

function maskApiKey(key) {
  const raw = String(key || "").trim();
  if (!raw) return "";
  if (raw.length <= 8) return "***";
  return `${raw.slice(0, 4)}…${raw.slice(-4)}`;
}

function isProbablySafeBaseUrl(url) {
  const raw = String(url || "").trim();
  if (!raw) return true;
  try {
    const u = new URL(raw);
    if (!["http:", "https:"].includes(u.protocol)) return false;
    const host = (u.hostname || "").toLowerCase();
    if (!host) return false;
    if (u.username || u.password) return false;
    if (
      host === "localhost" ||
      host === "127.0.0.1" ||
      host === "0.0.0.0" ||
      host === "metadata" ||
      host === "metadata.google.internal" ||
      host === "169.254.169.254"
    ) {
      return host === "localhost" || host === "127.0.0.1";
    }
    if (/^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[0-1])\.)/.test(host)) return false;
    if (u.protocol === "http:" && host !== "localhost" && host !== "127.0.0.1") return false;
    return true;
  } catch {
    return false;
  }
}

function loadClientLlmConfig() {
  try {
    const raw = localStorage.getItem(LLM_CONFIG_STORAGE_KEY);
    if (!raw) return { provider: "server", base_url: "", api_key: "", model: "" };
    const parsed = JSON.parse(raw);
    return {
      provider: String(parsed.provider || "server"),
      base_url: String(parsed.base_url || "").trim(),
      api_key: String(parsed.api_key || "").trim(),
      model: String(parsed.model || "").trim(),
    };
  } catch {
    return { provider: "server", base_url: "", api_key: "", model: "" };
  }
}

function saveClientLlmConfig(cfg) {
  try {
    if (!cfg) localStorage.removeItem(LLM_CONFIG_STORAGE_KEY);
    else localStorage.setItem(LLM_CONFIG_STORAGE_KEY, JSON.stringify(cfg));
    return true;
  } catch {
    setLlmSettingsStatus(t("llmSettings.storageDenied"), "error");
    return false;
  }
}

/** 请求体里附带的自定义 LLM 字段（无自定义时为空对象） */
function getClientLlmPayload() {
  const cfg = loadClientLlmConfig();
  if (cfg.provider === "server" || !cfg.api_key) {
    return {};
  }
  if (cfg.base_url && !isProbablySafeBaseUrl(cfg.base_url)) {
    console.warn("[llm] skipped unsafe base_url from localStorage");
    return {};
  }
  const payload = { llm_api_key: cfg.api_key };
  if (cfg.base_url) payload.llm_base_url = cfg.base_url;
  return payload;
}

function getEffectiveModelId() {
  const cfg = loadClientLlmConfig();
  return (modelSelect?.value || cfg.model || serverLlmDefaults.model || "").trim() || null;
}

function updateLlmSettingsButton() {
  if (!llmSettingsBtn) return;
  const cfg = loadClientLlmConfig();
  const custom = cfg.provider !== "server" && Boolean(cfg.api_key);
  llmSettingsBtn.classList.toggle("active", custom);
  llmSettingsBtn.title = custom
    ? t("llmSettings.usingCustom")
    : t("llmSettings.usingServer");
  if (llmSettingsMode) {
    if (custom) {
      llmSettingsMode.textContent = t("llmSettings.modeCustom", {
        provider: cfg.provider,
        key: maskApiKey(cfg.api_key),
        model: getEffectiveModelId() || "-",
      });
    } else {
      llmSettingsMode.textContent = t("llmSettings.modeServer", {
        model: serverLlmDefaults.model || modelSelect?.value || "-",
      });
    }
  }
}

function setLlmSettingsStatus(text, kind) {
  if (!llmSettingsStatus) return;
  llmSettingsStatus.textContent = text || "";
  llmSettingsStatus.className = "plot-agent-editor-status";
  if (kind === "error") llmSettingsStatus.classList.add("error");
  if (kind === "ok") llmSettingsStatus.classList.add("ok");
}

function fillModelSuggestions(providerId) {
  if (!llmModelSuggestions) return;
  llmModelSuggestions.innerHTML = "";
  const hit = getLlmProviders().find((p) => p.id === providerId);
  const models = hit?.models || [];
  models.forEach((name) => {
    const opt = document.createElement("option");
    opt.value = name;
    llmModelSuggestions.appendChild(opt);
  });
}

function fillLlmProviderSelect(providers) {
  if (!llmProviderSelect) return;
  const list = providers?.length ? providers : getLlmProviders();
  const prev = llmProviderSelect.value;
  llmProviderSelect.innerHTML = "";
  list.forEach((p) => {
    const opt = document.createElement("option");
    opt.value = p.id;
    opt.textContent = p.label || p.id;
    opt.dataset.baseUrl = p.base_url || "";
    opt.dataset.modelHint = p.model_hint || "";
    llmProviderSelect.appendChild(opt);
  });
  if (prev && [...llmProviderSelect.options].some((o) => o.value === prev)) {
    llmProviderSelect.value = prev;
  }
}

function applyProviderPreset(providerId, { forceFields = false } = {}) {
  const providers = getLlmProviders();
  const hit = providers.find((p) => p.id === providerId) || providers[0];
  if (!hit || !llmProviderSelect) return;
  llmProviderSelect.value = hit.id;
  fillModelSuggestions(hit.id);
  const isServer = hit.id === "server";
  if (llmBaseUrlInput) {
    llmBaseUrlInput.disabled = isServer;
    llmBaseUrlInput.placeholder = isServer
      ? serverLlmDefaults.base_url || "server default"
      : hit.base_url || "https://...";
  }
  if (llmApiKeyInput) {
    llmApiKeyInput.disabled = isServer;
    if (isServer && forceFields) llmApiKeyInput.value = "";
  }
  if (isServer) {
    if (forceFields || !(llmBaseUrlInput?.value || "").trim()) {
      if (llmBaseUrlInput) llmBaseUrlInput.value = serverLlmDefaults.base_url || "";
    }
    if (forceFields || !(llmModelInput?.value || "").trim()) {
      if (llmModelInput) llmModelInput.value = serverLlmDefaults.model || "";
    }
    return;
  }
  if (forceFields || !(llmBaseUrlInput?.value || "").trim()) {
    if (llmBaseUrlInput) llmBaseUrlInput.value = hit.base_url || "";
  }
  if (forceFields || !(llmModelInput?.value || "").trim()) {
    if (llmModelInput) {
      llmModelInput.value = hit.model_hint || serverLlmDefaults.model || "";
    }
  }
}

function openLlmSettingsModal() {
  if (!llmSettingsModal) return;
  fillLlmProviderSelect(getLlmProviders());
  const cfg = loadClientLlmConfig();
  const provider = cfg.provider || "server";
  if (llmProviderSelect) llmProviderSelect.value = provider;
  applyProviderPreset(provider, { forceFields: false });
  if (llmBaseUrlInput) {
    llmBaseUrlInput.value =
      cfg.base_url ||
      (provider === "server" ? serverLlmDefaults.base_url : "") ||
      llmBaseUrlInput.value ||
      "";
  }
  if (llmApiKeyInput) {
    llmApiKeyInput.value = cfg.api_key || "";
    llmApiKeyInput.type = "password";
  }
  if (llmApiKeyToggle) llmApiKeyToggle.textContent = t("llmSettings.showKey");
  if (llmModelInput) {
    llmModelInput.value = modelSelect?.value || cfg.model || serverLlmDefaults.model || "";
  }
  updateLlmSettingsButton();
  setLlmSettingsStatus("");
  llmSettingsModal.classList.remove("hidden");
  llmSettingsModal.setAttribute("aria-hidden", "false");
}

function closeLlmSettingsModal() {
  if (!llmSettingsModal) return;
  llmSettingsModal.classList.add("hidden");
  llmSettingsModal.setAttribute("aria-hidden", "true");
  if (llmApiKeyInput) llmApiKeyInput.type = "password";
}

function syncModelSelectFromSettings(modelId) {
  if (!modelSelect) return;
  if (!modelId) { modelSelect.value = ""; return; }
  const exists = [...modelSelect.options].some((o) => o.value === modelId);
  if (!exists) {
    const opt = document.createElement("option");
    opt.value = modelId;
    opt.textContent = modelId;
    modelSelect.insertBefore(opt, modelSelect.firstChild);
  }
  modelSelect.value = modelId;
}

function validateLlmForm({ requireKey = true } = {}) {
  const provider = llmProviderSelect?.value || "server";
  if (provider === "server") return { ok: true };
  const baseUrl = (llmBaseUrlInput?.value || "").trim();
  const apiKey = (llmApiKeyInput?.value || "").trim();
  const model = (llmModelInput?.value || "").trim();
  if (!baseUrl) {
    return { ok: false, msg: t("llmSettings.needBaseUrl") };
  }
  if (!isProbablySafeBaseUrl(baseUrl)) {
    return { ok: false, msg: t("llmSettings.unsafeBaseUrl") };
  }
  if (requireKey && !apiKey) {
    return { ok: false, msg: t("llmSettings.needApiKey") };
  }
  if (!model) {
    return { ok: false, msg: t("llmSettings.needModel") };
  }
  return { ok: true, provider, baseUrl, apiKey, model };
}

async function probeLlmSettings() {
  setLlmSettingsStatus(t("llmSettings.probing"));
  try {
    const provider = llmProviderSelect?.value || "server";
    let body;
    if (provider === "server") {
      body = {
        model: (llmModelInput?.value || "").trim() || serverLlmDefaults.model || null,
        llm_api_key: null,
        llm_base_url: null,
      };
    } else {
      const checked = validateLlmForm({ requireKey: true });
      if (!checked.ok) throw new Error(checked.msg);
      body = {
        model: checked.model,
        llm_api_key: checked.apiKey,
        llm_base_url: checked.baseUrl,
      };
    }
    const res = await fetch("/api/llm/probe", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const detail = data.detail;
      throw new Error(
        typeof detail === "string"
          ? detail
          : Array.isArray(detail)
            ? detail.map((d) => d.msg || d).join("; ")
            : res.statusText || "probe failed"
      );
    }
    setLlmSettingsStatus(
      t("llmSettings.probeOk", { preview: data.preview || data.model || "ok" }),
      "ok"
    );
  } catch (err) {
    setLlmSettingsStatus(t("llmSettings.probeFail", { msg: err.message || String(err) }), "error");
  }
}

function saveLlmSettingsFromModal() {
  const provider = llmProviderSelect?.value || "server";
  if (provider === "server") {
    const model = llmModelInput.value.trim() || serverLlmDefaults.model || "";
    if (!saveClientLlmConfig({provider: "server", model})) return;
    syncModelSelectFromSettings(model);
    updateLlmSettingsButton();
    setLlmSettingsStatus(t("llmSettings.saved"), "ok");
    setTimeout(closeLlmSettingsModal, 350);
    return;
  }
  const checked = validateLlmForm({ requireKey: true });
  if (!checked.ok) {
    setLlmSettingsStatus(t("llmSettings.probeFail", { msg: checked.msg }), "error");
    return;
  }
  if (!saveClientLlmConfig({
    provider: checked.provider,
    base_url: checked.baseUrl,
    api_key: checked.apiKey,
    model: checked.model,
  })) return;
  syncModelSelectFromSettings(checked.model);
  updateLlmSettingsButton();
  setLlmSettingsStatus(t("llmSettings.saved"), "ok");
  setTimeout(closeLlmSettingsModal, 400);
}

let imageEditorState = {
  stage: null,
  layer: null,
  transformer: null,
  selectedNode: null,
  displayScale: 1,
  sourceRel: "",
  sourceTitle: "",
  editMeta: null,
  imageNode: null,
  rasterCanvas: null,
  rasterCtx: null,
  pickedRasterColor: null,
  eyedropperActive: false,
};
let plotlyEditorState = {
  sourceRel: "",
  sourceTitle: "",
  selectedTrace: null,
};
let semanticEditorState = {
  sourceRel: "",
  sourceTitle: "",
  plotType: "",
  config: null,
  metadataColumns: [],
  previewTimer: null,
  previewRequest: 0,
};
let paperSourceFiles = [];
const galleryInfo = new Map();
let konvaHistory = [];
let konvaHistoryIndex = -1;
let plotlyHistory = [];
let plotlyHistoryIndex = -1;
let plotAgentState = {
  sourceRel: "",
  sourceTitle: "",
  echartsInstance: null,
  vegaView: null,
};
let mergeAgentState = {
  sourceRel: "",
  sourceTitle: "",
};
function getUrlParams() {
  return new URLSearchParams(window.location.search);
}

function updateBrowserUrl(sessionId) {
  const url = new URL(window.location.href);
  url.hash = "";
  url.search = "";
  if (sessionId) url.searchParams.set("session", sessionId);
  window.history.replaceState({}, "", url.toString());
}

function formatSize(bytes) {
  const n = Number(bytes) || 0;
  if (n < 1024) return `${n} B`;
  if (n < 1024 ** 2) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 ** 3) return `${(n / 1024 ** 2).toFixed(1)} MB`;
  return `${(n / 1024 ** 3).toFixed(2)} GB`;
}

function displayTime(t) {
  if (!t) return "";
  const date = new Date(t);
  return Number.isNaN(date.getTime()) ? String(t)
    : date.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit", hour12: false});
}

function setStatus(text) {
  statusText.textContent = text || "";
}

function setSharedViewMode(enabled) {
  isSharedView = enabled;
  document.body.classList.toggle("shared-view", enabled);
  sharedBanner.classList.toggle("hidden", !enabled);
  composer.classList.toggle("hidden", enabled);
  newSessionBtn.disabled = enabled;
  clearSessionBtn.disabled = enabled;
  shareBtn.disabled = enabled;
  attachBtn.disabled = enabled;
  if (editMetadataBtn) editMetadataBtn.disabled = enabled;
  filesPanel.classList.toggle("hidden", enabled);
  setMetadataControls();
}

function createDownloadLink(sessionId, rel, label, source = "output") {
  const url = workspaceFileUrl(sessionId, rel, null, source);
  if (!url) return null;
  const link = document.createElement("a");
  link.className = "file-download-link";
  link.href = url;
  link.download = String(rel).split("/").pop() || "download";
  link.textContent = label || t("files.download");
  link.title = t("files.download");
  link.addEventListener("click", (event) => event.stopPropagation());
  return link;
}

function renderFileTree(listEl, files, emptyMsg, { sessionId = null, excludeImages = false, source = "output" } = {}) {
  listEl.innerHTML = "";
  const list = (files || []).filter((file) => !excludeImages || !isImagePath(file.name));
  if (!list.length) {
    const li = document.createElement("li");
    li.className = "file-empty";
    li.textContent = emptyMsg;
    listEl.appendChild(li);
    return;
  }
  let offset = 0;
  function more() {
    const page = list.slice(offset, offset + 100);
    offset += page.length;
    page.forEach((file) => {
      const li = document.createElement("li");
      li.className = "file-item";
      li.title = file.name || "";

      const main = document.createElement("div");
      main.className = "file-item-main";
      const name = document.createElement("span");
      name.className = "file-name";
      name.textContent = file.name;
      const meta = document.createElement("span");
      meta.className = "file-meta";
      meta.textContent = formatSize(file.size || 0);
      main.appendChild(name);
      main.appendChild(meta);
      li.appendChild(main);

      if (sessionId && !isSharedView) {
        const download = createDownloadLink(sessionId, file.name, null, source);
        if (download) li.appendChild(download);
      }
      listEl.appendChild(li);
    });
    if (offset < list.length) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = t("files.more", {n: list.length - offset});
      button.onclick = () => { button.remove(); more(); };
      listEl.append(button);
    }
  }
  more();
}

function galleryLabels(name) {
  const info = galleryInfo.get(name) || {};
  const en = window.MassI18n.getLang() === "en";
  const index = en ? 1 : 0;
  return {
    category: info.category_labels?.[index] || (en ? "Unclassified" : "未分类"),
    type: info.type_labels?.[index] || (en ? "Unspecified type" : "图型待确认"),
    title: [info.name, info.groups].filter(Boolean).join(" · "),
  };
}

// Both views group by identifiers. The user's selected panel order is independent.
function gallerySections(root, names, closed = new Set(), prefix = "") {
  const categories = new Map();
  const slots = new Map();
  for (const name of names) {
    const info = galleryInfo.get(name) || {};
    const id = info.category || "";
    if (!categories.has(id)) categories.set(id, new Map());
    const groups = categories.get(id);
    const type = info.type === "custom" ? "custom/" + info.name : info.type || "";
    if (!groups.has(type)) groups.set(type, []);
    groups.get(type).push(name);
  }
  const ordered = map => [...map.keys()].sort((a, b) => Number(!a) - Number(!b) || a.localeCompare(b));
  for (const id of ordered(categories)) {
    const groups = categories.get(id);
    const detail = document.createElement("details");
    detail.className = "gallery-category";
    detail.dataset.category = prefix + id;
    detail.open = !closed.has(detail.dataset.category);
    const heading = document.createElement("summary");
    detail.append(heading);
    let count = 0;
    for (const type of ordered(groups)) {
      const paths = groups.get(type).sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
      const labels = galleryLabels(paths[0]);
      const group = document.createElement("div");
      group.className = "gallery-type";
      const title = document.createElement("strong");
      title.textContent = labels.type + " (" + paths.length + ")";
      group.append(title);
      detail.append(group);
      count += paths.length;
      heading.textContent = labels.category + " (" + count + ")";
      for (const path of paths) slots.set(path, group);
    }
    root.append(detail);
  }
  return slots;
}

function closedCategories(root) {
  return new Set([...root.querySelectorAll(".gallery-category:not([open])")].map(el => el.dataset.category));
}

function renderOutputImageGallery(files, sessionId) {
  if (!outputImageGallery) return;
  const closed = closedCategories(outputImageGallery);
  outputImageGallery.replaceChildren();
  galleryInfo.clear();
  const fileNames = new Set((files || []).map(file => file.name));
  const paired = new Set();
  const images = [];
  for (const file of files || []) {
    if (!isImagePath(file.name)) continue;
    galleryInfo.set(file.name, file.gallery || {});
    if (file.vector && fileNames.has(file.vector)) paired.add(file.vector);
    if (!file.gallery_source || !fileNames.has(file.gallery_source)) images.push(file);
  }
  const visible = images.filter(file => !paired.has(file.name));
  paperSourceFiles = visible.filter(file => file.image_status === "current" && !isMergedFigureRel(file.name)).map(file => file.name);
  if (outputImageGalleryWrap) {
    outputImageGalleryWrap.classList.toggle("hidden", images.length === 0);
  }
  outputImageGallery.classList.toggle("hidden", images.length === 0);
  if (!images.length || !sessionId || isSharedView) return;

  const slots = new Map();
  for (const state of ["current", "history", "review", "invalid", "unknown"]) {
    const names = visible.filter(file => (file.image_status || "unknown") === state).map(file => file.name);
    if (!names.length) continue;
    const heading = document.createElement("strong");
    heading.textContent = t("gallery." + state) + " (" + names.length + ")";
    outputImageGallery.append(heading);
    for (const [path, group] of gallerySections(outputImageGallery, names, closed, state + "/")) {
      slots.set(path, group);
    }
  }
  const visibleByName = new Map(visible.map(file => [file.name, file]));
  slots.forEach((group, name) => {
    const file = visibleByName.get(name);
    const version = file.modified || file.size || null;
    const url = workspaceFileUrl(sessionId, file.name, version);
    if (!url) return;

    const item = document.createElement("article");
    item.className = "output-image-item";

    const thumbBtn = document.createElement("button");
    thumbBtn.type = "button";
    thumbBtn.className = "output-image-thumb";
    const img = document.createElement("img");
    img.loading = "lazy";
    img.alt = file.name;
    img.src = url;
    thumbBtn.appendChild(img);
    thumbBtn.addEventListener("click", () => {
      openImageLightbox({
        url: img.currentSrc || img.src || url,
        title: file.name.split("/").pop(),
      });
    });

    const side = document.createElement("div");
    side.className = "output-image-side";
    const title = document.createElement("div");
    title.className = "output-image-name";
    const baseName = file.name.split("/").pop();
    title.textContent = baseName;
    title.title = file.name;
    if (String(file.name || "").startsWith("merged_figures/")) {
      const badge = document.createElement("span");
      badge.className = "output-image-merge-badge";
      badge.textContent = t("image.mergeBadge");
      title.prepend(badge, " ");
    }
    const meta = document.createElement("div");
    meta.className = "output-image-meta";
    meta.textContent = [galleryLabels(file.name).title, outputImageParentDir(file.name),
      formatSize(file.size || 0)].filter(Boolean).join(" · ");
    const download = createDownloadLink(sessionId, file.name, t("image.download"));
    if (download) download.classList.add("output-image-download");
    const svgRel = file.vector;
    const svgDownload = fileNames.has(svgRel)
      ? createDownloadLink(sessionId, svgRel, "SVG")
      : null;
    if (svgDownload) svgDownload.classList.add("output-image-download");

    side.appendChild(title);
    side.appendChild(meta);

    const figMeta = file.image_status === "current" && lookupAgentCFigureCard(file.name);
    if (figMeta?.figure_id) {
      title.textContent = `${figMeta.figure_id} · ${baseName}`;
      title.title = `${figMeta.figure_id}\n${file.name}`;
    }
    if (figMeta?.figure_id) {
      const reportLink = document.createElement("div");
      reportLink.className = "output-image-report-link";
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = t("report.viewInReport");
      btn.addEventListener("click", async () => {
        await openAgentCReportViewer(sessionId);
        const anchor = document.getElementById(
          `report-fig-${String(figMeta.figure_id).replace(/\s+/g, "-")}`
        );
        anchor?.scrollIntoView({ behavior: "smooth", block: "start" });
      });
      reportLink.appendChild(btn);
      side.appendChild(reportLink);
    }

    side.appendChild(
      buildOutputImageActionsMenu({
        sessionId,
        file,
        url,
        download,
        svgDownload,
        hasRecipe: fileNames.has(file.name.replace(/\.(png|svg)$/i, ".merge.json")),
      })
    );

    item.appendChild(thumbBtn);
    item.appendChild(side);
    group.appendChild(item);
  });
}

function closeAllOutputImageMenus(except = null) {
  document.querySelectorAll(".output-image-menu.open").forEach((menu) => {
    if (except && menu === except) return;
    menu.classList.remove("open");
    const btn = menu.querySelector(".output-image-menu-toggle");
    if (btn) btn.setAttribute("aria-expanded", "false");
  });
}

window.addEventListener("resize", () => closeAllOutputImageMenus());
document.addEventListener("scroll", event => {
  if (!event.target.closest?.(".output-image-menu-panel")) closeAllOutputImageMenus();
}, true);

function buildOutputImageActionsMenu({ sessionId, file, url, download, svgDownload, hasRecipe }) {
  const wrap = document.createElement("div");
  wrap.className = "output-image-menu";

  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "output-image-menu-toggle secondary-btn small-btn";
  toggle.setAttribute("aria-expanded", "false");
  toggle.setAttribute("aria-haspopup", "true");
  toggle.textContent = t("image.actions");
  toggle.addEventListener("click", (event) => {
    event.stopPropagation();
    const willOpen = !wrap.classList.contains("open");
    closeAllOutputImageMenus(wrap);
    wrap.classList.toggle("open", willOpen);
    toggle.setAttribute("aria-expanded", willOpen ? "true" : "false");
    if (willOpen) {
      const rect = toggle.getBoundingClientRect();
      panel.style.position = "fixed";
      panel.style.right = "auto";
      panel.style.maxHeight = Math.max(90, Math.max(rect.top, innerHeight - rect.bottom) - 12) + "px";
      panel.style.overflowY = "auto";
      panel.style.left = Math.max(6, Math.min(rect.right - panel.offsetWidth, innerWidth - panel.offsetWidth - 6)) + "px";
      panel.style.top = (rect.bottom + panel.offsetHeight < innerHeight - 6 ? rect.bottom + 4
        : Math.max(6, rect.top - panel.offsetHeight - 4)) + "px";
    }
  });

  const panel = document.createElement("div");
  panel.className = "output-image-menu-panel";
  panel.setAttribute("role", "menu");

  const addItem = (label, onClick, { danger = false } = {}) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = danger ? "output-image-menu-item danger" : "output-image-menu-item";
    btn.setAttribute("role", "menuitem");
    btn.textContent = label;
    btn.addEventListener("click", async (event) => {
      event.stopPropagation();
      closeAllOutputImageMenus();
      await onClick();
    });
    panel.appendChild(btn);
    return btn;
  };

  const current = file.image_status === "current" && !isSharedView;
  if (current) addItem(t("image.edit"), async () => {
    await openImageEditor({
      url,
      rel: file.name,
      title: file.name.split("/").pop(),
    });
  });

  if (current && isAgentPlotEditable(file.name)) {
    addItem(t("image.agentEdit"), () => {
      openPlotAgentEditor({
        rel: file.name,
        title: file.name.split("/").pop(),
      });
    });
  }

  const composite = current && isMergedFigureRel(file.name);
  if (composite && hasRecipe) {
    addItem(t("paper.relayout"), () => window.openPaperFigureEditor(file.name));
  }
  if (composite && /\.png$/i.test(file.name)) {
    addItem(t("paper.addWhole"), () => window.openPaperFigureEditor(file.name, { asPanel: true }));
  }
  if (composite && hasRecipe) {
    addItem(t("image.mergeAgentEdit"), () => {
      openMergeAgentEditor({
        rel: file.name,
        title: file.name.split("/").pop(),
      });
    });
  }

  if (download?.href) {
    addItem(t("image.download"), () => {
      const a = document.createElement("a");
      a.href = download.href;
      a.download = download.download || String(file.name).split("/").pop() || "download";
      document.body.appendChild(a);
      a.click();
      a.remove();
    });
  }

  if (svgDownload?.href) {
    addItem(t("image.downloadSvg"), () => {
      const a = document.createElement("a");
      a.href = svgDownload.href;
      a.download =
        svgDownload.download ||
        String(file.name).split("/").pop().replace(/\.\w+$/i, ".svg") ||
        "download.svg";
      document.body.appendChild(a);
      a.click();
      a.remove();
    });
  }

  if (current && file.deletable && !workflowIsBusy()) {
    addItem(t("image.delete"), async () => {
      await deleteWorkspaceOutputImage(sessionId, file.name);
    }, { danger: true });
  }

  wrap.append(toggle, panel);
  return wrap;
}

async function deleteWorkspaceOutputImage(sessionId, rel) {
  const view = activeView;
  if (!sessionId || !rel) return;
  const name = String(rel).split("/").pop();
  if (!window.confirm(t("image.deleteConfirm", { name }))) return;
  try {
    const res = await sessionFetch(
      `/api/sessions/${sessionId}/workspace-file?source_kind=output&rel=${encodeURIComponent(rel)}`,
      { method: "DELETE" }
    );
    const data = await res.json().catch(() => ({}));
    if (view !== activeView) return;
    if (!res.ok) throw new Error(data.detail || t("image.deleteFail"));
    setStatus(t("image.deleteDone", { name }));
    await loadWorkspaceFiles(sessionId);
    if (view !== activeView) return;
  } catch (err) {
    if (view !== activeView) return;
    setStatus(t("image.deleteFailDetail", { msg: err.message || String(err) }));
  }
}

async function loadWorkspaceFiles(sessionId, token = null) {
  const view = activeView;
  if (sessionId && sessionId !== view?.id) return;
  const seq = Symbol();
  if (view) view.filesRequest = seq;
  if (!sessionId || isSharedView) {
    renderFileTree(inputFilesList, [], t("files.empty"));
    renderFileTree(outputFilesList, [], t("files.empty"));
    renderOutputImageGallery([], sessionId);
    inputFilesDir.textContent = "";
    outputFilesDir.textContent = "";
    return;
  }
  try {
    const res = await sessionFetch(`/api/sessions/${sessionId}/workspace-files`);
    const data = await res.json();
    if (view !== activeView || view?.filesRequest !== seq || (token != null && token !== sessionViewToken)) return;
    if (!res.ok) throw new Error(data.detail || t("files.loadFail", { msg: "" }));
    filesPanelHint.textContent = t("files.count", {
      in: data.input_counts?.data ?? (data.inputs || []).length,
      aux: data.input_counts?.auxiliary ?? 0,
      out: (data.outputs || []).length,
    });
    if (inputFilesDir) inputFilesDir.textContent = "";
    if (outputFilesDir) outputFilesDir.textContent = "";
    await Promise.all([syncAgentCReportButton(sessionId), refreshMetadataSummary(sessionId)]);
    if (view !== activeView || view?.filesRequest !== seq || (token != null && token !== sessionViewToken)) return;
    renderOutputImageGallery(data.outputs || [], sessionId);
    renderFileTree(inputFilesList, data.inputs, t("files.noInput"), { sessionId, source: "input" });
    renderFileTree(outputFilesList, data.outputs, t("files.noOutput"), {
      sessionId,
      excludeImages: true,
    });

  } catch (err) {
    if (view !== activeView || view?.filesRequest !== seq || (token != null && token !== sessionViewToken)) return;
    filesPanelHint.textContent = t("files.loadFail", { msg: err.message });
  }
}

function syncAttachmentFold(count) {
  if (!attachmentBar || !attachmentToggle) return;
  if (count === 0) {
    attachmentOpen = null;
    return;
  }
  const open = attachmentOpen === null ? count <= 4 : attachmentOpen;
  attachmentBar.classList.toggle("is-collapsed", !open);
  attachmentToggle.setAttribute("aria-expanded", open ? "true" : "false");
  if (attachmentSummary) {
    attachmentSummary.textContent = t("attach.summary", { n: count });
  }
}

function renderAttachments() {
  attachmentList.innerHTML = "";
  const chips = [
    ...pendingFiles.map((file, index) => ({
      name: file.name,
      size: file.size,
      source: "browser",
      index,
    })),
    ...importedServerFiles.map((file, index) => ({
      name: file.name,
      size: file.size,
      source: "server",
      index,
    })),
  ];
  attachmentBar.classList.toggle("hidden", chips.length === 0);
  syncAttachmentFold(chips.length);
  chips.forEach((item) => {
    const chip = document.createElement("div");
    chip.className = item.source === "server" ? "attachment-chip is-server" : "attachment-chip";
    const sizeLabel =
      item.source === "server"
        ? `${formatSize(item.size)} · ${t("welcome.serverImport")}`
        : formatSize(item.size);
    chip.innerHTML = `
      <span class="attachment-name" title="${item.name}">${item.name}</span>
      <span class="attachment-size">${sizeLabel}</span>
      <button type="button" aria-label="${t("attach.remove")}">×</button>
    `;
    chip.querySelector("button").addEventListener("click", () => {
      if (item.source === "server") {
        importedServerFiles.splice(item.index, 1);
      } else {
        pendingFiles.splice(item.index, 1);
      }
      renderAttachments();
    });
    attachmentList.appendChild(chip);
  });
}

function addPendingFiles(fileList) {
  if (sessionLocked() || isSharedView) return;
  const existing = new Set(pendingFiles.map((f) => `${f.name}:${f.size}`));
  Array.from(fileList || []).forEach((file) => {
    const key = `${file.name}:${file.size}`;
    if (!existing.has(key)) {
      pendingFiles.push(file);
      existing.add(key);
    }
  });
  renderAttachments();
}

function workflowIsBusy(st) {
  const s = st || currentWorkflowStatus;
  return ["PLANNING", "EXECUTING", "REPORTING", "CANCELLING"].includes(s);
}

function syncStopButton() {
  const stopping = sessionLocked();
  setMetadataControls();
  for (const id of [...draftFields, "goalReferenceFiles", "welcomeUploadBtn", "welcomeServerImportBtn",
    "importServerPathBtn", "openPaperFigure", "openRequestedPlot"]) {
    const el = document.getElementById(id);
    if (el) el.disabled = stopping || isSharedView || serverImportInProgress ||
      (id === "metadataServerPath" && (workflowIsBusy() || metadataPreviewInProgress));
  }
  clearSessionBtn.disabled = stopping || isSharedView || !currentSessionId;
  for (const el of [attachBtn, promptInput, confirmPlanBtn, revisePlanBtn, resumePlanBtn, restartPlanBtn]) {
    if (el) el.disabled = stopping || isSharedView || isStreaming;
  }
  if (confirmPlanBtn && !activeView?.review) confirmPlanBtn.disabled = true;
  const show = !isSharedView && !stopping && (isStreaming || workflowIsBusy());
  if (stopping) stageStopBtn?.classList.add("hidden");
  sendButton.disabled = isStreaming || stopping || isSharedView;
  stopButton?.classList.toggle("hidden", !show);
  sendButton?.classList.toggle("hidden", isStreaming);
}

function setStreamingState(streaming) {
  isStreaming = streaming;
  if (stageStopBtn) stageStopBtn.disabled = isSharedView;
  syncStopButton();
  if (streaming) scrollMessagesIfPinned(true);
}

function forceStopStreamingUI() {
  const previous = activeStreamAbort;
  activeStreamAbort = null;
  setStreamingState(false);
  if (previous) {
    try {
      previous.abort();
    } catch {
      /* ignore abort errors on view switch */
    }
  }
}

async function attachLiveStream(sessionId, view, { retryCount = 0 } = {}) {
  if (!sessionId || !view || view !== activeView || isSharedView) return;
  if (activeStreamAbort) forceStopStreamingUI();
  const ctrl = new AbortController();
  const isCurrent = () => ctrl === activeStreamAbort && view === activeView;
  activeStreamAbort = ctrl;
  setStreamingState(true);
  const assistantEl = createMessageEl("assistant", "", "");
  setAssistantLive(assistantEl, true);
  let assistantText = "";
  let sawPayload = false;
  let reconnecting = false;
  try {
    const res = await sessionFetch(`/api/sessions/${sessionId}/live-stream`, {
      method: "GET",
      signal: ctrl.signal,
    });
    if (!res.ok || !res.body) {
      assistantEl.div?.remove();
      return;
    }
    await consumeSseStream(
      res,
      (delta) => {
        if (!isCurrent()) return;
        sawPayload = true;
        assistantText += delta;
        setMessageContent(assistantEl.contentEl, assistantText, {
          markdown: true,
          immediate: false,
        });
        scrollMessagesIfPinned();
      },
      async (payload) => {
        if (!isCurrent()) return;
        setAssistantLive(assistantEl, false);
        if (payload?.reattached === false && !sawPayload) {
          assistantEl.div?.remove();
          if (payload?.workflow_status) updateWorkflowStatus(payload.workflow_status);
          return;
        }
        if (assistantText) {
          setMessageContent(assistantEl.contentEl, assistantText, {
            markdown: true,
            immediate: true,
          });
        }
        applyCompletionStatus(payload);
        if (payload?.workflow_status) updateWorkflowStatus(payload.workflow_status);
        if (payload?.agent_c_report?.view_url) {
          attachAgentCReportButton(assistantEl, currentSessionId);
          await syncAgentCReportButton(sessionId);
        }
      },
      (msg) => {
        if (!isCurrent()) return;
        sawPayload = true;
        assistantText = [assistantText, msg].filter(Boolean).join("\n\n");
        setMessageContent(assistantEl.contentEl, assistantText, {
          markdown: true,
          immediate: true,
        });
      },
      ctrl.signal,
      (img) => {
        if (!isCurrent()) return;
        sawPayload = true;
        const entry = normalizeChatImageEntry(img);
        if (entry) appendChatImageToMessage(assistantEl, currentSessionId, entry.file, entry.version);
      },
      (status) => {
        if (!isCurrent()) return;
        sawPayload = true;
        updateWorkflowStatus(status);
      }
    );
    if (!isCurrent()) return;
    if (sawPayload) {
      await fetchSessions();
      if (!isCurrent()) return;
      renderSessionList();
      await loadSessionView(sessionId);
    }
  } catch (err) {
    if (!isCurrent() || ctrl.signal.aborted) return;
    assistantEl.div?.remove();
    try {
      const checkRes = await sessionFetch(`/api/sessions/${sessionId}`);
      if (checkRes.ok) {
        const data = await checkRes.json();
        if (!isCurrent()) return;
        if (data?.has_live_stream && retryCount < 5) {
          reconnecting = true;
          activeStreamAbort = null;
          const delayMs = Math.min(1500 * (retryCount + 1), 6000);
          await new Promise((resolve) => setTimeout(resolve, delayMs));
          if (view === activeView && !activeStreamAbort) {
            await attachLiveStream(sessionId, view, { retryCount: retryCount + 1 });
          }
          return;
        }
        if (!data?.has_live_stream) {
          if (data?.session?.workflow_status) {
            updateWorkflowStatus(data.session.workflow_status, data.session);
          }
          await loadSessionView(sessionId);
        }
      }
    } catch {
      /* 静默检查失败时不误报中断 */
    }
  } finally {
    if (isCurrent() && !reconnecting) {
      activeStreamAbort = null;
      setStreamingState(false);
    }
  }
}

function applyCompletionStatus(payload) {
  if (payload?.input_required === "metadata") {
    statusText.className = "status-text status-warn";
    setStatus(t("metadata.notConfirmed"));
    return;
  }
  if (payload?.cancelled) {
    statusText.className = "status-text status-warn";
    setStatus(t("status.cancelled"));
    return;
  }
  if (payload?.error) {
    statusText.className = "status-text status-error";
    setStatus(t("status.error", { msg: payload.error }));
    return;
  }
  statusText.className = "status-text";
  if (payload?.input_required === "plan") return setStatus(t("session.reviewAgain"));
  if (payload?.finished !== true) return setStatus("");
  if (payload.operation === "execute") {
    return setStatus(payload.workflow_status === "COMPLETED" ? t("status.done") : "");
  }
  if (payload.plot_edit) return setStatus(t("status.plotEditDone"));
  if (payload.image_merge) return setStatus(t("status.imageMergeDone"));
  if (payload.chat_images?.length || payload.visual_results?.length) return setStatus(t("status.visualDone"));
  setStatus("");
}

function parseUserIntake(raw) {
  const text = String(raw || "");
  const markers = [
    { key: "data", label: "【数据描述】" },
    { key: "literature", label: "【参考文献/资料】" },
    { key: "group", label: "【样本分组】" },
    { key: "files", label: "[已上传附件]" },
    { key: "files", label: "[Attachments uploaded]" },
  ];
  const hits = [];
  markers.forEach((marker) => {
    const at = text.indexOf(marker.label);
    if (at >= 0) hits.push({ ...marker, at });
  });
  if (!hits.length) return null;
  hits.sort((a, b) => a.at - b.at);
  const sections = [];
  const objective = text.slice(0, hits[0].at).trim();
  if (objective) sections.push({ key: "objective", text: objective });
  hits.forEach((hit, index) => {
    const end = index + 1 < hits.length ? hits[index + 1].at : text.length;
    const body = text.slice(hit.at + hit.label.length, end).trim();
    if (body) sections.push({ key: hit.key, text: body });
  });
  return sections.length ? sections : null;
}

function renderIntakeFiles(container, text) {
  const rows = [];
  String(text || "").split("\n").forEach((line) => {
    const file = line.match(/^\s*-\s+(.+)$/);
    const path = line.match(/(?:路径|Path)\s*[:：]\s*(.+)$/i);
    if (file) {
      rows.push({ name: file[1].trim(), path: "" });
      return;
    }
    if (path && rows.length) rows[rows.length - 1].path = path[1].trim();
  });
  if (!rows.length) {
    const plain = document.createElement("div");
    plain.className = "user-intake-body";
    plain.textContent = text;
    container.appendChild(plain);
    return;
  }
  rows.forEach((row) => {
    const item = document.createElement("div");
    item.className = "user-file-row";
    const name = document.createElement("div");
    name.className = "user-file-name";
    name.textContent = row.name;
    item.appendChild(name);
    if (row.path) {
      const path = document.createElement("div");
      path.className = "user-file-path";
      path.textContent = row.path;
      item.appendChild(path);
    }
    container.appendChild(item);
  });
}

function renderUserIntake(contentEl, raw, sections) {
  contentEl.dataset.raw = raw;
  contentEl.classList.add("user-intake");
  contentEl.replaceChildren();
  const order = ["files", "group", "objective", "data", "literature"];
  const labels = {
    files: t("intake.files"),
    group: t("intake.group"),
    objective: t("intake.objective"),
    data: t("intake.data"),
    literature: t("intake.literature"),
  };
  order.forEach((key) => {
    const section = sections.find((item) => item.key === key);
    if (!section) return;
    const block = document.createElement("section");
    block.className = `user-intake-section is-${key}`;
    const title = document.createElement("p");
    title.className = "user-intake-label";
    title.textContent = labels[key] || key;
    const body = document.createElement("div");
    body.className = "user-intake-body";
    if (key === "files") renderIntakeFiles(body, section.text);
    else body.textContent = section.text;
    block.append(title, body);
    contentEl.appendChild(block);
  });
}

function createMessageEl(role, content, timeStr = "", messageId = null, options = null) {
  const mount = !options || options.mount !== false;
  const div = document.createElement("div");
  div.className = `message ${role}`;
  if (messageId != null) div.dataset.messageId = String(messageId);

  const { text, images } = parseChatImagesFromContent(content || "");

  const contentEl = document.createElement("div");
  contentEl.className = "message-content";
  const intake = role === "user" ? parseUserIntake(text) : null;
  if (intake) renderUserIntake(contentEl, text, intake);
  else setMessageContent(contentEl, text, {
    markdown: role === "assistant" && !isSharedView,
    immediate: true,
    scroll: mount,
  });

  const actionsEl = document.createElement("div");
  actionsEl.className = "message-actions";
  // 仅用户提问可编辑；助手回答不可修改
  if (!isSharedView && options?.editableGoal && !activeView?.readOnly && messageId != null && role === "user") {
    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "message-action-btn";
    editBtn.textContent = t("msg.edit");
    editBtn.addEventListener("click", () =>
      openMessageEditor(div, messageId, options.editableGoal)
    );
    actionsEl.appendChild(editBtn);
  }

  const metaEl = document.createElement("div");
  metaEl.className = "message-meta";
  const label = role === "user" ? (options?.sharedOwner || t("role.user")) : t("role.assistant");
  metaEl.textContent = `${label} · ${displayTime(timeStr) || ""}`;
  if (options?.editUnavailable) metaEl.textContent += " · " + t("msg.editUnavailable");

  div.appendChild(contentEl);
  if (role === "assistant" && !isSharedView) {
    const galleryEl = ensureChatImageGallery(div);
    if (images.length && currentSessionId) {
      images.forEach((entry) =>
        appendChatImage(galleryEl, currentSessionId, entry.file, entry.version)
      );
      syncChatImageGalleryCollapse(galleryEl);
    }
  }
  if (actionsEl.childElementCount) div.appendChild(actionsEl);
  div.appendChild(metaEl);
  if (mount) {
    const sentinel = ensureMessagesSentinel();
    if (sentinel) messagesEl.insertBefore(div, sentinel);
    else messagesEl.appendChild(div);
    observeMessageSize(div);
    scrollMessagesIfPinned(true);
  }

  return { div, contentEl, metaEl, actionsEl };
}

const CHAT_IMAGES_MARKER_RE = /<!--massagent:chat_images:(\[[\s\S]*?\])-->/g;

/** 兼容 chat_images 字符串与 {file, version} 对象，统一成可比较的条目 */
function normalizeChatImageEntry(item) {
  if (typeof item === "string") {
    const file = item.trim();
    return file ? { file, version: null } : null;
  }
  if (item && typeof item === "object") {
    const file = String(item.file || item.name || item.rel || "").trim();
    if (!file) return null;
    const version = item.version ?? item.v ?? item.modified ?? null;
    return { file, version: version == null || version === "" ? null : String(version) };
  }
  return null;
}

function distinctChatImages(rels) {
  const byPath = new Map();
  for (const item of rels || []) {
    const entry = normalizeChatImageEntry(item);
    if (entry && (!byPath.has(entry.file) || entry.version)) byPath.set(entry.file, entry);
  }
  return [...byPath.values()];
}

function parseChatImagesFromContent(content) {
  const images = [];
  const text = String(content || "")
    .replace(CHAT_IMAGES_MARKER_RE, (_, jsonStr) => {
      try {
        const arr = JSON.parse(jsonStr);
        if (Array.isArray(arr)) {
          arr.forEach((item) => {
            const entry = normalizeChatImageEntry(item);
            if (!entry) return;
            const existing = images.find((img) => img.file === entry.file);
            if (existing) {
              if (entry.version) existing.version = entry.version;
              return;
            }
            images.push(entry);
          });
        }
      } catch {
        /* ignore bad marker */
      }
      return "";
    })
    .replace(/\n{3,}/g, "\n\n")
    .trimEnd();
  return { text, images: distinctChatImages(images) };
}

/** 聊天预览默认只展示前 N 张，其余点「展开」显示全部 */
const CHAT_IMAGE_PREVIEW_LIMIT = 3;

function ensureChatImageGallery(messageDiv) {
  let gallery = messageDiv.querySelector(".chat-image-gallery");
  if (gallery) return gallery;
  gallery = document.createElement("div");
  gallery.className = "chat-image-gallery";
  const contentEl = messageDiv.querySelector(".message-content");
  if (contentEl && contentEl.nextSibling) {
    messageDiv.insertBefore(gallery, contentEl.nextSibling);
  } else if (contentEl) {
    contentEl.after(gallery);
  } else {
    messageDiv.appendChild(gallery);
  }
  return gallery;
}

function syncChatImageGalleryCollapse(galleryEl) {
  if (!galleryEl) return;
  const cards = Array.from(
    galleryEl.querySelectorAll(".chat-image-card-wrap, .chat-image-card:not(.chat-image-card-wrap *)")
  );
  let moreBtn = galleryEl.querySelector(".chat-image-more-btn");
  const expanded = galleryEl.getAttribute("data-chat-images-expanded") === "1";
  const overflow = cards.length > CHAT_IMAGE_PREVIEW_LIMIT;

  cards.forEach((card, index) => {
    const hide = !expanded && overflow && index >= CHAT_IMAGE_PREVIEW_LIMIT;
    card.classList.toggle("chat-image-card-collapsed", hide);
    card.hidden = hide;
  });

  if (!overflow) {
    if (moreBtn) moreBtn.remove();
    galleryEl.removeAttribute("data-chat-images-expanded");
    return;
  }

  if (!moreBtn) {
    moreBtn = document.createElement("button");
    moreBtn.type = "button";
    moreBtn.className = "chat-image-more-btn";
    moreBtn.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      const open = galleryEl.getAttribute("data-chat-images-expanded") === "1";
      galleryEl.setAttribute("data-chat-images-expanded", open ? "0" : "1");
      syncChatImageGalleryCollapse(galleryEl);
      scrollMessagesIfPinned();
    });
    galleryEl.appendChild(moreBtn);
  }

  // 放在当前最后一张可见图之后（折叠=第 N 张；展开=全部最后一张）
  const anchor = expanded
    ? cards[cards.length - 1]
    : cards[CHAT_IMAGE_PREVIEW_LIMIT - 1] || cards[cards.length - 1];
  if (anchor && moreBtn.previousElementSibling !== anchor) {
    anchor.after(moreBtn);
  }

  const hiddenCount = Math.max(0, cards.length - CHAT_IMAGE_PREVIEW_LIMIT);
  if (expanded) {
    moreBtn.textContent = t("image.chatCollapse") || "收起";
    moreBtn.title = t("image.chatCollapseHint") || "收起多余预览图";
  } else {
    moreBtn.textContent = t("image.chatExpand") || "展开";
    moreBtn.title =
      t("image.chatExpandHint", { n: hiddenCount }) ||
      `展开其余 ${hiddenCount} 张预览图`;
  }
}

function appendChatImage(galleryEl, sessionId, rel, version) {
  const entry = normalizeChatImageEntry(rel);
  const fileRel = entry?.file || "";
  if (!galleryEl || !sessionId || !fileRel) return;
  const effectiveVersion = version ?? entry.version;
  const token = effectiveVersion || Date.now();
  const url = workspaceFileUrl(sessionId, fileRel, token);
  if (!url) return;
  const existingWrap = Array.from(
    galleryEl.querySelectorAll("[data-chat-image-rel]")
  ).find((el) => el.getAttribute("data-chat-image-rel") === fileRel);
  if (existingWrap) {
    const old = existingWrap.querySelector("img");
    if (old) old.src = url;
    existingWrap.setAttribute("data-chat-image-version", String(token));
    return;
  }

  const wrap = document.createElement("div");
  wrap.className = "chat-image-card-wrap";
  wrap.setAttribute("data-chat-image-rel", fileRel);
  wrap.setAttribute("data-chat-image-version", String(token));

  const card = document.createElement("button");
  card.type = "button";
  card.className = "chat-image-card";
  card.title = fileRel;

  const img = document.createElement("img");
  img.loading = "lazy";
  img.alt = fileRel.split("/").pop() || fileRel;
  img.addEventListener("load", () => scrollMessagesIfPinned());
  img.src = url;

  const caption = document.createElement("span");
  caption.className = "chat-image-caption";
  const figMeta = lookupAgentCFigureCard(fileRel);
  caption.textContent = [figMeta?.figure_id, fileRel].filter(Boolean).join(" · ");

  card.appendChild(img);
  card.appendChild(caption);
  card.addEventListener("click", () => {
    openImageLightbox({
      url: img.currentSrc || img.src || url,
      title: fileRel.split("/").pop() || fileRel,
    });
  });
  wrap.appendChild(card);

  const moreBtn = galleryEl.querySelector(".chat-image-more-btn");
  if (moreBtn) galleryEl.insertBefore(wrap, moreBtn);
  else galleryEl.appendChild(wrap);
  galleryEl.classList.remove("hidden");
  syncChatImageGalleryCollapse(galleryEl);
}

function appendChatImageToMessage(messageApi, sessionId, rel, version) {
  if (!messageApi?.div) return;
  const gallery = ensureChatImageGallery(messageApi.div);
  appendChatImage(gallery, sessionId, rel, version);
  scrollMessagesIfPinned();
}

function getMessagePlainText(contentEl) {
  if (!contentEl) return "";
  if (contentEl.dataset.raw != null) return contentEl.dataset.raw;
  return contentEl.textContent || "";
}

function openMessageEditor(messageDiv, messageId, currentText) {
  if (isStreaming) {
    setStatus(t("status.waitEdit"));
    return;
  }
  const contentEl = messageDiv.querySelector(".message-content");
  const existing = messageDiv.querySelector(".message-editor-wrap");
  if (existing) return;

  const wrap = document.createElement("div");
  wrap.className = "message-editor-wrap";
  const editor = document.createElement("textarea");
  editor.className = "message-editor";
  editor.value = currentText || getMessagePlainText(contentEl);

  const btnRow = document.createElement("div");
  btnRow.className = "message-edit-actions";
  const cancelBtn = document.createElement("button");
  cancelBtn.type = "button";
  cancelBtn.className = "secondary-btn small-btn";
  cancelBtn.textContent = t("msg.cancel");
  const saveBtn = document.createElement("button");
  saveBtn.type = "button";
  saveBtn.className = "small-btn";
  saveBtn.textContent = t("msg.saveResend");

  const closeEditor = () => {
    wrap.remove();
    contentEl.classList.remove("hidden");
  };

  cancelBtn.addEventListener("click", closeEditor);
  saveBtn.addEventListener("click", async () => {
    const newText = editor.value.trim();
    if (!newText) return;
    closeEditor();
    try {
      await resendFromEditedUser(messageId, newText);
    } catch (err) {
      setStatus(t("status.failed", { msg: err.message }));
    }
  });

  btnRow.appendChild(cancelBtn);
  btnRow.appendChild(saveBtn);
  wrap.appendChild(editor);
  wrap.appendChild(btnRow);
  contentEl.classList.add("hidden");
  messageDiv.insertBefore(wrap, messageDiv.querySelector(".message-meta"));
}

async function resendFromEditedUser(messageId, content) {
  if (isSharedView || sessionLocked() || isStreaming) return;
  await runAssistantStream({
    userMessage: content,
    editMessageId: messageId,
    useAgent: shouldUseAgent(content),
  });
}

function openImageLightbox({ url, title }) {
  if (!url || !imageLightbox) return;
  lightboxImg.src = url;
  lightboxImg.alt = title || "";
  lightboxTitle.textContent = title || "";
  imageLightbox.classList.remove("hidden");
  imageLightbox.setAttribute("aria-hidden", "false");
}

function closeImageLightbox() {
  if (!imageLightbox) return;
  imageLightbox.classList.add("hidden");
  imageLightbox.setAttribute("aria-hidden", "true");
  lightboxImg.removeAttribute("src");
}

function setEditorStatus(text, kind = "") {
  if (!editorStatus) return;
  editorStatus.textContent = text || "";
  editorStatus.className = kind ? `image-editor-status ${kind}` : "image-editor-status";
}

function resetImageEditor() {
  if (imageEditorState.stage) {
    imageEditorState.stage.destroy();
  }
  imageEditorState = {
    stage: null,
    layer: null,
    transformer: null,
    selectedNode: null,
    displayScale: 1,
    sourceRel: "",
    sourceTitle: "",
    editMeta: null,
    imageNode: null,
    rasterCanvas: null,
    rasterCtx: null,
    pickedRasterColor: null,
    eyedropperActive: false,
  };
  resetKonvaUndo();
  setEyedropperActive(false);
  if (editorStage) editorStage.innerHTML = "";
  if (editorStageScaler) {
    editorStageScaler.style.width = "";
    editorStageScaler.style.height = "";
    editorStageScaler.style.cursor = "";
  }
  if (editorTextInput) editorTextInput.value = "";
  updateSourceColorSwatch(null);
  if (editorRasterToleranceVal && editorRasterTolerance) {
    editorRasterToleranceVal.textContent = editorRasterTolerance.value;
  }
  setEditorStatus("");
}

let imageOpenRequest = 0;

async function readEditRecord(rel) {
  const res = await sessionFetch(`/api/sessions/${currentSessionId}/image-edit-record?rel=${encodeURIComponent(rel)}`);
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || t("image.loadFail"));
  return data;
}

function isSemanticEditableRel(rel) {
  return !!galleryInfo.get(rel)?.semantic;
}

function visualStatus(message, data) {
  const warnings = Array.isArray(data.visual_warnings) ? data.visual_warnings : [];
  return [message, ...warnings].join(" ");
}

function setSemanticEditorStatus(text, kind = "") {
  if (!semanticEditorStatus) return;
  semanticEditorStatus.textContent = text || "";
  semanticEditorStatus.className = kind
    ? `semantic-editor-status ${kind}`
    : "semantic-editor-status";
}

function semanticNumber(input) {
  const text = String(input?.value ?? "").trim();
  if (!text) return null;
  const value = Number(text);
  return Number.isFinite(value) ? value : null;
}

function semanticSetNumber(input, value) {
  if (input) input.value = value == null ? "" : String(value);
}

function semanticColorSection(plotType, key) {
  if (
    plotType === "volcano" ||
    plotType === "degree_hist" ||
    plotType === "cosine_hist" ||
    plotType === "precursor_mass_diff" ||
    plotType === "vip_bar"
  ) {
    return "colors";
  }
  return "palette";
}

function populateSemanticPalette(config, colorKeys, plotType) {
  if (!semanticPalette) return;
  semanticPalette.innerHTML = "";
  const keys = [...(colorKeys || [])];
  if (plotType === "volcano") {
    keys.splice(0, keys.length, "significant", "nonsignificant");
  } else if (plotType === "degree_hist") {
    keys.splice(0, keys.length, "histogram_color", "threshold_color");
  } else if (plotType === "cosine_hist" || plotType === "precursor_mass_diff") {
    keys.splice(0, keys.length, "histogram_color", "threshold_color", "median_color");
  } else if (plotType === "vip_bar") {
    keys.splice(0, keys.length, "bar_color");
  }
  keys.forEach((key) => {
    const section = semanticColorSection(plotType, key);
    const value = config?.[section]?.[key] || "#4c72b0";
    const row = document.createElement("label");
    row.className = "semantic-palette-row";
    const name = document.createElement("span");
    name.textContent = key;
    name.title = key;
    const input = document.createElement("input");
    input.type = "color";
    input.value = value;
    input.dataset.key = key;
    input.dataset.section = section;
    input.addEventListener("input", scheduleSemanticPreview);
    row.append(name, input);
    semanticPalette.appendChild(row);
  });
}

function populateSemanticColorBy(payload) {
  if (!semanticColorBy) return;
  const plotType = payload.plot_type;
  const isScores = plotType === "pca" || plotType === "plsda";
  const isTopology = plotType === "network_topology";
  if (semanticColorByField) {
    semanticColorByField.classList.toggle("hidden", !(isScores || isTopology));
  }
  if (!isScores && !isTopology) {
    if (semanticClusterNField) semanticClusterNField.classList.add("hidden");
    return;
  }

  const config = payload.plot_config || {};
  const kmeansValue = "__kmeans__";
  semanticColorBy.innerHTML = "";

  if (isTopology) {
    const columns = payload.color_by_columns || ["family"];
    columns.forEach((name) => {
      if (!name) return;
      const opt = document.createElement("option");
      opt.value = name;
      opt.textContent = name;
      semanticColorBy.appendChild(opt);
    });
    const colorBy = config.color_by || "family";
    const hasOption = [...semanticColorBy.options].some((o) => o.value === colorBy);
    if (!hasOption && colorBy) {
      const opt = document.createElement("option");
      opt.value = colorBy;
      opt.textContent = colorBy;
      semanticColorBy.appendChild(opt);
    }
    semanticColorBy.value = colorBy || semanticColorBy.options[0]?.value || "family";
    if (semanticClusterNField) semanticClusterNField.classList.add("hidden");
    return;
  }

  const columns = payload.metadata_columns || [];
  columns.forEach((col) => {
    const name = typeof col === "string" ? col : col.name;
    if (!name) return;
    const opt = document.createElement("option");
    opt.value = name;
    const ctype = typeof col === "object" && col.color_type ? ` (${col.color_type})` : "";
    opt.textContent = `${name}${ctype}`;
    semanticColorBy.appendChild(opt);
  });

  const kmeansOpt = document.createElement("option");
  kmeansOpt.value = kmeansValue;
  kmeansOpt.textContent = t("image.semanticKmeans");
  semanticColorBy.appendChild(kmeansOpt);

  const cluster = config.cluster;
  semanticSetNumber(semanticClusterN, null);
  const usingKmeans =
    cluster &&
    typeof cluster === "object" &&
    String(cluster.method || "").toLowerCase().includes("kmeans");
  if (usingKmeans) {
    semanticColorBy.value = kmeansValue;
    semanticSetNumber(semanticClusterN, cluster.n);
  } else {
    const colorBy = config.color_by || "Group";
    const hasOption = [...semanticColorBy.options].some((o) => o.value === colorBy);
    if (!hasOption && colorBy) {
      const opt = document.createElement("option");
      opt.value = colorBy;
      opt.textContent = colorBy;
      semanticColorBy.insertBefore(opt, kmeansOpt);
    }
    semanticColorBy.value = colorBy || semanticColorBy.options[0]?.value || "";
  }
  if (semanticClusterNField) {
    semanticClusterNField.classList.toggle("hidden", semanticColorBy.value !== kmeansValue);
  }
}

function populateSemanticControls(payload) {
  const config = payload.plot_config || {};
  const axes = config.axes || {};
  const font = config.font_size || {};
  const marks = config.marks || {};
  const legend = config.legend || {};
  if (semanticTitleInput) semanticTitleInput.value = config.title || "";
  if (semanticXTitle) semanticXTitle.value = axes.x_title || "";
  if (semanticYTitle) semanticYTitle.value = axes.y_title || "";
  semanticSetNumber(semanticXMin, axes.x_min);
  semanticSetNumber(semanticXMax, axes.x_max);
  semanticSetNumber(semanticYMin, axes.y_min);
  semanticSetNumber(semanticYMax, axes.y_max);
  semanticSetNumber(semanticTitleSize, font.title || 16);
  semanticSetNumber(semanticAxisSize, font.axis || 12);
  semanticSetNumber(semanticMarkSize, marks.size || 70);
  semanticSetNumber(semanticOpacity, marks.opacity ?? 0.85);
  semanticSetNumber(semanticBins, config.histogram?.bins || 40);
  if (semanticLegendPosition) semanticLegendPosition.value = legend.position || "right";
  if (semanticLegendShow) semanticLegendShow.checked = legend.show !== false;
  if (semanticLabelsShow) semanticLabelsShow.checked = config.show_sample_labels !== false;

  const isScores = payload.plot_type === "pca" || payload.plot_type === "plsda";
  const isHistogram =
    payload.plot_type === "degree_hist" ||
    payload.plot_type === "cosine_hist" ||
    payload.plot_type === "precursor_mass_diff";
  const isVolcano = payload.plot_type === "volcano";
  if (semanticLabelsShow?.closest(".semantic-check-field")) {
    semanticLabelsShow.closest(".semantic-check-field").classList.toggle("hidden", !isScores);
  }
  if (semanticBins?.closest(".image-editor-field")) {
    semanticBins.closest(".image-editor-field").classList.toggle("hidden", !isHistogram);
  }
  if (semanticVolcanoThresholds) {
    semanticVolcanoThresholds.classList.toggle("hidden", !isVolcano);
  }
  if (isVolcano) {
    const meta = payload.vega_spec?.usermeta || {};
    const lines = meta.reference_lines || {};
    semanticEditorState.originalReferences = {...config.reference_lines};
    const key = meta.reference_metric;
    semanticThreshP.dataset.metric = key || "";
    semanticThreshP.closest("label").classList.toggle("hidden", !key);
    semanticThreshFc.closest("label").classList.toggle("hidden", !meta.supports_log2fc_reference);
    document.getElementById("semanticMetric").textContent = t(key === "padj" ? "image.semanticThreshAdj" : "image.semanticThreshP");
    semanticSetNumber(semanticThreshP, lines[key]);
    semanticSetNumber(semanticThreshFc, lines.log2fc);
    for (const input of [semanticThreshP, semanticThreshFc]) input.dataset.original = input.value;
  }
  populateSemanticColorBy(payload);
  populateSemanticPalette(config, payload.color_keys, payload.plot_type);
}

function collectSemanticConfig() {
  const base = JSON.parse(JSON.stringify(semanticEditorState.config || {}));
  base.title = (semanticTitleInput?.value || "").trim();
  base.axes = {
    ...(base.axes || {}),
    x_title: (semanticXTitle?.value || "").trim(),
    y_title: (semanticYTitle?.value || "").trim(),
    x_min: semanticNumber(semanticXMin),
    x_max: semanticNumber(semanticXMax),
    y_min: semanticNumber(semanticYMin),
    y_max: semanticNumber(semanticYMax),
  };
  base.font_size = {
    ...(base.font_size || {}),
    title: semanticNumber(semanticTitleSize) || 16,
    axis: semanticNumber(semanticAxisSize) || 12,
  };
  base.marks = {
    ...(base.marks || {}),
    size: semanticNumber(semanticMarkSize) || 70,
    opacity: semanticNumber(semanticOpacity) ?? 0.85,
  };
  base.legend = {
    ...(base.legend || {}),
    show: Boolean(semanticLegendShow?.checked),
    position: semanticLegendPosition?.value || "right",
  };
  base.histogram = {
    ...(base.histogram || {}),
    bins: semanticNumber(semanticBins) || 40,
  };
  base.show_sample_labels = Boolean(semanticLabelsShow?.checked);

  const isScores =
    semanticEditorState.plotType === "pca" || semanticEditorState.plotType === "plsda";
  const isTopology = semanticEditorState.plotType === "network_topology";
  if ((isScores || isTopology) && semanticColorBy) {
    const selected = semanticColorBy.value;
    if (isScores && selected === "__kmeans__") {
      const n = semanticNumber(semanticClusterN);
      if (!Number.isInteger(n) || n < 2 || n > 12) throw new Error(t("image.semanticKmeans") + " (2–12)");
      base.color_by = "Cluster";
      base.color_type = "nominal";
      base.cluster = {
        method: "kmeans",
        n,
      };
      base.palette = {};
    } else if (selected) {
      base.color_by = selected;
      base.cluster = null;
      if (isScores) {
        const metaCols = semanticEditorState.metadataColumns || [];
        const matched = metaCols.find((c) => (typeof c === "string" ? c : c.name) === selected);
        if (matched && typeof matched === "object" && matched.color_type) {
          base.color_type = matched.color_type;
        }
        if ((semanticEditorState.config || {}).color_by !== selected) {
          base.palette = {};
        }
      } else if (selected === "degree" || selected === "log2FC") {
        base.color_type = "quantitative";
        if ((semanticEditorState.config || {}).color_by !== selected) {
          base.palette = {};
        }
      } else {
        base.color_type = "nominal";
        if ((semanticEditorState.config || {}).color_by !== selected) {
          base.palette = {};
        }
      }
    }
  }
  if (semanticEditorState.plotType === "volcano") {
    const lines = {...semanticEditorState.originalReferences};
    for (const [input, key] of [[semanticThreshP, semanticThreshP.dataset.metric], [semanticThreshFc, "log2fc"]]) {
      if (!key || input.closest("label").classList.contains("hidden")) continue;
      if (!input.checkValidity() || (input.value && Number(input.value) <= 0)) throw new Error(t("image.invalidThreshold"));
      if (input.value !== input.dataset.original) lines[key] = semanticNumber(input);
    }
    base.reference_lines = lines;
    delete base.thresholds;
  }

  semanticPalette?.querySelectorAll("input[type=color]").forEach((input) => {
    const section = input.dataset.section;
    const key = input.dataset.key;
    if (!section || !key) return;
    base[section] = { ...(base[section] || {}), [key]: input.value };
  });
  return base;
}

async function renderSemanticSpec(spec) {
  const preview = spec?.usermeta?.preview_png;
  if (semanticChart && preview?.startsWith("data:image/png;base64,")) {
    semanticEditorState.view?.finalize?.();
    semanticEditorState.view = null;
    const image = document.createElement("img");
    image.alt = "成图预览";
    image.style.maxWidth = "100%";
    image.src = preview;
    semanticChart.replaceChildren(image);
    if (window.vegaEmbed && (spec.usermeta.score_render || spec.usermeta.score_region_layers)) {
      const toggle = document.createElement("button");
      toggle.type = "button";
      toggle.textContent = t("image.scoreExplore");
      semanticChart.prepend(toggle);
      toggle.onclick = async () => {
        if (image.isConnected) {
          const target = document.createElement("div");
          image.replaceWith(target);
          toggle.textContent = t("image.scoreActual");
          try {
            const { usermeta, ...interactive } = spec;
            const result = await window.vegaEmbed(target, interactive, {
              renderer: "svg", actions: { export: true, source: false, compiled: false, editor: false },
            });
            if (target.isConnected) semanticEditorState.view = result.view;
            else result.view.finalize();
          } catch (err) {
            if (!target.isConnected) return;
            await renderSemanticSpec(spec);
            setSemanticEditorStatus(t("image.semanticFail", { msg: err.message }), "error");
          }
        } else {
          await renderSemanticSpec(spec);
        }
      };
    }
    return;
  }
  if (!semanticChart || !window.vegaEmbed) {
    throw new Error("Vega 编辑器未加载");
  }
  if (semanticEditorState.view?.finalize) semanticEditorState.view.finalize();
  const target = document.createElement("div");
  semanticChart.replaceChildren(target);
  const result = await window.vegaEmbed(target, spec, {
    actions: { export: true, source: false, compiled: false, editor: false },
    renderer: "svg",
  });
  if (!target.isConnected) { result.view.finalize(); return; }
  semanticEditorState.view = result.view;
}

async function refreshSemanticPreview() {
  const view = activeView;
  const instance = semanticEditorState;
  if (!currentSessionId || !semanticEditorState.sourceRel) return;
  const requestId = ++semanticEditorState.previewRequest;
  try {
    setSemanticEditorStatus(t("image.semanticPreviewing"));
    const res = await sessionFetch(`/api/sessions/${currentSessionId}/semantic-plot/preview`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        source_rel: semanticEditorState.sourceRel,
        plot_config: collectSemanticConfig(),
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (view !== activeView || instance !== semanticEditorState) return;
    if (requestId !== semanticEditorState.previewRequest) return;
    if (!res.ok) throw new Error(data.detail || "preview failed");
    semanticEditorState.config = data.plot_config;
    if (Array.isArray(data.metadata_columns)) {
      semanticEditorState.metadataColumns = data.metadata_columns;
    }
    populateSemanticPalette(
      data.plot_config || {},
      data.color_keys || [],
      data.plot_type || semanticEditorState.plotType
    );
    await renderSemanticSpec(data.vega_spec);
    if (view !== activeView || instance !== semanticEditorState || requestId !== instance.previewRequest) return;
    setSemanticEditorStatus(visualStatus(t("image.semanticReady"), data));
  } catch (err) {
    if (view !== activeView || instance !== semanticEditorState) return;
    if (requestId === semanticEditorState.previewRequest) {
      setSemanticEditorStatus(t("image.semanticFail", { msg: err.message }), "error");
    }
  }
}

function scheduleSemanticPreview() {
  semanticEditorState.previewRequest++;
  clearTimeout(semanticEditorState.previewTimer);
  semanticEditorState.previewTimer = setTimeout(refreshSemanticPreview, 250);
}

async function tryOpenSemanticEditor({ rel, title }, request) {
  const view = activeView;
  if (isScorePlotRel(rel)) {
    openPlotAgentEditor({ rel, title });
    return true;
  }
  if (!isSemanticEditableRel(rel) || !currentSessionId || !window.vegaEmbed || !semanticEditor) {
    return false;
  }
  try {
    const res = await sessionFetch(
      `/api/sessions/${currentSessionId}/semantic-plot?source_rel=${encodeURIComponent(rel)}`
    );
    const payload = await res.json();
    if (view !== activeView || request !== imageOpenRequest) return;
    if (!res.ok) {
      const detail = payload.detail || res.statusText || "semantic plot unavailable";
      if (res.headers.get("X-MOA-Edit") === "unavailable") return false;
      throw new Error(detail);
    }
    closeSemanticEditor();
    closeImageLightbox();
    closeImageEditor();
    closePlotlyEditor();
    semanticEditorState.sourceRel = payload.source_rel || rel;
    semanticEditorState.sourceTitle = title || rel.split("/").pop();
    semanticEditorState.plotType = payload.plot_type;
    semanticEditorState.config = payload.plot_config;
    semanticEditorState.metadataColumns = payload.metadata_columns || [];
    const instance = semanticEditorState;
    if (semanticEditorTitle) {
      semanticEditorTitle.textContent = t("image.semanticEditorTitle", {
        name: semanticEditorState.sourceTitle,
      });
    }
    populateSemanticControls(payload);
    semanticEditor.classList.remove("hidden");
    semanticEditor.setAttribute("aria-hidden", "false");
    await renderSemanticSpec(payload.vega_spec);
    if (instance !== semanticEditorState) return true;
    if (view !== activeView || request !== imageOpenRequest) return;
    setSemanticEditorStatus(visualStatus(t("image.semanticReady"), payload));
    return true;
  } catch (err) {
    if (view !== activeView || request !== imageOpenRequest) return;
    closeSemanticEditor();
    throw err;
  }
}

function closeSemanticEditor() {
  if (semanticEditorSave) semanticEditorSave.disabled = false;
  if (!semanticEditor) return;
  clearTimeout(semanticEditorState.previewTimer);
  if (semanticEditorState.view?.finalize) semanticEditorState.view.finalize();
  semanticEditor.classList.add("hidden");
  semanticEditor.setAttribute("aria-hidden", "true");
  if (semanticChart) semanticChart.innerHTML = "";
  semanticEditorState = {
    sourceRel: "",
    sourceTitle: "",
    plotType: "",
    config: null,
    metadataColumns: [],
    previewTimer: null,
    previewRequest: 0,
  };
  setSemanticEditorStatus("");
}

async function saveSemanticEdit() {
  const view = activeView;
  const instance = semanticEditorState;
  if (semanticEditorSave?.disabled) return;
  if (!currentSessionId || !semanticEditorState.sourceRel) return;
  try {
    setSemanticEditorStatus(t("image.saving"));
    if (semanticEditorSave) semanticEditorSave.disabled = true;
    const stem = editableFileStem(semanticEditorState.sourceTitle);
    const res = await sessionFetch(`/api/sessions/${currentSessionId}/semantic-plot-edits`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        source_rel: semanticEditorState.sourceRel,
        plot_config: collectSemanticConfig(),
        filename: `${stem}_edited.png`,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (view !== activeView || instance !== semanticEditorState) return;
    if (!res.ok) throw new Error(data.detail || t("image.saveFail"));
    closeSemanticEditor();
    await loadWorkspaceFiles(currentSessionId);
    if (view !== activeView) return;
    setStatus(visualStatus(t("image.semanticSaved", { name: data.file?.name || `${stem}_edited.png` }), data));
  } catch (err) {
    if (view !== activeView || instance !== semanticEditorState) return;
    setSemanticEditorStatus(t("image.semanticFail", { msg: err.message }), "error");
  } finally {
    if (view === activeView && instance === semanticEditorState) {
      if (semanticEditorSave) semanticEditorSave.disabled = false;
    }
  }
}

function fitKonvaStageDisplay(natW, natH) {
  const maxWidth = Math.min(1100, Math.max(360, window.innerWidth - 300));
  const maxHeight = Math.min(760, Math.max(280, window.innerHeight - 180));
  const scale = Math.min(1, maxWidth / natW, maxHeight / natH);
  const displayW = Math.max(1, Math.ceil(natW * scale));
  const displayH = Math.max(1, Math.ceil(natH * scale));
  if (editorStageScaler) {
    editorStageScaler.style.width = `${displayW}px`;
    editorStageScaler.style.height = `${displayH}px`;
  }
  if (editorStage) {
    editorStage.style.width = `${natW}px`;
    editorStage.style.height = `${natH}px`;
    editorStage.style.transform = `scale(${scale})`;
    editorStage.style.transformOrigin = "top left";
  }
  imageEditorState.displayScale = scale;
  return scale;
}

function editableFileStem(name) {
  return String(name || "image").replace(/\.[^.]+$/, "");
}

function isMergedFigureRel(rel) {
  return String(rel || "").startsWith("merged_figures/");
}

function isAgentPlotEditable(rel) {
  const name = String(rel || "");
  if (!name || isMergedFigureRel(name)) return false;
  return /\.png$/i.test(name);
}

function updateSourceColorSwatch(color) {
  if (!editorSourceColorSwatch) return;
  if (!color) {
    editorSourceColorSwatch.textContent = "—";
    editorSourceColorSwatch.style.background = "#fff";
    editorSourceColorSwatch.style.color = "";
    return;
  }
  const hex = rgbToHex(color.r, color.g, color.b);
  editorSourceColorSwatch.textContent = hex;
  editorSourceColorSwatch.style.background = hex;
  editorSourceColorSwatch.style.color = "#fff";
}

function rasterToleranceValue() {
  return Number(editorRasterTolerance?.value || 55);
}

function cloneImageData(imageData) {
  if (!imageData) return null;
  return new ImageData(
    new Uint8ClampedArray(imageData.data),
    imageData.width,
    imageData.height
  );
}

function captureKonvaSnapshot() {
  const { rasterCtx, rasterCanvas } = imageEditorState;
  const raster =
    rasterCtx && rasterCanvas
      ? rasterCtx.getImageData(0, 0, rasterCanvas.width, rasterCanvas.height)
      : null;
  return {
    raster,
    objects: JSON.parse(JSON.stringify(serializeEditableState().objects || [])),
    pickedColor: imageEditorState.pickedRasterColor
      ? { ...imageEditorState.pickedRasterColor }
      : null,
  };
}

function konvaSnapshotsEqual(a, b) {
  if (!a || !b) return false;
  if (JSON.stringify(a.objects) !== JSON.stringify(b.objects)) return false;
  if (JSON.stringify(a.pickedColor) !== JSON.stringify(b.pickedColor)) return false;
  if (!a.raster || !b.raster) return !a.raster && !b.raster;
  if (a.raster.data.length !== b.raster.data.length) return false;
  for (let i = 0; i < a.raster.data.length; i++) {
    if (a.raster.data[i] !== b.raster.data[i]) return false;
  }
  return true;
}

function refreshKonvaRasterImage() {
  const { imageNode, rasterCanvas, layer } = imageEditorState;
  if (!imageNode || !rasterCanvas) return;
  if (typeof imageNode.clearCache === "function") imageNode.clearCache();
  imageNode.image(null);
  imageNode.image(rasterCanvas);
  layer?.batchDraw();
}

function commitKonvaState() {
  if (!imageEditorState.layer) return;
  const snap = captureKonvaSnapshot();
  konvaHistory = konvaHistory.slice(0, konvaHistoryIndex + 1);
  if (konvaHistoryIndex >= 0 && konvaSnapshotsEqual(konvaHistory[konvaHistoryIndex], snap)) {
    if (editorUndo) editorUndo.disabled = konvaHistoryIndex <= 0;
    return;
  }
  konvaHistory.push(snap);
  const limit = Math.max(2, Math.min(KONVA_UNDO_LIMIT, Math.floor(128 * 1024 ** 2 / (snap.raster?.data.length || 1))));
  while (konvaHistory.length > limit) konvaHistory.shift();
  konvaHistoryIndex = konvaHistory.length - 1;
  if (editorUndo) editorUndo.disabled = konvaHistoryIndex <= 0;
}

function restoreKonvaSnapshot(snap) {
  if (!snap || !imageEditorState.layer) return;
  const { rasterCtx, rasterCanvas } = imageEditorState;
  if (snap.raster && rasterCtx && rasterCanvas) {
    rasterCtx.putImageData(cloneImageData(snap.raster), 0, 0);
    refreshKonvaRasterImage();
  }
  imageEditorState.layer.children.slice().forEach((node) => {
    const name = node.name?.();
    if (name && String(name).startsWith("editable-")) node.destroy();
  });
  (snap.objects || []).forEach((obj) => restoreEditableObject(obj, { silent: true }));
  imageEditorState.pickedRasterColor = snap.pickedColor || null;
  updateSourceColorSwatch(imageEditorState.pickedRasterColor);
  setSelectedEditorNode(null);
  imageEditorState.layer.batchDraw();
}

function undoKonvaEdit() {
  commitKonvaOverlayIfDirty();
  if (konvaHistoryIndex <= 0) {
    setEditorStatus(t("image.undoEmpty"));
    return;
  }
  konvaHistoryIndex -= 1;
  restoreKonvaSnapshot(konvaHistory[konvaHistoryIndex]);
  if (editorUndo) editorUndo.disabled = konvaHistoryIndex <= 0;
  setEditorStatus(t("image.undoDone"));
}

function resetKonvaUndo() {
  konvaHistory = [];
  konvaHistoryIndex = -1;
  if (editorUndo) editorUndo.disabled = true;
}

function capturePlotlySnapshot() {
  if (!plotlyChart) return null;
  return {
    data: JSON.parse(JSON.stringify(plotlyChart.data || [])),
    layout: JSON.parse(JSON.stringify(plotlyChart.layout || {})),
  };
}

function commitPlotlyState() {
  const snap = capturePlotlySnapshot();
  if (!snap) return;
  plotlyHistory = plotlyHistory.slice(0, plotlyHistoryIndex + 1);
  const current = plotlyHistory[plotlyHistoryIndex];
  if (current && JSON.stringify(current) === JSON.stringify(snap)) {
    if (plotlyEditorUndo) plotlyEditorUndo.disabled = plotlyHistoryIndex <= 0;
    return;
  }
  plotlyHistory.push(snap);
  if (plotlyHistory.length > PLOTLY_UNDO_LIMIT) plotlyHistory.shift();
  plotlyHistoryIndex = plotlyHistory.length - 1;
  if (plotlyEditorUndo) plotlyEditorUndo.disabled = plotlyHistoryIndex <= 0;
}

function restorePlotlySnapshot(snap) {
  const view = activeView;
  const instance = plotlyEditorState;
  if (!plotlyChart || !window.Plotly || !snap) return;
  Plotly.react(plotlyChart, structuredClone(snap.data || []), structuredClone(snap.layout || {}), {
    responsive: true,
    displayModeBar: false,
    editable: true,
    edits: {
      annotationPosition: true,
      annotationText: true,
      legendPosition: true,
      legendText: true,
      titleText: true,
      axisTitleText: true,
    },
  }).then(() => {
    if (view !== activeView || instance !== plotlyEditorState) return;
    bindPlotlyLegendColorPicker();
    populatePlotlyTraceSelect(snap.data || []);
    syncPlotlyFontControlsFromLayout();
  });
}

function undoPlotlyEdit() {
  if (plotlyHistoryIndex <= 0) {
    setPlotlyEditorStatus(t("image.undoEmpty"));
    return;
  }
  plotlyHistoryIndex -= 1;
  restorePlotlySnapshot(plotlyHistory[plotlyHistoryIndex]);
  if (plotlyEditorUndo) plotlyEditorUndo.disabled = plotlyHistoryIndex <= 0;
  setPlotlyEditorStatus(t("image.undoDone"));
}

function resetPlotlyUndo() {
  plotlyHistory = [];
  plotlyHistoryIndex = -1;
  if (plotlyEditorUndo) plotlyEditorUndo.disabled = true;
}

function plotlyEditableTitleAnnotationIndex(layout = plotlyChart?.layout) {
  const annotations = layout?.annotations;
  if (!Array.isArray(annotations)) return -1;
  return annotations.findIndex((item) => item?.name === "editable-title");
}

function syncPlotlyFontControlsFromLayout() {
  const layout = plotlyChart?.layout || {};
  const annIdx = plotlyEditableTitleAnnotationIndex(layout);
  let titleSize = 18;
  if (annIdx >= 0) {
    titleSize = layout.annotations[annIdx]?.font?.size || 18;
  } else if (layout.title?.font?.size != null) {
    titleSize = layout.title.font.size;
  } else if (typeof layout.title === "object" && layout.title?.font?.size != null) {
    titleSize = layout.title.font.size;
  }
  const axisSize =
    layout.xaxis?.title?.font?.size ??
    layout.yaxis?.title?.font?.size ??
    14;
  if (plotlyTitleFontSizeInput) plotlyTitleFontSizeInput.value = String(titleSize);
  if (plotlyAxisFontSizeInput) plotlyAxisFontSizeInput.value = String(axisSize);
}

async function applyPlotlyFontSizes({ titleSize, axisSize } = {}) {
  const view = activeView;
  if (!plotlyChart || !window.Plotly) return;
  const relayoutPatch = {};
  if (titleSize != null) {
    const annIdx = plotlyEditableTitleAnnotationIndex();
    if (annIdx >= 0) {
      relayoutPatch[`annotations[${annIdx}].font.size`] = titleSize;
    } else {
      relayoutPatch["title.font.size"] = titleSize;
    }
  }
  if (axisSize != null) {
    relayoutPatch["xaxis.title.font.size"] = axisSize;
    relayoutPatch["yaxis.title.font.size"] = axisSize;
  }
  if (!Object.keys(relayoutPatch).length) return;
  await Plotly.relayout(plotlyChart, relayoutPatch);
  if (view !== activeView) return;
  commitPlotlyState();
  syncPlotlyFontControlsFromLayout();
  setPlotlyEditorStatus(t("image.plotlyFontApplied"));
}

function setEyedropperActive(active) {
  imageEditorState.eyedropperActive = Boolean(active);
  if (editorEyedropper) {
    editorEyedropper.classList.toggle("active", imageEditorState.eyedropperActive);
    editorEyedropper.textContent = imageEditorState.eyedropperActive
      ? t("image.eyedropperActive")
      : t("image.eyedropperOff");
  }
  if (editorStageScaler) {
    editorStageScaler.style.cursor = imageEditorState.eyedropperActive ? "crosshair" : "";
  }
}

function setSelectedEditorNode(node) {
  const state = imageEditorState;
  state.selectedNode = node || null;
  if (state.transformer) {
    state.transformer.nodes(node ? [node] : []);
    state.transformer.moveToTop();
    state.transformer.keepRatio(false);
    state.transformer.enabledAnchors(
      node && node.getClassName && node.getClassName() === "Rect"
        ? [
            "top-left",
            "top-center",
            "top-right",
            "middle-left",
            "middle-right",
            "bottom-left",
            "bottom-center",
            "bottom-right",
          ]
        : ["top-left", "top-right", "bottom-left", "bottom-right"]
    );
  }
  if (editorDelete) editorDelete.disabled = !node;
  if (editorTextInput) {
    editorTextInput.disabled = !node || typeof node.text !== "function";
    editorTextInput.value = node && typeof node.text === "function" ? node.text() : "";
  }
  if (editorColorInput && node) {
    const color = typeof node.fill === "function" ? node.fill() : node.stroke?.();
    if (/^#[0-9a-f]{6}$/i.test(color || "")) editorColorInput.value = color;
  }
  if (editorFontSizeInput && node && typeof node.fontSize === "function") {
    editorFontSizeInput.value = String(node.fontSize());
  }
  if (editorFontSizeLabel) {
    const isTitle = node?.name?.() === "editable-title";
    editorFontSizeLabel.textContent = isTitle ? t("image.titleFontSize") : t("image.fontSize");
  }
  state.layer?.batchDraw();
}

function bindEditableNode(node) {
  node.on("click tap", (event) => {
    event.cancelBubble = true;
    setSelectedEditorNode(node);
  });
  node.on("dragstart", () => setSelectedEditorNode(node));
  node.on("dragend transformend", () => commitKonvaState());
  return node;
}

function rgbToHex(r, g, b) {
  return `#${[r, g, b].map((v) => Math.max(0, Math.min(255, v)).toString(16).padStart(2, "0")).join("")}`;
}

function hexToRgb(hex) {
  const m = String(hex || "").match(/^#?([0-9a-f]{6})$/i);
  if (!m) return null;
  const n = Number.parseInt(m[1], 16);
  return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 };
}

function colorDistance(a, b) {
  return Math.sqrt((a.r - b.r) ** 2 + (a.g - b.g) ** 2 + (a.b - b.b) ** 2);
}

function prepareRasterCanvas(img, width, height) {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(img, 0, 0, width, height);
  imageEditorState.rasterCanvas = canvas;
  imageEditorState.rasterCtx = ctx;
  return canvas;
}

function pickRasterColorAt(x, y) {
  const { rasterCtx, rasterCanvas } = imageEditorState;
  if (!rasterCtx || !rasterCanvas) return null;
  const px = Math.max(0, Math.min(rasterCanvas.width - 1, Math.floor(x)));
  const py = Math.max(0, Math.min(rasterCanvas.height - 1, Math.floor(y)));
  const [r, g, b, a] = rasterCtx.getImageData(px, py, 1, 1).data;
  if (a < 10) return null;
  const color = { r, g, b };
  imageEditorState.pickedRasterColor = color;
  updateSourceColorSwatch(color);
  setSelectedEditorNode(null);
  setEyedropperActive(false);
  setEditorStatus(t("image.rasterColorPicked", { color: rgbToHex(r, g, b) }));
  return color;
}

function replaceRasterColor(targetColor, replacementHex, tolerance = rasterToleranceValue()) {
  const replacement = hexToRgb(replacementHex);
  const { rasterCtx, rasterCanvas, imageNode } = imageEditorState;
  if (!targetColor || !replacement || !rasterCtx || !rasterCanvas || !imageNode) return 0;

  const imageData = rasterCtx.getImageData(0, 0, rasterCanvas.width, rasterCanvas.height);
  const data = imageData.data;
  let changed = 0;
  for (let i = 0; i < data.length; i += 4) {
    if (data[i + 3] < 10) continue;
    const current = { r: data[i], g: data[i + 1], b: data[i + 2] };
    const dist = colorDistance(current, targetColor);
    if (dist > tolerance) continue;
    const weight = Math.max(0.25, 1 - dist / tolerance);
    data[i] = Math.round(current.r * (1 - weight) + replacement.r * weight);
    data[i + 1] = Math.round(current.g * (1 - weight) + replacement.g * weight);
    data[i + 2] = Math.round(current.b * (1 - weight) + replacement.b * weight);
    changed += 1;
  }
  rasterCtx.putImageData(imageData, 0, 0);
  refreshKonvaRasterImage();
  imageEditorState.pickedRasterColor = replacement;
  updateSourceColorSwatch(replacement);
  commitKonvaState();
  setEditorStatus(t("image.rasterColorApplied", { count: changed }));
  return changed;
}

function titlePositionCoords(position, stage) {
  const width = stage?.width() || 800;
  const height = stage?.height() || 600;
  const textWidth = Math.min(Math.max(width * 0.45, 260), Math.max(280, width - 80));
  const y = position === "inside" ? Math.max(32, height * 0.08) : 24;
  if (position === "top-left") return { x: 36, y, width: textWidth, align: "left" };
  if (position === "top-right") {
    return { x: Math.max(36, width - textWidth - 36), y, width: textWidth, align: "right" };
  }
  return { x: Math.max(36, (width - textWidth) / 2), y, width: textWidth, align: "center" };
}

function addEditorText(text, options = {}) {
  const state = imageEditorState;
  if (!state.layer) return null;
  const width = state.stage?.width() || 800;
  const isTitle = options.role === "title";
  const titleAttrs = isTitle
    ? titlePositionCoords(options.titlePosition || "top-center", state.stage)
    : {};
  const node = new Konva.Text({
    x: options.x ?? titleAttrs.x ?? Math.max(24, width * 0.08),
    y: options.y ?? titleAttrs.y ?? 24,
    width: options.width ?? titleAttrs.width,
    align: options.align ?? titleAttrs.align,
    text,
    fontSize: Number(options.fontSize || editorFontSizeInput?.value || 28),
    fontFamily: "Arial",
    fontStyle: options.fontStyle || "normal",
    fill: options.fill || editorColorInput?.value || "#111827",
    rotation: options.rotation || 0,
    draggable: true,
    padding: 4,
    name: isTitle ? "editable-title" : "editable-text",
    titlePosition: options.titlePosition || (isTitle ? "top-center" : undefined),
  });
  state.layer.add(bindEditableNode(node));
  if (!options.silent) {
    setSelectedEditorNode(node);
    commitKonvaState();
  }
  return node;
}

function addEditorArrow(options = {}) {
  const state = imageEditorState;
  if (!state.layer || !state.stage) return null;
  const width = state.stage.width();
  const height = state.stage.height();
  const node = new Konva.Arrow({
    points: [
      Math.max(40, width * 0.25),
      Math.max(60, height * 0.35),
      Math.max(160, width * 0.55),
      Math.max(100, height * 0.35),
    ],
    pointerLength: 14,
    pointerWidth: 14,
    fill: editorColorInput?.value || "#ef4444",
    stroke: editorColorInput?.value || "#ef4444",
    strokeWidth: 4,
    draggable: true,
    name: "editable-arrow",
  });
  state.layer.add(bindEditableNode(node));
  if (!options.silent) {
    setSelectedEditorNode(node);
    commitKonvaState();
  }
  return node;
}

function addEditorColorBlock(options = {}) {
  const state = imageEditorState;
  if (!state.layer || !state.stage) return null;
  const node = new Konva.Rect({
    x: Math.max(24, state.stage.width() * 0.08),
    y: Math.max(80, state.stage.height() * 0.18),
    width: 28,
    height: 18,
    fill: editorColorInput?.value || "#2563eb",
    stroke: "#ffffff",
    strokeWidth: 1,
    draggable: true,
    name: "editable-rect",
  });
  state.layer.add(bindEditableNode(node));
  if (!options.silent) {
    setSelectedEditorNode(node);
    commitKonvaState();
  }
  return node;
}

function restoreEditableObject(obj, options = {}) {
  if (!obj || !imageEditorState.layer) return;
  if (obj.type === "text" || obj.type === "title") {
    const node = addEditorText(obj.text || "", {
      silent: true,
      role: obj.type === "title" ? "title" : "text",
      x: obj.x,
      y: obj.y,
      width: obj.width,
      align: obj.align,
      fontSize: obj.fontSize,
      fontStyle: obj.fontStyle,
      fill: obj.fill,
      rotation: obj.rotation,
      titlePosition: obj.titlePosition,
    });
    node?.scale({x: obj.scaleX ?? 1, y: obj.scaleY ?? 1});
    return;
  }
  if (obj.type === "arrow") {
    const node = addEditorArrow({ silent: true });
    node?.setAttrs({
      x: obj.x || 0,
      y: obj.y || 0,
      points: obj.points || node.points(),
      fill: obj.fill || node.fill(),
      stroke: obj.stroke || node.stroke(),
      strokeWidth: obj.strokeWidth || node.strokeWidth(),
      rotation: obj.rotation || 0,
    });
    node?.scale({x: obj.scaleX ?? 1, y: obj.scaleY ?? 1});
    return;
  }
  if (obj.type === "rect") {
    const node = addEditorColorBlock({ silent: true });
    node?.setAttrs({
      x: obj.x ?? node.x(),
      y: obj.y ?? node.y(),
      width: obj.width || node.width(),
      height: obj.height || node.height(),
      fill: obj.fill || node.fill(),
      stroke: obj.stroke || node.stroke(),
      strokeWidth: obj.strokeWidth ?? node.strokeWidth(),
      rotation: obj.rotation || 0,
    });
    node?.scale({x: obj.scaleX ?? 1, y: obj.scaleY ?? 1});
  }
}

function serializeEditableState() {
  const state = imageEditorState;
  const objects = [];
  state.layer?.children?.forEach((node) => {
    if (!node.name || !String(node.name()).startsWith("editable-")) return;
    const klass = node.getClassName?.();
    if (klass === "Text") {
      const isTitle = node.name() === "editable-title";
      objects.push({
        type: isTitle ? "title" : "text",
        text: node.text(),
        x: node.x(),
        y: node.y(),
        width: node.width(),
        align: node.align?.(),
        fontSize: node.fontSize(),
        fontStyle: node.fontStyle(),
        fill: node.fill(),
        rotation: node.rotation(),
        scaleX: node.scaleX(), scaleY: node.scaleY(),
        titlePosition: node.getAttr("titlePosition"),
      });
    } else if (klass === "Arrow") {
      objects.push({
        type: "arrow",
        x: node.x(),
        y: node.y(),
        points: node.points(),
        fill: node.fill(),
        stroke: node.stroke(),
        strokeWidth: node.strokeWidth(),
        rotation: node.rotation(),
        scaleX: node.scaleX(), scaleY: node.scaleY(),
      });
    } else if (klass === "Rect") {
      objects.push({
        type: "rect",
        x: node.x(),
        y: node.y(),
        width: node.width(),
        height: node.height(),
        fill: node.fill(),
        stroke: node.stroke(),
        strokeWidth: node.strokeWidth(),
        rotation: node.rotation(),
        scaleX: node.scaleX(), scaleY: node.scaleY(),
      });
    }
  });
  return {
    version: 2,
    source_rel: state.sourceRel,
    title: state.editMeta?.title || editableFileStem(state.sourceTitle),
    title_position: "top-center",
    width: state.stage?.width(),
    height: state.stage?.height(),
    objects,
  };
}

function openKonvaEditor({ url, rel, title, editMeta = null }) {
  if (!url || !rel || !imageEditor || !editorStage) return;
  if (!window.Konva) {
    setStatus(t("image.editorUnavailable"));
    return;
  }
  closeImageLightbox();
  closePlotlyEditor();
  resetImageEditor();
  const instance = imageEditorState;
  editorSave.disabled = false;
  imageEditorState.sourceRel = rel;
  imageEditorState.sourceTitle = title || rel.split("/").pop();
  imageEditorState.editMeta = editMeta;
  editorTitle.textContent = t("image.editorTitle", { name: imageEditorState.sourceTitle });
  imageEditor.classList.remove("hidden");
  imageEditor.setAttribute("aria-hidden", "false");
  setEditorStatus(t("image.loading"));

  const view = activeView;
  const img = new Image();
  img.onload = () => {
    if (view !== activeView || instance !== imageEditorState) return;
    const natW = Math.max(1, img.naturalWidth);
    const natH = Math.max(1, img.naturalHeight);
    fitKonvaStageDisplay(natW, natH);
    const stage = new Konva.Stage({
      container: editorStage,
      width: natW,
      height: natH,
    });
    const layer = new Konva.Layer();
    const rasterCanvas = prepareRasterCanvas(img, natW, natH);
    const imageNode = new Konva.Image({
      x: 0,
      y: 0,
      width: natW,
      height: natH,
      image: rasterCanvas,
      listening: true,
    });
    imageNode.on("click tap", (event) => {
      if (!imageEditorState.eyedropperActive) return;
      event.cancelBubble = true;
      const pos = stage.getPointerPosition();
      if (pos) pickRasterColorAt(pos.x, pos.y);
    });
    const transformer = new Konva.Transformer({
      rotateEnabled: true,
      enabledAnchors: ["top-left", "top-right", "bottom-left", "bottom-right"],
      keepRatio: false,
      boundBoxFunc: (oldBox, newBox) => {
        if (newBox.width < 6 || newBox.height < 6) return oldBox;
        return newBox;
      },
    });

    layer.add(imageNode);
    layer.add(transformer);
    stage.add(layer);
    stage.on("click tap", (event) => {
      if (event.target === stage) setSelectedEditorNode(null);
    });
    imageEditorState.stage = stage;
    imageEditorState.layer = layer;
    imageEditorState.transformer = transformer;
    imageEditorState.imageNode = imageNode;
    (editMeta?.objects || []).forEach(restoreEditableObject);
    setSelectedEditorNode(null);
    commitKonvaState();
    setEditorStatus(t("image.ready"));
  };
  img.onerror = () => view === activeView && instance === imageEditorState && setEditorStatus(t("image.loadFail"), "error");
  img.src = editMeta?.base_png || url;
}

async function openImageEditor({ url, rel, title }) {
  const view = activeView;
  const request = ++imageOpenRequest;
  const current = () => view === activeView && request === imageOpenRequest;
  try {
    const {kind, record, managed} = await readEditRecord(rel);
    if (!current()) return;
    if (!managed && await tryOpenSemanticEditor({rel, title}, request)) return;
    if (!current()) return;
    if (kind === "plotly") {
      if (!window.Plotly) throw new Error(t("image.editorUnavailable"));
      openPlotlyEditor({ rel, title, figure: record });
      return;
    }
    const editMeta = kind === "editable" && record.version === 2 ? record : null;
    openKonvaEditor({url, rel, title, editMeta});
    if (kind === "editable" && !editMeta && record.objects?.length) setStatus(t("image.flatVersion"));
  } catch (err) {
    if (current()) setStatus(t("image.editReadFail", {msg: err.message}));
  }
}

function setPlotlyEditorStatus(text, kind = "") {
  if (!plotlyEditorStatus) return;
  plotlyEditorStatus.textContent = text || "";
  plotlyEditorStatus.className = kind ? `plotly-editor-status ${kind}` : "plotly-editor-status";
}

function traceColorValue(trace) {
  if (!trace) return "#111827";
  const markerColor = trace.marker?.color;
  if (typeof markerColor === "string") return markerColor;
  if (Array.isArray(markerColor) && markerColor.length) return markerColor[0];
  if (typeof trace.line?.color === "string") return trace.line.color;
  if (typeof trace.fillcolor === "string") return trace.fillcolor;
  return "#111827";
}

function applyPlotlyTraceColor(traceIndex, color) {
  const view = activeView;
  if (!plotlyChart || !window.Plotly || traceIndex == null) return;
  const trace = plotlyChart.data?.[traceIndex];
  if (!trace) return;
  const update = {};
  if (trace.type === "scatter" && trace.mode && String(trace.mode).includes("lines")) {
    update["line.color"] = color;
    if (trace.marker) update["marker.color"] = color;
  } else if (trace.type === "bar" || trace.type === "histogram") {
    update["marker.color"] = color;
  } else {
    update["marker.color"] = color;
    if (trace.line) update["line.color"] = color;
  }
  Plotly.restyle(plotlyChart, update, [traceIndex]).then(() => {
    if (view !== activeView) return;
    commitPlotlyState();
    setPlotlyEditorStatus(t("image.plotlyColorApplied", { name: trace.name || traceIndex + 1 }));
  });
}

function plotlyTraceLabel(trace, index) {
  return trace?.name || `Series ${index + 1}`;
}

function selectPlotlyTrace(traceIndex, { openPicker = false } = {}) {
  if (!plotlyChart || traceIndex == null || traceIndex < 0) return;
  const trace = plotlyChart.data?.[traceIndex];
  if (!trace) return;

  plotlyEditorState.selectedTrace = traceIndex;
  const label = plotlyTraceLabel(trace, traceIndex);

  if (plotlyLegendColorRow) plotlyLegendColorRow.classList.remove("hidden");
  if (plotlyTraceSelect && plotlyTraceSelect.value !== String(traceIndex)) {
    plotlyTraceSelect.value = String(traceIndex);
  }
  if (plotlyLegendColorInput) {
    plotlyLegendColorInput.value = traceColorValue(trace);
    plotlyLegendColorInput.disabled = false;
    if (openPicker) {
      requestAnimationFrame(() => {
        try {
          if (typeof plotlyLegendColorInput.showPicker === "function") {
            plotlyLegendColorInput.showPicker();
          }
        } catch {
          /* 浏览器可能禁止自动弹出；用户可点击色块 */
        }
      });
    }
  }
  setPlotlyEditorStatus(t("image.plotlyPickLegend", { name: label }));
}

function populatePlotlyTraceSelect(traces) {
  if (!plotlyTraceSelect) return;
  plotlyTraceSelect.innerHTML = "";
  const items = (traces || []).map((trace, index) => ({ trace, index })).filter(
    ({ trace }) => trace.showlegend !== false
  );
  if (!items.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = t("image.plotlyNoLegend");
    plotlyTraceSelect.appendChild(opt);
    plotlyTraceSelect.disabled = true;
    return;
  }
  plotlyTraceSelect.disabled = false;
  items.forEach(({ trace, index }) => {
    const opt = document.createElement("option");
    opt.value = String(index);
    opt.textContent = plotlyTraceLabel(trace, index);
    plotlyTraceSelect.appendChild(opt);
  });
  plotlyTraceSelect.value = String(items[0].index);
}

function bindPlotlyLegendColorPicker() {
  if (!plotlyChart || !window.Plotly) return;
  if (typeof plotlyChart.removeAllListeners === "function") {
    plotlyChart.removeAllListeners("plotly_legendclick");
    plotlyChart.removeAllListeners("plotly_legenddoubleclick");
  }
  plotlyChart.on("plotly_legenddoubleclick", () => false);
}

function plotlyTitleText(layout) {
  const title = layout?.title;
  if (typeof title === "string") return title;
  if (title && typeof title.text === "string") return title.text;
  return "";
}

function sanitizePlotlyFigure(figure) {
  const raw = figure && typeof figure === "object" ? figure : {};
  const data = JSON.parse(JSON.stringify(raw.data || []));
  const layout = normalizePlotlyLayoutForEditing(raw.layout || {});

  delete layout.width;
  delete layout.height;
  delete layout.template;
  delete layout.autosize;
  layout.autosize = true;
  layout.margin = layout.margin || { l: 60, r: 30, t: 80, b: 60 };

  return { data, layout };
}

function normalizePlotlyLayoutForEditing(layout = {}) {
  const next = JSON.parse(JSON.stringify(layout || {}));
  const titleText = plotlyTitleText(next);
  const annotations = Array.isArray(next.annotations) ? next.annotations : [];
  const hasEditableTitle = annotations.some((item) => item?.name === "editable-title");

  if (titleText && !hasEditableTitle) {
    annotations.push({
      name: "editable-title",
      text: titleText,
      x: next.title?.x ?? 0.5,
      y: next.title?.y ?? 1.08,
      xref: "paper",
      yref: "paper",
      xanchor: next.title?.xanchor || "center",
      yanchor: next.title?.yanchor || "bottom",
      showarrow: false,
      font: next.title?.font || { size: 18, color: "#111827" },
    });
    next.title = { ...(typeof next.title === "object" ? next.title : {}), text: "" };
  }

  next.annotations = annotations;
  next.legend = {
    x: 1.02,
    y: 1,
    ...(next.legend || {}),
  };
  return next;
}

function openPlotlyEditor({ rel, title, figure }) {
  const view = activeView;
  if (!plotlyEditor || !plotlyChart || !window.Plotly) {
    openKonvaEditor({
      url: workspaceFileUrl(currentSessionId, rel),
      rel,
      title,
    });
    return;
  }
  closeImageLightbox();
  closeImageEditor();
  closeSemanticEditor();
  closePlotlyEditor();
  const instance = plotlyEditorState;
  plotlyEditorSave.disabled = false;
  plotlyEditorState.sourceRel = rel;
  plotlyEditorState.sourceTitle = title || rel.split("/").pop();
  plotlyEditorState.selectedTrace = null;
  if (plotlyLegendColorInput) {
    plotlyLegendColorInput.value = "#111827";
    plotlyLegendColorInput.disabled = true;
  }
  populatePlotlyTraceSelect(figure.data || []);
  plotlyEditorTitle.textContent = t("image.plotlyEditorTitle", {
    name: plotlyEditorState.sourceTitle,
  });
  if (plotlyEditorHint) plotlyEditorHint.textContent = t("image.plotlyHint");
  plotlyEditor.classList.remove("hidden");
  plotlyEditor.setAttribute("aria-hidden", "false");
  setPlotlyEditorStatus(t("image.loading"));

  const sanitized = sanitizePlotlyFigure(figure);
  const layout = {
    ...sanitized.layout,
    autosize: true,
    margin: sanitized.layout?.margin || { l: 60, r: 30, t: 80, b: 60 },
  };
  Plotly.react(plotlyChart, sanitized.data || [], layout, {
    responsive: true,
    editable: true,
    edits: {
      annotationPosition: true,
      annotationText: true,
      legendPosition: true,
      legendText: true,
      titleText: true,
      axisTitleText: true,
    },
    displayModeBar: false,
  }).then(() => {
    if (view !== activeView || instance !== plotlyEditorState) return;
    for (const event of ["plotly_relayout", "plotly_restyle"]) {
      plotlyChart.on(event, () => {
        if (instance === plotlyEditorState) commitPlotlyState();
      });
    }
    bindPlotlyLegendColorPicker();
    syncPlotlyFontControlsFromLayout();
    commitPlotlyState();
    if (plotlyTraceSelect?.value) {
      selectPlotlyTrace(Number(plotlyTraceSelect.value), { openPicker: false });
    }
    setPlotlyEditorStatus(t("image.plotlyReady"));
  });
}

function closePlotlyEditor() {
  clearTimeout(plotlyFontEditTimer);
  if (!plotlyEditor) return;
  plotlyEditor.classList.add("hidden");
  plotlyEditor.setAttribute("aria-hidden", "true");
  if (plotlyChart && window.Plotly) {
    Plotly.purge(plotlyChart);
    plotlyChart.innerHTML = "";
  }
  plotlyEditorState = { sourceRel: "", sourceTitle: "", selectedTrace: null };
  resetPlotlyUndo();
  setPlotlyEditorStatus("");
}

function setPlotAgentEditorStatus(text, kind = "") {
  if (!plotAgentEditorStatus) return;
  plotAgentEditorStatus.textContent = text || "";
  plotAgentEditorStatus.classList.toggle("error", kind === "error");
}

function disposePlotAgentEcharts() {
  if (plotAgentState.vegaView?.finalize) {
    plotAgentState.vegaView.finalize();
    plotAgentState.vegaView = null;
  }
  if (plotAgentState.echartsInstance) {
    plotAgentState.echartsInstance.dispose();
    plotAgentState.echartsInstance = null;
  }
  if (plotAgentEcharts) {
    plotAgentEcharts.replaceChildren();
    plotAgentEcharts.classList.add("hidden");
  }
}

function rememberModalFocus(modal) {
  if (!modal) return;
  const active = document.activeElement;
  modal._returnFocus = active instanceof HTMLElement && active !== document.body ? active : null;
}

function restoreModalFocus(modal) {
  const target = modal?._returnFocus;
  if (modal) modal._returnFocus = null;
  if (target && target.isConnected) {
    requestAnimationFrame(() => target.focus({ preventScroll: true }));
  }
}

function focusModalFirst(modal, selector) {
  const target = modal?.querySelector(selector);
  if (target && typeof target.focus === "function") {
    requestAnimationFrame(() => target.focus({ preventScroll: true }));
  }
}

function scoreTextMentionsPcaOrPlsda(text) {
  const value = String(text || "").toLowerCase();
  if (!value) return false;
  if (/opls[\s_-]?da/.test(value) || /(^|[^a-z0-9])opls([^a-z0-9]|$)/.test(value)) {
    return false;
  }
  return (
    /(^|[^a-z0-9])pca([^a-z0-9]|$)/.test(value) ||
    /(^|[^a-z0-9])pls[\s_-]?da([^a-z0-9]|$)/.test(value) ||
    /主成分/.test(value)
  );
}

function isScorePlotRel(rel) {
  return !!galleryInfo.get(rel)?.score;
}

function messageNeedsScoreStyle(text) {
  return scoreTextMentionsPcaOrPlsda(text) && /重画|重新绘|重绘|风格|样式|redraw|style/i.test(text);
}

let plotAgentScoreStyle = "";
let plotAgentScoreStyleTouched = false;

function selectScoreStyleCards(root, style) {
  if (!root) return;
  root.querySelectorAll(".score-style-card").forEach((card) => {
    card.classList.toggle("is-selected", card.dataset.scoreStyle === style);
    card.setAttribute("aria-pressed", String(card.dataset.scoreStyle === style));
  });
}

async function previewScoreStyle(style) {
  const view = activeView;
  const instance = plotAgentState;
  const request = ++instance.styleRequest;
  instance.preview = null;
  const current = () => view === activeView && instance === plotAgentState && request === instance.styleRequest;
  setPlotAgentEditorStatus(t("image.semanticPreviewing"));
  try {
    const res = await sessionFetch(`/api/sessions/${currentSessionId}/semantic-plot/preview`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source_rel: instance.sourceRel, plot_config: { score_style: style } }),
    });
    const data = await res.json();
    if (!current()) return;
    const png = data.vega_spec?.usermeta?.preview_png;
    if (!res.ok || !png?.startsWith("data:image/png;base64,")) throw new Error(data.detail || res.statusText);
    instance.preview = {
      preview_image: data.plot_config._preview_image,
      preview_inputs: data.plot_config._preview_inputs,
    };
    plotAgentPreviewImg.src = png;
    plotAgentPreviewImg.classList.remove("hidden");
    plotAgentPreviewWrap.classList.remove("hidden");
    setPlotAgentEditorStatus(t("image.stylePreview"));
  } catch (err) {
    if (!current()) return;
    plotAgentScoreStyleTouched = false;
    selectScoreStyleCards(document.getElementById("plotAgentScoreStyles"), "");
    plotAgentPreviewImg.src = workspaceFileUrl(currentSessionId, instance.savedRel || instance.sourceRel, Date.now());
    setPlotAgentEditorStatus(t("image.stylePreviewFail", { msg: err.message }), "error");
  }
}

async function loadSavedScoreStyle(rel) {
  const view = activeView;
  const instance = plotAgentState;
  if (!currentSessionId || !rel) return;
  try {
    const res = await sessionFetch(
      `/api/sessions/${currentSessionId}/semantic-plot?include_preview=false&source_rel=${encodeURIComponent(rel)}`
    );
    const data = await res.json().catch(() => ({}));
    if (view !== activeView || instance !== plotAgentState) return;
    if (!res.ok || instance.styleRequest || plotAgentScoreStyleTouched) return;
    const saved = String(data?.plot_config?.data?.score_style || data?.plot_config?.score_style || data?.score_style || "");
    plotAgentScoreStyle = saved === "ggplot2" ? "ggplot" : saved;
    selectScoreStyleCards(
      document.getElementById("plotAgentScoreStyles"),
      plotAgentScoreStyle
    );
  } catch {
    if (view !== activeView || instance !== plotAgentState) return;
    /* 读不到记录时不预选风格，保留原图 */
  }
}

function pickScoreStyle() {
  const modal = document.getElementById("scoreStyleModal");
  if (!modal) return Promise.resolve(undefined);
  return new Promise((resolve) => {
    rememberModalFocus(modal);
    let settled = false;
    const cancelBtn = document.getElementById("scoreStyleModalCancel");
    const backdrop = document.getElementById("scoreStyleModalBackdrop");
    const cards = Array.from(modal.querySelectorAll(".score-style-card"));

    const finish = (value) => {
      if (settled) return;
      settled = true;
      cards.forEach((card) => card.removeEventListener("click", onCardClick));
      cancelBtn?.removeEventListener("click", onCancel);
      backdrop?.removeEventListener("click", onCancel);
      document.removeEventListener("keydown", onKeydown, true);
      modal.classList.add("hidden");
      modal.setAttribute("aria-hidden", "true");
      restoreModalFocus(modal);
      resolve(value);
    };
    const onCardClick = (event) => {
      finish(event.currentTarget?.dataset?.scoreStyle || "original");
    };
    const onCancel = () => finish(null);
    const onKeydown = (event) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      finish(null);
    };

    cards.forEach((card) => card.addEventListener("click", onCardClick));
    cancelBtn?.addEventListener("click", onCancel);
    backdrop?.addEventListener("click", onCancel);
    document.addEventListener("keydown", onKeydown, true);

    selectScoreStyleCards(modal, "original");
    modal.classList.remove("hidden");
    modal.setAttribute("aria-hidden", "false");
    focusModalFirst(modal, ".score-style-card.is-selected, .score-style-card");
  });
}

async function pickScoreStyleForMessage(message) {
  if (!messageNeedsScoreStyle(message)) return undefined;
  if (!document.getElementById("scoreStyleModal")) return undefined;
  return pickScoreStyle();
}

function openPlotAgentEditor({ rel, title }) {
  if (!plotAgentEditor) return;
  rememberModalFocus(plotAgentEditor);
  closeImageLightbox();
  closeImageEditor();
  closeSemanticEditor();
  closePlotlyEditor();
  disposePlotAgentEcharts();
  plotAgentState = {echartsInstance: null, vegaView: null, styleRequest: 0};
  plotAgentEditorApply.disabled = false;
  plotAgentState.sourceRel = rel;
  plotAgentState.sourceTitle = title || rel.split("/").pop();
  if (plotAgentInstruction) plotAgentInstruction.value = "";
  if (plotAgentPreviewWrap) plotAgentPreviewWrap.classList.add("hidden");
  if (plotAgentPreviewImg) {
    plotAgentPreviewImg.classList.add("hidden");
    plotAgentPreviewImg.removeAttribute("src");
    plotAgentPreviewImg.style.maxHeight = isScorePlotRel(rel) ? "clamp(240px, 33vh, 560px)" : "";
  }
  if (plotAgentEditorTitle) {
    plotAgentEditorTitle.textContent = t("image.plotAgentTitle", {
      name: plotAgentState.sourceTitle,
    });
  }
  if (plotAgentEditorHint) plotAgentEditorHint.textContent = t("image.plotAgentHint");
  plotAgentScoreStyle = "";
  plotAgentScoreStyleTouched = false;
  const stylePicker = document.getElementById("plotAgentScoreStyles");
  if (stylePicker) {
    if (!stylePicker.childElementCount) stylePicker.append(document.querySelector("#scoreStyleModal .score-style-grid").cloneNode(true));
    const show = isScorePlotRel(rel);
    stylePicker.classList.toggle("hidden", !show);
    selectScoreStyleCards(stylePicker, plotAgentScoreStyle);
    stylePicker.querySelectorAll(".score-style-card").forEach((card) => {
      card.onclick = () => {
        if (plotAgentEditorApply.disabled) return;
        plotAgentScoreStyleTouched = true;
        plotAgentScoreStyle = card.dataset.scoreStyle;
        selectScoreStyleCards(stylePicker, plotAgentScoreStyle);
        if (show) void previewScoreStyle(plotAgentScoreStyle);
      };
    });
    if (show) void loadSavedScoreStyle(rel);
  }
  if (isScorePlotRel(rel) && currentSessionId && plotAgentPreviewImg && plotAgentPreviewWrap) {
    const url = workspaceFileUrl(currentSessionId, rel, Date.now());
    if (url) {
      plotAgentPreviewWrap.classList.remove("hidden");
      plotAgentPreviewImg.src = url;
      plotAgentPreviewImg.classList.remove("hidden");
    }
  }
  plotAgentEditor.classList.remove("hidden");
  plotAgentEditor.setAttribute("aria-hidden", "false");
  setPlotAgentEditorStatus("");
  focusModalFirst(plotAgentEditor, "#plotAgentInstruction");
}

function closePlotAgentEditor() {
  if (!plotAgentEditor) return;
  plotAgentEditor.classList.add("hidden");
  plotAgentEditor.setAttribute("aria-hidden", "true");
  disposePlotAgentEcharts();
  plotAgentState = { sourceRel: "", sourceTitle: "", echartsInstance: null, vegaView: null };
  setPlotAgentEditorStatus("");
  restoreModalFocus(plotAgentEditor);
}

async function renderPlotAgentPreview(result) {
  const view = activeView;
  const instance = plotAgentState;
  if (!plotAgentPreviewWrap) return;
  plotAgentPreviewWrap.classList.remove("hidden");
  disposePlotAgentEcharts();

  const fileRel = result?.file?.name;
  // A just-saved revision is not yet in galleryInfo.
  const score = ["pca", "plsda"].includes(result?.plot_type) || isScorePlotRel(fileRel) || isScorePlotRel(instance.sourceRel);
  const rankedVip = result?.plot_config?.data?.heatmap_presentation === "vip_ranked_columns";
  if ((score || rankedVip) && currentSessionId && plotAgentPreviewImg) {
    plotAgentEcharts?.classList.add("hidden");
    const url = workspaceFileUrl(currentSessionId, fileRel, Date.now());
    if (url) {
      plotAgentPreviewImg.src = url;
      plotAgentPreviewImg.classList.remove("hidden");
      instance.savedRel = fileRel;
      return;
    }
  }
  const vegaRel = result?.vega?.name;
  const echartsRel = result?.echarts?.name;
  if (vegaRel && currentSessionId && window.vegaEmbed && plotAgentEcharts) {
    try {
      const url = workspaceFileUrl(currentSessionId, vegaRel);
      const res = await fetch(url);
      if (res.ok) {
        const spec = await res.json();
        if (view !== activeView || instance !== plotAgentState) return;
        const target = document.createElement("div");
        plotAgentEcharts.classList.remove("hidden");
        plotAgentEcharts.replaceChildren(target);
        const embedded = await window.vegaEmbed(target, spec, {
          actions: false,
          renderer: "svg",
        });
        if (view !== activeView || instance !== plotAgentState || !target.isConnected) { embedded.view.finalize(); return; }
        plotAgentState.vegaView = embedded.view;
        if (plotAgentPreviewImg) plotAgentPreviewImg.classList.add("hidden");
        return;
      }
    } catch {
      if (view !== activeView || instance !== plotAgentState) return;
      /* fallback to ECharts or PNG */
    }
  }
  if (echartsRel && currentSessionId && window.echarts && plotAgentEcharts) {
    try {
      const url = workspaceFileUrl(currentSessionId, echartsRel);
      const res = await fetch(url);
      if (res.ok) {
        const option = await res.json();
        if (view !== activeView || instance !== plotAgentState) return;
        plotAgentEcharts.classList.remove("hidden");
        plotAgentState.echartsInstance = window.echarts.init(plotAgentEcharts);
        plotAgentState.echartsInstance.setOption(option, true);
        if (plotAgentPreviewImg) plotAgentPreviewImg.classList.add("hidden");
        return;
      }
    } catch {
      if (view !== activeView || instance !== plotAgentState) return;
      /* fallback to PNG */
    }
  }

  if (fileRel && currentSessionId && plotAgentPreviewImg) {
    const url = workspaceFileUrl(currentSessionId, fileRel);
    if (url) {
      plotAgentEcharts?.classList.add("hidden");
      plotAgentPreviewImg.src = `${url}&_=${Date.now()}`;
      plotAgentPreviewImg.classList.remove("hidden");
    }
  }
}

async function submitPlotAgentEdit() {
  const view = activeView;
  const instance = plotAgentState;
  if (plotAgentEditorApply?.disabled) return;
  if (!currentSessionId || !plotAgentState.sourceRel) return;
  const instruction = (plotAgentInstruction?.value || "").trim();
  if (!instruction) {
    setPlotAgentEditorStatus(t("image.plotAgentFail", { msg: "请先输入改图要求" }), "error");
    return;
  }
  try {
    instance.styleRequest++;
    setPlotAgentEditorStatus(t("image.plotAgentWorking"));
    if (plotAgentEditorApply) plotAgentEditorApply.disabled = true;
    const res = await sessionFetch(`/api/sessions/${currentSessionId}/plot-edits/agent`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        source_rel: plotAgentState.sourceRel,
        instruction,
        model: getEffectiveModelId(),
        ...instance.preview,
        score_style:
          isScorePlotRel(plotAgentState.sourceRel) && plotAgentScoreStyleTouched
            ? plotAgentScoreStyle
            : null,
        ...getClientLlmPayload(),
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (view !== activeView || instance !== plotAgentState) return;
    if (!res.ok) throw new Error(data.detail || t("image.plotAgentFail", { msg: "request failed" }));
    instance.preview = null;
    plotAgentScoreStyleTouched = false;
    const savedStyle = data.plot_config?.data?.score_style;
    if (isScorePlotRel(instance.sourceRel) && savedStyle) {
      plotAgentScoreStyle = savedStyle;
      selectScoreStyleCards(document.getElementById("plotAgentScoreStyles"), savedStyle);
    }
    await renderPlotAgentPreview(data);
    if (view !== activeView || instance !== plotAgentState) return;
    await loadWorkspaceFiles(currentSessionId);
    if (view !== activeView || instance !== plotAgentState) return;
    const name = data.file?.name?.split("/").pop() || "";
    const done = t("image.plotAgentDone", { name });
    setPlotAgentEditorStatus(visualStatus(done, data));
    setStatus(done);
  } catch (err) {
    if (view !== activeView || instance !== plotAgentState) return;
    setPlotAgentEditorStatus(t("image.plotAgentFail", { msg: err.message }), "error");
  } finally {
    if (view === activeView && instance === plotAgentState) {
      if (plotAgentEditorApply) plotAgentEditorApply.disabled = false;
    }
  }
}

function setMergeAgentEditorStatus(text, kind = "") {
  if (!mergeAgentEditorStatus) return;
  mergeAgentEditorStatus.textContent = text || "";
  mergeAgentEditorStatus.classList.toggle("error", kind === "error");
}

function openMergeAgentEditor({ rel, title }) {
  if (!mergeAgentEditor) return;
  if (!isMergedFigureRel(rel)) {
    setStatus(t("image.mergeAgentNeedSidecar"));
    return;
  }
  mergeAgentState = {};
  mergeAgentEditorApply.disabled = false;
  mergeAgentState.sourceRel = rel;
  mergeAgentState.sourceTitle = title || rel.split("/").pop();
  if (mergeAgentInstruction) mergeAgentInstruction.value = "";
  if (mergeAgentEditorTitle) {
    mergeAgentEditorTitle.textContent = t("image.mergeAgentTitle", {
      name: mergeAgentState.sourceTitle,
    });
  }
  if (mergeAgentEditorHint) mergeAgentEditorHint.textContent = t("image.mergeAgentHint");
  if (mergeAgentPreviewImg && currentSessionId) {
    const url = workspaceFileUrl(currentSessionId, rel);
    if (url) {
      mergeAgentPreviewImg.src = `${url}&_=${Date.now()}`;
      mergeAgentPreviewImg.classList.remove("hidden");
    }
  }
  if (mergeAgentPreviewWrap) mergeAgentPreviewWrap.classList.remove("hidden");
  mergeAgentEditor.classList.remove("hidden");
  mergeAgentEditor.setAttribute("aria-hidden", "false");
  setMergeAgentEditorStatus("");
}

function closeMergeAgentEditor() {
  if (!mergeAgentEditor) return;
  mergeAgentEditor.classList.add("hidden");
  mergeAgentEditor.setAttribute("aria-hidden", "true");
  mergeAgentState = { sourceRel: "", sourceTitle: "" };
  setMergeAgentEditorStatus("");
}

async function submitMergeAgentEdit() {
  const view = activeView;
  const instance = mergeAgentState;
  if (mergeAgentEditorApply?.disabled) return;
  if (!currentSessionId || !mergeAgentState.sourceRel) return;
  const instruction = (mergeAgentInstruction?.value || "").trim();
  if (!instruction) {
    setMergeAgentEditorStatus(t("image.mergeAgentFail", { msg: "请先输入改拼图要求" }), "error");
    return;
  }
  try {
    setMergeAgentEditorStatus(t("image.mergeAgentWorking"));
    if (mergeAgentEditorApply) mergeAgentEditorApply.disabled = true;
    const res = await sessionFetch(`/api/sessions/${currentSessionId}/image-merge/edit`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        source_rel: mergeAgentState.sourceRel,
        instruction,
        model: getEffectiveModelId(), ...getClientLlmPayload(),
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (view !== activeView || instance !== mergeAgentState) return;
    if (!res.ok) throw new Error(data.detail || t("image.mergeAgentFail", { msg: "request failed" }));
    if (data.edited === false || !data.file?.name) {
      setMergeAgentEditorStatus(visualStatus("拼图未发生变化。", data));
      return;
    }
    if (mergeAgentPreviewImg && data.file?.name && currentSessionId) {
      mergeAgentState.sourceRel = data.file.name;
      if (mergeAgentEditorTitle) mergeAgentEditorTitle.textContent = t("image.mergeAgentTitle", { name: data.file.name.split("/").pop() });
      const url = workspaceFileUrl(currentSessionId, data.file.name);
      if (url) mergeAgentPreviewImg.src = `${url}&_=${Date.now()}`;
    }
    await loadWorkspaceFiles(currentSessionId);
    if (view !== activeView || instance !== mergeAgentState) return;
    const name = data.file?.name?.split("/").pop() || "";
    setMergeAgentEditorStatus(visualStatus(t("image.mergeAgentDone", { name }), data));
    setStatus(t("image.mergeAgentDone", { name }));
  } catch (err) {
    if (view !== activeView || instance !== mergeAgentState) return;
    setMergeAgentEditorStatus(t("image.mergeAgentFail", { msg: err.message }), "error");
  } finally {
    if (view === activeView && instance === mergeAgentState) {
      if (mergeAgentEditorApply) mergeAgentEditorApply.disabled = false;
    }
  }
}

async function savePlotlyEdit() {
  const view = activeView;
  const instance = plotlyEditorState;
  if (plotlyEditorSave?.disabled) return;
  if (!currentSessionId || !plotlyChart || !window.Plotly || !plotlyEditorState.sourceRel) return;
  try {
    setPlotlyEditorStatus(t("image.saving"));
    if (plotlyEditorSave) plotlyEditorSave.disabled = true;
    const width = Math.max(900, plotlyChart.offsetWidth || 1100);
    const height = Math.max(540, plotlyChart.offsetHeight || 640);
    const figureJson = capturePlotlySnapshot();
    const imageData = await Plotly.toImage(structuredClone(figureJson), {
      format: "png",
      width,
      height,
      scale: 2,
    });
    const stem = editableFileStem(plotlyEditorState.sourceTitle);
    if (view !== activeView || instance !== plotlyEditorState) return;
    const res = await sessionFetch(`/api/sessions/${currentSessionId}/plotly-edits`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        source_rel: plotlyEditorState.sourceRel,
        figure_json: figureJson,
        image_data: imageData,
        filename: `${stem}_edited.png`,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (view !== activeView || instance !== plotlyEditorState) return;
    if (!res.ok) throw new Error(data.detail || t("image.saveFail"));
    closePlotlyEditor();
    await loadWorkspaceFiles(currentSessionId);
    if (view !== activeView) return;
    setStatus(t("image.saved", { name: data.file?.name || `${stem}_edited.png` }));
  } catch (err) {
    if (view !== activeView || instance !== plotlyEditorState) return;
    setPlotlyEditorStatus(t("image.saveFailWithMsg", { msg: err.message }), "error");
  } finally {
    if (view === activeView && instance === plotlyEditorState) {
      if (plotlyEditorSave) plotlyEditorSave.disabled = false;
    }
  }
}

function closeImageEditor() {
  if (!imageEditor) return;
  imageEditor.classList.add("hidden");
  imageEditor.setAttribute("aria-hidden", "true");
  resetImageEditor();
}

async function saveImageEdit() {
  const view = activeView;
  if (editorSave?.disabled) return;
  const state = imageEditorState;
  if (!currentSessionId || !state.stage || !state.sourceRel) return;
  try {
    setEditorStatus(t("image.saving"));
    if (editorSave) editorSave.disabled = true;
    setSelectedEditorNode(null);
    const stem = editableFileStem(state.sourceTitle);
    const imageData = state.stage.toDataURL({ mimeType: "image/png", pixelRatio: 1 });
    const res = await sessionFetch(`/api/sessions/${currentSessionId}/image-edits`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        source_rel: state.sourceRel,
        image_data: imageData,
        edit_state: {...serializeEditableState(), base_png: state.rasterCanvas.toDataURL("image/png")},
        filename: `${stem}_edited.png`,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (view !== activeView || state !== imageEditorState) return;
    if (!res.ok) throw new Error(data.detail || t("image.saveFail"));
    closeImageEditor();
    await loadWorkspaceFiles(currentSessionId);
    if (view !== activeView) return;
    setStatus(t("image.saved", { name: data.file?.name || `${stem}_edited.png` }));
  } catch (err) {
    if (view !== activeView || state !== imageEditorState) return;
    setEditorStatus(t("image.saveFailWithMsg", { msg: err.message }), "error");
  } finally {
    if (view === activeView && state === imageEditorState) {
      if (editorSave) editorSave.disabled = false;
    }
  }
}

function isMessagesNearBottom(threshold = 80) {
  if (!messagesEl) return true;
  return (
    messagesEl.scrollHeight - messagesEl.scrollTop - messagesEl.clientHeight <= threshold
  );
}

function ensureMessagesSentinel() {
  if (!messagesEl) return null;
  let sentinel = messagesEl.querySelector(".messages-end-sentinel");
  if (!sentinel) {
    sentinel = document.createElement("div");
    sentinel.className = "messages-end-sentinel";
    sentinel.setAttribute("aria-hidden", "true");
    messagesEl.appendChild(sentinel);
  } else if (sentinel !== messagesEl.lastElementChild) {
    messagesEl.appendChild(sentinel);
  }
  return sentinel;
}

function syncJumpToLatestBtn() {
  if (!jumpToLatestBtn || !messagesEl) return;
  const overflow = messagesEl.scrollHeight - messagesEl.clientHeight > 8;
  jumpToLatestBtn.classList.toggle("hidden", !overflow || messagesPinToBottom);
}

function setMessagesPinned(pinned) {
  messagesPinToBottom = Boolean(pinned);
  syncJumpToLatestBtn();
}

function observeMessageSize(el) {
  if (!el || typeof ResizeObserver === "undefined") return;
  if (!messagesSizeObserver) {
    messagesSizeObserver = new ResizeObserver(() => {
      if (messagesPinToBottom) scrollMessagesIfPinned();
    });
  }
  messagesSizeObserver.observe(el);
}

function resetMessagesSizeObserver() {
  if (!messagesSizeObserver) return;
  messagesSizeObserver.disconnect();
}

function followMessagesToBottom() {
  if (!messagesEl) return;
  const sentinel = ensureMessagesSentinel();
  messagesScrollLock += 1;
  messagesEl.scrollTop = messagesEl.scrollHeight;
  if (sentinel) {
    try {
      sentinel.scrollIntoView({ block: "end", inline: "nearest" });
    } catch {
      /* ignore */
    }
  }
  requestAnimationFrame(() => {
    if (messagesEl) messagesEl.scrollTop = messagesEl.scrollHeight;
    messagesScrollLock = Math.max(0, messagesScrollLock - 1);
    syncJumpToLatestBtn();
  });
}

function scrollMessagesIfPinned(force = false) {
  if (force) setMessagesPinned(true);
  if (!messagesPinToBottom) {
    syncJumpToLatestBtn();
    return;
  }
  if (messagesFollowRaf) cancelAnimationFrame(messagesFollowRaf);
  messagesFollowRaf = requestAnimationFrame(() => {
    messagesFollowRaf = 0;
    followMessagesToBottom();
  });
}

function onMessagesUserScroll() {
  if (messagesScrollLock > 0) return;
  setMessagesPinned(isMessagesNearBottom(100));
}

if (messagesEl) {
  messagesEl.addEventListener("scroll", onMessagesUserScroll, { passive: true });
  messagesEl.addEventListener(
    "wheel",
    (event) => {
      if (event.deltaY < -4) setMessagesPinned(false);
    },
    { passive: true }
  );
  messagesEl.addEventListener(
    "touchmove",
    () => {
      if (!isMessagesNearBottom(100)) setMessagesPinned(false);
    },
    { passive: true }
  );
}

if (jumpToLatestBtn) {
  jumpToLatestBtn.addEventListener("click", () => {
    scrollMessagesIfPinned(true);
  });
}

function renderRuntimeMessage(key) {
  appRuntime = null;
  runtimeMessageKey = key;
  if (!runtimeInfo) return;
  runtimeInfo.classList.remove("runtime-ok");
  runtimeInfo.classList.add("muted");
  runtimeInfo.textContent = t(key);
}

function renderRuntimeInfo(runtime) {
  if (!runtimeInfo) return;
  const validProgram = (program) => program &&
    ["detected", "not_detected", "unknown"].includes(program.status) &&
    (program.status === "detected"
      ? typeof program.executable === "string" && program.executable.length > 0
      : program.executable === null);
  if (!runtime || runtime.scope !== "web_server" ||
      typeof runtime.platform !== "string" || !runtime.platform ||
      typeof runtime.python?.version !== "string" || !runtime.python.version ||
      typeof runtime.python?.executable !== "string" || !runtime.python.executable ||
      typeof runtime.observed_at !== "string" || !Number.isFinite(Date.parse(runtime.observed_at)) ||
      !validProgram(runtime.rscript) || !validProgram(runtime.docker_cli)) {
    renderRuntimeMessage("runtime.unavailable");
    return false;
  }
  appRuntime = runtime;
  runtimeMessageKey = null;
  const sep = window.MassI18n.getLang() === "en" ? ": " : "：";
  runtimeInfo.replaceChildren();
  runtimeInfo.classList.remove("muted", "runtime-ok");
  const list = document.createElement("ul");
  list.className = "runtime-list";
  const addItem = (label, value, status) => {
    const li = document.createElement("li");
    li.textContent = `${label}${sep}${value}`;
    if (status) li.className = `runtime-state-${status}`;
    list.appendChild(li);
  };
  addItem(t("runtime.platform"), runtime.platform);
  addItem("Python", runtime.python.version);
  for (const [label, program] of [["Rscript", runtime.rscript], ["Docker CLI", runtime.docker_cli]]) {
    const key = { detected: "runtime.detected", not_detected: "runtime.notDetected", unknown: "runtime.unknown" }[program.status];
    addItem(label, t(key), program.status);
  }
  runtimeInfo.appendChild(list);
  const note = document.createElement("p");
  note.className = "runtime-note";
  note.textContent = t("runtime.checkScope");
  runtimeInfo.appendChild(note);
  const paths = document.createElement("details");
  paths.className = "runtime-paths";
  const pathTitle = document.createElement("summary");
  pathTitle.textContent = t("runtime.paths");
  paths.appendChild(pathTitle);
  for (const [label, program] of [["Python", runtime.python], ["Rscript", runtime.rscript], ["Docker CLI", runtime.docker_cli]]) {
    if (!program.executable) continue;
    const path = document.createElement("p");
    path.textContent = `${label}${sep}${program.executable}`;
    paths.appendChild(path);
  }
  runtimeInfo.appendChild(paths);
  const time = document.createElement("p");
  time.className = "runtime-time";
  time.textContent = `${t("runtime.observedAt")}${sep}${new Date(runtime.observed_at).toLocaleString(window.MassI18n.getLang())}`;
  runtimeInfo.appendChild(time);
  return true;
}

function fetchTimeoutSignal(ms) {
  if (typeof AbortSignal !== "undefined" && typeof AbortSignal.timeout === "function") {
    return AbortSignal.timeout(ms);
  }
  const ctrl = new AbortController();
  setTimeout(() => ctrl.abort(), ms);
  return ctrl.signal;
}

async function initRuntime() {
  if (!runtimeInfo) return;
  try {
    const res = await fetch("/api/runtime-summary", { signal: fetchTimeoutSignal(8000), cache: "no-store" });
    if (!res.ok) throw new Error(String(res.status));
    const data = await res.json();
    if (!renderRuntimeInfo(data)) throw new Error("Invalid runtime summary");
  } catch {
    renderRuntimeMessage("runtime.detectFailed");
  }
}

async function initModels() {
  try {
    const res = await fetch("/api/models");
    const data = await res.json();
    serverLlmDefaults = {
      model: data.default_model || "",
      base_url: data.default_base_url || "",
      providers: data.providers || [],
      has_server_key: Boolean(data.has_server_key),
    };
    const models = data.models || [];
    if (models.length === 0 && data.default_model) models.push(data.default_model);
    const saved = loadClientLlmConfig();
    if (saved.model && !models.includes(saved.model)) {
      models.unshift(saved.model);
    }
    modelSelect.innerHTML = "";
    models.forEach((model) => {
      const option = document.createElement("option");
      option.value = model;
      option.textContent = model;
      modelSelect.appendChild(option);
    });
    const preferred = saved.model || data.default_model || models[0] || "";
    if (preferred) modelSelect.value = preferred;
    fillLlmProviderSelect(getLlmProviders());
    updateLlmSettingsButton();
  } catch {
    modelSelect.innerHTML = `<option value=''>${t("models.loadFail")}</option>`;
    fillLlmProviderSelect(getLlmProviders());
  }
}

async function fetchSessions() {
  const seq = ++listRequest;
  const res = await fetch("/api/sessions", { cache: "no-store" });
  if (!res.ok) throw new Error(t("err.fetchSessions"));
  const data = await res.json();
  if (seq === listRequest) sessions = data.sessions || [];
  return data.sessions || [];
}

async function createSession({ title, model, temperature } = {}) {
  const body = {
    model: model || null,
    temperature: Number(temperature || 0),
  };
  if (title) body.title = title;
  const res = await fetch("/api/sessions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || t("err.createSession"));
  return data.session_id;
}

async function deleteSession(session) {
  const url = `/api/sessions/${session.id}?storage_slug=${encodeURIComponent(session.storage_slug)}`;
  const res = await fetch(url, { method: "DELETE" });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || t("err.deleteSession"));
  return res.json();
}

async function renameSession({ id: sessionId, storage_slug }, title) {
  const res = await fetch(`/api/sessions/${sessionId}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json", "X-MOA-Run": encodeURIComponent(storage_slug) },
    body: JSON.stringify({ title }),
  });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || t("err.renameSession"));
}

let shareTarget = null;

function shareNotice(text, error = false) {
  shareFeedback.classList.toggle("is-error", error);
  shareFeedback.textContent = text;
}

function renderShares(shares) {
  shareList.replaceChildren();
  if (!shares.length) shareList.textContent = t("share.empty");
  for (const grant of shares) {
    const row = document.createElement("div");
    row.className = "share-row";
    const name = document.createElement("span");
    name.textContent = grant.recipient;
    const copy = document.createElement("button");
    copy.type = "button";
    copy.className = "secondary-btn";
    copy.textContent = t("share.copy");
    copy.addEventListener("click", async () => {
      const link = new URL(grant.share_path, location.origin).href;
      const target = shareTarget;
      try {
        await navigator.clipboard.writeText(link);
        if (shareTarget !== target) return;
        shareNotice(t("toolbar.shareCopied"));
      } catch {
        if (shareTarget !== target) return;
        shareLink.value = link;
        shareLink.hidden = false;
        shareLink.select();
        shareNotice(t("share.manual"));
      }
    });
    const revoke = document.createElement("button");
    revoke.type = "button";
    revoke.className = "secondary-btn";
    revoke.textContent = t("share.revoke");
    revoke.addEventListener("click", () => updateShares(grant.recipient, false));
    row.append(name, copy, revoke);
    shareList.append(row);
  }
}

async function updateShares(recipient, shared) {
  const target = shareTarget;
  if (!target || target.id !== currentSessionId || isSharedView) return;
  shareLink.hidden = true;
  shareNotice("");
  const controls = shareDialog.querySelectorAll("#shareForm button, #shareList button");
  controls.forEach(button => { button.disabled = true; });
  try {
    const opts = recipient ? {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ recipient, shared, storage_slug: target.storage_slug }),
    } : { cache: "no-store" };
    const res = await sessionFetch(`/api/sessions/${target.id}/share`, opts);
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || t("err.enableShare"));
    if (target !== shareTarget || !shareDialog.open) return;
    renderShares(data.shares);
    const session = sessions.find(s => s.id === target.id);
    if (session) session.is_shared = data.shares.length > 0;
    renderSessionList();
    if (recipient) {
      shareRecipient.value = "";
      shareNotice(t(shared ? "share.granted" : "share.revoked"));
    }
  } catch (err) {
    if (target === shareTarget) shareNotice(err.message || t("err.enableShare"), true);
  } finally {
    if (target === shareTarget) controls.forEach(button => { button.disabled = false; });
  }
}

async function uploadSingleFile(sessionId, file) {
  const formData = new FormData();
  const name = file.name || "upload.bin";
  formData.append("files", file, name);
  const res = await sessionFetch(`/api/sessions/${sessionId}/files`, {
    method: "POST",
    body: formData,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = data.detail?.message || data.detail || t("err.upload");
    throw new Error(`${name}: ${detail}`);
  }
  return data.files || [];
}

async function uploadPendingFiles(sessionId) {
  const view = activeView;
  if (pendingFiles.length === 0) return [];
  const queue = pendingFiles.filter((file) => file && file.size > 0);
  if (!queue.length) {
    pendingFiles = [];
    renderAttachments();
    throw new Error(t("err.uploadEmpty"));
  }

  const saved = [];
  for (let i = 0; i < queue.length; i += 1) {
    const file = queue[i];
    setStatus(t("status.uploadingProgress", { current: i + 1, total: queue.length, name: file.name }));
    const batch = await uploadSingleFile(sessionId, file);
    if (view !== activeView) return;
    saved.push(...batch);
  }
  pendingFiles = [];
  renderAttachments();
  return saved;
}

async function importFilesFromServerPath(sessionId, path) {
  const res = await sessionFetch(`/api/sessions/${sessionId}/files/from-path`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail?.message || data.detail || t("welcome.serverImportFail", { msg: res.status }));
  }
  return data;
}

async function importServerPathFromUi(path) {
  const view = activeView;
  const trimmed = (path || "").trim();
  if (!trimmed) {
    setStatus(t("welcome.serverPathNeed"));
    return null;
  }
  if (serverImportInProgress) return null;
  serverImportInProgress = true;
  setMetadataControls();
  const controls = ["welcomeServerImportBtn", "importServerPathBtn", "welcomeServerPath"]
    .map(id => document.getElementById(id)).filter(Boolean);
  const disabledBefore = controls.map(control => control.disabled);
  controls.forEach(control => { control.disabled = true; });
  try {
    if (!activeView?.ready || activeView.readOnly) return null;
    const sessionId = currentSessionId;
    setStatus(t("status.uploading"));
    const data = await importFilesFromServerPath(sessionId, trimmed);
    if (view !== activeView) return;
    const files = data.files || [];
    const pathInput = document.getElementById("welcomeServerPath");
    if (pathInput?.value.trim() === trimmed) pathInput.value = "";
    if (currentSessionId !== sessionId) return null;
    const byPath = new Map(importedServerFiles.map(file => [file.path, file]));
    files.forEach(file => byPath.set(file.path, file));
    importedServerFiles = [...byPath.values()];
    renderAttachments();
    await loadWorkspaceFiles(sessionId);
    if (view !== activeView) return;
    const counts = data.counts || { added: files.length, existing: 0, conflict: 0, failed: 0 };
    const message = t("welcome.serverImportOk", counts);
    setStatus(data.metadata_error
      ? `${message} · ${t("welcome.metadataFailed", { msg: data.metadata_error })}` : message);
    return files;
  } catch (err) {
    if (view !== activeView) return;
    setStatus(t("welcome.serverImportFail", { msg: err.message || String(err) }));
    return null;
  } finally {
    if (view === activeView) {
      serverImportInProgress = false;
      setMetadataControls();
      controls.forEach((control, index) => { control.disabled = disabledBefore[index]; });
    }
  }
}

function intentText(message) {
  let text = (message || "").trim();
  ["[已上传附件]", "[Attachments uploaded]"].forEach((marker) => {
    const idx = text.indexOf(marker);
    if (idx >= 0) text = text.slice(0, idx).trim();
  });
  return text;
}

/** 与 backend/agent_intent.py 对齐：C 出图/改图/报告或向 B 交接；上传本身不进 Agent */
function isPlanConfirmation(text) {
  const phrase = String(t("stage.confirmPhrase") || "").trim();
  const raw = String(text || "").trim();
  if (!raw) return false;
  if (phrase && raw === phrase) return true;
  return /^(?:确认计划|confirm(?:\s+the)?\s+plan)$/i.test(raw);
}

function setAssistantLive(assistantEl, live) {
  if (!assistantEl?.div) return;
  assistantEl.div.classList.toggle("is-live", live);
  const meta = assistantEl.metaEl;
  if (!meta) return;
  let dots = meta.querySelector(".live-dots");
  if (!live) {
    dots?.remove();
    return;
  }
  if (!dots) {
    dots = document.createElement("span");
    dots.className = "live-dots";
    dots.setAttribute("aria-hidden", "true");
    dots.append(document.createElement("i"), document.createElement("i"), document.createElement("i"));
    meta.appendChild(dots);
  }
}

function shouldUseAgent(message) {
  const text = intentText(message);
  return isPlanConfirmation(text);
}

async function uploadReferences(sessionId, files) {
  const view = activeView;
  const ids = [];
  for (const file of files) {
    const body = new FormData();
    body.append("file", file);
    try {
      const response = await sessionFetch(`/api/sessions/${sessionId}/references`, { method: "POST", body });
      if (!response.ok) throw new Error("reference upload");
      const { id } = await response.json();
      if (view !== activeView) return;
      ids.push(id);
    } catch {
      if (view !== activeView) return;
      createMessageEl("system", t("goal.referenceSkipped", { name: file.name }), "");
    }
  }
  return ids;
}

function composeAnalysisGoalMessage(objective, dataDesc) {
  const parts = [];
  if (objective) parts.push(objective);
  if (dataDesc) parts.push(`【数据描述】\n${dataDesc}`);
  const welcomeOpen = welcomePanel && !welcomePanel.classList.contains("hidden");
  if (welcomeOpen) {
    const summary = document.getElementById("metadataSummary");
    const grouping = (summary?.textContent || "").trim();
    const unset = new Set([
      t("metadata.notConfirmed"),
      t("metadata.summaryUnavailable"),
      "",
    ]);
    if (activeView?.confirmedGroups && grouping && !unset.has(grouping)) parts.push(`【样本分组】\n${grouping}`);
  }
  return parts.join("\n\n");
}

function clearGoalExtraFields() {
  const objectiveEl = document.getElementById("goalObjectiveInput");
  const dataEl = document.getElementById("goalDataDescInput");
  const litEl = document.getElementById("goalLiteratureInput");
  if (objectiveEl) objectiveEl.value = "";
  if (dataEl) dataEl.value = "";
  if (litEl) litEl.value = "";
  document.getElementById("goalReferenceFiles").value = "";
}

function syncObjectiveFromWelcome() {
  const objectiveEl = document.getElementById("goalObjectiveInput");
  if (!objectiveEl || !promptInput) return;
  promptInput.value = objectiveEl.value;
  promptInput.dispatchEvent(new Event("input"));
}

function fillGoalFields({ objective, dataDesc, literature }) {
  const objectiveEl = document.getElementById("goalObjectiveInput");
  const dataEl = document.getElementById("goalDataDescInput");
  const litEl = document.getElementById("goalLiteratureInput");
  if (objectiveEl && objective != null) objectiveEl.value = objective;
  if (dataEl && dataDesc != null) dataEl.value = dataDesc;
  if (litEl && literature != null) litEl.value = literature;
  if (objective != null && promptInput) {
    promptInput.value = objective;
    promptInput.dispatchEvent(new Event("input"));
  }
}

function buildUserMessage(text, uploadedFiles) {
  const trimmed = (text || "").trim();
  if (!uploadedFiles.length) return trimmed;

  const fileLines = uploadedFiles
    .map(
      (f) =>
        `- ${f.name} (${formatSize(f.size)})\n  ${t("upload.path")}: ${normalizePath(f.path)}`
    )
    .join("\n");

  const base = trimmed || t("upload.defaultPrompt");
  const marker = t("upload.marker");
  const suffix = (t("upload.suffix") || "").trim();
  const body = `${base}\n\n${marker}\n${fileLines}`;
  return suffix ? `${body}\n\n${suffix}` : body;
}

function renderSessionList() {
  sessionListEl.innerHTML = "";
  if (isSharedView) {
    const item = document.createElement("div");
    item.className = "session-item active";
    item.textContent = t("session.shared");
    sessionListEl.appendChild(item);
    return;
  }

  sessions.forEach((session) => {
    const item = document.createElement("div");
    item.className = `session-item ${session.id === currentSessionId ? "active" : ""}`;
    const titleEl = document.createElement("div");
    titleEl.className = "session-title";
    titleEl.textContent = session.title || t("session.unnamed");
    if (session.is_shared) {
      const badge = document.createElement("span");
      badge.className = "share-badge";
      badge.textContent = t("session.sharedBadge");
      titleEl.appendChild(badge);
    }
    const actionsEl = document.createElement("div");
    actionsEl.className = "session-actions";
    const renameBtn = document.createElement("button");
    renameBtn.type = "button";
    renameBtn.className = "session-action-btn";
    renameBtn.textContent = t("session.rename");
    renameBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const newTitle = prompt(
        t("session.renamePrompt"),
        session.title || t("session.newTitle")
      );
      if (!newTitle) return;
      const title = newTitle.trim();
      if (!title || title === (session.title || "")) return;
      const previous = session.title;
      session.title = title;
      renderSessionList();
      try {
        await renameSession(session, title);
      } catch (err) {
        session.title = previous;
        renderSessionList();
        setStatus(err.message || t("err.renameSession"));
      }
    });
    const deleteBtn = document.createElement("button");
    deleteBtn.type = "button";
    deleteBtn.className = "session-action-btn";
    deleteBtn.textContent = t("session.delete");
    deleteBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      if (
        !confirm(
          t("session.deleteConfirm", { title: session.title || t("session.unnamed") })
        )
      )
        return;
      try {
        const result = await deleteSession(session);
        drafts.delete(JSON.stringify([session.id, session.storage_slug]));
        if (activeView?.id === session.id && activeView.slug === session.storage_slug) {
          activeView.readOnly = true;
          await openWelcomeHome();
        } else {
          await fetchSessions();
          renderSessionList();
        }
        if (result.pending_cleanup) window.alert(t("session.cleanupPending"));
      } catch (err) {
        setStatus(err.message || t("err.deleteSession"));
      }
    });
    item.appendChild(titleEl);
    actionsEl.appendChild(renameBtn);
    actionsEl.appendChild(deleteBtn);
    item.appendChild(actionsEl);
    item.addEventListener("click", () => {
      if (session.id === currentSessionId && session.storage_slug === activeView?.slug && activeView.ready) return;
      void switchSession(session);
    });
    sessionListEl.appendChild(item);
  });
}

function toggleWelcomePanel(show) {
  if (!welcomePanel) return;
  const visible = Boolean(show) && !isSharedView;
  welcomePanel.classList.toggle("hidden", !visible);
  if (messagesEl) messagesEl.classList.toggle("is-empty-hidden", visible);
  if (visible && jumpToLatestBtn) jumpToLatestBtn.classList.add("hidden");
  applyWorkflowChrome(currentWorkflowStatus);
}

const DEFAULT_ASSISTANT_GREETING_RE = /^你好，我是 MassAgent[。.]/;

function isDefaultGreetingMessage(message) {
  const role = String(message?.role || "").toLowerCase();
  if (role !== "assistant") return false;
  return DEFAULT_ASSISTANT_GREETING_RE.test(String(message?.content || "").trim());
}

function sessionHasConversation(msgs) {
  return (msgs || []).some((m) => {
    const role = String(m.role || "").toLowerCase();
    if (role === "system") return false;
    if (isDefaultGreetingMessage(m)) return false;
    return String(m.content || "").trim().length > 0;
  });
}

function bindWelcomePanel() {
  const uploadBtn = document.getElementById("welcomeUploadBtn");
  const uploadZone = document.getElementById("welcomeUploadZone");
  if (uploadBtn && fileInput) {
    uploadBtn.addEventListener("click", (event) => {
      event.stopPropagation();
      fileInput.click();
    });
  }
  if (uploadZone && fileInput) {
    uploadZone.addEventListener("click", (event) => {
      if (event.target.closest("button, input, .welcome-server-import")) return;
      fileInput.click();
    });
    uploadZone.addEventListener("dragover", (event) => {
      event.preventDefault();
      uploadZone.classList.add("dragover");
    });
    uploadZone.addEventListener("dragleave", () => {
      uploadZone.classList.remove("dragover");
    });
    uploadZone.addEventListener("drop", (event) => {
      event.preventDefault();
      uploadZone.classList.remove("dragover");
      addPendingFiles(event.dataTransfer.files);
    });
  }
  const welcomeServerPath = document.getElementById("welcomeServerPath");
  const welcomeServerImportBtn = document.getElementById("welcomeServerImportBtn");
  const welcomeServerImport = document.getElementById("welcomeServerImport");
  if (welcomeServerImport) {
    welcomeServerImport.addEventListener("click", (event) => event.stopPropagation());
  }
  if (welcomeServerImportBtn) {
    welcomeServerImportBtn.addEventListener("click", async (event) => {
      event.preventDefault();
      event.stopPropagation();
      await importServerPathFromUi(welcomeServerPath ? welcomeServerPath.value : "");
    });
  }
  if (welcomeServerPath) {
    welcomeServerPath.addEventListener("keydown", async (event) => {
      if (event.isComposing || event.key !== "Enter") return;
      event.preventDefault();
      event.stopPropagation();
      await importServerPathFromUi(welcomeServerPath.value);
    });
  }
  const importServerPathBtn = document.getElementById("importServerPathBtn");
  if (importServerPathBtn) {
    importServerPathBtn.addEventListener("click", async () => {
      const preset = welcomeServerPath ? welcomeServerPath.value.trim() : "";
      const path = window.prompt(t("welcome.serverPathNeed"), preset);
      if (path == null) return;
      await importServerPathFromUi(path);
    });
  }
  document.querySelectorAll(".welcome-example").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.getAttribute("data-example-key");
      const dataKey = btn.getAttribute("data-example-data-key");
      const litKey = btn.getAttribute("data-example-lit-key");
      const prompt = key ? t(key) : "";
      if (!prompt) return;
      fillGoalFields({
        objective: prompt,
        dataDesc: dataKey ? t(dataKey) : "",
        literature: litKey ? t(litKey) : "",
      });
      const dataEl = document.getElementById("goalDataDescInput");
      if (dataEl) dataEl.focus();
      else if (promptInput) promptInput.focus();
    });
  });
  const goalObjectiveInput = document.getElementById("goalObjectiveInput");
  if (goalObjectiveInput) {
    goalObjectiveInput.addEventListener("input", syncObjectiveFromWelcome);
  }
  const goalLiteratureInput = document.getElementById("goalLiteratureInput");
  if (goalLiteratureInput) {
    goalLiteratureInput.addEventListener("keydown", (event) => {
      if (event.isComposing || event.key !== "Enter") return;
      event.preventDefault();
      event.stopPropagation();
      if (promptInput) promptInput.focus();
    });
  }
}

async function loadMessages(sessionId, token = null) {
  const res = await sessionFetch(`/api/sessions/${sessionId}/messages`);
  if (token != null && (token !== sessionViewToken || sessionId !== currentSessionId)) return;
  const data = await res.json();
  if (token != null && (token !== sessionViewToken || sessionId !== currentSessionId)) return;
  if (!res.ok) throw new Error(data.detail || t("err.loadMessages"));
  const msgs = data.messages || [];
  const view = activeView;
  if (!view || data.session?.id !== view.id || data.session.storage_slug !== view.slug) {
    throw new Error(t("session.unavailable"));
  }
  view.readOnly = data.session.read_only;
  const preview = data.plan_review;
  const markdown = preview?.markdown?.trim();
  const planned = data.session.workflow_status === "AWAITING_APPROVAL";
  let index = -1;
  if (markdown) {
    const body = preview.chat_text.trim();
    for (let i = msgs.length - 1; i >= 0; --i) {
      if (msgs[i].role === "assistant" && msgs[i].content.trim().endsWith(body)) {
        index = i;
        break;
      }
    }
    if (index < 0) index = msgs.push({ role: "assistant", content: markdown }) - 1;
  }
  toggleWelcomePanel(!sessionHasConversation(msgs));
  resetMessagesSizeObserver();
  const fragment = document.createDocumentFragment();
  const mounted = [];
  msgs.forEach((m, i) => {
    if (isDefaultGreetingMessage(m)) return;
    const el = createMessageEl(m.role, m.content, m.time || "", m.id, {
      mount: false, editableGoal: m.editable_goal, editUnavailable: m.edit_unavailable,
    });
    if (i === index) el.div.dataset.reviewedPlan = "true";
    fragment.appendChild(el.div);
    mounted.push(el.div);
  });
  messagesEl.replaceChildren(fragment);
  view.review = messagesEl.querySelector("[data-reviewed-plan]") ? preview.identity : null;
  view.resumeAttempt = view.review ? data.resume_attempt : null;
  view.missingInputs = data.missing_inputs;
  view.restoring = data.restoring_inputs;
  view.ready = true;
  updateWorkflowStatus(data.session.workflow_status, data.session);
  if (data.missing_inputs) setStatus(t("session.missingInputs"));
  if (data.review_error || (planned && !view.review)) setStatus(data.review_error || t("session.unavailable"));
  if (view.readOnly) setStatus(t("session.historyOnly"));
  ensureMessagesSentinel();
  mounted.forEach((el) => observeMessageSize(el));
  scrollMessagesIfPinned(true);
  if (data.has_live_stream && !isSharedView && (token == null || token === sessionViewToken)) {
    attachLiveStream(sessionId, view);
  }
}

let sessionViewToken = 0;
async function loadSessionView(sessionId) {
  if (sessionId !== activeView?.id) return;
  const token = ++sessionViewToken;
  activeView.ready = false;
  activeView.review = null;
  syncStopButton();
  messagesEl?.classList.add("is-loading");
  try {
    await loadMessages(sessionId, token);
    if (token === sessionViewToken) await loadWorkspaceFiles(sessionId, token);
  } catch (err) {
    if (token === sessionViewToken) setStatus(err.message || t("err.loadMessages"));
  } finally {
    if (token === sessionViewToken) messagesEl?.classList.remove("is-loading");
  }
}

function workflowStepIndex(status) {
  switch (status) {
    case "CANCELLING":
      return -1;
    case "PLANNING":
      return 1;
    case "AWAITING_APPROVAL":
      return 2;
    case "EXECUTING":
      return 3;
    case "REPORTING":
      return 4;
    case "PARTIAL":
      return 4;
    case "COMPLETED":
      return 5;
    case "FAILED":
      return 3;
    default:
      return 0;
  }
}

function shortStatusLabel(status) {
  const key = `workflow.status.${status || "WAITING_INPUT"}`;
  const label = t(key);
  return label && label !== key ? label : t("workflow.statusWaiting");
}

function renderWorkflowStepper(status) {
  const items = workflowStepper?.querySelectorAll("li") || [];
  const failed = status === "FAILED";
  const completed = status === "COMPLETED";
  const current = workflowStepIndex(status);
  const running = status === "PLANNING" || status === "EXECUTING" || status === "REPORTING";

  items.forEach((el, index) => {
    el.classList.remove("is-current", "is-done", "is-error", "needs-action", "is-running");
    el.removeAttribute("aria-current");
    if (completed) {
      el.classList.add("is-done");
      return;
    }
    if (failed) return;  // No failed stage was reported.
    if (status === "PARTIAL" && index >= 3) {
      el.classList.add("needs-action");
      return;
    }
    if (index < current) el.classList.add("is-done");
    else if (index === current) {
      el.classList.add("is-current");
      el.setAttribute("aria-current", "step");
      if (status === "AWAITING_APPROVAL") el.classList.add("needs-action");
      if (running) el.classList.add("is-running");
    }
  });
}

function planHeadingId(index, text) {
  const slug = String(text || "")
    .trim()
    .toLowerCase()
    .replace(/\s+/g, "-")
    .replace(/[^\w\u4e00-\u9fff-]+/g, "")
    .slice(0, 40);
  return `plan-sec-${index}-${slug || "h"}`;
}

function decoratePlanMessage(status) {
  document.querySelectorAll(".message.assistant.plan-review").forEach((el) => {
    el.classList.remove("plan-review", "has-outline");
    el.querySelector(".plan-review-badge")?.remove();
    el.querySelector(".plan-review-outline")?.remove();
  });
  if (status !== "AWAITING_APPROVAL" || !messagesEl) return;
  const last = messagesEl.querySelector(".message.assistant[data-reviewed-plan]");
  if (!last) return;
  last.classList.add("plan-review");
  const badge = document.createElement("div");
  badge.className = "plan-review-badge";
  badge.textContent = t("stage.planBadge");
  last.insertBefore(badge, last.firstChild);

  const content = last.querySelector(".message-content");
  const headings = content
    ? [...content.querySelectorAll("h1, h2, h3")].filter((h) => String(h.textContent || "").trim())
    : [];
  if (headings.length >= 2) {
    last.classList.add("has-outline");
    const nav = document.createElement("nav");
    nav.className = "plan-review-outline";
    nav.setAttribute("aria-label", t("stage.outlineTitle"));
    const label = document.createElement("p");
    label.className = "plan-review-outline-label";
    label.textContent = t("stage.outlineTitle");
    nav.appendChild(label);
    headings.forEach((h, i) => {
      h.id = planHeadingId(i, h.textContent);
      const link = document.createElement("a");
      link.href = `#${h.id}`;
      link.textContent = h.textContent.trim();
      link.addEventListener("click", (event) => {
        event.preventDefault();
        h.scrollIntoView({ behavior: "smooth", block: "nearest" });
      });
      nav.appendChild(link);
    });
    if (content) last.insertBefore(nav, content);
  }

  requestAnimationFrame(() => {
    last.scrollIntoView({ behavior: "smooth", block: "start" });
  });
}

function composerPlaceholderFor(status) {
  if (activeView?.missingInputs && !workflowIsBusy(status)) return t("session.missingInputs");
  if (status === "WAITING_INPUT" && activeView?.restoring) return t("session.restoreInputs");
  if (activeView?.resumeAttempt && ["AWAITING_APPROVAL", "PARTIAL", "FAILED"].includes(status)) {
    return t("stage.resumeHint");
  }
  if (status === "AWAITING_APPROVAL") return t("composer.placeholderApproval");
  if (status === "PLANNING" || status === "EXECUTING" || status === "REPORTING") {
    return t("composer.placeholderRunning");
  }
  if (["COMPLETED", "PARTIAL"].includes(status)) return t("composer.placeholderDone");
  if (status === "FAILED") return t("stage.failedHint");
  return t("composer.placeholderWaiting");
}

function applyWorkflowChrome(status) {
  const st = status || "WAITING_INPUT";
  currentWorkflowStatus = st;
  renderWorkflowStepper(st);
  decoratePlanMessage(st);

  if (toolbarStageBadge) {
    toolbarStageBadge.textContent = {
      WAITING_INPUT: t("workflow.stage.input"),
      PLANNING: t("workflow.stage.plan"),
      AWAITING_APPROVAL: t("workflow.stage.confirm"),
      EXECUTING: t("workflow.stage.run"),
      REPORTING: t("workflow.stage.report"),
      CANCELLING: t("workflow.status.CANCELLING"),
      COMPLETED: t("stage.completedTitle"),
      PARTIAL: t("stage.partialTitle"),
      FAILED: t("stage.failedTitle"),
    }[st] || t("workflow.stage.input");
    toolbarStageBadge.classList.remove("is-confirm", "is-run", "is-done", "is-error");
    if (st === "AWAITING_APPROVAL") toolbarStageBadge.classList.add("is-confirm");
    else if (workflowIsBusy(st)) {
      toolbarStageBadge.classList.add("is-run");
    } else if (st === "COMPLETED") toolbarStageBadge.classList.add("is-done");
    else if (st === "FAILED") toolbarStageBadge.classList.add("is-error");
  }

  const welcomeVisible = Boolean(welcomePanel && !welcomePanel.classList.contains("hidden"));
  const showColor = st === "COMPLETED" || st === "REPORTING";
  composer?.classList.toggle("allow-color", showColor);
  if (!showColor && typeof closeChatColorPicker === "function") {
    try {
      closeChatColorPicker();
    } catch {
      /* defined later */
    }
  }

  if (promptInput && !promptInput.value) {
    promptInput.placeholder = composerPlaceholderFor(st);
  } else if (promptInput) {
    promptInput.setAttribute("data-i18n-placeholder-dynamic", composerPlaceholderFor(st));
    promptInput.placeholder = composerPlaceholderFor(st);
  }

  if (!stageActionBar) {
    syncStopButton();
    return;
  }
  const hideBar = isSharedView || activeView?.readOnly || welcomeVisible || st === "WAITING_INPUT";
  stageActionBar.classList.toggle("hidden", hideBar);
  stageActionBar.classList.remove("is-confirm", "is-done", "is-error", "is-run");
  resumePlanBtn?.classList.add("hidden");
  restartPlanBtn?.classList.add("hidden");
  confirmPlanBtn?.classList.add("hidden");
  revisePlanBtn?.classList.add("hidden");
  stageStopBtn?.classList.add("hidden");
  stageReportBtn?.classList.add("hidden");
  if (hideBar) {
    syncStopButton();
    return;
  }

  let title = "";
  let hint = "";
  if (st === "CANCELLING") {
    title = t("workflow.status.CANCELLING");
    hint = t("status.stopPending");
    stageActionBar.classList.add("is-run");
  } else if (st === "AWAITING_APPROVAL") {
    title = t("stage.confirmTitle");
    hint = t("stage.confirmHint");
    stageActionBar.classList.add("is-confirm");
    confirmPlanBtn?.classList.remove("hidden");
    revisePlanBtn?.classList.remove("hidden");
    if (confirmPlanBtn) confirmPlanBtn.disabled = isStreaming;
    if (revisePlanBtn) revisePlanBtn.disabled = isStreaming;
  } else if (st === "PLANNING" || st === "EXECUTING" || st === "REPORTING") {
    stageActionBar.classList.add("is-run");
    stageStopBtn?.classList.remove("hidden");
    if (stageStopBtn) stageStopBtn.disabled = isSharedView;
    if (st === "PLANNING") {
      title = t("stage.planningTitle");
      hint = t("stage.planningHint");
    } else if (st === "EXECUTING") {
      title = t("stage.executingTitle");
      hint = t("stage.executingHint");
    } else {
      title = t("stage.reportingTitle");
      hint = t("stage.reportingHint");
    }
  } else if (["COMPLETED", "PARTIAL"].includes(st)) {
    title = t(st === "PARTIAL" ? "stage.partialTitle" : "stage.completedTitle");
    hint = t(st === "PARTIAL" ? "stage.partialHint" : "stage.completedHint");
    stageActionBar.classList.add("is-done");
    if (hasAgentCReport) stageReportBtn?.classList.remove("hidden");
  } else if (st === "FAILED") {
    title = t("stage.failedTitle");
    hint = t("stage.failedHint");
    stageActionBar.classList.add("is-error");
  }
  if (activeView?.review && ["AWAITING_APPROVAL", "PARTIAL", "FAILED", "COMPLETED"].includes(st)) {
    if (activeView.resumeAttempt) {
      confirmPlanBtn?.classList.add("hidden");
      resumePlanBtn?.classList.remove("hidden");
      hint = t("stage.resumeHint");
    }
    if (activeView.resumeAttempt || st !== "AWAITING_APPROVAL") {
      restartPlanBtn?.classList.remove("hidden");
    }
  }
  if (activeView?.missingInputs && !workflowIsBusy(st)) hint = t("session.missingInputs");
  if (stageActionTitle) stageActionTitle.textContent = title;
  if (stageActionHint) stageActionHint.textContent = hint;
  syncStopButton();
}

function updateWorkflowStatus(status, session) {
  const st = status || "WAITING_INPUT";
  if (workflowStatusEl) workflowStatusEl.textContent = shortStatusLabel(st);
  applyWorkflowChrome(st);
  setMetadataControls();
  if (st === "CANCELLING" && currentSessionId && !isSharedView && !activeView?.readOnly) {
    void watchStop(currentSessionId);
  }
}

async function bootSessionsAndLoad() {
  const seq = ++navigation;
  const list = await fetchSessions();
  if (seq !== navigation) return;
  const selected = list.find(s => s.id === getUrlParams().get("session"));
  if (selected) return switchSession(selected);
  return openWelcomeHome();
}

async function openWelcomeHome() {
  if (isSharedView) {
    window.location.href = "/";
    return;
  }
  const seq = ++navigation;
  try {
    const id = await createSession({
      model: getEffectiveModelId(),
      temperature: Number(tempInput.value || 0),
    });
    const list = await fetchSessions();
    if (seq === navigation) await switchSession(list.find(s => s.id === id), { home: true });
  } catch (err) {
    if (seq === navigation) setStatus(t("status.createSessionFailed", { msg: err.message }));
  }
}

async function enterSharedView(link) {
  setSharedViewMode(true);
  toggleWelcomePanel(false);
  if (toolbarStageBadge) toolbarStageBadge.textContent = t("session.shared");
  renderSessionList();
  const token = link.get("share");
  const owner = link.get("owner");
  messagesEl.replaceChildren();
  if (!token || !owner) throw new Error(t("err.sharedNotFound"));
  const res = await fetch(
    `/api/shared/${encodeURIComponent(token)}?owner=${encodeURIComponent(owner)}`, { cache: "no-store" }
  );
  if (!res.ok) throw new Error(t("err.sharedNotFound"));
  const data = await res.json();
  if (toolbarStageBadge) toolbarStageBadge.textContent = data.title;
  setStatus(data.messages.length ? "" : t("share.noMessages"));
  data.messages.forEach(m => createMessageEl(m.role, m.content, m.time || "", null, { sharedOwner: data.owner }));
  scrollMessagesIfPinned(true);
}

async function consumeSseStream(res, onDelta, onDone, onError, signal, onChatImage, onStatus) {
  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";
  let receivedDone = false;

  async function dispatch(part) {
    for (const line of part.split(/\r?\n/)) {
      if (!line.startsWith("data:")) continue;
      const dataStr = line.slice(5).trim();
      if (!dataStr) continue;
      let payload;
      try {
        payload = JSON.parse(dataStr);
      } catch {
        continue;
      }
      if (receivedDone) continue;
      if (payload?.workflow_status && !payload.done && typeof onStatus === "function") {
        onStatus(payload.workflow_status);
      }
      if (payload?.chat_image && typeof onChatImage === "function") onChatImage(payload.chat_image);
      // A terminal event can also carry the final text or a validation message.
      if (payload?.delta !== undefined) onDelta(payload.delta);
      if (payload?.done) {
        receivedDone = true;
        await onDone(payload);
      } else if (payload?.error) {
        onError(payload.error);
      }
    }
  }

  try {
    while (true) {
      if (signal?.aborted) {
        await reader.cancel();
        throw new DOMException("Aborted", "AbortError");
      }
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const parts = buffer.split(/\r?\n\r?\n/);
      buffer = parts.pop() || "";
      for (const part of parts) await dispatch(part);
      if (done) {
        if (buffer.trim()) await dispatch(buffer);
        if (!receivedDone) throw new Error(t("err.streamInterrupted"));
        break;
      }
    }
  } finally {
    reader.releaseLock();
  }
}

async function streamChat({
  sessionId,
  review,
  planningInput,
  userMessage,
  model,
  temperature,
  editMessageId,
  scoreStyle,
  signal,
  onDelta,
  onDone,
  onError,
  onChatImage,
  onStatus,
}) {
  let res;
  try {
    res = await sessionFetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal,
      body: JSON.stringify({
        session_id: sessionId,
        plan_review: review,
        user_message: userMessage,
        ...planningInput,
        model: model || null,
        temperature: Number(temperature || 0),
        score_style: scoreStyle || null,
        edit_message_id:
          editMessageId != null ? Number(editMessageId) : null,
        regenerate_assistant: false,
        ...getClientLlmPayload(),
      }),
    });
  } catch (err) {
    if (err.name === "AbortError") throw err;
    throw new Error(t("err.network"));
  }
  if (!res.ok) {
    const detail = (await res.json().catch(() => ({}))).detail;
    const error = new Error(detail || t("err.requestFailed", { status: res.status }));
    error.refreshReview = res.headers.get("X-MOA-Review") === "refresh";
    throw error;
  }
  try {
    await consumeSseStream(res, onDelta, onDone, onError, signal, onChatImage, onStatus);
  } catch (err) {
    if (err.name === "AbortError") throw err;
    throw new Error(t("err.streamInterrupted"));
  }
}

async function runAssistantStream({
  review = activeView?.review,
  userMessage,
  planningInput,
  useAgent = false,
  editMessageId = null,
  scoreStyle = null,
}) {
  const sessionId = currentSessionId;
  if (!sessionId || isSharedView || sessionLocked()) return;
  const ctrl = new AbortController();
  const view = activeView;
  const isCurrent = () => ctrl === activeStreamAbort && view === activeView;
  setStreamingState(true);
  activeStreamAbort = ctrl;
  scrollMessagesIfPinned(true);

  const assistantEl = createMessageEl("assistant", "", "");
  setAssistantLive(assistantEl, true);
  let assistantText = "";
  setStatus(
    useAgent
      ? t("status.agentMode", {
          platform: appRuntime?.platform || t("status.crossPlatform"),
        })
      : t("status.replying")
  );

  try {
    await streamChat({
      sessionId,
      review,
      planningInput,
      userMessage,
      model: getEffectiveModelId(),
      temperature: Number(tempInput.value || 0),
      editMessageId,
      scoreStyle,
      signal: ctrl.signal,
      onDelta: (delta) => {
        if (!isCurrent()) return;
        assistantText += delta;
        setMessageContent(assistantEl.contentEl, assistantText, {
          markdown: true,
          immediate: false,
        });
        scrollMessagesIfPinned();
      },
      onChatImage: (img) => {
        if (!isCurrent()) return;
        const entry = normalizeChatImageEntry(img);
        if (entry) appendChatImageToMessage(assistantEl, currentSessionId, entry.file, entry.version);
      },
      onStatus: (status) => { if (isCurrent()) updateWorkflowStatus(status); },
      onDone: async (payload) => {
        if (!isCurrent()) return;
        setAssistantLive(assistantEl, false);
        if (assistantText) {
          setMessageContent(assistantEl.contentEl, assistantText, {
            markdown: true,
            immediate: true,
          });
        }
        if (payload?.time) {
          assistantEl.metaEl.textContent = `${t("role.assistant")} · ${displayTime(payload.time)}`;
        }
        if (payload?.error) {
          if (!assistantText.includes(payload.error)) assistantText += "\n\n" + payload.error;
          setMessageContent(assistantEl.contentEl, assistantText, {
            markdown: true,
            immediate: true,
          });
        }
        if (payload?.merge_draft && !payload.cancelled && !promptInput.value) {
          promptInput.value = payload.merge_draft;
          promptInput.dispatchEvent(new Event("input"));
          saveDraft();
        }
        const fromChat = Array.isArray(payload?.chat_images) ? payload.chat_images : [];
        const fromVisual = Array.isArray(payload?.visual_results) ? payload.visual_results : [];
        const doneImages = distinctChatImages([...fromChat, ...fromVisual]);
        const gallery = assistantEl.div?.querySelector?.(".chat-image-gallery");
        doneImages.forEach((entry) =>
          appendChatImageToMessage(assistantEl, currentSessionId, entry.file, entry.version)
        );
        if (gallery) syncChatImageGalleryCollapse(gallery);
        scrollMessagesIfPinned();
        applyCompletionStatus(payload);
        if (payload?.agent_c_report?.view_url) {
          attachAgentCReportButton(assistantEl, currentSessionId);
          await syncAgentCReportButton(sessionId);
          if (!isCurrent()) return;
        }
        if (payload?.workflow_status) {
          updateWorkflowStatus(payload.workflow_status);
        }
        if (payload?.input_required === "metadata") await openMetadataEditor();
      },
      onError: (msg) => {
        if (!isCurrent()) return;
        assistantText = [assistantText, msg].filter(Boolean).join("\n\n");
        setMessageContent(assistantEl.contentEl, assistantText, {
          markdown: true,
          immediate: true,
        });
      },
    });
    if (!isCurrent()) return;
    await fetchSessions();
    if (!isCurrent()) return;
    renderSessionList();
    await loadSessionView(currentSessionId);
  } catch (err) {
    if (!isCurrent() || ctrl.signal.aborted) return;
    if (err.refreshReview) {
      await loadSessionView(sessionId);
      if (isCurrent() && activeView.review) setStatus(t("session.reviewAgain"));
      else if (isCurrent()) setStatus(err.message);
      return;
    }
    let sessionData = null;
    const retryDelays = [800, 1500, 2500, 4000];
    for (let attempt = 0; attempt < retryDelays.length; attempt++) {
      if (!isCurrent() || ctrl.signal.aborted) return;
      await new Promise((resolve) => setTimeout(resolve, retryDelays[attempt]));
      if (!isCurrent() || ctrl.signal.aborted) return;
      try {
        const res = await sessionFetch(`/api/sessions/${sessionId}`);
        if (res.ok) {
          sessionData = await res.json();
          break;
        }
      } catch {
        /* 端口转发或网络瞬断时继续退避重试 */
      }
    }
    if (!isCurrent() || ctrl.signal.aborted) return;
    if (sessionData?.has_live_stream === true) {
      assistantEl.div?.remove();
      activeStreamAbort = null;
      await attachLiveStream(sessionId, view);
      return;
    }
    const wfStatus = sessionData?.session?.workflow_status;
    if (
      sessionData &&
      !sessionData.has_live_stream &&
      err.message === t("err.streamInterrupted") &&
      ["COMPLETED", "PARTIAL", "FAILED"].includes(wfStatus)
    ) {
      assistantEl.div?.remove();
      activeStreamAbort = null;
      updateWorkflowStatus(wfStatus, sessionData.session);
      await loadSessionView(sessionId);
      return;
    }
    statusText.className = "status-text status-error";
    setStatus(t("status.failed", { msg: err.message }));
    setMessageContent(assistantEl.contentEl, [assistantText, err.message].filter(Boolean).join("\n\n"), {
      markdown: true,
      immediate: true,
    });
    if (wfStatus) {
      updateWorkflowStatus(wfStatus, sessionData.session);
    }
  } finally {
    setAssistantLive(assistantEl, false);
    if (activeStreamAbort === ctrl) forceStopStreamingUI();
    else if (view !== activeView && view.key === activeView?.key && !isStreaming && !sessionLocked()) {
      await loadSessionView(sessionId);
    }
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (isSharedView || sessionLocked() || activeView.sending || metadataPreviewInProgress) return;
  const view = activeView;
  const review = view.review;
  const sessionId = view.id;
  if (isStreaming) {
    setStatus(t("status.streaming"));
    return;
  }

  if (serverImportInProgress) {
    setStatus(t("status.uploading"));
    return;
  }
  const objective = promptInput.value.trim();
  const dataDescription = document.getElementById("goalDataDescInput").value.trim();
  const references = document.getElementById("goalLiteratureInput").value.trim();
  const papers = Array.from(document.getElementById("goalReferenceFiles").files);
  if (!objective && (dataDescription || references || papers.length)) {
    setStatus(t("goal.objectivePlaceholder"));
    document.getElementById("goalObjectiveInput").focus();
    return;
  }
  const text = composeAnalysisGoalMessage(objective, dataDescription);
  if (!text && pendingFiles.length === 0 && importedServerFiles.length === 0) return;
  view.sending = true;
  try {
    const scoreStyle = await pickScoreStyleForMessage(text);
    if (view !== activeView) return;
    if (scoreStyle === null) {
      setStatus("");
      return;
    }
    // 一旦真正开始任务，就把会话写入 URL，刷新后仍回到本次分析。
    updateBrowserUrl(sessionId);

    const welcomeServerPath = document.getElementById("welcomeServerPath");
    const serverPath = welcomeServerPath ? welcomeServerPath.value.trim() : "";
    if (serverPath && importedServerFiles.length === 0 && pendingFiles.length === 0) {
      const imported = await importServerPathFromUi(serverPath);
      if (view !== activeView || !imported) return;
    }
    setStatus(pendingFiles.length ? t("status.uploading") : t("status.sending"));
    const local = await uploadPendingFiles(sessionId);
    if (view !== activeView) return;
    const uploaded = [...local, ...importedServerFiles];
    importedServerFiles = [];
    renderAttachments();
    if (uploaded.length && !text && (view.resumeAttempt || view.missingInputs || view.restoring)) {
      await loadSessionView(sessionId);
      if (view === activeView) setStatus(t(view.resumeAttempt ? "stage.resumeHint" : "session.restoreInputs"));
      return;
    }
    if (uploaded.length) await loadWorkspaceFiles(sessionId);
    if (view !== activeView) return;
    const referenceIds = await uploadReferences(sessionId, papers);
    if (view !== activeView || sessionLocked()) return;
    const finalMessage = buildUserMessage(text, uploaded);
    const useAgent = shouldUseAgent(finalMessage);

    promptInput.value = "";
    promptInput.style.height = "auto";
    clearGoalExtraFields();
    toggleWelcomePanel(false);
    scrollMessagesIfPinned(true);

    await runAssistantStream({
      review,
      userMessage: finalMessage,
      planningInput: {
        goal: objective,
        data_description: dataDescription,
        references,
        reference_ids: referenceIds,
      },
      useAgent,
      scoreStyle,
    });
    // 从服务端加载消息（含正确 message id，便于后续编辑）
  } catch (err) {
    if (view === activeView) setStatus(t("status.sendFailed", { msg: err.message }));
  } finally {
    view.sending = false;
  }
});

function markAssistantCancelled(lastContent) {
  if (!lastContent) return;
  const cur = String(getMessagePlainText(lastContent) || "").trim();
  if (cur && !cur.includes("已终止")) {
    setMessageContent(lastContent, `${cur}\n\n⚠️ **[已终止]**`, {
      markdown: true,
      immediate: true,
    });
    scrollMessagesIfPinned();
  } else if (!cur) {
    setMessageContent(lastContent, "⚠️ **[已终止]**", {
      markdown: true,
      immediate: true,
    });
  }
}

async function watchStop(sessionId) {
  if (watchingStops.has(sessionId)) return;
  watchingStops.add(sessionId);
  try {
    while (sessionId === currentSessionId && currentWorkflowStatus === "CANCELLING") {
      await new Promise(resolve => setTimeout(resolve, 1000));
      if (sessionId !== currentSessionId || currentWorkflowStatus !== "CANCELLING") return;
      const version = sessionViewToken;
      try {
        const res = await sessionFetch(`/api/sessions/${sessionId}/activity`, {
          cache: "no-store", signal: fetchTimeoutSignal(8000),
        });
        if (sessionId !== currentSessionId || version !== sessionViewToken) continue;
        if (res.status === 401 || res.status === 404) {
          setStatus(t("status.stopUnavailable"));
          return;
        }
        if (!res.ok) throw new Error(String(res.status));
        const state = await res.json();
        if (sessionId !== currentSessionId || version !== sessionViewToken) continue;
        if (state.pending !== false || state.active !== false || !state.workflow_status ||
            workflowIsBusy(state.workflow_status)) continue;
        await loadSessionView(sessionId);
        if (sessionId === currentSessionId) setStatus(t("status.stopDone"));
        return;
      } catch (err) {
        if (sessionId === currentSessionId && version === sessionViewToken) setStatus(t("status.stopUnknown"));
      }
    }
  } finally {
    watchingStops.delete(sessionId);
  }
}

async function handleStopClick() {
  const sessionId = currentSessionId;
  if (!sessionId || isSharedView || sessionLocked()) return;
  stoppingSessions.add(sessionId);
  const version = ++sessionViewToken;
  messagesEl?.classList.remove("is-loading");
  const ctrl = activeStreamAbort;
  const content = messagesEl.querySelector(".message.assistant.is-live .message-content");
  syncStopButton();
  statusText.className = "status-text status-warn";
  setStatus(t("status.stopRequested"));
  try {
    const res = await sessionFetch(`/api/sessions/${sessionId}/cancel`, {
      method: "POST", signal: fetchTimeoutSignal(10000),
    });
    const data = await res.json();
    if (!res.ok || !data.cancelled || typeof data.pending !== "boolean" || !data.workflow_status) {
      throw new Error(data.detail || t("err.requestFailed", { status: res.status }));
    }
    if (sessionId !== currentSessionId || version !== sessionViewToken) return;
    if (ctrl && ctrl === activeStreamAbort) {
      forceStopStreamingUI();
      ctrl.abort();
      markAssistantCancelled(content);
    }
    const pending = data.pending || data.workflow_status === "CANCELLING";
    updateWorkflowStatus(pending ? "CANCELLING" : data.workflow_status);
    if (!pending) await loadSessionView(sessionId);
    if (sessionId === currentSessionId) setStatus(t(pending ? "status.stopPending" : "status.stopDone"));
  } catch (err) {
    if (sessionId === currentSessionId && version === sessionViewToken) {
      statusText.className = "status-text status-error";
      setStatus(t("status.stopFailed", { msg: err.message }));
    }
  } finally {
    stoppingSessions.delete(sessionId);
    if (sessionId === currentSessionId) applyWorkflowChrome(currentWorkflowStatus);
  }
}

stopButton.addEventListener("click", () => {
  handleStopClick();
});
if (stageStopBtn) {
  stageStopBtn.addEventListener("click", () => {
    handleStopClick();
  });
}

promptInput.addEventListener("input", () => {
  promptInput.style.height = "auto";
  promptInput.style.height = `${Math.min(promptInput.scrollHeight, 260)}px`;
  syncChatColorPickerFromInput();
  const objectiveEl = document.getElementById("goalObjectiveInput");
  if (objectiveEl && objectiveEl.value !== promptInput.value) {
    objectiveEl.value = promptInput.value;
  }
});

function normalizeHexColor(value) {
  const raw = String(value || "").trim();
  if (!raw) return "#4DBBD5";
  const withHash = raw.startsWith("#") ? raw : `#${raw}`;
  if (/^#[0-9a-fA-F]{3}$/.test(withHash)) {
    const r = withHash[1];
    const g = withHash[2];
    const b = withHash[3];
    return `#${r}${r}${g}${g}${b}${b}`.toUpperCase();
  }
  if (/^#[0-9a-fA-F]{6}$/.test(withHash)) return withHash.toUpperCase();
  return "#4DBBD5";
}

function insertTextAtCursor(textarea, text) {
  if (!textarea) return;
  const start = textarea.selectionStart ?? textarea.value.length;
  const end = textarea.selectionEnd ?? start;
  const before = textarea.value.slice(0, start);
  const after = textarea.value.slice(end);
  textarea.value = `${before}${text}${after}`;
  const pos = start + text.length;
  textarea.setSelectionRange(pos, pos);
  textarea.focus();
  textarea.dispatchEvent(new Event("input", { bubbles: true }));
}

function setChatColorSelection(hex) {
  const color = normalizeHexColor(hex);
  chatColorState.selected = color;
  if (chatColorNative) chatColorNative.value = color;
  if (chatColorHexPreview) chatColorHexPreview.textContent = color;
  if (chatColorBtnSwatch) chatColorBtnSwatch.style.background = color;
  if (chatColorPresets) {
    chatColorPresets.querySelectorAll(".chat-color-preset").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.color?.toUpperCase() === color);
    });
  }
}

function renderChatColorPresets() {
  if (!chatColorPresets) return;
  chatColorPresets.innerHTML = "";
  CHAT_COLOR_PRESETS.forEach((hex) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "chat-color-preset";
    btn.dataset.color = hex.toUpperCase();
    btn.style.background = hex;
    btn.title = hex;
    btn.addEventListener("click", () => setChatColorSelection(hex));
    chatColorPresets.appendChild(btn);
  });
}

function openChatColorPicker({ replaceHash = false, hashIndex = -1 } = {}) {
  if (!chatColorPopover) return;
  chatColorState.open = true;
  chatColorState.replaceHash = replaceHash;
  chatColorState.hashIndex = hashIndex;
  chatColorPopover.classList.remove("hidden");
  chatColorPopover.setAttribute("aria-hidden", "false");
  setChatColorSelection(chatColorState.selected);
}

function closeChatColorPicker() {
  if (!chatColorPopover) return;
  chatColorState.open = false;
  chatColorState.replaceHash = false;
  chatColorState.hashIndex = -1;
  chatColorPopover.classList.add("hidden");
  chatColorPopover.setAttribute("aria-hidden", "true");
}

function applyChatColorSelection() {
  const color = normalizeHexColor(chatColorState.selected);
  if (!promptInput) {
    closeChatColorPicker();
    return;
  }
  if (chatColorState.replaceHash && chatColorState.hashIndex >= 0) {
    const value = promptInput.value;
    const index = chatColorState.hashIndex;
    if (value[index] === "#") {
      promptInput.value = `${value.slice(0, index)}${color}${value.slice(index + 1)}`;
      const pos = index + color.length;
      promptInput.setSelectionRange(pos, pos);
      promptInput.dispatchEvent(new Event("input", { bubbles: true }));
    } else {
      insertTextAtCursor(promptInput, color);
    }
  } else {
    insertTextAtCursor(promptInput, color);
  }
  closeChatColorPicker();
}

function syncChatColorPickerFromInput() {
  if (!promptInput || chatColorState.open) return;
  const value = promptInput.value;
  const cursor = promptInput.selectionStart ?? value.length;
  const tail = value.slice(0, cursor);
  const match = tail.match(/#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/);
  if (match) {
    setChatColorSelection(`#${match[1]}`);
  }
}

promptInput.addEventListener("keydown", (event) => {
  if (event.key === "#" && !event.ctrlKey && !event.metaKey && !event.altKey) {
    chatColorState.pendingHash = true;
    chatColorState.pendingHashIndex = promptInput.selectionStart;
  }
  if (event.key === "Escape" && chatColorState.open) {
    event.preventDefault();
    closeChatColorPicker();
    return;
  }
  if (!event.isComposing && event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    form.requestSubmit();
  }
});

promptInput.addEventListener("keyup", () => {
  if (!chatColorState.pendingHash) return;
  chatColorState.pendingHash = false;
  const index = chatColorState.pendingHashIndex ?? -1;
  if (index >= 0 && promptInput.value[index] === "#") {
    openChatColorPicker({ replaceHash: true, hashIndex: index });
  }
});

if (chatColorBtn) {
  chatColorBtn.addEventListener("click", () => {
    if (chatColorState.open) {
      closeChatColorPicker();
      return;
    }
    openChatColorPicker({ replaceHash: false });
  });
}
if (chatColorNative) {
  chatColorNative.addEventListener("input", () => setChatColorSelection(chatColorNative.value));
}
if (chatColorConfirm) chatColorConfirm.addEventListener("click", applyChatColorSelection);
if (chatColorCancel) {
  chatColorCancel.addEventListener("click", () => closeChatColorPicker());
}
if (chatColorClose) {
  chatColorClose.addEventListener("click", () => closeChatColorPicker());
}
renderChatColorPresets();
setChatColorSelection(chatColorState.selected);

attachBtn.addEventListener("click", () => fileInput.click());
bindWelcomePanel();
if (attachmentToggle) {
  attachmentToggle.addEventListener("click", () => {
    const count = pendingFiles.length + importedServerFiles.length;
    if (!count) return;
    attachmentOpen = attachmentBar.classList.contains("is-collapsed");
    syncAttachmentFold(count);
  });
}
fileInput.addEventListener("change", () => {
  addPendingFiles(fileInput.files);
  fileInput.value = "";
});

composer.addEventListener("dragover", (e) => {
  e.preventDefault();
  composer.classList.add("dragover");
});
composer.addEventListener("dragleave", () => composer.classList.remove("dragover"));
composer.addEventListener("drop", (e) => {
  e.preventDefault();
  composer.classList.remove("dragover");
  addPendingFiles(e.dataTransfer.files);
});

function setDevSettingsOpen(open) {
  if (!devSettingsBtn || !devSettingsPanel) return;
  devSettingsPanel.classList.toggle("hidden", !open);
  devSettingsBtn.classList.toggle("active", open);
  devSettingsBtn.setAttribute("aria-expanded", open ? "true" : "false");
}

function focusComposerForRevision() {
  if (!promptInput || isSharedView || isStreaming) return;
  promptInput.focus();
  composer?.classList.add("is-revise-focus");
  window.setTimeout(() => composer?.classList.remove("is-revise-focus"), 1200);
}

async function runReviewedAnalysis(action) {
  const view = activeView;
  if (sessionLocked() || !view.review || isSharedView || isStreaming || view.sending ||
      serverImportInProgress || metadataPreviewInProgress || workflowIsBusy()) return;
  const resume = action === "resume";
  if (resume && !view.resumeAttempt) return;
  if (pendingFiles.length || importedServerFiles.length) {
    view.sending = true;
    try {
      await uploadPendingFiles(view.id);
      if (view !== activeView) return;
      importedServerFiles = [];
      renderAttachments();
      await loadSessionView(view.id);
      if (view === activeView) setStatus(t(view.resumeAttempt ? "stage.resumeHint" : "session.restoreInputs"));
    } catch (err) {
      if (view === activeView) setStatus(t("status.sendFailed", { msg: err.message }));
    } finally {
      view.sending = false;
    }
    return;
  }
  if (view.missingInputs) {
    await loadSessionView(view.id);
    if (view === activeView && view.missingInputs) setStatus(t("session.missingInputs"));
    return;
  }
  view.sending = true;
  try {
    await runAssistantStream({
      review: view.review,
      userMessage: t(action === "confirm" ? "stage.confirmPhrase" : resume ? "stage.resumeBtn" : "stage.restartBtn"),
      planningInput: { b_action: action, resume_attempt: resume ? view.resumeAttempt : null },
      useAgent: true,
    });
  } finally {
    view.sending = false;
  }
}
resumePlanBtn?.addEventListener("click", () => runReviewedAnalysis("resume"));
restartPlanBtn?.addEventListener("click", () => runReviewedAnalysis("restart"));

if (confirmPlanBtn) {
  confirmPlanBtn.addEventListener("click", () => runReviewedAnalysis("confirm"));
}

if (revisePlanBtn) {
  revisePlanBtn.addEventListener("click", () => {
    focusComposerForRevision();
  });
}

if (stageReportBtn) {
  stageReportBtn.addEventListener("click", () => {
    if (!currentSessionId || isSharedView) return;
    openAgentCReportViewer(currentSessionId);
  });
}

if (devSettingsBtn && devSettingsPanel) {
  devSettingsBtn.addEventListener("click", (event) => {
    event.stopPropagation();
    setDevSettingsOpen(devSettingsPanel.classList.contains("hidden"));
  });
  document.addEventListener("click", (event) => {
    if (devSettingsPanel.classList.contains("hidden")) return;
    if (event.target.closest("#devSettingsPanel") || event.target.closest("#devSettingsBtn")) return;
    if (event.target.closest("#llmSettingsModal")) return;
    setDevSettingsOpen(false);
  });
}

if (runtimeToggle && runtimeCard) {
  runtimeToggle.addEventListener("click", () => {
    const collapsed = runtimeCard.classList.toggle("is-collapsed");
    runtimeToggle.setAttribute("aria-expanded", collapsed ? "false" : "true");
  });
}

let mcpInventory = null;
let mcpCapabilityMap = new Map();
let mcpCapabilityByName = new Map();
let selectedMcpToolKey = "";
let mcpDrawerReturnFocus = null;
let mcpGeneration = 0;
let mcpInventoryLoading = false;
let mcpInventoryController = null;
let mcpCapabilitiesController = null;
let mcpObservedDate = null;
let mcpCapabilityStateKey = "";
let mcpCapabilityStateParams = null;

function setMcpDrawerOpen(open) {
  if (!mcpDrawer || !mcpDrawerBackdrop) return;
  mcpDrawer.classList.toggle("open", open);
  mcpDrawerBackdrop.classList.toggle("hidden", !open);
  mcpDrawer.setAttribute("aria-hidden", open ? "false" : "true");
  mcpToolsBtn?.setAttribute("aria-expanded", String(open));
  if (open) {
    mcpDrawerReturnFocus = document.activeElement;
    mcpDrawerClose?.focus();
  } else {
    mcpDrawerReturnFocus?.focus?.();
    mcpDrawerReturnFocus = null;
  }
}

function mcpStateBadge(label, state = "ready") {
  const badge = document.createElement("span");
  badge.className = `mcp-tool-state${state === "blocked" ? " is-blocked" : state === "unknown" ? " is-unknown" : ""}`;
  badge.textContent = label;
  return badge;
}

function mcpCurrentLang() {
  return window.MassI18n?.getLang?.() === "en" ? "en" : "zh";
}

function mcpLocalized(value) {
  if (value == null) return "";
  if (typeof value === "string") return value;
  const lang = mcpCurrentLang();
  return value[lang] || value.zh || value.en || "";
}

function mcpDisplayName(tool) {
  return mcpLocalized(tool?.presentation?.display_name) || tool?.name || "";
}

function mcpCapabilityName(tool) {
  return mcpLocalized(tool?.presentation?.capability_name);
}

function mcpStageOrder(tool) {
  const raw = tool?.presentation?.stage_order;
  if (raw == null || raw === "") return Number.MAX_SAFE_INTEGER;
  const order = Number(raw);
  return Number.isFinite(order) ? order : Number.MAX_SAFE_INTEGER;
}

function mcpTagText(tag) {
  return mcpLocalized(tag) || tag?.id || "";
}

function mcpTagTone(tag) {
  const source = String(typeof tag === "string" ? tag : tag?.id || tag?.zh || tag?.en || "");
  let hash = 0;
  for (let index = 0; index < source.length; index += 1) {
    hash = (hash * 31 + source.charCodeAt(index)) >>> 0;
  }
  return hash % 6;
}

function mcpCreateTag(tag) {
  const element = document.createElement("span");
  element.className = `mcp-tag mcp-tag--tone-${mcpTagTone(tag)}`;
  element.textContent = mcpTagText(tag);
  return element;
}

function mcpServerId(server) {
  return String(server?.id ?? server?.name ?? "");
}

function mcpToolKey(server, tool) {
  return `${mcpServerId(server)}::${tool?.name || ""}`;
}

function mcpCompareText(left, right) {
  const locale = mcpCurrentLang() === "en" ? "en" : "zh-Hans-CN";
  return String(left || "").localeCompare(String(right || ""), locale, { sensitivity: "base", numeric: true });
}

function mcpNormalizeStatus(value) {
  return value === "available" || value === "unavailable" ? value : "unknown";
}

function mcpStatusLabel(status) {
  if (status === "available") return t("mcp.statusAvailable");
  if (status === "unavailable") return t("mcp.statusUnavailable");
  return t("mcp.statusUnknown");
}

function mcpStatusTone(status) {
  return status === "available" ? "ready" : status === "unavailable" ? "blocked" : "unknown";
}

function mcpBuildCapabilityIndex(data) {
  mcpCapabilityMap = new Map();
  mcpCapabilityByName = new Map();
  const servers = Array.isArray(data?.servers) ? data.servers : [];
  servers.forEach((server) => {
    const serverIds = [server?.id, server?.name]
      .filter((value) => value != null && value !== "")
      .map(String);
    const tools = Array.isArray(server?.tools) ? server.tools : [];
    tools.forEach((entry) => {
      if (!entry?.name) return;
      serverIds.forEach((serverId) => {
        mcpCapabilityMap.set(`${serverId}::${entry.name}`, entry);
      });
      const list = mcpCapabilityByName.get(entry.name) || [];
      list.push(entry);
      mcpCapabilityByName.set(entry.name, list);
    });
  });
}

function mcpCapabilityEntry(server, toolName) {
  const serverKeys = [server?.id, server?.name]
    .filter((value) => value != null && value !== "")
    .map((value) => `${String(value)}::${toolName}`);
  for (const key of serverKeys) {
    const direct = mcpCapabilityMap.get(key);
    if (direct) return direct;
  }
  const list = mcpCapabilityByName.get(toolName);
  return list && list.length === 1 ? list[0] : null;
}

function mcpPendingProbeReason() {
  if (mcpCapabilityStateKey === "mcp.capabilityFailed") return t("mcp.capabilityFailed");
  if (mcpCapabilityStateKey === "mcp.capabilityStale") return t("mcp.capabilityStale");
  if (mcpCapabilityStateKey === "mcp.capabilityNoSnapshot") return t("mcp.capabilityNoSnapshot");
  if (mcpCapabilityStateKey === "mcp.capabilityReady") return t("mcp.probeMissing");
  return t("mcp.pendingProbe");
}

function mcpAvailability(server, tool) {
  if (tool?.callability === "blocked") {
    return {
      status: "unavailable",
      dependency_status: "unknown",
      reasons: [tool.callability_reason].filter(Boolean),
      observed_at: mcpInventory?.observed_at || "",
      check_scope: "",
      source: "inventory",
    };
  }
  const entry = mcpCapabilityEntry(server, tool?.name || "");
  if (!entry) {
    return {
      status: "unknown",
      dependency_status: "unknown",
      reasons: [mcpPendingProbeReason()],
      observed_at: "",
      check_scope: "",
      source: "pending",
    };
  }
  return {
    status: mcpNormalizeStatus(entry.status),
    dependency_status: mcpNormalizeStatus(entry.dependency_status),
    reasons: Array.isArray(entry.reasons) ? entry.reasons.filter(Boolean) : [],
    observed_at: entry.observed_at || "",
    check_scope: entry.check_scope || "",
    source: "probe",
  };
}

function mcpCompareTools(server, left, right, mode) {
  if (mode === "availability") {
    const rank = { available: 0, unknown: 1, unavailable: 2 };
    const statusDiff = rank[mcpAvailability(server, left).status] - rank[mcpAvailability(server, right).status];
    if (statusDiff) return statusDiff;
  }
  if (mode === "stage") {
    const stageDiff = mcpStageOrder(left) - mcpStageOrder(right);
    if (stageDiff) return stageDiff;
  }
  return mcpCompareText(mcpDisplayName(left), mcpDisplayName(right))
    || mcpCompareText(mcpCapabilityName(left), mcpCapabilityName(right))
    || mcpCompareText(left?.name, right?.name);
}

function mcpToolHaystack(server, tool) {
  const presentation = tool?.presentation || {};
  const tags = (Array.isArray(presentation.tags) ? presentation.tags : [])
    .map((tag) => (typeof tag === "string" ? tag : `${tag?.id || ""} ${tag?.zh || ""} ${tag?.en || ""}`))
    .join(" ");
  return [
    mcpDisplayName(tool),
    mcpCapabilityName(tool),
    presentation.capability_name?.zh,
    presentation.capability_name?.en,
    tags,
    tool?.name,
    tool?.description,
    server?.name,
  ].join(" ").toLocaleLowerCase();
}

function visibleMcpTools() {
  const query = String(mcpSearch?.value || "").trim().toLocaleLowerCase();
  const sortMode = mcpSortSelect?.value || "stage";
  const servers = Array.isArray(mcpInventory?.servers) ? mcpInventory.servers : [];
  return servers
    .map((server) => {
      const serverTools = Array.isArray(server.tools) ? server.tools : [];
      const tools = serverTools.filter((tool) => !query || mcpToolHaystack(server, tool).includes(query));
      tools.sort((left, right) => mcpCompareTools(server, left, right, sortMode));
      return { ...server, tools };
    })
    .filter((server) => !query || server.tools.length);
}

function mcpHasOwn(object, key) {
  return Boolean(object) && Object.prototype.hasOwnProperty.call(object, key);
}

function mcpFormatValue(value) {
  if (value === null) return t("mcp.valueNull");
  if (typeof value === "boolean") return t(value ? "mcp.valueTrue" : "mcp.valueFalse");
  if (typeof value === "string") return JSON.stringify(value);
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

function mcpDescribeSchemaType(schema) {
  if (!schema || typeof schema !== "object") return "";
  if (mcpHasOwn(schema, "const")) return mcpFormatValue(schema.const);
  if (Array.isArray(schema.enum)) return schema.enum.map(mcpFormatValue).join(" | ");
  if (Array.isArray(schema.anyOf)) {
    return schema.anyOf.map(mcpDescribeSchemaType).filter(Boolean).join(" | ");
  }
  if (Array.isArray(schema.oneOf)) {
    return schema.oneOf.map(mcpDescribeSchemaType).filter(Boolean).join(" | ");
  }
  if (Array.isArray(schema.allOf)) {
    return schema.allOf.map(mcpDescribeSchemaType).filter(Boolean).join(" & ");
  }
  if (Array.isArray(schema.type)) return schema.type.map((type) => mcpDescribeSchemaType({ type })).join(" / ");
  if (schema.type === "array") {
    const itemType = mcpDescribeSchemaType(schema.items);
    return itemType ? `${t("mcp.typeArray")}（${itemType}）` : t("mcp.typeArray");
  }
  const key = { string: "mcp.typeString", number: "mcp.typeNumber", integer: "mcp.typeInteger",
    boolean: "mcp.typeBoolean", object: "mcp.typeObject", null: "mcp.valueNull" }[schema.type];
  return key ? t(key) : schema.type || "";
}

function mcpConstraintParts(property) {
  const parts = [];
  if (!property || typeof property !== "object") return parts;
  if (mcpHasOwn(property, "default")) {
    parts.push(`${t("mcp.default")}: ${mcpFormatValue(property.default)}`);
  } else {
    parts.push(t("mcp.noDefault"));
  }
  if (mcpHasOwn(property, "const")) {
    parts.push(`${t("mcp.const")}: ${mcpFormatValue(property.const)}`);
  }
  if (Array.isArray(property.enum)) {
    parts.push(`${t("mcp.enum")}: ${property.enum.map(mcpFormatValue).join(", ")}`);
  }
  const hasAlternatives = Array.isArray(property.anyOf) || Array.isArray(property.oneOf);
  if (Array.isArray(property.anyOf)) {
    const alternatives = property.anyOf.map(mcpDescribeSchemaType).filter(Boolean);
    if (alternatives.length) parts.push(`${t("mcp.anyOf")}: ${alternatives.join(" | ")}`);
  }
  if (Array.isArray(property.oneOf)) {
    const alternatives = property.oneOf.map(mcpDescribeSchemaType).filter(Boolean);
    if (alternatives.length) parts.push(`${t("mcp.anyOf")}: ${alternatives.join(" | ")}`);
  }
  const type = mcpDescribeSchemaType(property);
  if (type && !hasAlternatives && !Array.isArray(property.enum) && !mcpHasOwn(property, "const")) {
    parts.push(`${t("mcp.type")}: ${type}`);
  }
  ["minimum", "maximum", "minItems", "maxItems", "pattern", "format"].forEach((key) => {
    if (!mcpHasOwn(property, key)) return;
    const value = property[key];
    if (value == null || value === "") return;
    const labelKey = {
      minimum: "mcp.minimum",
      maximum: "mcp.maximum",
      minItems: "mcp.minItems",
      maxItems: "mcp.maxItems",
      pattern: "mcp.pattern",
      format: "mcp.format",
    }[key];
    parts.push(`${t(labelKey)}: ${mcpFormatValue(value)}`);
  });
  if (property.items && typeof property.items === "object") {
    const item = property.items;
    const itemParts = [];
    if (mcpHasOwn(item, "default")) itemParts.push(`${t("mcp.default")}: ${mcpFormatValue(item.default)}`);
    if (Array.isArray(item.enum)) itemParts.push(`${t("mcp.enum")}: ${item.enum.map(mcpFormatValue).join(", ")}`);
    if (Array.isArray(item.anyOf) || Array.isArray(item.oneOf)) {
      const alternatives = (item.anyOf || item.oneOf).map(mcpDescribeSchemaType).filter(Boolean);
      if (alternatives.length) itemParts.push(alternatives.join(" | "));
    } else {
      const itemType = mcpDescribeSchemaType(item);
      if (itemType) itemParts.push(itemType);
    }
    if (itemParts.length) parts.push(`${t("mcp.arrayOf")}: ${itemParts.join(" · ")}`);
  }
  return parts;
}

function mcpSchemaPropertyEntries(schema) {
  const properties = new Map();
  const mentioned = new Set();
  function visit(node) {
    const required = new Set(Array.isArray(node?.required) ? node.required : []);
    for (const name of required) mentioned.add(name);
    for (const [name, value] of Object.entries(node?.properties || {})) {
      if (!properties.has(name)) properties.set(name, value);
    }
    for (const part of node?.allOf || []) {
      for (const name of visit(part)) required.add(name);
    }
    for (const key of ["anyOf", "oneOf"]) {
      const alternatives = (node?.[key] || []).map(visit);
      for (const name of alternatives[0] || []) {
        if (alternatives.every(set => set.has(name))) required.add(name);
      }
    }
    return required;
  }
  const required = visit(schema);
  const entries = Array.from(properties.entries()).map(([name, property]) => ({
    name,
    property: property && typeof property === "object" ? property : {},
    required: required.has(name), conditional: mentioned.has(name) && !required.has(name),
  }));
  entries.sort((left, right) => Number(right.required) - Number(left.required));
  return entries;
}

function mcpReadableParamName(name) {
  const readable = String(name || "").replace(/[_-]+/g, " ").trim();
  return readable || String(name || "");
}

function mcpParameterHelp(tool, name) {
  const help = tool?.presentation?.parameter_help;
  const entry = help && typeof help === "object" ? help[name] || null : null;
  if (mcpCurrentLang() === "en") return null;
  return entry;
}

function updateMcpConnectionState() {
  if (!mcpConnectionState || !mcpInventory || mcpInventoryLoading) return;
  const server = mcpInventory.servers?.[0];
  const connected = server?.connection === "connected";
  mcpConnectionState.textContent = connected ? t("mcp.connectionOk") : t("mcp.connectionFailed");
  mcpConnectionState.classList.toggle("is-error", !connected);
}

function renderMcpObservedAt() {
  if (!mcpObservedAt) return;
  mcpObservedAt.textContent = mcpObservedDate
    ? `${t("mcp.observedAt")}: ${mcpObservedDate.toLocaleString()}`
    : "";
}

function refreshMcpCapabilityStateText() {
  if (!mcpCapabilityState) return;
  mcpCapabilityState.textContent = mcpCapabilityStateKey
    ? t(mcpCapabilityStateKey, mcpCapabilityStateParams)
    : "";
}

function setMcpCapabilityState(key, params = null) {
  mcpCapabilityStateKey = key || "";
  mcpCapabilityStateParams = params;
  refreshMcpCapabilityStateText();
}

function renderMcpToolDetail(server, tool) {
  if (!mcpToolDetail) return;
  const key = tool ? mcpToolKey(server, tool) : "";
  const sameTool = mcpToolDetail.dataset.toolKey === key;
  const scrollTop = sameTool ? mcpToolDetail.scrollTop : 0;
  const rawOpen = sameTool && Boolean(mcpToolDetail.querySelector(".mcp-raw-details:not(.mcp-option-help)")?.open);
  const optionsOpen = sameTool && Boolean(mcpToolDetail.querySelector(".mcp-option-help")?.open);
  mcpToolDetail.dataset.toolKey = key;
  mcpToolDetail.replaceChildren();
  if (!tool) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = t("mcp.selectTool");
    mcpToolDetail.appendChild(empty);
    return;
  }

  const availability = mcpAvailability(server, tool);
  const title = document.createElement("h3");
  title.textContent = mcpDisplayName(tool);

  const subtitle = document.createElement("p");
  subtitle.className = "mcp-detail-subtitle muted";
  const subtitleParts = [];
  const capabilityName = mcpCapabilityName(tool);
  const stageTag = tool.presentation?.tags?.find((tag) => tag.id === tool.presentation.stage_id);
  if (capabilityName && capabilityName !== mcpTagText(stageTag)) {
    subtitleParts.push(`${t("mcp.capability")}: ${capabilityName}`);
  }
  if (stageTag) subtitleParts.push(`${t("mcp.stage")}: ${mcpTagText(stageTag)}`);
  subtitle.textContent = subtitleParts.join(" · ") || t("mcp.capabilityUnknown");

  const statusRow = document.createElement("div");
  statusRow.className = "mcp-drawer-actions";
  const loadedLabel = tool.agent_b_loaded === "loaded"
    ? t("mcp.loaded")
    : tool.agent_b_loaded === "not_loaded" ? t("mcp.activeNotLoaded") : t("mcp.agentLoadedUnknown");
  const loadedState = tool.agent_b_loaded === "loaded"
    ? "ready"
    : tool.agent_b_loaded === "not_loaded" ? "blocked" : "unknown";
  statusRow.append(
    mcpStateBadge(`${t("mcp.availability")}: ${mcpStatusLabel(availability.status)}`, mcpStatusTone(availability.status)),
    mcpStateBadge(tool.discovered_registered ? t("mcp.discovered") : t("mcp.notDiscovered"), tool.discovered_registered ? "ready" : "blocked"),
    mcpStateBadge(tool.agent_b_allowed === true ? t("mcp.agentAllowed") : tool.agent_b_allowed === false ? t("mcp.agentNotAllowed") : t("mcp.statusUnknown"), tool.agent_b_allowed === true ? "ready" : tool.agent_b_allowed === false ? "blocked" : "unknown"),
    mcpStateBadge(loadedLabel, loadedState),
    mcpStateBadge(
      tool.callability === "eligible" ? t("mcp.callReady") : tool.callability === "blocked" ? t("mcp.callBlocked") : t("mcp.statusUnknown"),
      tool.callability === "eligible" ? "ready" : tool.callability === "blocked" ? "blocked" : "unknown",
    ),
  );

  let tagsSection = null;
  const tags = Array.isArray(tool.presentation?.tags) ? tool.presentation.tags : [];
  if (tags.length) {
    tagsSection = document.createElement("div");
    tagsSection.className = "mcp-detail-tags";
    const tagsLabel = document.createElement("span");
    tagsLabel.className = "mcp-detail-tags-label muted";
    tagsLabel.textContent = t("mcp.tags");
    const tagsList = document.createElement("div");
    tagsList.className = "mcp-tag-list";
    tags.forEach((tag) => tagsList.appendChild(mcpCreateTag(tag)));
    tagsSection.append(tagsLabel, tagsList);
  }

  const metadata = document.createElement("dl");
  metadata.className = "mcp-detail-meta";
  [
    [t("mcp.server"), server?.name || ""],
    [t("mcp.originalName"), tool.name || ""],
    [t("mcp.loadedReason"), tool.agent_b_loaded_reason || ""],
    [t("mcp.callReason"), tool.callability_reason || ""],
  ].filter(([, value]) => value).forEach(([label, value]) => {
    const term = document.createElement("dt");
    term.textContent = label;
    const detail = document.createElement("dd");
    detail.textContent = value;
    metadata.append(term, detail);
  });

  const availabilitySection = document.createElement("section");
  availabilitySection.className = "mcp-availability";
  const availabilityHead = document.createElement("div");
  availabilityHead.className = "mcp-availability-head";
  const availabilityTitle = document.createElement("h4");
  availabilityTitle.textContent = t("mcp.availability");
  availabilityHead.append(
    availabilityTitle,
    mcpStateBadge(mcpStatusLabel(availability.status), mcpStatusTone(availability.status)),
  );
  const observed = availability.observed_at ? new Date(availability.observed_at) : null;
  const observedText = observed && !Number.isNaN(observed.getTime()) ? observed.toLocaleString() : "—";
  const reasonText = availability.reasons.length ? availability.reasons.join("; ") : t("mcp.noReasons");
  const availabilityMeta = document.createElement("dl");
  availabilityMeta.className = "mcp-detail-meta";
  [
    [t("mcp.dependencyStatus"), mcpStatusLabel(availability.dependency_status)],
    [t("mcp.reasons"), reasonText],
    [t("mcp.toolObservedAt"), observedText],
    [t("mcp.checkScope"), availability.check_scope || "—"],
  ].forEach(([label, value]) => {
    const term = document.createElement("dt");
    term.textContent = label;
    const detail = document.createElement("dd");
    detail.textContent = value;
    availabilityMeta.append(term, detail);
  });
  const caveat = document.createElement("p");
  caveat.className = "mcp-caveat";
  caveat.textContent = t("mcp.dependencyCaveat");
  availabilitySection.append(availabilityHead, availabilityMeta, caveat);

  const parametersHeading = document.createElement("h4");
  parametersHeading.textContent = t("mcp.parameters");
  const parameterEntries = mcpSchemaPropertyEntries(tool.input_schema);
  let parameterBody = null;
  if (!parameterEntries.length) {
    parameterBody = document.createElement("p");
    parameterBody.className = "muted mcp-no-parameters";
    parameterBody.textContent = t("mcp.noParameters");
  } else {
    const tableWrap = document.createElement("div");
    tableWrap.className = "mcp-param-table-wrap";
    const table = document.createElement("table");
    table.className = "mcp-param-table";
    const thead = document.createElement("thead");
    const headRow = document.createElement("tr");
    [t("mcp.paramName"), t("mcp.paramRequired"), t("mcp.paramDefault"), t("mcp.paramDescription")].forEach((label) => {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = label;
      headRow.appendChild(th);
    });
    thead.appendChild(headRow);
    const tbody = document.createElement("tbody");
    parameterEntries.forEach(({ name, property, required, conditional }) => {
      const help = mcpParameterHelp(tool, name);
      const row = document.createElement("tr");

      const nameCell = document.createElement("td");
      const nameLabel = document.createElement("span");
      nameLabel.className = "mcp-param-name";
      nameLabel.textContent = help?.label || mcpReadableParamName(name);
      nameCell.appendChild(nameLabel);
      if (help?.label && help.label !== name) {
        const nameKey = document.createElement("code");
        nameKey.className = "mcp-param-key";
        nameKey.textContent = name;
        nameCell.appendChild(nameKey);
      }

      const requiredCell = document.createElement("td");
      requiredCell.className = `mcp-param-required${required ? " is-required" : ""}`;
      requiredCell.textContent = required ? t("mcp.required") : t(conditional ? "mcp.conditional" : "mcp.optional");

      const constraintCell = document.createElement("td");
      constraintCell.className = "mcp-param-constraints";
      const constraints = mcpConstraintParts(property);
      constraintCell.textContent = constraints.length ? constraints.join(" · ") : "—";

      const descriptionCell = document.createElement("td");
      descriptionCell.className = "mcp-param-description";
      descriptionCell.textContent = help?.description || property?.description || t("mcp.noParamDescription");

      row.append(nameCell, requiredCell, constraintCell, descriptionCell);
      tbody.appendChild(row);
    });
    table.append(thead, tbody);
    tableWrap.appendChild(table);
    parameterBody = tableWrap;
  }

  const options = mcpParameterHelp(tool, "parameters")?.options;
  const optionHelp = document.createElement("details");
  if (options) {
    optionHelp.className = "mcp-option-help mcp-raw-details";
    optionHelp.open = optionsOpen;
    const summary = document.createElement("summary");
    summary.textContent = "查看部分工具选项说明";
    const list = document.createElement("dl");
    list.className = "mcp-detail-meta";
    for (const [key, option] of Object.entries(options)) {
      const term = document.createElement("dt");
      term.textContent = key;
      const detail = document.createElement("dd");
      detail.textContent = [option.label, option.description].filter(Boolean).join("。");
      list.append(term, detail);
    }
    optionHelp.append(summary, list);
  }

  const rawDetails = document.createElement("details");
  rawDetails.className = "mcp-raw-details";
  rawDetails.open = rawOpen;
  const rawSummary = document.createElement("summary");
  rawSummary.textContent = t("mcp.rawDetails");
  const rawDescriptionHeading = document.createElement("h5");
  rawDescriptionHeading.textContent = t("mcp.rawDescription");
  const rawDescription = document.createElement("p");
  rawDescription.className = "mcp-detail-description";
  rawDescription.textContent = tool.description || t("mcp.noDescription");
  const schemaHeading = document.createElement("h5");
  schemaHeading.textContent = t("mcp.schema");
  const schema = document.createElement("pre");
  schema.className = "mcp-schema";
  schema.textContent = JSON.stringify(tool.input_schema || {}, null, 2);
  rawDetails.append(rawSummary, rawDescriptionHeading, rawDescription, schemaHeading, schema);

  mcpToolDetail.append(
    title,
    subtitle,
    statusRow,
    ...(tagsSection ? [tagsSection] : []),
    metadata,
    availabilitySection,
    parametersHeading,
    parameterBody,
    ...(options ? [optionHelp] : []),
    rawDetails,
  );
  mcpToolDetail.scrollTop = scrollTop;
}

function renderMcpInventory() {
  if (!mcpServerList) return;
  updateMcpConnectionState();
  renderMcpObservedAt();
  refreshMcpCapabilityStateText();

  const servers = visibleMcpTools();
  const inventoryServers = Array.isArray(mcpInventory?.servers) ? mcpInventory.servers : [];
  const total = inventoryServers.reduce((sum, server) => sum + (Array.isArray(server.tools) ? server.tools.length : 0), 0);
  const shown = servers.reduce((sum, server) => sum + server.tools.length, 0);
  if (mcpToolCount) mcpToolCount.textContent = t("mcp.toolCount", { shown, total });

  const visibleTools = servers.flatMap((server) => server.tools.map((tool) => ({
    server,
    tool,
    key: mcpToolKey(server, tool),
  })));
  let selected = visibleTools.find((item) => item.key === selectedMcpToolKey) || null;
  if (!selected) {
    selected = visibleTools[0] || null;
    selectedMcpToolKey = selected?.key || "";
  }

  mcpServerList.replaceChildren();
  const query = String(mcpSearch?.value || "").trim();

  servers.forEach((server, index) => {
    const section = document.createElement("section");
    section.className = "mcp-server-group";
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "mcp-server-toggle";
    toggle.setAttribute("aria-expanded", "true");
    const serverName = document.createElement("span");
    serverName.textContent = server.name || `MCP Server ${index + 1}`;
    const count = document.createElement("span");
    count.className = "muted";
    count.textContent = `${server.tools.length} ${t("mcp.serverTools")}`;
    toggle.append(serverName, count);

    const list = document.createElement("div");
    list.className = "mcp-server-tools";
    server.tools.forEach((tool) => {
      const key = mcpToolKey(server, tool);
      const row = document.createElement("button");
      row.type = "button";
      row.className = `mcp-tool-row${selectedMcpToolKey === key ? " is-selected" : ""}`;
      row.dataset.toolKey = key;

      const name = document.createElement("strong");
      name.textContent = mcpDisplayName(tool);
      row.appendChild(name);

      const capability = mcpCapabilityName(tool);
      if (capability && !tool.presentation?.tags?.some(tag => mcpTagText(tag) === capability)) {
        const capabilityElement = document.createElement("span");
        capabilityElement.className = "mcp-tool-capability";
        capabilityElement.textContent = capability;
        row.appendChild(capabilityElement);
      }

      const tags = Array.isArray(tool.presentation?.tags) ? tool.presentation.tags : [];
      if (tags.length) {
        const tagsElement = document.createElement("span");
        tagsElement.className = "mcp-tool-tags";
        tags.forEach((tag) => tagsElement.appendChild(mcpCreateTag(tag)));
        row.appendChild(tagsElement);
      }

      row.addEventListener("click", () => {
        selectedMcpToolKey = key;
        renderMcpInventory();
      });
      list.appendChild(row);
    });

    toggle.addEventListener("click", () => {
      const expanded = toggle.getAttribute("aria-expanded") === "true";
      toggle.setAttribute("aria-expanded", expanded ? "false" : "true");
      list.hidden = expanded;
    });
    section.append(toggle, list);
    const serverStatus = document.createElement("p");
    serverStatus.className = "mcp-empty-state";
    serverStatus.textContent = `${server.backend || ""} · ${server.connection === "connected" ? t("mcp.connectionOk") : t("mcp.connectionFailed")} · ${t("mcp.connectionScope")}`;
    section.appendChild(serverStatus);
    if (server.discovery && server.discovery !== "complete") {
      const discoveryStatus = document.createElement("p");
      discoveryStatus.className = "mcp-empty-state";
      discoveryStatus.textContent = `${t("mcp.discoveryFailed")}: ${server.discovery}`;
      section.appendChild(discoveryStatus);
    }
    if (server.error) {
      const error = document.createElement("p");
      error.className = "mcp-empty-state";
      error.textContent = server.discovery === "timeout" ? t("mcp.timeout") : server.error || t("mcp.loadError");
      section.appendChild(error);
    }
    mcpServerList.appendChild(section);
  });

  if (!servers.some((server) => server.tools.length)) {
    const empty = document.createElement("p");
    empty.className = "mcp-empty-state";
    empty.textContent = query ? t("mcp.empty") : t("mcp.noTools");
    mcpServerList.appendChild(empty);
  }
  renderMcpToolDetail(selected?.server, selected?.tool);
}

async function refreshMcpInventory(allowRetry = true) {
  if (!mcpConnectionState) return;
  mcpGeneration += 1;
  const generation = mcpGeneration;
  mcpInventoryController?.abort();
  mcpCapabilitiesController?.abort();
  mcpCapabilitiesController = null;
  const controller = new AbortController();
  mcpInventoryController = controller;
  const timer = setTimeout(() => controller.abort(), 100000);
  mcpInventoryLoading = true;

  mcpConnectionState.classList.remove("is-error");
  mcpConnectionState.textContent = t("mcp.loading");
  if (mcpRefreshBtn) mcpRefreshBtn.disabled = true;
  setMcpCapabilityState("");

  try {
    const response = await fetch("/api/mcp/inventory", { cache: "no-store", signal: controller.signal });
    if (generation !== mcpGeneration) return;
    if (!response.ok) throw new Error(String(response.status));
    const data = await response.json();
    if (generation !== mcpGeneration) return;

    mcpInventory = data;
    mcpInventoryLoading = false;
    mcpBuildCapabilityIndex(null);
    mcpObservedDate = data?.observed_at ? new Date(data.observed_at) : null;
    if (mcpObservedDate && Number.isNaN(mcpObservedDate.getTime())) mcpObservedDate = null;

    const snapshotId = data?.snapshot_id || "";
    setMcpCapabilityState(snapshotId ? "mcp.capabilityLoading" : "mcp.capabilityNoSnapshot");
    renderMcpInventory();
    if (snapshotId) fetchMcpCapabilities(snapshotId, generation, allowRetry);
  } catch {
    if (generation !== mcpGeneration) return;
    mcpInventory = null;
    mcpInventoryLoading = false;
    mcpBuildCapabilityIndex(null);
    mcpObservedDate = null;
    setMcpCapabilityState("");
    mcpConnectionState.textContent = t(controller.signal.aborted ? "mcp.timeout" : "mcp.loadError");
    mcpConnectionState.classList.add("is-error");
    mcpServerList?.replaceChildren();
    mcpToolDetail?.replaceChildren();
    if (mcpObservedAt) mcpObservedAt.textContent = "";
    if (mcpToolCount) mcpToolCount.textContent = t("mcp.toolCount", { shown: 0, total: 0 });
  } finally {
    clearTimeout(timer);
    if (mcpInventoryController === controller) mcpInventoryController = null;
    if (generation === mcpGeneration) {
      mcpInventoryLoading = false;
      if (mcpRefreshBtn) mcpRefreshBtn.disabled = false;
    }
  }
}

async function fetchMcpCapabilities(snapshotId, generation, allowRetry) {
  mcpCapabilitiesController?.abort();
  const controller = new AbortController();
  mcpCapabilitiesController = controller;
  const timer = setTimeout(() => controller.abort(), 70000);

  try {
    const response = await fetch(
      `/api/mcp/capabilities?snapshot_id=${encodeURIComponent(snapshotId)}`,
      { cache: "no-store", signal: controller.signal },
    );
    if (generation !== mcpGeneration) return;
    if (response.status === 409) {
      if (allowRetry) return refreshMcpInventory(false);
      setMcpCapabilityState("mcp.capabilityStale");
      renderMcpInventory();
      return;
    }
    if (!response.ok) throw new Error(String(response.status));
    const data = await response.json();
    if (generation !== mcpGeneration) return;
    if (!data || data.snapshot_id == null || String(data.snapshot_id) !== String(snapshotId)) {
      if (allowRetry) return refreshMcpInventory(false);
      setMcpCapabilityState("mcp.capabilityStale");
      renderMcpInventory();
      return;
    }

    mcpBuildCapabilityIndex(data);
    setMcpCapabilityState("mcp.capabilityReady");
    renderMcpInventory();
  } catch {
    if (generation !== mcpGeneration) return;
    setMcpCapabilityState("mcp.capabilityFailed");
    renderMcpInventory();
  } finally {
    clearTimeout(timer);
    if (mcpCapabilitiesController === controller) mcpCapabilitiesController = null;
  }
}

if (mcpToolsBtn) {
  mcpToolsBtn.addEventListener("click", () => {
    setMcpDrawerOpen(true);
    refreshMcpInventory();
  });
}
mcpDrawerClose?.addEventListener("click", () => setMcpDrawerOpen(false));
mcpDrawerBackdrop?.addEventListener("click", () => setMcpDrawerOpen(false));
mcpRefreshBtn?.addEventListener("click", () => refreshMcpInventory());
mcpSearch?.addEventListener("input", renderMcpInventory);
mcpSortSelect?.addEventListener("change", renderMcpInventory);
document.addEventListener("keydown", (event) => {
  if (!mcpDrawer?.classList.contains("open")) return;
  if (event.key === "Escape") {
    event.preventDefault();
    setMcpDrawerOpen(false);
  }
  if (event.key === "Tab") {
    const controls = Array.from(mcpDrawer.querySelectorAll("button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), summary, a[href], [tabindex='0']"))
      .filter((element) => element.getClientRects().length);
    const first = controls[0];
    const last = controls[controls.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last?.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first?.focus();
    }
  }
});

if (homeBtn) {
  homeBtn.addEventListener("click", async () => {
    try {
      await openWelcomeHome();
    } catch (err) {
      setStatus(t("status.pageLoadFailed", { msg: err.message }));
    }
  });
}

newSessionBtn.addEventListener("click", openWelcomeHome);

clearSessionBtn.addEventListener("click", async () => {
  const sessionId = currentSessionId;
  const slug = activeView?.slug;
  if (!sessionId || !slug || isSharedView || sessionLocked()) return;
  if (isStreaming || workflowIsBusy()) {
    setStatus(t("session.stopBeforeReset"));
    return;
  }
  if (!confirm(t("session.clearConfirm"))) return;
  const version = sessionViewToken;
  const sameView = () => sessionId === currentSessionId && version === sessionViewToken;
  resettingSessions.add(sessionId);
  syncStopButton();
  try {
    const base = `/api/sessions/${sessionId}`;
    const check = await sessionFetch(base + "/activity", { cache: "no-store", signal: fetchTimeoutSignal(8000) });
    if (!check.ok) throw new Error(t("err.clearSession"));
    const state = await check.json();
    if (!sameView()) return;
    if (state.active !== false || state.pending !== false || !state.workflow_status ||
        workflowIsBusy(state.workflow_status) || state.storage_slug !== slug) {
      if (state.workflow_status) updateWorkflowStatus(state.workflow_status);
      throw new Error(t("session.resetBlocked"));
    }
    const res = await sessionFetch(base + "/clear?storage_slug=" + encodeURIComponent(slug), { method: "POST" });
    if (!res.ok) throw new Error((await res.json()).detail || t("err.clearSession"));
    const result = await res.json();
    drafts.delete(JSON.stringify([sessionId, slug]));
    const list = await fetchSessions();
    if (activeView?.id === sessionId && activeView.slug === slug) {
      await switchSession(list.find(s => s.id === sessionId), { home: true, discard: true });
    } else renderSessionList();
    if (result.pending_cleanup) window.alert(t("session.cleanupPending"));
  } catch (err) {
    if (sameView()) setStatus(err.message || t("err.clearSession"));
  } finally {
    resettingSessions.delete(sessionId);
    syncStopButton();
  }
});

refreshFilesBtn.addEventListener("click", async () => {
  if (!currentSessionId || isSharedView) return;
  filesPanelHint.textContent = t("files.refreshing");
  await loadWorkspaceFiles(currentSessionId);
});

if (editMetadataBtn) editMetadataBtn.addEventListener("click", openMetadataEditor);
["metadataQuickEditBtn", "welcomeEditMetadataBtn"].forEach(id => {
  document.getElementById(id)?.addEventListener("click", openMetadataEditor);
});
document.getElementById("metadataReadPathBtn")?.addEventListener("click", () => previewMetadataInput());
document.getElementById("metadataEditorReadPathBtn")?.addEventListener("click", () =>
  previewMetadataInput(null, document.getElementById("metadataEditorServerPath").value.trim()));
document.getElementById("metadataEditorServerPath")?.addEventListener("keydown", event => {
  if (!event.isComposing && event.key === "Enter") {
    event.preventDefault();
    previewMetadataInput(null, event.target.value.trim());
  }
});
document.getElementById("metadataEditorUploadBtn")?.addEventListener("click", () => document.getElementById("metadataUploadInput").click());
document.getElementById("metadataServerPath")?.addEventListener("keydown", event => {
  if (!event.isComposing && event.key === "Enter") { event.preventDefault(); previewMetadataInput(); }
});
document.getElementById("metadataUploadBtn")?.addEventListener("click", () => document.getElementById("metadataUploadInput").click());
document.getElementById("metadataUploadInput")?.addEventListener("change", event => {
  const file = event.target.files[0];
  if (file) previewMetadataInput(file);
  event.target.value = "";
});
if (metadataEditorSave) metadataEditorSave.addEventListener("click", saveMetadataEditor);
if (metadataEditorCancel) metadataEditorCancel.addEventListener("click", closeMetadataEditor);
if (metadataEditorClose) metadataEditorClose.addEventListener("click", closeMetadataEditor);
if (metadataEditorBackdrop) metadataEditorBackdrop.addEventListener("click", closeMetadataEditor);
if (metadataAddRowBtn) metadataAddRowBtn.addEventListener("click", addMetadataRow);
if (metadataAddColBtn) metadataAddColBtn.addEventListener("click", addMetadataColumn);
if (metadataInferBtn) metadataInferBtn.addEventListener("click", inferMetadataFromFiles);
document.getElementById("metadataSplitGroupBtn")?.addEventListener("click", () => {
  const picked = selectedMetadataRows();
  const indexes = picked.length ? picked : metadataEditorState.rows.map((_, index) => index);
  indexes.forEach((index) => {
    const row = metadataEditorState.rows[index];
    if (!row) return;
    row.Group = suggestGroupLabel(row.Sample);
  });
  markMetadataEdited();
  renderMetadataEditorTable();
  updateMetadataEditorMeta();
});
document.getElementById("metadataApplyGroupBtn")?.addEventListener("click", () => {
  const group = document.getElementById("metadataBatchGroup")?.value.trim();
  const picked = selectedMetadataRows();
  if (!picked.length) { setMetadataEditorStatus(t("metadata.needSelection"), "error"); return; }
  if (!group) { setMetadataEditorStatus(t("metadata.needGroup"), "error"); return; }
  picked.forEach((index) => {
    if (metadataEditorState.rows[index]) metadataEditorState.rows[index].Group = group;
  });
  markMetadataEdited();
  renderMetadataEditorTable();
  updateMetadataEditorMeta();
  setMetadataEditorStatus("");
});
document.getElementById("metadataApplyRoleBtn")?.addEventListener("click", () => {
  const role = document.getElementById("metadataBatchRole")?.value;
  const picked = selectedMetadataRows();
  if (!picked.length) { setMetadataEditorStatus(t("metadata.needSelection"), "error"); return; }
  if (!role) return;
  picked.forEach((index) => {
    if (metadataEditorState.rows[index]) metadataEditorState.rows[index].SampleType = role;
  });
  markMetadataEdited();
  renderMetadataEditorTable();
  updateMetadataEditorMeta();
  setMetadataEditorStatus("");
});
openLegacyReportBtn?.addEventListener("click", () => openAgentCReportViewer(currentSessionId, true));
if (openAgentCReportBtn) {
  openAgentCReportBtn.addEventListener("click", () => {
    if (currentSessionId) openAgentCReportViewer(currentSessionId);
  });
}
if (agentCReportRegenPdfBtn) {
  agentCReportRegenPdfBtn.addEventListener("click", async () => {
    const sessionId = agentCReportRegenPdfBtn.getAttribute("data-session-id") || currentSessionId;
    const request = reportViewRequest;
    const { snapshot, original } = agentCReportRegenPdfBtn.dataset;
    if (!sessionId || sessionId !== currentSessionId || !snapshot) return;
    agentCReportRegenPdfBtn.disabled = true;
    try {
      const res = await sessionFetch(`/api/sessions/${sessionId}/agent-c/regenerate-pdf?snapshot_id=${encodeURIComponent(snapshot)}`, { method: "POST" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || res.statusText);
      if (request !== reportViewRequest) return;
      if (data.pdf_rel) showReportPdf(sessionId, data.pdf_rel, original);
      const prev = agentCReportSummary.textContent;
      agentCReportSummary.textContent = prev
        ? `${prev} · ${t("report.regenPdfOk")}`
        : t("report.regenPdfOk");
    } catch (err) {
      if (request !== reportViewRequest) return;
      alert(`${t("report.loadFailed")}: ${err.message || err}`);
    } finally {
      if (request === reportViewRequest) agentCReportRegenPdfBtn.disabled = false;
    }
  });
}
if (agentCReportClose) agentCReportClose.addEventListener("click", closeAgentCReportViewer);
if (agentCReportCloseBtn) agentCReportCloseBtn.addEventListener("click", closeAgentCReportViewer);
if (agentCReportBackdrop) agentCReportBackdrop.addEventListener("click", closeAgentCReportViewer);

shareBtn.addEventListener("click", () => {
  const session = sessions.find(s => s.id === currentSessionId);
  if (!session || isSharedView) return;
  if (!activeView?.ready || session.storage_slug !== activeView.slug) return;
  shareTarget = { id: session.id, storage_slug: activeView.slug };
  shareForm.reset();
  shareLink.value = "";
  shareForm.querySelectorAll("button").forEach(button => { button.disabled = false; });
  shareList.replaceChildren();
  shareDialog.showModal();
  shareRecipient.focus();
  void updateShares();
});

shareDialog.addEventListener("close", () => { shareTarget = null; });
shareForm.addEventListener("submit", event => {
  event.preventDefault();
  const recipient = shareRecipient.value.trim();
  if (recipient) void updateShares(recipient, true);
});

exitShareViewBtn.addEventListener("click", () => {
  window.location.href = "/";
});

if (lightboxClose) {
  lightboxClose.addEventListener("click", closeImageLightbox);
}
if (lightboxBackdrop) {
  lightboxBackdrop.addEventListener("click", closeImageLightbox);
}
if (editorAddTitle) {
  editorAddTitle.addEventListener("click", () => {
    addEditorText(editableFileStem(imageEditorState.sourceTitle), {
      role: "title",
      fontStyle: "bold",
      titlePosition: "top-center",
    });
  });
}
if (editorAddText) {
  editorAddText.addEventListener("click", () => addEditorText(t("image.newText")));
}
if (editorAddArrow) {
  editorAddArrow.addEventListener("click", addEditorArrow);
}
if (editorAddColorBlock) {
  editorAddColorBlock.addEventListener("click", addEditorColorBlock);
}
if (editorDelete) {
  editorDelete.disabled = true;
  editorDelete.addEventListener("click", () => {
    const node = imageEditorState.selectedNode;
    if (!node) return;
    node.destroy();
    setSelectedEditorNode(null);
    commitKonvaState();
  });
}
let konvaOverlayDirty = false;
function markKonvaOverlayDirty() {
  konvaOverlayDirty = true;
}
function commitKonvaOverlayIfDirty() {
  if (!konvaOverlayDirty) return;
  commitKonvaState();
  konvaOverlayDirty = false;
}
if (editorTextInput) {
  editorTextInput.addEventListener("input", () => {
    const node = imageEditorState.selectedNode;
    if (node && typeof node.text === "function") {
      node.text(editorTextInput.value);
      imageEditorState.layer?.batchDraw();
      markKonvaOverlayDirty();
    }
  });
  editorTextInput.addEventListener("blur", commitKonvaOverlayIfDirty);
}
if (editorColorInput) {
  editorColorInput.addEventListener("input", () => {
    const node = imageEditorState.selectedNode;
    if (!node) return;
    if (typeof node.fill === "function") node.fill(editorColorInput.value);
    if (typeof node.stroke === "function") node.stroke(editorColorInput.value);
    imageEditorState.layer?.batchDraw();
    markKonvaOverlayDirty();
  });
  editorColorInput.addEventListener("blur", commitKonvaOverlayIfDirty);
}
if (editorRasterTolerance) {
  editorRasterTolerance.addEventListener("input", () => {
    if (editorRasterToleranceVal) editorRasterToleranceVal.textContent = editorRasterTolerance.value;
  });
}
if (editorEyedropper) {
  editorEyedropper.addEventListener("click", () => {
    setEyedropperActive(!imageEditorState.eyedropperActive);
    if (imageEditorState.eyedropperActive) {
      setEditorStatus(t("image.eyedropperActive"));
    }
  });
}
if (editorReplaceAllColors) {
  editorReplaceAllColors.addEventListener("click", () => {
    if (!imageEditorState.pickedRasterColor) {
      setEditorStatus(t("image.rasterPickFirst"), "error");
      return;
    }
    replaceRasterColor(
      imageEditorState.pickedRasterColor,
      editorRasterTargetColor?.value || "#2563eb"
    );
  });
}
if (editorUndo) {
  editorUndo.addEventListener("click", undoKonvaEdit);
}
if (editorFontSizeInput) {
  editorFontSizeInput.addEventListener("input", () => {
    const node = imageEditorState.selectedNode;
    if (node && typeof node.fontSize === "function") {
      node.fontSize(Number(editorFontSizeInput.value || 24));
      imageEditorState.layer?.batchDraw();
      markKonvaOverlayDirty();
    }
  });
  editorFontSizeInput.addEventListener("blur", commitKonvaOverlayIfDirty);
}
if (editorSave) editorSave.addEventListener("click", saveImageEdit);
if (editorCancel) editorCancel.addEventListener("click", closeImageEditor);
if (editorClose) editorClose.addEventListener("click", closeImageEditor);
if (editorBackdrop) editorBackdrop.addEventListener("click", closeImageEditor);
[
  semanticTitleInput,
  semanticXTitle,
  semanticYTitle,
  semanticXMin,
  semanticXMax,
  semanticYMin,
  semanticYMax,
  semanticTitleSize,
  semanticAxisSize,
  semanticMarkSize,
  semanticOpacity,
  semanticBins,
  semanticClusterN,
  semanticThreshP,
  semanticThreshFc,
].forEach((control) => control?.addEventListener("input", scheduleSemanticPreview));
[semanticLegendPosition, semanticLegendShow, semanticLabelsShow, semanticColorBy].forEach((control) =>
  control?.addEventListener("change", scheduleSemanticPreview)
);
if (semanticColorBy) {
  semanticColorBy.addEventListener("change", () => {
    if (semanticClusterNField) {
      semanticClusterNField.classList.toggle(
        "hidden",
        semanticEditorState.plotType !== "pca" &&
          semanticEditorState.plotType !== "plsda"
          ? true
          : semanticColorBy.value !== "__kmeans__"
      );
    }
  });
}
if (semanticEditorSave) semanticEditorSave.addEventListener("click", saveSemanticEdit);
if (semanticEditorCancel) semanticEditorCancel.addEventListener("click", closeSemanticEditor);
if (semanticEditorClose) semanticEditorClose.addEventListener("click", closeSemanticEditor);
document.addEventListener("click", () => closeAllOutputImageMenus());
if (semanticEditorBackdrop) semanticEditorBackdrop.addEventListener("click", closeSemanticEditor);
if (plotlyLegendColorInput) {
  plotlyLegendColorInput.addEventListener("change", () => {
    applyPlotlyTraceColor(plotlyEditorState.selectedTrace, plotlyLegendColorInput.value);
  });
}
let plotlyFontEditTimer = null;
function schedulePlotlyFontApply() {
  if (plotlyFontEditTimer) clearTimeout(plotlyFontEditTimer);
  plotlyFontEditTimer = setTimeout(() => {
    plotlyFontEditTimer = null;
    applyPlotlyFontSizes({
      titleSize: Number(plotlyTitleFontSizeInput?.value || 18),
      axisSize: Number(plotlyAxisFontSizeInput?.value || 14),
    });
  }, 280);
}
if (plotlyTitleFontSizeInput) {
  plotlyTitleFontSizeInput.addEventListener("input", schedulePlotlyFontApply);
}
if (plotlyAxisFontSizeInput) {
  plotlyAxisFontSizeInput.addEventListener("input", schedulePlotlyFontApply);
}
if (plotlyTraceSelect) {
  plotlyTraceSelect.addEventListener("change", () => {
    if (!plotlyTraceSelect.value) return;
    selectPlotlyTrace(Number(plotlyTraceSelect.value), { openPicker: false });
  });
}
if (plotlyEditorUndo) {
  plotlyEditorUndo.addEventListener("click", undoPlotlyEdit);
}
if (plotlyEditorSave) plotlyEditorSave.addEventListener("click", savePlotlyEdit);
if (plotlyEditorCancel) plotlyEditorCancel.addEventListener("click", closePlotlyEditor);
if (plotlyEditorClose) plotlyEditorClose.addEventListener("click", closePlotlyEditor);
if (plotlyEditorBackdrop) plotlyEditorBackdrop.addEventListener("click", closePlotlyEditor);
if (plotAgentEditorApply) plotAgentEditorApply.addEventListener("click", submitPlotAgentEdit);
if (plotAgentEditorCancel) plotAgentEditorCancel.addEventListener("click", closePlotAgentEditor);
if (plotAgentEditorClose) plotAgentEditorClose.addEventListener("click", closePlotAgentEditor);
if (plotAgentEditorBackdrop) plotAgentEditorBackdrop.addEventListener("click", closePlotAgentEditor);
if (llmSettingsBtn) llmSettingsBtn.addEventListener("click", openLlmSettingsModal);
if (llmSettingsClose) llmSettingsClose.addEventListener("click", closeLlmSettingsModal);
if (llmSettingsCancel) llmSettingsCancel.addEventListener("click", closeLlmSettingsModal);
if (llmSettingsBackdrop) llmSettingsBackdrop.addEventListener("click", closeLlmSettingsModal);
if (llmSettingsSave) llmSettingsSave.addEventListener("click", saveLlmSettingsFromModal);
if (llmSettingsProbe) llmSettingsProbe.addEventListener("click", probeLlmSettings);
if (llmSettingsReset) {
  llmSettingsReset.addEventListener("click", () => {
    if (!saveClientLlmConfig(null)) return;
    syncModelSelectFromSettings(serverLlmDefaults.model || "");
    if (llmProviderSelect) llmProviderSelect.value = "server";
    applyProviderPreset("server", { forceFields: true });
    if (llmApiKeyInput) llmApiKeyInput.value = "";
    updateLlmSettingsButton();
    setLlmSettingsStatus(t("llmSettings.resetDone"), "ok");
  });
}
if (llmProviderSelect) {
  llmProviderSelect.addEventListener("change", () => {
    applyProviderPreset(llmProviderSelect.value, { forceFields: true });
  });
}
if (llmApiKeyToggle && llmApiKeyInput) {
  llmApiKeyToggle.addEventListener("click", () => {
    const show = llmApiKeyInput.type === "password";
    llmApiKeyInput.type = show ? "text" : "password";
    llmApiKeyToggle.textContent = show ? t("llmSettings.hideKey") : t("llmSettings.showKey");
  });
}
if (mergeAgentEditorApply) mergeAgentEditorApply.addEventListener("click", submitMergeAgentEdit);
if (mergeAgentEditorCancel) mergeAgentEditorCancel.addEventListener("click", closeMergeAgentEditor);
if (mergeAgentEditorClose) mergeAgentEditorClose.addEventListener("click", closeMergeAgentEditor);
if (mergeAgentEditorBackdrop) mergeAgentEditorBackdrop.addEventListener("click", closeMergeAgentEditor);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && agentCReportViewer && !agentCReportViewer.classList.contains("hidden")) {
    closeAgentCReportViewer();
    return;
  }
  if (event.key === "Escape" && llmSettingsModal && !llmSettingsModal.classList.contains("hidden")) {
    closeLlmSettingsModal();
    return;
  }
  if (event.key === "Escape" && devSettingsPanel && !devSettingsPanel.classList.contains("hidden")) {
    setDevSettingsOpen(false);
    return;
  }
  if (event.key === "Escape" && metadataEditor && !metadataEditor.classList.contains("hidden")) {
    closeMetadataEditor();
    return;
  }
  if (event.key === "Escape" && semanticEditor && !semanticEditor.classList.contains("hidden")) {
    closeSemanticEditor();
    return;
  }
  if (event.key === "Escape" && mergeAgentEditor && !mergeAgentEditor.classList.contains("hidden")) {
    closeMergeAgentEditor();
    return;
  }
  if (event.key === "Escape" && plotAgentEditor && !plotAgentEditor.classList.contains("hidden")) {
    closePlotAgentEditor();
    return;
  }
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z") {
    if (imageEditor && !imageEditor.classList.contains("hidden")) {
      event.preventDefault();
      undoKonvaEdit();
      return;
    }
    if (plotlyEditor && !plotlyEditor.classList.contains("hidden")) {
      event.preventDefault();
      undoPlotlyEdit();
      return;
    }
  }
  if (event.key === "Escape" && plotlyEditor && !plotlyEditor.classList.contains("hidden")) {
    closePlotlyEditor();
    return;
  }
  if (event.key === "Escape" && imageEditor && !imageEditor.classList.contains("hidden")) {
    closeImageEditor();
    return;
  }
  if (
    (event.key === "Delete" || event.key === "Backspace") &&
    imageEditor &&
    !imageEditor.classList.contains("hidden") &&
    imageEditorState.selectedNode &&
    document.activeElement !== editorTextInput
  ) {
    imageEditorState.selectedNode.destroy();
    setSelectedEditorNode(null);
    commitKonvaState();
    return;
  }
  if (event.key === "Escape" && imageLightbox && !imageLightbox.classList.contains("hidden")) {
    closeImageLightbox();
  }
});

function onLanguageChanged() {
  if (isSharedView) return;
  renderSessionList();
  if (appRuntime) renderRuntimeInfo(appRuntime);
  else renderRuntimeMessage(runtimeMessageKey || "runtime.detecting");
  if (mcpInventory) renderMcpInventory();
  updateWorkflowStatus(currentWorkflowStatus);
  if (currentSessionId && !isSharedView) {
    loadWorkspaceFiles(currentSessionId).then(() => applyWorkflowChrome(currentWorkflowStatus));
  } else if (!currentSessionId || isSharedView) {
    filesPanelHint.textContent = t("files.hint");
  }
}

(async () => {
  window.MassI18n.init();
  window.MassI18n.onLangChange(onLanguageChanged);
  forceStopStreamingUI();
  const params = getUrlParams();
  const link = new URLSearchParams(location.hash.slice(1));

  const shared = link.has("share") || params.get("view") === "shared";
  const sideTasks = shared ? null : Promise.allSettled([
    initModels(),
    initRuntime(),
  ]);

  try {
    if (shared) {
      await enterSharedView(link);
    } else {
      await bootSessionsAndLoad();
    }
  } catch (err) {
    setStatus(t("status.pageLoadFailed", { msg: err.message }));
  }

  await sideTasks;
})();
