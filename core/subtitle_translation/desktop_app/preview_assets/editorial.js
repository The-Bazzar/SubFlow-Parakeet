(function() {
  var tocAnchor = document.getElementById('toc-anchor');
  var tocBtn = document.getElementById('toc-btn');
  var tocPop = document.getElementById('toc-pop');
  var docRoot = document.getElementById('doc-root');
  var docShell = document.getElementById('doc-shell');

  function sendCopy(str, btn) {
    if (!str) return;
    if (btn) {
      var orig = btn.textContent;
      btn.classList.add('copied');
      btn.textContent = '已复制 ✓';
      setTimeout(function() { btn.classList.remove('copied'); btn.textContent = orig; }, 1200);
    }
    var a = document.createElement('a');
    a.href = 'subflow://copy?text=' + encodeURIComponent(str);
    a.style.display = 'none';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  }

  document.addEventListener('click', function(ev) {
    var cp = ev.target.closest('[data-copy]');
    if (cp) {
      ev.preventDefault();
      sendCopy(cp.getAttribute('data-copy') || '', cp.classList.contains('copy-btn') ? cp : null);
      return;
    }
    var tocItem = ev.target.closest('.toc-item');
    if (tocItem) {
      var target = document.getElementById(tocItem.getAttribute('data-target') || '');
      if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
      tocPop.classList.remove('open');
      tocBtn.classList.remove('open');
      return;
    }
    if (tocBtn && ev.target.closest('#toc-btn')) {
      var open = !tocPop.classList.contains('open');
      tocPop.classList.toggle('open', open);
      tocBtn.classList.toggle('open', open);
      return;
    }
    if (tocPop && !ev.target.closest('#toc-anchor')) {
      tocPop.classList.remove('open');
      tocBtn.classList.remove('open');
    }
  });

  function renderToc(toc) {
    if (!tocAnchor || !tocPop || !tocBtn) return;
    tocPop.innerHTML = '';
    var hasToc = !!(toc && toc.length >= 2);
    if (docShell) docShell.classList.toggle('has-toc', hasToc);
    if (!hasToc) {
      tocAnchor.classList.remove('visible');
      tocPop.classList.remove('open');
      tocBtn.classList.remove('open');
      return;
    }
    tocAnchor.classList.add('visible');
    tocBtn.textContent = '目录 · ' + toc.length;
    toc.forEach(function(item) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'toc-item lvl-' + (item.level || 2);
      b.setAttribute('data-target', item.id || '');
      b.textContent = item.text || '';
      tocPop.appendChild(b);
    });
  }

  window.__subflowApplyTheme = function(varsObj, isDark) {
    var root = document.documentElement;
    Object.keys(varsObj || {}).forEach(function(k) { root.style.setProperty(k, varsObj[k]); });
    document.body.classList.toggle('dark', !!isDark);
  };

  window.__subflowPatch = function(bodyHtml, tocList, resetScroll) {
    var prevY = window.scrollY;
    if (docRoot) docRoot.innerHTML = bodyHtml || '';
    renderToc(tocList || []);
    if (resetScroll) window.scrollTo(0, 0);
    else window.scrollTo(0, prevY);
  };

  window.__subflowSetScrollRatio = function(ratio) {
    var maxScroll = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
    if (maxScroll <= 0) return;
    window.scrollTo({ top: Math.round(maxScroll * Math.max(0, Math.min(1, ratio))), behavior: 'auto' });
  };

  if (window.__INITIAL_TOC__) renderToc(window.__INITIAL_TOC__);
})();
