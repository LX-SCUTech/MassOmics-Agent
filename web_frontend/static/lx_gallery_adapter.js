/* 部署版图库地址之上，保留原先的选图和缓存戳。
   同一种输出图优先用图库里去重后的那张，缓存戳优先用可解析的时间。 */
(function () {
  function preferredOutputImageForRel(rel) {
    if (typeof outputGalleryDedupeKey !== "function" || typeof preferOutputGalleryImage !== "function") {
      return null;
    }
    const key = outputGalleryDedupeKey(rel);
    const matches = (typeof workspaceOutputImages !== "undefined" ? workspaceOutputImages : []).filter(function (file) {
      return outputGalleryDedupeKey(file.name) === key;
    });
    if (!matches.length) return null;
    return matches.reduce(function (best, file) {
      return preferOutputGalleryImage(file, best);
    });
  }

  const originalWorkspaceFileUrl = workspaceFileUrl;
  window.workspaceFileUrl = function (sessionId, relOrAbs, version) {
    const base = originalWorkspaceFileUrl(sessionId, relOrAbs, null);
    if (!base || version == null || version === "") return base;
    const stamp = Date.parse(version);
    const token = Number.isFinite(stamp) ? String(stamp) : encodeURIComponent(String(version));
    return base + "&v=" + token;
  };

  const originalRenderReportFigureCard = renderReportFigureCard;
  window.renderReportFigureCard = function (sessionId, fig) {
    const preferred = preferredOutputImageForRel(fig && fig.rel);
    if (!preferred) return originalRenderReportFigureCard(sessionId, fig);
    const imageRel = preferred.name || fig.rel;
    const imgUrl = window.workspaceFileUrl(sessionId, imageRel, preferred.modified);
    const next = Object.assign({}, fig, { rel: imageRel, image_url: imgUrl || fig.image_url });
    return originalRenderReportFigureCard(sessionId, next);
  };
})();
