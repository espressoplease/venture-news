/* Venture News interactive funding radar, favicon graph, and dual VC feed. */
(function () {
  var state = {
    range: '1w',
    customFrom: '',
    customTo: '',
    datePickerOpen: false,
    offset: 0,
    groupBy: 'stage', // stage | sector | all
    viewMode: 'deck', // deck | list | squares
    listSort: 'date', // date | amount | smallest
    activeGroup: null, // Level 1: { kind, key, label } when popped into a stage/sector
    filterStage: null, // Optional combined stage filter (e.g. 'seed', 'series-a', 'series-b', 'growth')
    filterSector: null, // Optional combined sector filter (e.g. 'Developer Tools', 'Enterprise SaaS')
    subfilterOpen: false, // Compressed stage/sector filter drawer on the square canvas
    focusedRound: null, // Level 2: full round object when popped into a company card
    focusedHistory: null,
    query: '',
    sort: 'date',
    sortDir: 'desc',
    feedMode: 'all', // all | opinions | funding
    boardPage: 1,
    selectedRoundId: null,
    selectedSlug: null,
    payload: null,
    allRoundsCache: null,
    opinionsCache: null,
    opinionSource: 'all',
    opinionSearch: '',
    fundingStageFilter: 'all',
    fundingSearch: '',
    popOrigin: null,
    token: 0
  };

  var viewKey = 'venture-news.view.v2';
  var watchKey = 'venture-news.watchlist.v1';
  var themeStorageKey = 'venture-news.theme.v1';
  var visitedStorageKey = 'venture-news.visited.v1';
  var visitedUrlSet = null;
  var accountVisitedState = { loaded: false, signedIn: false, pending: [] };
  var VISITED_LINK_SELECTOR = 'a.vn-item-url, .feed-hl a, .titleline > a, a.vn-sub-link, a.company-article-link';
  var LUCIDE_CHECK_SVG = '<svg class="visited-check-ico" width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>';

  function normVisitedUrl(url) {
    if (!url) return '';
    try {
      var u = new URL(url, location.origin);
      var src = (u.searchParams.get('utm_source') || '').toLowerCase();
      if (src === 'venturenews.fyi' || src === 'tradernews.fyi' || src === 'mlnews.fyi' || src === 'f1news.fyi') {
        u.searchParams.delete('utm_source');
      }
      var qs = u.searchParams.toString();
      return (u.origin + u.pathname + (qs ? '?' + qs : '')).replace(/\/+$/, '').toLowerCase();
    } catch (_) {
      return String(url).trim().replace(/\/+$/, '').toLowerCase();
    }
  }
  function loadVisitedUrls() {
    if (visitedUrlSet) return visitedUrlSet;
    visitedUrlSet = {};
    try {
      var arr = JSON.parse(localStorage.getItem(visitedStorageKey) || '[]');
      if (Array.isArray(arr)) arr.forEach(function (k) { if (typeof k === 'string' && k) visitedUrlSet[k] = true; });
    } catch (_) {}
    return visitedUrlSet;
  }
  function saveVisitedLocal() {
    if (!visitedUrlSet) return;
    try {
      var keys = Object.keys(visitedUrlSet);
      if (keys.length > 800) keys = keys.slice(keys.length - 800);
      localStorage.setItem(visitedStorageKey, JSON.stringify(keys));
    } catch (_) {}
  }
  function isVisitedUrl(url) {
    var k = normVisitedUrl(url);
    return !!(k && loadVisitedUrls()[k]);
  }
  function decorateVisitedLink(a) {
    if (!a) return;
    a.classList.add('is-visited');
    if (!a.classList.contains('vn-item-url') && !a.querySelector('.visited-check-badge')) {
      var badge = document.createElement('span');
      badge.className = a.classList.contains('vn-sub-link') ? 'visited-check-badge is-inline' : 'visited-check-badge';
      badge.setAttribute('aria-label', 'Visited');
      badge.title = 'Visited';
      badge.innerHTML = LUCIDE_CHECK_SVG;
      a.insertBefore(badge, a.firstChild);
    }
    if (a.matches && a.matches('.feed-hl a, .company-article-link')) {
      var card = a.closest('.feed-card');
      if (card) card.classList.add('is-visited-card');
    }
  }
  function pushVisitedToAccount(urls) {
    if (!urls || !urls.length) return;
    try {
      var body = new URLSearchParams();
      if (urls.length === 1) body.set('url', urls[0]);
      else body.set('urls', urls.slice(-200).join('\n'));
      fetch('/visited.json', {
        method: 'POST',
        credentials: 'same-origin',
        keepalive: true,
        headers: { 'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8' },
        body: body.toString()
      }).catch(function () {});
    } catch (_) {}
  }
  function syncAccountVisited() {
    fetch('/visited.json', { credentials: 'same-origin' })
      .then(function (r) { return r.ok ? r.json().catch(function () { return null; }) : null; })
      .then(function (data) {
        accountVisitedState.loaded = true;
        if (!data || !data.ok || !(data.signedIn || data.signedin)) {
          accountVisitedState.signedIn = false;
          accountVisitedState.pending = [];
          return;
        }
        accountVisitedState.signedIn = true;
        var map = loadVisitedUrls();
        var serverSet = {};
        var serverUrls = Array.isArray(data.urls) ? data.urls : [];
        var mergedNewFromServer = false;
        serverUrls.forEach(function (raw) {
          var k = normVisitedUrl(raw);
          if (!k) return;
          serverSet[k] = true;
          if (!map[k]) {
            map[k] = true;
            mergedNewFromServer = true;
          }
        });
        if (mergedNewFromServer) {
          saveVisitedLocal();
          applyVisitedClasses(document);
        }
        var toUpload = [];
        Object.keys(map).forEach(function (k) {
          if (!serverSet[k]) toUpload.push(k);
        });
        accountVisitedState.pending.forEach(function (k) {
          if (k && !serverSet[k] && toUpload.indexOf(k) < 0) toUpload.push(k);
        });
        accountVisitedState.pending = [];
        if (toUpload.length) pushVisitedToAccount(toUpload);
      })
      .catch(function () {
        accountVisitedState.loaded = true;
      });
  }
  function markVisitedUrl(url) {
    var k = normVisitedUrl(url);
    if (!k) return;
    var map = loadVisitedUrls();
    var isNew = !map[k];
    if (isNew) {
      map[k] = true;
      saveVisitedLocal();
    }
    if (accountVisitedState.signedIn) {
      pushVisitedToAccount([k]);
    } else if (!accountVisitedState.loaded) {
      if (accountVisitedState.pending.indexOf(k) < 0) accountVisitedState.pending.push(k);
    }
    document.querySelectorAll(VISITED_LINK_SELECTOR).forEach(function (a) {
      if (normVisitedUrl(a.getAttribute('href')) === k) decorateVisitedLink(a);
    });
  }
  function applyVisitedClasses(root) {
    var map = loadVisitedUrls();
    var scope = root || document;
    scope.querySelectorAll(VISITED_LINK_SELECTOR).forEach(function (a) {
      var k = normVisitedUrl(a.getAttribute('href'));
      if (k && map[k]) decorateVisitedLink(a);
    });
  }
  function initVisitedTracking() {
    if (!document.__vnVisitedBound) {
      document.__vnVisitedBound = true;
      function onTrackVisited(ev) {
        var a = ev.target && ev.target.closest ? ev.target.closest(VISITED_LINK_SELECTOR) : null;
        if (!a) return;
        var href = a.getAttribute('href');
        if (href && href !== '#') markVisitedUrl(href);
        if (ev.detail > 0 && a.classList.contains('vn-item-url')) {
          window.setTimeout(function () { if (document.activeElement === a) a.blur(); }, 0);
        }
      }
      document.addEventListener('click', onTrackVisited);
      document.addEventListener('auxclick', onTrackVisited);
    }
    applyVisitedClasses(document);
    syncAccountVisited();
  }
  function companyHomepageInfo(co) {
    if (!co) return null;
    var raw = (co.website || '').trim();
    var dom = (co.domain || '').trim().replace(/^https?:\/\//i, '').replace(/^www\./i, '').replace(/\/.*$/, '');
    if (!raw && dom) raw = 'https://' + dom;
    if (!raw) return null;
    if (!/^https?:\/\//i.test(raw)) raw = 'https://' + raw;
    var label = dom || hostname(raw);
    if (!label) return null;
    return { href: raw, label: label };
  }
  function companyUrlRowHtml(co, extraClass) {
    var info = companyHomepageInfo(co);
    if (!info) return '';
    var vis = isVisitedUrl(info.href) ? ' is-visited' : '';
    return '<div class="vn-item-url-row' + (extraClass ? ' ' + extraClass : '') + '">' +
      '<a class="vn-item-url' + vis + '" href="' + esc(info.href) + '" target="_blank" rel="noopener" title="' + (vis ? 'Visited · ' : '') + 'Open ' + esc(info.label) + ' in a new tab">' +
        '<span class="vn-item-url-check" aria-hidden="true">' + LUCIDE_CHECK_SVG + '</span>' +
        '<span class="vn-item-url-label">' + esc(info.label) + '</span>' +
        '<svg class="vn-item-url-ext" width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 7h10v10"/><path d="M7 17 17 7"/></svg>' +
      '</a>' +
    '</div>';
  }
  var STAGE_META = {
    'seed': { label: 'Seed', short: 'Seed', mini: 'Seed', color: '#d97706', border: '#e7d6b4', borderDark: '#4d3e20', bg: '#fef3c7', bgDark: 'rgba(251, 191, 36, 0.16)', ink: '#92400e', inkDark: '#fbbf24', soft: 'rgba(217, 119, 6, 0.10)' },
    'series-a': { label: 'Series A', short: 'Ser A', mini: 'A', color: '#0f766e', border: '#c2dfd9', borderDark: '#1f4946', bg: '#ccfbf1', bgDark: 'rgba(45, 212, 191, 0.16)', ink: '#115e59', inkDark: '#2dd4bf', soft: 'rgba(15, 118, 110, 0.10)' },
    'series-b': { label: 'Series B', short: 'Ser B', mini: 'B', color: '#3b49b8', border: '#cbd4ef', borderDark: '#303d72', bg: '#e0e7ff', bgDark: 'rgba(147, 164, 255, 0.18)', ink: '#2d3a9f', inkDark: '#93a4ff', soft: 'rgba(59, 73, 184, 0.10)' },
    'growth': { label: 'Series C+', short: 'C+', mini: 'C+', color: '#7c3aed', border: '#d9ccf3', borderDark: '#483273', bg: '#ede9fe', bgDark: 'rgba(192, 132, 252, 0.18)', ink: '#5b21b6', inkDark: '#c084fc', soft: 'rgba(124, 58, 237, 0.10)' }
  };
  var LUCIDE_PATHS = {
    'cpu': '<rect width="16" height="16" x="4" y="4" rx="2"/><rect width="6" height="6" x="9" y="9" rx="1"/><path d="M15 2v2"/><path d="M15 20v2"/><path d="M2 15h2"/><path d="M2 9h2"/><path d="M20 15h2"/><path d="M20 9h2"/><path d="M9 2v2"/><path d="M9 20v2"/>',
    'bot': '<path d="M12 8V4H8"/><rect width="16" height="12" x="4" y="8" rx="2"/><path d="M2 14h2"/><path d="M20 14h2"/><path d="M15 13v2"/><path d="M9 13v2"/>',
    'rocket': '<path d="M4.5 16.5c-1.5 1.26-2 5-2 5s3.74-.5 5-2c.71-.84.7-2.13-.09-2.91a2.18 2.18 0 0 0-2.91-.09z"/><path d="m12 15-3-3a22 22 0 0 1 2-3.95A12.88 12.88 0 0 1 22 2c0 2.72-.78 7.5-6 11a22.35 22.35 0 0 1-4 2z"/><path d="M9 12H4s.55-3.03 2-4c1.62-1.08 5 0 5 0"/><path d="M12 15v5s3.03-.55 4-2c1.08-1.62 0-5 0-5"/>',
    'landmark': '<line x1="3" x2="21" y1="22" y2="22"/><line x1="6" x2="6" y1="18" y2="11"/><line x1="10" x2="10" y1="18" y2="11"/><line x1="14" x2="14" y1="18" y2="11"/><line x1="18" x2="18" y1="18" y2="11"/><polygon points="12 2 20 7 4 7"/>',
    'terminal': '<polyline points="4 17 10 11 4 5"/><line x1="12" x2="20" y1="19" y2="19"/>',
    'heart-pulse': '<path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/><path d="M3.22 12H9.5l.5-1 2 4.5 2-7 1.5 3.5h5.27"/>',
    'leaf': '<path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.48 19 2c1 2 2 4.18 2 8 0 5.5-4.78 10-10 10Z"/><path d="M2 21c0-3 1.85-5.36 5.08-6C9.5 14.52 12 13 13 12"/>',
    'layers': '<path d="m12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z"/><path d="m22 17.65-9.17 4.16a2 2 0 0 1-1.66 0L2 17.65"/><path d="m22 12.65-9.17 4.16a2 2 0 0 1-1.66 0L2 12.65"/>',
    'shield': '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/>',
    'sparkles': '<path d="M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z"/>',
    'package': '<path d="m7.5 4.27 9 5.15"/><path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/>',
    'briefcase': '<path d="M16 20V4a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/><rect width="20" height="14" x="2" y="6" rx="2"/>',
    'sprout': '<path d="M7 20h10"/><path d="M10 20c5.5-2.5.8-6.4 3-10"/><path d="M9.5 9.4c1.1.8 1.8 2.2 2.3 3.7-2 .4-3.5.4-4.8-.3-1.2-.6-2.3-1.9-3-4.2 2.8-.5 4.4 0 5.5.8z"/><path d="M14.1 6a7 7 0 0 0-1.1 4c1.9-.1 3.3-.6 4.3-1.4 1-1 1.6-2.3 1.7-4.6-2.7.1-4 1-4.9 2z"/>',
    'zap': '<path d="M4 14a1 1 0 0 1-.78-1.63l9.9-10.2a.5.5 0 0 1 .86.46l-1.92 6.02A1 1 0 0 0 13 10h7a1 1 0 0 1 .78 1.63l-9.9 10.2a.5.5 0 0 1-.86-.46l1.92-6.02A1 1 0 0 0 11 14z"/>',
    'trending-up': '<polyline points="22 7 13.5 15.5 8.5 10.5 2 17"/><polyline points="16 7 22 7 22 13"/>',
    'crown': '<path d="M11.562 3.266a.5.5 0 0 1 .876 0L15.39 8.87a1 1 0 0 0 1.516.294L21.183 5.5a.5.5 0 0 1 .798.519l-2.834 10.246a1 1 0 0 1-.956.734H5.81a1 1 0 0 1-.957-.734L2.02 6.02a.5.5 0 0 1 .798-.519l4.276 3.664a1 1 0 0 0 1.516-.294z"/><path d="M5 21h14"/>'
  };
  function stageIconName(stageGroup) {
    if (stageGroup === 'seed') return 'sprout';
    if (stageGroup === 'series-a') return 'zap';
    if (stageGroup === 'series-b') return 'trending-up';
    return 'crown';
  }
  function stageIconSvg(stageGroup, size) {
    var sz = size || 12;
    var key = stageIconName(stageGroup);
    var paths = LUCIDE_PATHS[key] || LUCIDE_PATHS.sprout;
    return '<svg class="vn-stage-ico" width="' + sz + '" height="' + sz + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + paths + '</svg>';
  }
  function sectorIconName(sector) {
    var s = String(sector || '').toLowerCase();
    if (s.indexOf('robot') >= 0 || s.indexOf('physical') >= 0) return 'bot';
    if (s.indexOf('infra') >= 0 || s.indexOf('chip') >= 0 || s.indexOf('compute') >= 0) return 'cpu';
    if (s.indexOf('defense') >= 0 || s.indexOf('space') >= 0 || s.indexOf('aero') >= 0) return 'rocket';
    if (s.indexOf('fin') >= 0 || s.indexOf('pay') >= 0 || s.indexOf('bank') >= 0 || s.indexOf('insur') >= 0) return 'landmark';
    if (s.indexOf('dev') >= 0 || s.indexOf('code') >= 0 || s.indexOf('tool') >= 0) return 'terminal';
    if (s.indexOf('bio') >= 0 || s.indexOf('health') >= 0 || s.indexOf('med') >= 0) return 'heart-pulse';
    if (s.indexOf('climate') >= 0 || s.indexOf('energy') >= 0 || s.indexOf('clean') >= 0) return 'leaf';
    if (s.indexOf('cyber') >= 0 || s.indexOf('secur') >= 0) return 'shield';
    if (s.indexOf('consumer') >= 0 || s.indexOf('media') >= 0 || s.indexOf('social') >= 0) return 'sparkles';
    if (s.indexOf('commerce') >= 0 || s.indexOf('logist') >= 0 || s.indexOf('supply') >= 0) return 'package';
    if (s.indexOf('saas') >= 0 || s.indexOf('enterprise') >= 0 || s.indexOf('cloud') >= 0) return 'layers';
    if (s.indexOf('ai') >= 0 || s.indexOf('software') >= 0) return 'sparkles';
    return 'briefcase';
  }
  function shortSectorLabel(sector) {
    var map = {
      'Robotics & Physical AI': 'Robotics',
      'AI Infrastructure': 'AI Infra',
      'Defense & Space': 'Defense',
      'Developer Tools': 'DevTools',
      'Bio & Health': 'Bio',
      'Climate & Industry': 'Climate',
      'Enterprise SaaS': 'SaaS',
      'Cybersecurity': 'Security',
      'Consumer AI': 'Consumer',
      'Commerce & Logistics': 'Commerce'
    };
    return map[sector] || sector || 'Startup';
  }
  function sectorIconSvg(sector, size) {
    var sz = size || 13;
    var key = sectorIconName(sector);
    var paths = LUCIDE_PATHS[key] || LUCIDE_PATHS.briefcase;
    return '<svg class="vn-sec-ico" width="' + sz + '" height="' + sz + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + paths + '</svg>';
  }
  function stageBadgeHtml(stageGroup, labelText, extraClass, iconSize) {
    var sm = stageMeta(stageGroup);
    return '<span class="vn-stage-tag' + (extraClass ? ' ' + extraClass : '') + '" style="--st-bg:' + sm.bg + ';--st-bg-dark:' + sm.bgDark + ';--st-ink:' + sm.ink + ';--st-ink-dark:' + sm.inkDark + '" title="' + esc(sm.label) + '">' +
      stageIconSvg(stageGroup, iconSize || 11) +
      '<span>' + esc(labelText) + '</span>' +
    '</span>';
  }
  var SECTOR_THEMES = {
    'cpu':         { color: '#3b49b8', border: '#cbd4ef', borderDark: '#303d72', bg: '#e0e7ff', bgDark: 'rgba(147, 164, 255, 0.18)', ink: '#2d3a9f', inkDark: '#a5b4fc', soft: 'rgba(59, 73, 184, 0.10)' },
    'bot':         { color: '#d97706', border: '#e7d6b4', borderDark: '#4d3e20', bg: '#fef3c7', bgDark: 'rgba(251, 191, 36, 0.16)', ink: '#92400e', inkDark: '#fbbf24', soft: 'rgba(217, 119, 6, 0.10)' },
    'heart-pulse': { color: '#0f766e', border: '#c2dfd9', borderDark: '#1f4946', bg: '#ccfbf1', bgDark: 'rgba(45, 212, 191, 0.16)', ink: '#115e59', inkDark: '#2dd4bf', soft: 'rgba(15, 118, 110, 0.10)' },
    'leaf':        { color: '#15803d', border: '#bfe6cd', borderDark: '#1e4a30', bg: '#dcfce7', bgDark: 'rgba(74, 222, 128, 0.16)', ink: '#166534', inkDark: '#4ade80', soft: 'rgba(21, 128, 61, 0.10)' },
    'landmark':    { color: '#be185d', border: '#ecc9d9', borderDark: '#5b2640', bg: '#fce7f3', bgDark: 'rgba(244, 114, 182, 0.17)', ink: '#9d174d', inkDark: '#f472b6', soft: 'rgba(190, 24, 93, 0.10)' },
    'shield':      { color: '#0369a1', border: '#c3dced', borderDark: '#1e425e', bg: '#e0f2fe', bgDark: 'rgba(56, 189, 248, 0.17)', ink: '#075985', inkDark: '#38bdf8', soft: 'rgba(3, 105, 161, 0.10)' },
    'sparkles':    { color: '#7c3aed', border: '#d9ccf3', borderDark: '#483273', bg: '#ede9fe', bgDark: 'rgba(192, 132, 252, 0.18)', ink: '#5b21b6', inkDark: '#c084fc', soft: 'rgba(124, 58, 237, 0.10)' },
    'terminal':    { color: '#0e7490', border: '#bce5ec', borderDark: '#1c4754', bg: '#cffafe', bgDark: 'rgba(34, 211, 238, 0.16)', ink: '#155e75', inkDark: '#22d3ee', soft: 'rgba(14, 116, 144, 0.10)' },
    'rocket':      { color: '#b91c1c', border: '#efc9c9', borderDark: '#572828', bg: '#fee2e2', bgDark: 'rgba(248, 113, 113, 0.17)', ink: '#991b1b', inkDark: '#f87171', soft: 'rgba(185, 28, 28, 0.10)' },
    'layers':      { color: '#475569', border: '#cbd5e1', borderDark: '#334155', bg: '#e2e8f0', bgDark: 'rgba(148, 163, 184, 0.18)', ink: '#334155', inkDark: '#cbd5e1', soft: 'rgba(71, 85, 105, 0.10)' },
    'package':     { color: '#c2410c', border: '#f0d2b6', borderDark: '#57331a', bg: '#ffedd5', bgDark: 'rgba(251, 146, 60, 0.17)', ink: '#9a3412', inkDark: '#fb923c', soft: 'rgba(194, 65, 12, 0.10)' }
  };
  var SECTOR_PALETTE = [
    SECTOR_THEMES.cpu,
    SECTOR_THEMES['heart-pulse'],
    SECTOR_THEMES.bot,
    SECTOR_THEMES.sparkles,
    SECTOR_THEMES.landmark,
    SECTOR_THEMES.shield,
    SECTOR_THEMES.leaf
  ];
  function sectorStyleAttr(sector) {
    var th = sectorTheme(sector);
    return '--sec-bg:' + th.bg + ';--sec-bg-dark:' + (th.bgDark || 'rgba(147, 164, 255, 0.18)') + ';--sec-ink:' + th.ink + ';--sec-ink-dark:' + (th.inkDark || '#93a4ff');
  }
  function sectorBadgeHtml(sector, labelText, extraClass, iconSize) {
    var full = sector || 'Startup';
    var txt = labelText || full;
    return '<span class="vn-sector-tag' + (extraClass ? ' ' + extraClass : '') + '" style="' + sectorStyleAttr(full) + '" title="' + esc(full) + '">' +
      sectorIconSvg(full, iconSize || 12) +
      '<span class="vn-sector-tag-txt">' + esc(txt) + '</span>' +
    '</span>';
  }
  function sectorIconBadgeHtml(sector, iconSize, extraClass) {
    var full = sector || 'Startup';
    return '<span class="vn-sector-tag is-icon' + (extraClass ? ' ' + extraClass : '') + '" style="' + sectorStyleAttr(full) + '" title="' + esc(full) + '">' +
      sectorIconSvg(full, iconSize || 12) +
    '</span>';
  }

  function el(id) { return document.getElementById(id); }
  function text(id, value) { var n = el(id); if (n) n.textContent = value; }
  function esc(str) {
    return String(str == null ? '' : str)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function hostname(url) {
    try { return new URL(url).hostname.replace(/^www\./, ''); } catch (_) { return ''; }
  }
  function isHomeFeedPage() {
    return (location.pathname === '/' || location.pathname === '/news') && !!el('feed-intro');
  }
  function isCompactViewport() {
    return !!(window.matchMedia && window.matchMedia('(max-width: 1099px)').matches);
  }
  function savedView() {
    try {
      var v = JSON.parse(localStorage.getItem(viewKey));
      return v && typeof v === 'object' ? v : {};
    } catch (_) { return {}; }
  }
  function saveView() {
    try {
      var strip = el('venture-strip');
      localStorage.setItem(viewKey, JSON.stringify({
        range: state.range,
        groupBy: state.groupBy,
        feedMode: state.feedMode,
        collapsed: strip ? strip.classList.contains('is-collapsed') : false
      }));
    } catch (_) {}
  }
  function readWatchlist() {
    try {
      var list = JSON.parse(localStorage.getItem(watchKey));
      return Array.isArray(list) ? list.filter(function (s) { return typeof s === 'string' && s; }).slice(0, 16) : [];
    } catch (_) { return []; }
  }
  function saveWatchlist(list) {
    try { localStorage.setItem(watchKey, JSON.stringify(list.slice(0, 16))); } catch (_) {}
  }
  function isWatched(slug) { return readWatchlist().indexOf(slug) >= 0; }
  function toggleWatch(slug, name) {
    var list = readWatchlist(), idx = list.indexOf(slug);
    if (idx >= 0) list.splice(idx, 1);
    else list.unshift(slug);
    saveWatchlist(list);
    if (state.groupBy === 'watchlist' && !list.length) {
      state.groupBy = 'stage';
      state.activeGroup = null;
      state.focusedRound = null;
    }
    renderWatchBar();
    updateWatchButtons();
    if (state.groupBy === 'watchlist' && state.payload) {
      if (state.focusedRound && state.focusedRound.companySlug === slug && idx >= 0) state.focusedRound = null;
      updateRadarControls(state.payload);
      drawFundingGraph(state.payload, false);
    }
    if (state.feedMode === 'funding' && state.allRoundsCache) renderFundingFeed();
  }
  function updateWatchButtons() {
    var list = readWatchlist();
    document.querySelectorAll('[data-watch-slug]').forEach(function (btn) {
      var on = list.indexOf(btn.dataset.watchSlug) >= 0;
      btn.classList.toggle('is-pinned', on);
      if (btn.dataset.watchStyle === 'pill') btn.innerHTML = on ? (LUCIDE_STAR_FILLED + '<span>Watching</span>') : (LUCIDE_STAR + '<span>Watch</span>');
      else btn.innerHTML = on ? LUCIDE_STAR_FILLED : LUCIDE_STAR;
    });
  }

  function formatShortDate(iso) {
    if (!iso) return '';
    var parts = String(iso).slice(0, 10).split('-');
    if (parts.length !== 3) return iso;
    var months = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
    var m = parseInt(parts[1], 10) - 1, d = parseInt(parts[2], 10);
    return (months[m] || parts[1]) + ' ' + d;
  }
  function formatRelativeAge(epochOrIso) {
    if (!epochOrIso) return '';
    var ts = typeof epochOrIso === 'number'
      ? epochOrIso
      : (/^\d+$/.test(String(epochOrIso)) ? Number(epochOrIso) : Math.floor(Date.parse(String(epochOrIso)) / 1000));
    if (!isFinite(ts) || ts <= 0) return '';
    var diff = Math.max(0, Math.floor(Date.now() / 1000) - ts);
    if (diff < 3600) return Math.max(1, Math.floor(diff / 60)) + 'm';
    if (diff < 86400) return Math.floor(diff / 3600) + 'h';
    var days = Math.floor(diff / 86400);
    if (days < 14) return days + 'd';
    if (days < 60) return Math.floor(days / 7) + 'w';
    if (days < 365) return Math.floor(days / 30) + 'mo';
    return Math.floor(days / 365) + 'y';
  }
  function formatAmount(usd, fallback) {
    if (fallback && fallback !== 'Undisclosed') return fallback;
    if (!usd || !isFinite(usd) || usd <= 0) return 'Undisclosed';
    if (usd >= 1e9) return '$' + (usd / 1e9).toFixed(usd >= 1e10 ? 1 : 2).replace(/\.0+$/, '').replace(/(\.\d)0$/, '$1') + 'B';
    if (usd >= 1e6) return '$' + (usd / 1e6).toFixed(usd >= 1e7 ? 0 : 1).replace(/\.0$/, '') + 'M';
    if (usd >= 1e3) return '$' + Math.round(usd / 1e3) + 'K';
    return '$' + Math.round(usd);
  }
  function stageMeta(group) {
    return STAGE_META[group] || STAGE_META.growth;
  }
  function faviconImgHtml(url, name, sizeClass) {
    var letter = esc((name || '?').trim().charAt(0).toUpperCase());
    var cls = 'vn-logo' + (sizeClass ? ' ' + sizeClass : '');
    var img = url ? '<img src="' + esc(url) + '" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.style.display=\'none\'">' : '';
    return '<span class="' + cls + '" aria-hidden="true"><span class="vn-logo-fallback">' + letter + '</span>' + img + '</span>';
  }

  function isDarkTheme() {
    return document.documentElement.getAttribute('data-theme') === 'dark';
  }
  var THEME_ICONS = {
    moon: '<svg class="theme-ico" viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>',
    sun: '<svg class="theme-ico" viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg>'
  };
  function updateThemeToggle(btn) {
    if (!btn) btn = el('theme-toggle');
    if (!btn) return;
    var dark = isDarkTheme();
    btn.innerHTML = dark ? THEME_ICONS.sun : THEME_ICONS.moon;
    btn.setAttribute('aria-pressed', dark ? 'true' : 'false');
    btn.setAttribute('aria-label', dark ? 'Switch to light mode' : 'Switch to night mode');
    btn.title = dark ? 'Switch to light mode' : 'Switch to night mode';
  }
  function setTheme(dark) {
    if (dark) document.documentElement.setAttribute('data-theme', 'dark');
    else document.documentElement.removeAttribute('data-theme');
    try { localStorage.setItem(themeStorageKey, dark ? 'dark' : 'light'); } catch (_) {}
    updateThemeToggle();
  }

  var NAV_ICONS = {
    home: '<svg class="topbar-ico" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><polyline points="9 22 9 12 15 12 15 22"/></svg>',
    portfolios: '<svg class="topbar-ico" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M16 20V4a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/><rect width="20" height="14" x="2" y="6" rx="2"/></svg>',
    new: '<svg class="topbar-ico" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>',
    threads: '<svg class="topbar-ico" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 9a2 2 0 0 1-2 2H6l-4 4V4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2z"/><path d="M18 9h2a2 2 0 0 1 2 2v11l-4-4h-6a2 2 0 0 1-2-2v-1"/></svg>',
    chat: '<svg class="topbar-ico" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/></svg>',
    submit: '<svg class="topbar-ico" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"/><path d="M12 5v14"/></svg>'
  };
  var NAV_LABELS = { home: 'Home', portfolios: 'Portfolios', new: 'New', threads: 'Threads', chat: 'Chat', submit: 'Submit' };
  function setupTopBar() {
    var headerRow = document.querySelector('#hnmain .hn-header-row');
    if (!headerRow || document.querySelector('.trader-topbar')) return;
    var bar = document.createElement('header'); bar.className = 'trader-topbar';
    var inner = document.createElement('div'); inner.className = 'trader-topbar-inner';
    var left = document.createElement('div'); left.className = 'trader-topbar-left';
    var navWrap = document.createElement('nav'); navWrap.className = 'trader-topbar-links';
    navWrap.setAttribute('aria-label', 'Primary navigation');
    var logoLink = headerRow.querySelector('td:first-child a');
    var brandSpan = headerRow.querySelector('.hn-brand-cell .pagetop');
    var accountSpan = headerRow.querySelector('.hn-account-cell .pagetop');
    if (logoLink) left.appendChild(logoLink);
    var path = (window.location && window.location.pathname || '/').replace(/\/+$/, '') || '/';
    var rawLinks = [];
    if (brandSpan) {
      var hnName = brandSpan.querySelector('.hnname');
      if (hnName) left.appendChild(hnName);
      var anchors = brandSpan.querySelectorAll('a');
      for (var i = 0; i < anchors.length; i++) rawLinks.push(anchors[i]);
    } else {
      var fb = document.createElement('b'); fb.className = 'hnname';
      var fa = document.createElement('a'); fa.href = '/'; fa.textContent = 'Venture News';
      fb.appendChild(fa); left.appendChild(fb);
      [['Home', '/'], ['Portfolios', '/portfolios'], ['Chat', 'chat'], ['Submit', 'submit']].forEach(function (pair) {
        var a = document.createElement('a'); a.href = pair[1]; a.textContent = pair[0];
        rawLinks.push(a);
      });
    }
    rawLinks.forEach(function (a) {
      var key = (a.textContent || '').trim().toLowerCase();
      var href = a.getAttribute('href') || '';
      var isTopSel = !!(a.parentNode && a.parentNode.classList && a.parentNode.classList.contains('topsel'));
      var isActive = isTopSel
        || (key === 'home' && (path === '/' || path === '/news'))
        || (key === 'new' && path === '/newest')
        || (key === 'portfolios' && (path === '/portfolios' || path === '/investors' || path.indexOf('/investor/') === 0))
        || (key === 'chat' && path === '/chat')
        || (key === 'submit' && (path === '/submit' || path === '/submitlink'))
        || (key === 'threads' && path === '/threads');
      var link = document.createElement('a');
      link.href = href;
      var safeKey = key.replace(/[^a-z0-9]+/g, '-');
      link.className = 'topbar-nav-link' + (safeKey ? ' is-' + safeKey : '') + (isActive ? ' is-active' : '');
      if (isActive) link.setAttribute('aria-current', 'page');
      var labelText = NAV_LABELS[key] || a.textContent.trim();
      link.setAttribute('aria-label', labelText);
      link.setAttribute('title', labelText);
      var icon = NAV_ICONS[key] || '';
      link.innerHTML = icon + '<span>' + labelText.replace(/</g, '&lt;') + '</span>';
      navWrap.appendChild(link);
    });
    var themeBtn = document.createElement('button');
    themeBtn.id = 'theme-toggle';
    themeBtn.type = 'button';
    themeBtn.className = 'theme-toggle-btn';
    updateThemeToggle(themeBtn);
    themeBtn.addEventListener('click', function () { setTheme(!isDarkTheme()); });
    left.appendChild(themeBtn);
    left.appendChild(navWrap);
    inner.appendChild(left);
    var right = document.createElement('div'); right.className = 'trader-topbar-right';
    var isSignedIn = Boolean(accountSpan && accountSpan.querySelector('#me'));
    function sisterHref(u) {
      return isSignedIn ? ('https://allthenews.fyi/go?to=' + encodeURIComponent(u + '/')) : u;
    }
    var sisterLink = document.createElement('a');
    sisterLink.href = sisterHref('https://tradernews.fyi');
    sisterLink.className = 'topbar-sister-link is-trader';
    sisterLink.innerHTML = '<span>Trader News</span><svg class="topbar-sister-ico" viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 17 17 7"/><path d="M7 7h10v10"/></svg>';
    right.appendChild(sisterLink);
    var mlLink = document.createElement('a');
    mlLink.href = sisterHref('https://mlnews.fyi');
    mlLink.className = 'topbar-sister-link is-ml';
    mlLink.innerHTML = '<span>ML News</span><svg class="topbar-sister-ico" viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 17 17 7"/><path d="M7 7h10v10"/></svg>';
    right.appendChild(mlLink);
    var f1Link = document.createElement('a');
    f1Link.href = sisterHref('https://f1news.fyi');
    f1Link.className = 'topbar-sister-link is-f1';
    f1Link.innerHTML = '<span>F1 News</span><svg class="topbar-sister-ico" viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 17 17 7"/><path d="M7 7h10v10"/></svg>';
    right.appendChild(f1Link);
    var polLink = document.createElement('a');
    polLink.href = sisterHref('https://politicalnews.fyi');
    polLink.className = 'topbar-sister-link is-political';
    polLink.innerHTML = '<span>Political News</span><svg class="topbar-sister-ico" viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 17 17 7"/><path d="M7 7h10v10"/></svg>';
    right.appendChild(polLink);
    if (accountSpan) {
      var acctWrap = document.createElement('div'); acctWrap.className = 'trader-topbar-account';
      var meLink = accountSpan.querySelector('#me');
      var karmaEl = accountSpan.querySelector('#karma');
      var logoutLink = accountSpan.querySelector('#logout');
      var loginLink = accountSpan.querySelector('#login') || accountSpan.querySelector('a[href^="login"]');
      if (meLink) {
        var userPill = document.createElement('a');
        userPill.href = meLink.getAttribute('href') || '#';
        userPill.id = 'me';
        userPill.className = 'topbar-user-pill';
        var initial = (meLink.textContent || 'U').trim().charAt(0).toUpperCase();
        var karmaTxt = karmaEl ? karmaEl.textContent.trim() : '';
        userPill.innerHTML = '<span class="topbar-user-avatar">' + initial + '</span><span class="topbar-user-name">'
          + (meLink.textContent || '').trim().replace(/</g, '&lt;') + '</span>'
          + (karmaTxt ? '<span id="karma" class="topbar-user-karma">' + karmaTxt.replace(/</g, '&lt;') + '</span>' : '');
        acctWrap.appendChild(userPill);
        if (logoutLink) {
          var out = document.createElement('a');
          out.href = logoutLink.getAttribute('href') || 'logout';
          out.id = 'logout';
          out.className = 'topbar-auth-btn is-logout';
          out.textContent = 'Sign out';
          acctWrap.appendChild(out);
        }
      } else if (loginLink) {
        var sin = document.createElement('a');
        sin.href = loginLink.getAttribute('href') || 'login';
        sin.id = 'login';
        sin.className = 'topbar-auth-btn is-login' + (path === '/login' ? ' is-active' : '');
        sin.textContent = 'Sign in';
        acctWrap.appendChild(sin);
      } else {
        while (accountSpan.firstChild) acctWrap.appendChild(accountSpan.firstChild);
      }
      right.appendChild(acctWrap);
    }
    inner.appendChild(right);
    bar.appendChild(inner);
    document.body.insertBefore(bar, document.body.firstChild);
    document.body.classList.add('has-trader-topbar');
  }

  function setupVentureLayout() {
    var main = el('hnmain'), strip = el('venture-strip');
    setupTopBar();
    if (!main || !strip || !main.parentNode) return;
    var layout = document.createElement('div'), newsPane = document.createElement('main'), sidePane = document.createElement('aside');
    layout.className = 'trader-layout'; newsPane.className = 'trader-news-pane'; sidePane.className = 'trader-market-pane';
    main.parentNode.insertBefore(layout, main);
    layout.appendChild(newsPane); layout.appendChild(sidePane);
    newsPane.appendChild(main); sidePane.appendChild(strip);
    var sidebarAd = el('sponsor-sidebar');
    if (sidebarAd) sidePane.appendChild(sidebarAd);
    if (!isHomeFeedPage()) return;
    var feedCell = document.querySelector('#bigbox > td');
    if (!feedCell) return;
    var panel = document.createElement('section');
    panel.id = 'venture-feed-panel';
    panel.className = 'company-articles';
    panel.setAttribute('aria-live', 'polite');
    var intro = el('feed-intro');
    if (intro && intro.parentNode === feedCell) feedCell.insertBefore(panel, intro.nextSibling);
    else feedCell.insertBefore(panel, feedCell.firstChild);
  }

  function setSlim(slim, persist) {
    var layout = document.querySelector('.trader-layout');
    var btn = el('venture-slim');
    var on = !!slim && window.innerWidth >= 1100;
    if (on && layout && layout.classList.contains('is-market-expanded')) {
      setExpanded(false, { pushHistory: true });
    }
    if (layout) layout.classList.toggle('is-market-slim', on);
    if (btn) {
      btn.classList.toggle('is-active', on);
      var iN = btn.querySelector('.vn-slim-ico-narrow');
      var iW = btn.querySelector('.vn-slim-ico-wide');
      if (iN) iN.classList.toggle('noshow', on);
      if (iW) iW.classList.toggle('noshow', !on);
      btn.title = on ? 'Default split width' : 'Narrow sidebar (wider article feed)';
      btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    }
    if (persist) {
      try { localStorage.setItem('venture-news.pane-slim.v1', on ? '1' : '0'); } catch (_) {}
    }
    if (state.payload) {
      window.requestAnimationFrame(function () { drawFundingGraph(state.payload, false); });
    }
  }

  function setExpanded(expanded, opts) {
    var layout = document.querySelector('.trader-layout');
    var btn = el('venture-expand');
    var on = !!expanded && window.innerWidth >= 1100;
    if (on) {
      var strip = el('venture-strip');
      if (strip && strip.classList.contains('is-collapsed')) setCollapsed(false, false);
      if (layout) layout.classList.remove('is-market-slim');
      var sBtn = el('venture-slim');
      if (sBtn) { sBtn.classList.remove('is-active'); sBtn.setAttribute('aria-pressed', 'false'); }
    } else if (layout) {
      var wantSlim = false;
      try { wantSlim = localStorage.getItem('venture-news.pane-slim.v1') === '1'; } catch (_) {}
      layout.classList.toggle('is-market-slim', wantSlim && window.innerWidth >= 1100);
      var sBtn2 = el('venture-slim');
      if (sBtn2) {
        sBtn2.classList.toggle('is-active', wantSlim);
        sBtn2.setAttribute('aria-pressed', wantSlim ? 'true' : 'false');
      }
    }
    if (layout) layout.classList.toggle('is-market-expanded', on);
    if (btn) {
      btn.classList.toggle('is-active', on);
      var icoOpen = btn.querySelector('.vn-fs-ico-open');
      var icoClose = btn.querySelector('.vn-fs-ico-close');
      if (icoOpen) icoOpen.classList.toggle('noshow', on);
      if (icoClose) icoClose.classList.toggle('noshow', !on);
      btn.title = on ? 'Exit full screen (Esc)' : 'Full screen';
      btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    }
    if (opts && opts.pushHistory) syncUrlState('push');
    if (state.payload) {
      window.requestAnimationFrame(function () {
        drawFundingGraph(state.payload, false);
      });
    }
  }

  function setCollapsed(collapsed, persist) {
    var strip = el('venture-strip'); if (!strip) return;
    var on = !!collapsed;
    if (on) {
      var layout0 = document.querySelector('.trader-layout');
      if (layout0 && layout0.classList.contains('is-market-expanded')) setExpanded(false);
    }
    strip.classList.toggle('is-collapsed', on);
    var layout = document.querySelector('.trader-layout');
    if (layout) layout.classList.toggle('is-market-collapsed', on);
    var toggle = el('venture-toggle');
    if (toggle) {
      var lbl = toggle.querySelector('.vn-toggle-label');
      var icoUp = toggle.querySelector('.vn-toggle-ico-up');
      var icoDown = toggle.querySelector('.vn-toggle-ico-down');
      if (lbl) lbl.textContent = on ? 'Show' : 'Hide';
      else toggle.textContent = on ? 'Show' : 'Hide';
      if (icoUp) icoUp.classList.toggle('noshow', on);
      if (icoDown) icoDown.classList.toggle('noshow', !on);
      toggle.title = on ? 'Show funding rounds' : 'Hide funding rounds';
      toggle.setAttribute('aria-expanded', on ? 'false' : 'true');
    }
    if (persist) saveView();
  }

  function fetchRounds(range, offset, stage, query) {
    var url = '/venture-rounds?range=' + encodeURIComponent(range) +
      '&offset=' + encodeURIComponent(offset) +
      '&stage=' + encodeURIComponent(stage || 'all') +
      '&q=' + encodeURIComponent(query || '');
    return fetch(url, { credentials: 'same-origin' }).then(function (r) {
      if (!r.ok) throw Error('HTTP ' + r.status);
      return r.json();
    });
  }

  function fetchCompanyDossier(slug) {
    return fetch('/venture-company?slug=' + encodeURIComponent(slug), { credentials: 'same-origin' }).then(function (r) {
      if (!r.ok) throw Error('HTTP ' + r.status);
      return r.json();
    });
  }

  function fetchAllRoundsCache() {
    if (state.allRoundsCache) return Promise.resolve(state.allRoundsCache);
    return fetchRounds('all', 0, 'all', '').then(function (data) {
      state.allRoundsCache = data.rounds || [];
      renderWatchBar();
      renderMobilePreview(state.allRoundsCache.slice(0, 12));
      enhanceAllFeedRows();
      if (state.groupBy === 'watchlist') drawFundingGraph(state.payload || { rounds: [] }, false);
      return state.allRoundsCache;
    });
  }

  function matchRoundForRow(titleText, href) {
    var rounds = state.allRoundsCache || [];
    var hrefLow = (href || '').toLowerCase();
    var titleLow = (titleText || '').toLowerCase();
    for (var i = 0; i < rounds.length; i++) {
      var r = rounds[i];
      var links = r.newsLinks || [];
      for (var j = 0; j < links.length; j++) {
        if (links[j].url && links[j].url.toLowerCase() === hrefLow) return r;
      }
      if (r.company.website && r.company.website.toLowerCase() === hrefLow) return r;
    }
    for (var k = 0; k < rounds.length; k++) {
      var rk = rounds[k];
      var cname = (rk.company.name || '').trim().toLowerCase();
      if (cname.length >= 3) {
        var re = new RegExp('(^|[^a-z0-9])' + cname.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '($|[^a-z0-9])');
        if (re.test(titleLow)) return rk;
      }
    }
    return null;
  }

  function compactStageText(stage) {
    if (!stage) return '';
    return String(stage)
      .replace(/^Series\s+/i, 'Ser ')
      .replace(/^Growth\s+Equity$/i, 'Growth');
  }
  function feedFaviconHtml(url, name) {
    var letter = esc((name || 'V').trim().charAt(0).toUpperCase());
    var img = url ? '<img src="' + esc(url) + '" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.style.display=\'none\'">' : '';
    return '<span class="feed-fav" aria-hidden="true"><span class="feed-fav-fb">' + letter + '</span>' + img + '</span>';
  }
  var LUCIDE_TRIANGLE_SVG = '<svg class="feed-stub-ico" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13.73 4a2 2 0 0 0-3.46 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/></svg>';
  var LUCIDE_ARROW_UP_RIGHT = '<svg class="vn-act-ico" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 17 17 7"/><path d="M7 7h10v10"/></svg>';
  var LUCIDE_ARROW_RIGHT = '<svg class="vn-act-ico" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg>';
  var LUCIDE_CHEV_DOWN = '<svg class="vn-act-ico" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';
  var LUCIDE_CHEV_UP = '<svg class="vn-act-ico" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m18 15-6-6-6 6"/></svg>';
  var LUCIDE_STAR = '<svg class="vn-act-ico" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>';
  var LUCIDE_STAR_FILLED = '<svg class="vn-act-ico" width="12" height="12" viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>';
  var mobileFeedReturn = null;

  /* Enrich funding rows on the main "All" feed with company favicons, stage pills, sector, Website ↗ & On radar → */
  function enhanceAllFeedRows() {
    var rounds = state.allRoundsCache || [];
    if (!rounds.length) return;
    document.querySelectorAll('tr.athing').forEach(function (tr) {
      if (tr.dataset.vnEnhanced === '1') return;
      var pill = tr.querySelector('.vn-feed-pill.is-funding');
      var link = tr.querySelector('.titleline > a');
      if (!pill || !link) return;
      var round = matchRoundForRow(link.textContent, link.getAttribute('href'));
      if (!round) return;
      tr.dataset.vnEnhanced = '1';
      var sm = stageMeta(round.stageGroup);
      var fullLabel = round.amountDisplay + ' · ' + round.stage;
      var compactLabel = fullLabel.length > 13 ? (round.amountDisplay + ' · ' + compactStageText(round.stage)) : fullLabel;
      pill.textContent = compactLabel;
      pill.title = fullLabel + ' — click to filter by stage';
      pill.classList.add('is-stage-colored', 'is-clickable');
      pill.dataset.ufStage = round.stageGroup;
      delete pill.dataset.ufBoard;
      pill.style.setProperty('--st-bg', sm.bg);
      pill.style.setProperty('--st-bg-dark', sm.bgDark);
      pill.style.setProperty('--st-ink', sm.ink);
      pill.style.setProperty('--st-ink-dark', sm.inkDark);

      // Update separated meta-col sector sub-label as a clickable sector filter
      var metaSub = tr.querySelector('.feed-meta-sub');
      if (metaSub && round.company.sector) {
        var secBtn = document.createElement('button');
        secBtn.type = 'button';
        secBtn.className = 'feed-meta-sub is-clickable';
        secBtn.dataset.ufSector = round.company.sector;
        secBtn.textContent = shortSectorLabel(round.company.sector);
        secBtn.title = 'Filter by ' + round.company.sector;
        metaSub.replaceWith(secBtn);
      }

      // Add subtle right-aligned location filter in the metadata column
      var metaCol = tr.querySelector('.feed-meta-col');
      var rRegion = (round.company && (round.company.region || inferGeoRegion(round.company.hq))) || '';
      var geoLabel = (round.company && round.company.hq) || rRegion;
      if (metaCol && geoLabel && rRegion && !metaCol.querySelector('.feed-meta-geo')) {
        var geoBtn = document.createElement('button');
        geoBtn.type = 'button';
        geoBtn.className = 'feed-meta-geo';
        geoBtn.dataset.ufGeo = rRegion;
        geoBtn.title = 'Filter by region: ' + rRegion;
        geoBtn.textContent = '📍 ' + geoLabel;
        metaCol.appendChild(geoBtn);
      }

      // Swap favicon to the company's own favicon if available
      var favImg = tr.querySelector('.vn-row-fav img');
      var favFb = tr.querySelector('.vn-row-fav .vn-logo-fallback');
      if (round.company.faviconUrl && favImg) {
        favImg.style.display = '';
        favImg.src = round.company.faviconUrl;
      }
      if (favFb && round.company.name) favFb.textContent = round.company.name.charAt(0).toUpperCase();

      // Add Website ↗ + On radar → into footer, suppressing duplicate bare domain
      var subline = tr.querySelector('.feed-foot') || (tr.nextElementSibling && tr.nextElementSibling.querySelector('.subline'));
      if (subline && !subline.querySelector('.vn-inline-actions')) {
        var domEl = subline.querySelector('.feed-foot-domain');
        var domDot = subline.querySelector('.feed-foot-domain-dot');
        var rowDom = domEl ? (domEl.dataset.domain || domEl.textContent || '').trim().toLowerCase() : '';
        var coDom = (round.company.domain || hostname(round.company.website) || '').trim().toLowerCase();
        if (round.company.website && rowDom && coDom && rowDom === coDom) {
          if (domEl) domEl.style.display = 'none';
          if (domDot) domDot.style.display = 'none';
        }
        var wrap = document.createElement('span');
        wrap.className = 'vn-inline-actions';
        var html = '';
        if (round.company.website) {
          html += '<a class="vn-sub-link" href="' + esc(round.company.website) + '" target="_blank" rel="noopener"><span>Visit ' + esc(round.company.domain || 'site') + '</span>' + LUCIDE_ARROW_UP_RIGHT + '</a>';
        }
        var press = round.newsLinks && round.newsLinks[0];
        if (press && press.url && press.url !== link.getAttribute('href')) {
          html += '<a class="vn-sub-link" href="' + esc(press.url) + '" target="_blank" rel="noopener"><span>' + esc(press.source || 'Funding info') + '</span>' + LUCIDE_ARROW_UP_RIGHT + '</a>';
        }
        html += '<button type="button" class="vn-sub-radar-btn"><span>On radar</span>' + LUCIDE_ARROW_RIGHT + '</button>';
        wrap.innerHTML = html;
        var radarBtn = wrap.querySelector('.vn-sub-radar-btn');
        if (radarBtn) radarBtn.addEventListener('click', function () { focusRoundInRadar(round, tr); });
        subline.appendChild(wrap);
        applyVisitedClasses(wrap);
      }
    });
  }

  function returnToMobileFeed() {
    if (!mobileFeedReturn || !isCompactViewport()) return false;
    var saved = mobileFeedReturn;
    mobileFeedReturn = null;
    state.focusedRound = null;
    state.focusedHistory = null;
    state.activeGroup = null;
    setCollapsed(true, false);
    window.requestAnimationFrame(function () {
      if (saved.el && document.body.contains(saved.el)) {
        saved.el.scrollIntoView({ behavior: 'auto', block: 'center' });
        saved.el.classList.add('vn-return-flash');
        window.setTimeout(function () { saved.el.classList.remove('vn-return-flash'); }, 1200);
      } else {
        window.scrollTo(0, saved.scrollY || 0);
      }
    });
    return true;
  }

  function focusRoundInRadar(r, originEl) {
    if (!r) return;
    if (isCompactViewport()) {
      mobileFeedReturn = {
        el: originEl || null,
        scrollY: window.scrollY || window.pageYOffset || 0
      };
    } else {
      mobileFeedReturn = null;
      setCollapsed(false, false);
    }
    var sm = stageMeta(r.stageGroup);
    state.groupBy = 'stage';
    state.activeGroup = { kind: 'stage', key: r.stageGroup, label: sm.label };
    state.selectedRoundId = r.id;
    state.selectedSlug = r.companySlug;
    var inCur = state.payload && (state.payload.rounds || []).some(function (x) { return x.id === r.id; });
    if (inCur) {
      updateRadarControls(state.payload);
      popIntoCompany(r, null, null, sm.color, true);
      if (isCompactViewport()) {
        setCollapsed(false, true);
        var st = el('venture-strip'); if (st) st.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    } else {
      state.range = '3mo'; state.offset = 0; state.query = '';
      var searchEl = el('venture-search'); if (searchEl) searchEl.value = '';
      state.focusedRound = r;
      syncUrlState('push');
      loadRadarWindow(true);
      if (isCompactViewport()) {
        setCollapsed(false, true);
        var st2 = el('venture-strip'); if (st2) st2.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    }
  }

  var VN_URL_VOTE_KEY = 'venture-news.url-votes.v1';
  var VN_ID_VOTE_KEY = 'venture-news.anon-votes.v1';
  function readVnVotes(key) {
    try {
      var raw = JSON.parse(localStorage.getItem(key) || '{}');
      return raw && typeof raw === 'object' ? raw : {};
    } catch (_) { return {}; }
  }
  function writeVnVotes(key, map) {
    try { localStorage.setItem(key, JSON.stringify(map)); } catch (_) {}
  }
  function formatCommentsLabel(n) {
    n = Number(n) || 0;
    if (n <= 0) return 'comments';
    return n === 1 ? '1 comment' : (n + ' comments');
  }
  function upvoteControlHtml(opts) {
    opts = opts || {};
    var storyId = opts.id || null;
    var url = opts.url || '';
    var urlKey = url.toLowerCase();
    var idMap = readVnVotes(VN_ID_VOTE_KEY);
    var urlMap = readVnVotes(VN_URL_VOTE_KEY);
    if (!storyId && urlMap[urlKey] && urlMap[urlKey].id) storyId = urlMap[urlKey].id;
    var voted = opts.voted === true || (storyId && !!idMap[String(storyId)]) || !!(urlMap[urlKey] && urlMap[urlKey].voted);
    var score = (typeof opts.score === 'number' && isFinite(opts.score)) ? opts.score : 1;
    if (urlMap[urlKey] && typeof urlMap[urlKey].score === 'number' && urlMap[urlKey].score > score) {
      score = urlMap[urlKey].score;
    }
    var href = storyId ? ('/vote?id=' + encodeURIComponent(storyId) + '&how=' + (voted ? 'un' : 'up')) : '#vote';
    return '<a class="vote-btn feed-stub' + (voted ? ' is-voted' : '') + '"' +
      ' data-vn-vote-id="' + esc(storyId || '') + '"' +
      ' data-vn-vote-url="' + esc(url) + '"' +
      ' data-vn-vote-title="' + esc(opts.title || '') + '"' +
      ' data-vn-vote-source="' + esc(opts.source || '') + '"' +
      ' data-vn-vote-tags="' + esc((opts.tags || []).join(',')) + '"' +
      ' href="' + href + '" title="' + (voted ? 'Remove upvote' : 'Upvote') + '" aria-label="' + (voted ? 'Remove upvote' : 'Upvote') + '">' +
      LUCIDE_TRIANGLE_SVG + '<span class="score feed-vote-count">' + score + '</span></a>';
  }

  function wireUnifiedVotes(container) {
    container.querySelectorAll('.feed-stub[data-vn-vote-url]').forEach(function (a) {
      a.addEventListener('click', function (ev) {
        ev.preventDefault();
        var id = a.dataset.vnVoteId || '';
        var url = a.dataset.vnVoteUrl || '';
        var urlKey = url.toLowerCase();
        var isVoted = a.classList.contains('is-voted');
        var how = isVoted ? 'un' : 'up';
        var cnt = a.querySelector('.feed-vote-count');
        var curScore = cnt ? parseInt(cnt.textContent, 10) : 1;
        if (isNaN(curScore)) curScore = 1;
        var nextScore = Math.max(0, curScore + (how === 'up' ? 1 : -1));
        a.classList.toggle('is-voted', how === 'up');
        a.title = how === 'up' ? 'Remove upvote' : 'Upvote';
        if (cnt) cnt.textContent = String(nextScore);

        var reqUrl = id
          ? ('/vote?id=' + encodeURIComponent(id) + '&how=' + how + '&js=t')
          : ('/vote-url?url=' + encodeURIComponent(url) +
             '&title=' + encodeURIComponent(a.dataset.vnVoteTitle || '') +
             '&source=' + encodeURIComponent(a.dataset.vnVoteSource || '') +
             '&tags=' + encodeURIComponent(a.dataset.vnVoteTags || '') +
             '&how=' + how);

        fetch(reqUrl, {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
          body: 'js=t'
        })
          .then(function (r) { return r.ok ? r.json().catch(function () { return null; }) : null; })
          .then(function (data) {
            if (data && data.ok) {
              if (data.id) {
                id = String(data.id);
                a.dataset.vnVoteId = id;
                var card = a.closest('.feed-card');
                var foot = card && card.querySelector('.feed-foot');
                if (foot && !foot.querySelector('.feed-foot-link')) {
                  var dot = document.createElement('span'); dot.className = 'feed-dot'; dot.textContent = ' · ';
                  var cLink = document.createElement('a'); cLink.className = 'feed-foot-link'; cLink.href = '/item?id=' + encodeURIComponent(id); cLink.textContent = 'comments';
                  var insertBefore = foot.querySelector('.vn-sub-link, .vn-sub-radar-btn');
                  if (insertBefore && insertBefore.previousSibling && insertBefore.previousSibling.classList && insertBefore.previousSibling.classList.contains('feed-dot')) {
                    foot.insertBefore(dot, insertBefore.previousSibling);
                    foot.insertBefore(cLink, insertBefore.previousSibling);
                  } else {
                    foot.appendChild(dot);
                    foot.appendChild(cLink);
                  }
                }
              }
              if (cnt && typeof data.score === 'number') {
                cnt.textContent = String(data.score);
                nextScore = data.score;
              }
              var uMap = readVnVotes(VN_URL_VOTE_KEY);
              if (how === 'up') uMap[urlKey] = { voted: true, id: id || null, score: nextScore, at: Date.now() };
              else delete uMap[urlKey];
              writeVnVotes(VN_URL_VOTE_KEY, uMap);
              if (id) {
                var iMap = readVnVotes(VN_ID_VOTE_KEY);
                if (how === 'up') iMap[id] = { voted: true, score: nextScore, at: Date.now() };
                else delete iMap[id];
                writeVnVotes(VN_ID_VOTE_KEY, iMap);
              }
            }
          }).catch(function () {});
      });
    });
  }

  var boardCaches = {};
  function fetchBoardCache(only) {
    if (boardCaches[only]) return Promise.resolve(boardCaches[only]);
    return fetch('/articles.json?only=' + encodeURIComponent(only) + '&limit=500', { credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw Error('HTTP ' + r.status); return r.json(); })
      .then(function (data) {
        boardCaches[only] = Array.isArray(data.articles) ? data.articles : [];
        if (only === 'opinion') state.opinionsCache = boardCaches[only];
        return boardCaches[only];
      });
  }
  function fetchOpinionsCache() {
    return fetchBoardCache('opinion');
  }

  function watchedRoundsList() {
    var pins = readWatchlist();
    var lookup = {};
    (state.allRoundsCache || []).concat((state.payload && state.payload.rounds) || []).forEach(function (r) {
      if (!lookup[r.companySlug]) lookup[r.companySlug] = r;
    });
    var list = pins.map(function (slug) { return lookup[slug]; }).filter(Boolean);
    var q = (state.query || '').trim().toLowerCase();
    if (q) {
      list = list.filter(function (r) {
        var hay = (r.company.name + ' ' + r.company.description + ' ' + r.company.sector + ' ' + r.stage + ' ' + (r.investors || []).join(' ')).toLowerCase();
        return hay.indexOf(q) >= 0;
      });
    }
    return list;
  }

  function openWatchlistTab() {
    state.groupBy = 'watchlist';
    state.activeGroup = null;
    state.focusedRound = null;
    state.focusedHistory = null;
    saveView();
    syncUrlState('push');
    renderWatchBar();
    if (state.payload) {
      updateRadarControls(state.payload);
      drawFundingGraph(state.payload, true);
    }
  }

  function renderWatchBar() {
    var tab = el('venture-tab-watchlist');
    var pins = readWatchlist();
    if (tab) {
      tab.classList.toggle('noshow', !pins.length);
      tab.title = 'Watchlist (' + pins.length + ')';
      tab.setAttribute('aria-label', 'Watchlist (' + pins.length + ')');
      tab.classList.toggle('is-selected', state.groupBy === 'watchlist');
    }
  }

  function renderMobilePreview(rounds) {
    var rail = el('venture-preview-rail'); if (!rail) return;
    rail.innerHTML = '';
    (rounds || []).slice(0, 12).forEach(function (r) {
      var sm = stageMeta(r.stageGroup);
      var btn = document.createElement('button');
      btn.type = 'button'; btn.className = 'vn-preview-chip';
      btn.innerHTML =
        '<span class="vn-preview-top">' +
          faviconImgHtml(r.company.faviconUrl, r.company.name, 'is-xs') +
          '<span class="vn-preview-name">' + esc(r.company.name) + '</span>' +
        '</span>' +
        '<span class="vn-preview-nums">' +
          '<span class="vn-preview-amt">' + esc(r.amountDisplay) + '</span>' +
          '<span class="vn-stage-dot" style="background:' + sm.bg + ';color:' + sm.ink + '">' + esc(sm.short) + '</span>' +
        '</span>' +
        '<span class="vn-preview-meta">' + esc(r.leadInvestors[0] || r.company.sector) + ' · ' + esc(formatShortDate(r.announcedDate)) + '</span>';
      btn.addEventListener('click', function () {
        setCollapsed(false, true);
        selectRound(r, true);
      });
      rail.appendChild(btn);
    });
  }

  function updateStageBreadth(stageCounts) {
    var bar = el('venture-stage-bar'); if (!bar || !stageCounts) return;
    var total = (stageCounts.seed || 0) + (stageCounts['series-a'] || 0) + (stageCounts['series-b'] || 0) + (stageCounts.growth || 0);
    if (!total) { bar.classList.add('noshow'); return; }
    bar.classList.remove('noshow');
    ['seed', 'series-a', 'series-b', 'growth'].forEach(function (key) {
      var seg = el('vn-seg-' + key);
      if (seg) seg.style.width = ((stageCounts[key] || 0) / total * 100).toFixed(1) + '%';
    });
    var parts = [];
    if (stageCounts.seed) parts.push(stageCounts.seed + ' Seed');
    if (stageCounts['series-a']) parts.push(stageCounts['series-a'] + ' Ser A');
    if (stageCounts['series-b']) parts.push(stageCounts['series-b'] + ' Ser B');
    if (stageCounts.growth) parts.push(stageCounts.growth + ' C+');
    text('venture-stage-label', parts.join(' · '));
  }

  /* ========================================================================
     Poppable Bubble Explorer (Level 0: Stage/Sector -> Level 1: Companies)
     ======================================================================== */
  function sectorTheme(sector, index) {
    var iconKey = sectorIconName(sector);
    if (SECTOR_THEMES[iconKey]) return SECTOR_THEMES[iconKey];
    var h = 0, s = String(sector || '');
    for (var i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
    return SECTOR_PALETTE[(typeof index === 'number' ? index : h) % SECTOR_PALETTE.length];
  }

  function hasCrossFilter() {
    return !!(state.filterStage || state.filterSector);
  }

  function clearCrossFilters() {
    state.filterStage = null;
    state.filterSector = null;
  }

  function baseGroupRounds() {
    if (state.groupBy === 'watchlist') return watchedRoundsList();
    var rounds = (state.payload && state.payload.rounds) || [];
    if (!state.activeGroup) return rounds;
    return rounds.filter(function (r) {
      if (state.activeGroup.kind === 'stage') return r.stageGroup === state.activeGroup.key;
      if (state.activeGroup.kind === 'sector') return (r.company.sector || 'Other') === state.activeGroup.key;
      return true;
    });
  }

  function activeWindowRounds() {
    var rounds = baseGroupRounds();
    if (state.filterStage) {
      rounds = rounds.filter(function (r) { return r.stageGroup === state.filterStage; });
    }
    if (state.filterSector) {
      rounds = rounds.filter(function (r) { return (r.company.sector || 'Other') === state.filterSector; });
    }
    return rounds;
  }

  function renderSubfilterControls() {
    var btn = el('venture-subfilter-btn');
    var drawer = el('venture-subfilter-drawer');
    if (!btn || !drawer) return;

    var base = baseGroupRounds();
    var hide = !!state.focusedRound || !base.length;
    btn.classList.toggle('noshow', hide);
    if (hide) {
      drawer.classList.add('noshow');
      btn.setAttribute('aria-expanded', 'false');
      return;
    }

    var inStage = !!(state.activeGroup && state.activeGroup.kind === 'stage');
    var inSector = !!(state.activeGroup && state.activeGroup.kind === 'sector');
    var open = !!state.subfilterOpen;
    var caret = open ? ' ▴' : ' ▾';
    var active = hasCrossFilter();

    var label = 'Filters';
    if (inStage) {
      label = state.filterSector ? shortSectorLabel(state.filterSector) : 'Sector';
    } else if (inSector) {
      label = state.filterStage ? stageMeta(state.filterStage).label : 'Stage';
    } else if (state.filterStage && state.filterSector) {
      label = stageMeta(state.filterStage).short + ' · ' + shortSectorLabel(state.filterSector);
    } else if (state.filterStage) {
      label = stageMeta(state.filterStage).label;
    } else if (state.filterSector) {
      label = shortSectorLabel(state.filterSector);
    }

    var lblNode = el('venture-subfilter-label');
    if (lblNode) lblNode.textContent = label;
    else btn.textContent = label;
    btn.classList.toggle('is-open', open && !active);
    btn.classList.toggle('is-active', active);
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');

    drawer.classList.toggle('noshow', !open);
    if (!open) return;

    var html = '';
    var showStageRow = !inStage;
    var showSectorRow = !inSector;

    if (showStageRow) {
      var stageSource = state.filterSector
        ? base.filter(function (r) { return (r.company.sector || 'Other') === state.filterSector; })
        : base;
      var stageCounts = {};
      stageSource.forEach(function (r) {
        stageCounts[r.stageGroup] = (stageCounts[r.stageGroup] || 0) + 1;
      });
      var stageKeys = ['seed', 'series-a', 'series-b', 'growth'].filter(function (k) {
        return stageCounts[k] > 0 || state.filterStage === k;
      });
      html += '<div class="vn-subfilter-group" role="group" aria-label="Filter by stage">';
      html += '<span class="vn-subfilter-label">Stage</span>';
      html += '<button type="button" class="vn-subfilter-chip' + (!state.filterStage ? ' is-active' : '') + '" data-sf-kind="stage" data-sf-val="">All</button>';
      stageKeys.forEach(function (k) {
        var sm = stageMeta(k);
        var cnt = stageCounts[k] || 0;
        html += '<button type="button" class="vn-subfilter-chip' + (state.filterStage === k ? ' is-active' : '') + '" data-sf-kind="stage" data-sf-val="' + esc(k) + '">' +
          '<span class="vn-subfilter-chip-dot" style="background:' + sm.color + '"></span>' +
          '<span>' + esc(sm.label) + '</span>' +
          '<span class="vn-subfilter-chip-cnt">' + cnt + '</span>' +
        '</button>';
      });
      if (active && !showSectorRow) {
        html += '<button type="button" class="vn-subfilter-clear" data-sf-clear="1">Clear</button>';
      }
      html += '</div>';
    }

    if (showSectorRow) {
      var sectorSource = state.filterStage
        ? base.filter(function (r) { return r.stageGroup === state.filterStage; })
        : base;
      var sectorCounts = {};
      sectorSource.forEach(function (r) {
        var s = r.company.sector || 'Other';
        sectorCounts[s] = (sectorCounts[s] || 0) + 1;
      });
      var sectorKeys = Object.keys(sectorCounts);
      if (state.filterSector && sectorKeys.indexOf(state.filterSector) < 0) sectorKeys.push(state.filterSector);
      sectorKeys.sort(function (a, b) {
        return (sectorCounts[b] || 0) - (sectorCounts[a] || 0) || a.localeCompare(b);
      });
      html += '<div class="vn-subfilter-group" role="group" aria-label="Filter by sector">';
      html += '<span class="vn-subfilter-label">Sector</span>';
      html += '<button type="button" class="vn-subfilter-chip' + (!state.filterSector ? ' is-active' : '') + '" data-sf-kind="sector" data-sf-val="">All</button>';
      sectorKeys.forEach(function (sec) {
        var cnt = sectorCounts[sec] || 0;
        html += '<button type="button" class="vn-subfilter-chip' + (state.filterSector === sec ? ' is-active' : '') + '" data-sf-kind="sector" data-sf-val="' + esc(sec) + '" title="' + esc(sec) + '">' +
          sectorIconSvg(sec, 11) +
          '<span>' + esc(shortSectorLabel(sec)) + '</span>' +
          '<span class="vn-subfilter-chip-cnt">' + cnt + '</span>' +
        '</button>';
      });
      if (active) {
        html += '<button type="button" class="vn-subfilter-clear" data-sf-clear="1">Clear</button>';
      }
      html += '</div>';
    }

    drawer.innerHTML = html;
    drawer.querySelectorAll('[data-sf-kind]').forEach(function (chip) {
      chip.addEventListener('click', function () {
        var kind = chip.dataset.sfKind;
        var val = chip.dataset.sfVal || null;
        if (kind === 'stage') {
          state.filterStage = (val && state.filterStage === val) ? null : val;
        } else if (kind === 'sector') {
          state.filterSector = (val && state.filterSector === val) ? null : val;
        }
        // Collapse automatically after selecting a single cross-dimension inside a drilled group
        if (inStage || inSector) state.subfilterOpen = false;
        if (state.payload) {
          drawFundingGraph(state.payload, true);
          renderRoundsTable(activeWindowRounds());
        }
      });
    });
    var clr = drawer.querySelector('[data-sf-clear]');
    if (clr) {
      clr.addEventListener('click', function () {
        clearCrossFilters();
        state.subfilterOpen = false;
        if (state.payload) {
          drawFundingGraph(state.payload, true);
          renderRoundsTable(activeWindowRounds());
        }
      });
    }
  }

  function layoutTreemap(items, x, y, w, h, gap) {
    gap = gap == null ? 8 : gap;
    var list = (items || []).slice().sort(function (a, b) { return b.weight - a.weight; });
    var rects = [];
    if (!list.length || w <= 0 || h <= 0) return rects;

    function worstAspect(row, side) {
      var sum = row.reduce(function (s, it) { return s + it.area; }, 0);
      if (sum <= 0 || side <= 0) return Infinity;
      var s2 = sum * sum;
      var side2 = side * side;
      var maxA = row[0].area;
      var minA = row[row.length - 1].area;
      return Math.max((side2 * maxA) / s2, s2 / (side2 * minA));
    }

    var totalW = list.reduce(function (s, it) { return s + Math.max(0.001, it.weight); }, 0);
    var totalArea = w * h;
    var remaining = list.map(function (it) {
      return { item: it, area: (Math.max(0.001, it.weight) / totalW) * totalArea };
    });

    var rx = x, ry = y, rw = w, rh = h;
    while (remaining.length > 0) {
      var vertical = rw >= rh;
      var side = vertical ? rh : rw;
      var row = [remaining.shift()];
      while (remaining.length > 0) {
        var cand = row.concat([remaining[0]]);
        if (worstAspect(cand, side) <= worstAspect(row, side)) {
          row = cand;
          remaining.shift();
        } else {
          break;
        }
      }
      var rowArea = row.reduce(function (s, it) { return s + it.area; }, 0);
      var thick = side > 0 ? rowArea / side : 0;
      var offset = 0;
      row.forEach(function (entry) {
        var len = thick > 0 ? entry.area / thick : 0;
        var bx = vertical ? rx : rx + offset;
        var by = vertical ? ry + offset : ry;
        var bw = vertical ? thick : len;
        var bh = vertical ? len : thick;
        var tx = bx + gap / 2;
        var ty = by + gap / 2;
        var tw = Math.max(24, Math.min(bw - gap, (x + w) - tx - 2));
        var th = Math.max(24, Math.min(bh - gap, (y + h) - ty - 2));
        rects.push({
          item: entry.item,
          x: tx,
          y: ty,
          w: tw,
          h: th
        });
        offset += len;
      });
      if (vertical) {
        rx += thick;
        rw = Math.max(0, rw - thick);
      } else {
        ry += thick;
        rh = Math.max(0, rh - thick);
      }
    }
    return rects;
  }

  function updateBubbleBreadcrumbs(rounds) {
    var backBtn = el('venture-bubble-back');
    var backLbl = el('venture-back-label');
    var ctxEl = el('venture-active-context');
    var sortToggle = el('venture-sort-toggle');

    var crossParts = [];
    if (state.filterStage && !(state.activeGroup && state.activeGroup.kind === 'stage')) {
      crossParts.push(stageMeta(state.filterStage).label);
    }
    if (state.filterSector && !(state.activeGroup && state.activeGroup.kind === 'sector')) {
      crossParts.push(state.filterSector);
    }
    var crossLabel = crossParts.join(' · ');

    var hasGroup = !!(state.activeGroup && !state.query && state.groupBy !== 'all' && state.groupBy !== 'watchlist');
    var isNested = !!(state.focusedRound || hasCrossFilter() || hasGroup || state.query);

    if (backBtn) {
      backBtn.classList.toggle('noshow', !isNested);
      var backTarget = 'Back';
      if (state.focusedRound) {
        backTarget = hasGroup ? state.activeGroup.label : 'Back';
      } else if (hasCrossFilter() && hasGroup) {
        backTarget = state.activeGroup.label;
      } else if (state.query && !hasGroup && !hasCrossFilter()) {
        backTarget = 'Clear';
      }
      if (backLbl) backLbl.textContent = backTarget === 'Back' || backTarget === 'Clear' ? backTarget : 'Back';
      backBtn.title = state.focusedRound
        ? ('Back to ' + (hasGroup ? state.activeGroup.label : (state.groupBy === 'sector' ? 'Sectors' : 'Stages')))
        : (hasCrossFilter() ? 'Clear filter' : (hasGroup ? ('Back to ' + (state.groupBy === 'sector' ? 'Sectors' : 'Stages')) : 'Clear search'));
    }

    if (ctxEl) {
      var ctxText = '';
      if (state.focusedRound) {
        ctxText = (state.focusedRound.company && state.focusedRound.company.name) || '';
      } else if (hasGroup && crossLabel) {
        ctxText = state.activeGroup.label + ' · ' + crossLabel;
      } else if (hasGroup) {
        ctxText = state.activeGroup.label;
      } else if (crossLabel) {
        ctxText = crossLabel;
      }
      ctxEl.textContent = ctxText;
      ctxEl.title = ctxText;
      ctxEl.classList.toggle('noshow', !ctxText);
    }

    if (sortToggle) {
      var hideSort = !!state.focusedRound || state.viewMode === 'squares';
      sortToggle.classList.toggle('noshow', hideSort);
      sortToggle.querySelectorAll('.vn-inline-sort-btn').forEach(function (b) {
        b.classList.toggle('is-active', b.dataset.lsort === state.listSort);
      });
    }

    var vDeck = el('venture-view-deck');
    var vLi = el('venture-view-list');
    var vSq = el('venture-view-squares');
    var vWrap = (vDeck || vSq) && (vDeck || vSq).parentElement;
    if (vWrap) vWrap.classList.toggle('noshow', !!state.focusedRound);
    if (vDeck) {
      vDeck.classList.toggle('is-selected', state.viewMode === 'deck');
      vDeck.setAttribute('aria-pressed', state.viewMode === 'deck' ? 'true' : 'false');
    }
    if (vLi) {
      vLi.classList.toggle('is-selected', state.viewMode === 'list');
      vLi.setAttribute('aria-pressed', state.viewMode === 'list' ? 'true' : 'false');
    }
    if (vSq) {
      vSq.classList.toggle('is-selected', state.viewMode === 'squares');
      vSq.setAttribute('aria-pressed', state.viewMode === 'squares' ? 'true' : 'false');
    }
    renderSubfilterControls();
  }

  /* ── URL History Sync (Back / Forward + Deep Linking) ── */
  var historyCtrl = { restoring: false, initialized: false, pendingStartupSlug: null };
  var VN_VALID_TABS = ['all', 'opinions', 'funding', 'technical', 'podcasts'];
  var VN_TAB_TITLES = { opinions: 'Opinions', funding: 'Funding', technical: 'Technical', podcasts: 'Podcasts' };
  var VN_VALID_GROUPS = ['stage', 'sector', 'all', 'watchlist'];
  var VN_VALID_STAGES = ['seed', 'series-a', 'series-b', 'growth'];
  var VN_MANAGED_PARAMS = ['tab', 'group', 'stage', 'sector', 'startup', 'radar', 'view'];

  function computeDocumentTitle() {
    if (state.focusedRound && state.focusedRound.company && state.focusedRound.company.name) {
      return state.focusedRound.company.name + ' — Venture News';
    }
    if (state.activeGroup && state.activeGroup.label) {
      return state.activeGroup.label + ' Funding — Venture News';
    }
    if (state.feedMode && state.feedMode !== 'all' && VN_TAB_TITLES[state.feedMode]) {
      return VN_TAB_TITLES[state.feedMode] + ' — Venture News';
    }
    if (state.groupBy === 'sector') return 'Sectors — Venture News';
    if (state.groupBy === 'watchlist') return 'Watchlist — Venture News';
    return 'Venture News';
  }

  function buildUrlFromState() {
    var sp = new URLSearchParams(window.location.search || '');
    VN_MANAGED_PARAMS.forEach(function (k) { sp.delete(k); });
    if (state.feedMode && state.feedMode !== 'all') {
      sp.set('tab', state.feedMode);
      if (state.boardPage && state.boardPage > 1) sp.set('p', String(state.boardPage));
      else sp.delete('p');
    }
    if (state.activeGroup && state.activeGroup.key) {
      if (state.activeGroup.kind === 'stage') sp.set('stage', state.activeGroup.key);
      else if (state.activeGroup.kind === 'sector') sp.set('sector', state.activeGroup.key);
    } else if (state.groupBy && state.groupBy !== 'stage') {
      sp.set('group', state.groupBy);
    }
    if (state.focusedRound && state.focusedRound.companySlug) {
      sp.set('startup', state.focusedRound.companySlug);
    }
    var layout = document.querySelector('.trader-layout');
    if (layout && layout.classList.contains('is-market-expanded')) {
      sp.set('radar', 'full');
    }
    if (state.viewMode && state.viewMode !== 'deck') {
      sp.set('view', state.viewMode);
    }
    var qs = sp.toString();
    return (window.location.pathname || '/') + (qs ? '?' + qs : '') + (window.location.hash || '');
  }

  function syncUrlState(mode) {
    if (historyCtrl.restoring || !isHomeFeedPage()) return;
    if (!window.history || typeof window.history.pushState !== 'function') return;
    try {
      var target = buildUrlFromState();
      var current = (window.location.pathname || '/') + (window.location.search || '') + (window.location.hash || '');
      var title = computeDocumentTitle();
      if (document.title !== title) document.title = title;
      var snap = {
        vnNav: 1,
        tab: state.feedMode,
        groupBy: state.groupBy,
        activeGroup: state.activeGroup ? { kind: state.activeGroup.kind, key: state.activeGroup.key, label: state.activeGroup.label } : null,
        startup: state.focusedRound ? state.focusedRound.companySlug : ''
      };
      if (target === current) {
        if (mode === 'replace' && !historyCtrl.initialized) {
          window.history.replaceState(snap, '', target);
          historyCtrl.initialized = true;
        }
        return;
      }
      if (mode === 'replace') window.history.replaceState(snap, '', target);
      else window.history.pushState(snap, '', target);
      historyCtrl.initialized = true;
    } catch (_) {}
  }

  function findRoundBySlug(slug) {
    if (!slug) return null;
    var low = String(slug).trim().toLowerCase();
    var pools = [
      (state.payload && state.payload.rounds) || [],
      state.allRoundsCache || []
    ];
    for (var p = 0; p < pools.length; p++) {
      for (var i = 0; i < pools[p].length; i++) {
        var r = pools[p][i];
        if (r && String(r.companySlug || '').toLowerCase() === low) return r;
      }
    }
    return null;
  }

  function openPendingStartupIfReady() {
    var slug = historyCtrl.pendingStartupSlug;
    if (!slug) return false;
    var match = findRoundBySlug(slug);
    if (!match) return false;
    historyCtrl.pendingStartupSlug = null;
    historyCtrl.restoring = true;
    try {
      if (isCompactViewport()) setCollapsed(false, false);
      popIntoCompany(match, null, null, stageMeta(match.stageGroup).color, true, { skipHistory: true });
      var title = computeDocumentTitle();
      if (document.title !== title) document.title = title;
    } finally {
      historyCtrl.restoring = false;
    }
    return true;
  }

  function applyUrlState(searchStr, isInit) {
    if (!isHomeFeedPage()) return;
    historyCtrl.restoring = true;
    try {
      var sp = new URLSearchParams(searchStr !== undefined ? searchStr : (window.location.search || ''));
      var rawTab = (sp.get('tab') || '').trim().toLowerCase();
      var rawGroup = (sp.get('group') || '').trim().toLowerCase();
      var rawStage = (sp.get('stage') || '').trim().toLowerCase();
      var rawSector = (sp.get('sector') || '').trim();
      var rawStartup = (sp.get('startup') || '').trim().toLowerCase();
      var wantFull = sp.get('radar') === 'full';
      var rawView = (sp.get('view') || '').trim().toLowerCase();

      state.viewMode = (rawView === 'squares' || rawView === 'list') ? rawView : 'deck';
      setExpanded(wantFull, { skipHistory: true });

      clearCrossFilters();
      state.subfilterOpen = false;
      if (VN_VALID_STAGES.indexOf(rawStage) >= 0) {
        state.groupBy = 'stage';
        state.activeGroup = { kind: 'stage', key: rawStage, label: stageMeta(rawStage).label };
      } else if (rawSector) {
        state.groupBy = 'sector';
        state.activeGroup = { kind: 'sector', key: rawSector, label: rawSector };
      } else {
        state.activeGroup = null;
        state.groupBy = VN_VALID_GROUPS.indexOf(rawGroup) >= 0 ? rawGroup : 'stage';
        if (state.groupBy === 'watchlist' && !readWatchlist().length) state.groupBy = 'stage';
      }

      if (rawStartup) {
        historyCtrl.pendingStartupSlug = rawStartup;
        var found = findRoundBySlug(rawStartup);
        if (found) {
          historyCtrl.pendingStartupSlug = null;
          if (isCompactViewport()) setCollapsed(false, false);
          popIntoCompany(found, null, null, stageMeta(found.stageGroup).color, true, { skipHistory: true });
        } else {
          fetchAllRoundsCache().then(function () { openPendingStartupIfReady(); }).catch(function () {});
        }
      } else {
        historyCtrl.pendingStartupSlug = null;
        state.focusedRound = null;
        state.focusedHistory = null;
        if (state.payload) {
          updateRadarControls(state.payload);
          drawFundingGraph(state.payload, true);
          renderRoundsTable(activeWindowRounds());
        }
      }
      renderWatchBar();

      var rawPage = parseInt(sp.get('p') || '1', 10);
      var initPage = (!isNaN(rawPage) && rawPage >= 1) ? rawPage : 1;
      var tabMode = VN_VALID_TABS.indexOf(rawTab) >= 0 ? rawTab : 'all';
      if (tabMode === 'opinions') showOpinionsFeed({ skipHistory: true, page: initPage });
      else if (tabMode === 'funding') showFundingFeed({ skipHistory: true, page: initPage });
      else if (tabMode === 'technical' || tabMode === 'podcasts') showArticleBoard(tabMode, { skipHistory: true, page: initPage });
      else showAllStoriesFeed({ skipHistory: true });

      var title = computeDocumentTitle();
      if (document.title !== title) document.title = title;
    } finally {
      historyCtrl.restoring = false;
    }
    if (isInit) syncUrlState('replace');
  }

  function popOutToOverview(opts) {
    state.focusedRound = null;
    state.focusedHistory = null;
    state.activeGroup = null;
    clearCrossFilters();
    state.subfilterOpen = false;
    state.popOrigin = null;
    if (!(opts && opts.skipHistory)) syncUrlState('push');
    if (state.payload) {
      drawFundingGraph(state.payload, true);
      renderRoundsTable(state.payload.rounds || []);
    }
  }

  function popBackOneLevel() {
    if (state.focusedRound) {
      if (mobileFeedReturn && isCompactViewport()) {
        state.focusedRound = null;
        state.focusedHistory = null;
        state.activeGroup = null;
        syncUrlState('replace');
        returnToMobileFeed();
        return;
      }
      state.focusedRound = null;
      state.focusedHistory = null;
      syncUrlState('push');
      if (state.payload) {
        drawFundingGraph(state.payload, true);
        renderRoundsTable(activeWindowRounds());
      }
      return;
    }
    if (hasCrossFilter()) {
      clearCrossFilters();
      state.subfilterOpen = false;
      if (state.payload) {
        drawFundingGraph(state.payload, true);
        renderRoundsTable(activeWindowRounds());
      }
      return;
    }
    if (state.activeGroup) {
      popOutToOverview();
      return;
    }
    if (state.query) {
      state.query = '';
      var searchEl = el('venture-search');
      if (searchEl) searchEl.value = '';
      loadRadarWindow(false);
      return;
    }
    if (state.groupBy !== 'stage') {
      state.groupBy = 'stage';
      syncUrlState('push');
      updateRadarControls(state.payload);
      if (state.payload) {
        drawFundingGraph(state.payload, true);
        renderRoundsTable(activeWindowRounds());
      }
    }
  }

  function popIntoGroup(groupObj, opts) {
    state.focusedRound = null;
    state.focusedHistory = null;
    state.activeGroup = groupObj;
    clearCrossFilters();
    state.subfilterOpen = false;
    if (!(opts && opts.skipHistory)) syncUrlState('push');
    if (!state.payload) return;
    var subset = activeWindowRounds();
    drawFundingGraph(state.payload, true);
    renderRoundsTable(subset);
  }

  function popIntoCompany(round, originX, originY, color, immediate, opts) {
    if (!round) return;
    state.selectedRoundId = round.id;
    state.selectedSlug = round.companySlug;
    state.focusedRound = round;
    state.focusedHistory = null;
    if (!(opts && opts.skipHistory)) syncUrlState('push');
    drawFundingGraph(state.payload || { rounds: [round] }, !immediate);
    document.querySelectorAll('.vn-round-row').forEach(function (row) {
      row.classList.toggle('is-selected', row.dataset.roundId === round.id);
    });
    if (round.historyCount > 1) {
      fetchCompanyDossier(round.companySlug).then(function (data) {
        if (data && data.ok && state.focusedRound && state.focusedRound.id === round.id) {
          state.focusedHistory = data.rounds || [];
          drawFundingGraph(state.payload || { rounds: [round] }, false);
        }
      }).catch(function () {});
    }
  }

  function clampNum(lo, hi, v) { return Math.max(lo, Math.min(hi, v)); }

  function buildCompanyTileContent(r, w, h) {
    var sm = stageMeta(r.stageGroup);
    var watched = isWatched(r.companySlug);
    var isCompact = w < 128 || h < 92;
    var logoSz = w >= 185 && h >= 135 ? 22 : 20;
    var nameFs = isCompact ? 13 : (w >= 190 && h >= 145 ? 15 : 14);
    var amtFs = isCompact ? 13 : (w >= 190 && h >= 145 ? 15.5 : 14);
    var lead = r.leadInvestors && r.leadInvestors[0] ? r.leadInvestors[0] : (r.investors && r.investors[0] ? r.investors[0] : '');
    var desc = r.company.description || r.summary || '';
    var showSub = h >= 88;
    var descLines = Math.max(0, Math.min(4, Math.floor((h - 102) / 18.5)));
    var showDesc = descLines > 0 && w >= 92 && !!desc;
    var inSectorView = !!(state.activeGroup && state.activeGroup.kind === 'sector');
    var inStageView = !!(state.activeGroup && state.activeGroup.kind === 'stage');
    var showStagePill = inSectorView || (!inStageView && w >= 145);
    var botLeft = lead || (inSectorView ? r.stage : shortSectorLabel(r.company.sector));
    var tileDate = formatShortDate(r.announcedDate);
    if (!showSub && tileDate) {
      botLeft = botLeft ? (tileDate + ' · ' + botLeft) : tileDate;
    }

    var topRow =
      '<div class="vn-tile-head">' +
        '<span class="vn-tile-ident">' +
          faviconImgHtml(r.company.faviconUrl, r.company.name, 'is-tile') +
          '<span class="vn-tile-name">' + esc(r.company.name) + '</span>' +
        '</span>' +
        (watched
          ? '<span class="vn-tile-star" title="On Watchlist">★</span>'
          : (!showSub && !inSectorView && r.company.sector
              ? sectorIconBadgeHtml(r.company.sector, 12, 'vn-sec-ico-pill')
              : (w >= 115 ? '<span class="vn-tile-arrow" aria-hidden="true">↗</span>' : ''))) +
      '</div>';

    var subLeftHtml = inSectorView
      ? stageBadgeHtml(r.stageGroup, w >= 145 ? sm.label : sm.short)
      : sectorBadgeHtml(r.company.sector || r.stage, w >= 150 ? (r.company.sector || r.stage) : shortSectorLabel(r.company.sector), 'is-tile', 12);

    var subRow = showSub
      ? '<div class="vn-tile-sub">' +
          subLeftHtml +
          '<span class="vn-tile-date">' + esc(formatShortDate(r.announcedDate)) + '</span>' +
        '</div>'
      : '';

    var descRow = showDesc
      ? '<div class="vn-tile-desc" style="-webkit-line-clamp:' + descLines + '">' + esc(desc) + '</div>'
      : '';

    var botRow =
      '<div class="vn-tile-bot">' +
        '<span class="vn-tile-lead">' + esc(botLeft) + '</span>' +
        '<span class="vn-tile-amt-wrap">' +
          (showStagePill && !inSectorView ? stageBadgeHtml(r.stageGroup, sm.short, 'is-xs') : '') +
          '<span class="vn-tile-amt">' + esc(r.amountDisplay) + '</span>' +
        '</span>' +
      '</div>';

    return {
      html: '<div class="vn-tile-topblock">' + topRow + subRow + '</div>' + descRow + botRow,
      logoSz: logoSz,
      nameFs: nameFs,
      amtFs: amtFs,
      compact: isCompact
    };
  }

  function sortListRounds(list) {
    var mode = state.listSort || 'date';
    return (list || []).slice().sort(function (a, b) {
      if (mode === 'date') {
        var dc = String(b.announcedDate || '').localeCompare(String(a.announcedDate || ''));
        if (dc !== 0) return dc;
        return (b.amountUsd || 0) - (a.amountUsd || 0);
      }
      if (mode === 'smallest') {
        var av = (a.amountUsd && a.amountUsd > 0) ? a.amountUsd : Number.POSITIVE_INFINITY;
        var bv = (b.amountUsd && b.amountUsd > 0) ? b.amountUsd : Number.POSITIVE_INFINITY;
        if (av !== bv) return av - bv;
        return String(b.announcedDate || '').localeCompare(String(a.announcedDate || ''));
      }
      var ac = (b.amountUsd || 0) - (a.amountUsd || 0);
      if (ac !== 0) return ac;
      return String(b.announcedDate || '').localeCompare(String(a.announcedDate || ''));
    });
  }

  function buildListRowElement(r, groupKind) {
    var sm = stageMeta(r.stageGroup);
    var sectorLabel = (r.company && r.company.sector) || 'Startup';
    var lead = (r.leadInvestors && r.leadInvestors.length) ? r.leadInvestors[0] : '';
    var hq = (r.company && r.company.hq) || '';
    var shortDesc = (r.company && r.company.shortDescription) || '';
    var fullDesc = (r.company && r.company.description) || r.summary || '';
    var desc = shortDesc || fullDesc;
    var badgeHtml = groupKind === 'stage'
      ? sectorBadgeHtml(sectorLabel, shortSectorLabel(sectorLabel), 'is-deck', 11)
      : stageBadgeHtml(r.stageGroup, sm.short, 'is-deck');
    var dateStr = formatShortDate(r.announcedDate);
    var subTail = (lead && lead !== 'Undisclosed') ? lead : '';

    var btn = document.createElement('div');
    btn.setAttribute('role', 'button');
    btn.tabIndex = 0;
    btn.className = 'vn-list-row' + (r.id === state.selectedRoundId ? ' is-selected' : '');
    btn.dataset.roundId = r.id;
    btn.style.setProperty('--b-ink', sm.ink);
    btn.style.setProperty('--b-ink-dark', sm.inkDark || '#9aaaff');
    btn.innerHTML =
      '<div class="vn-list-top">' +
        faviconImgHtml(r.company && r.company.faviconUrl, r.company && r.company.name, 'is-xs') +
        '<div class="vn-list-id">' +
          '<span class="vn-list-name">' + esc((r.company && r.company.name) || '') + '</span>' +
          '<span class="vn-list-sub">' +
            badgeHtml +
            (subTail ? '<span class="vn-list-sub-tail" title="' + esc(subTail) + '">' + esc(subTail) + '</span>' : '') +
            (hq ? '<span class="vn-list-hq" title="' + esc(hq) + '">' + (subTail ? '· ' : '') + esc(hq) + '</span>' : '') +
          '</span>' +
        '</div>' +
        '<span class="vn-list-right">' +
          '<span class="vn-list-amt">' + esc(r.amountDisplay) + '</span>' +
          (dateStr ? '<span class="vn-list-date">' + esc(dateStr) + '</span>' : '') +
        '</span>' +
      '</div>' +
      (desc ? '<div class="vn-list-desc">' + esc(desc) + '</div>' : '') +
      companyUrlRowHtml(r.company, 'is-list');
    btn.addEventListener('click', function (ev) {
      if (ev.target && ev.target.closest && ev.target.closest('a.vn-item-url')) return;
      popIntoCompany(r, null, null, sm.color, false);
    });
    btn.addEventListener('keydown', function (ev) {
      if ((ev.key === 'Enter' || ev.key === ' ') && ev.target === btn) {
        ev.preventDefault();
        popIntoCompany(r, null, null, sm.color, false);
      }
    });
    return btn;
  }

  function renderFundingList(host, rounds, animate) {
    host.style.minHeight = '';
    host.style.height = 'auto';
    if (!rounds.length) {
      host.innerHTML =
        '<div class="vn-graph-empty">' +
          '<div class="vn-graph-empty-title">No rounds match this filter</div>' +
          '<div class="vn-graph-empty-sub">Clear your filter or widen the timeframe to 1M / All to explore more deals.</div>' +
        '</div>';
      return;
    }

    var wrap = document.createElement('div');
    wrap.className = 'vn-list-wrap' + (animate ? ' is-entering' : '');

    var grouped = !state.activeGroup && (state.groupBy === 'stage' || state.groupBy === 'sector');
    if (grouped) {
      var groupsMap = {};
      var orderKeys = state.groupBy === 'stage' ? ['seed', 'series-a', 'series-b', 'growth'] : [];
      rounds.forEach(function (r) {
        var key = state.groupBy === 'stage' ? r.stageGroup : ((r.company && r.company.sector) || 'Other');
        if (!groupsMap[key]) {
          var sm = state.groupBy === 'stage' ? stageMeta(key) : null;
          groupsMap[key] = {
            kind: state.groupBy,
            key: key,
            label: sm ? sm.label : key,
            theme: sm,
            rounds: [],
            totalUsd: 0
          };
          if (orderKeys.indexOf(key) < 0) orderKeys.push(key);
        }
        groupsMap[key].rounds.push(r);
        groupsMap[key].totalUsd += (r.amountUsd || 0);
      });

      var groupList = orderKeys.map(function (k) { return groupsMap[k]; }).filter(Boolean);
      if (state.groupBy === 'sector') {
        groupList.sort(function (a, b) { return b.totalUsd - a.totalUsd; });
        groupList.forEach(function (g, idx) { g.theme = sectorTheme(g.key, idx); });
      }

      groupList.forEach(function (g) {
        var th = g.theme || {};
        var sec = document.createElement('div');
        sec.className = 'vn-list-section';
        sec.style.setProperty('--b-color', th.color || '#3b49b8');
        sec.style.setProperty('--b-border', th.border || '#dfe2ee');
        sec.style.setProperty('--b-border-dark', th.borderDark || '#2a3350');
        sec.style.setProperty('--b-ink', th.ink || '#2d3a9f');
        sec.style.setProperty('--b-ink-dark', th.inkDark || '#9aaaff');
        sec.style.setProperty('--b-soft', th.soft || '#f6f7fc');

        var headBtn = document.createElement('button');
        headBtn.type = 'button';
        headBtn.className = 'vn-list-sec-head';
        headBtn.title = 'Open ' + g.label + ' (' + g.rounds.length + ' rounds)';
        var marker = g.kind === 'sector'
          ? '<span style="color:' + (th.ink || '#3b49b8') + ';display:inline-flex">' + sectorIconSvg(g.key, 13) + '</span>'
          : '<span class="vn-deck-sec-ico" style="color:' + (th.color || '#3b49b8') + '">' + stageIconSvg(g.key, 13) + '</span>';
        headBtn.innerHTML =
          '<span class="vn-list-sec-left">' +
            marker +
            '<span class="vn-list-sec-title">' + esc(g.label) + '</span>' +
            '<span class="vn-list-sec-cnt">' + g.rounds.length + '</span>' +
          '</span>' +
          '<span class="vn-list-sec-right">' +
            '<span class="vn-list-sec-amt">' + esc(formatAmount(g.totalUsd)) + '</span>' +
            '<span class="vn-list-sec-arr" aria-hidden="true">↗</span>' +
          '</span>';
        headBtn.addEventListener('click', function () {
          // Preserve complementary cross-filter when drilling into a group from List view
          var keepStage = g.kind === 'sector' ? state.filterStage : null;
          var keepSector = g.kind === 'stage' ? state.filterSector : null;
          state.focusedRound = null;
          state.focusedHistory = null;
          state.activeGroup = { kind: g.kind, key: g.key, label: g.label };
          state.filterStage = keepStage;
          state.filterSector = keepSector;
          state.subfilterOpen = false;
          syncUrlState('push');
          if (state.payload) {
            drawFundingGraph(state.payload, true);
            renderRoundsTable(activeWindowRounds());
          }
        });
        sec.appendChild(headBtn);

        var rowsEl = document.createElement('div');
        rowsEl.className = 'vn-list-rows';
        var sortedGroup = sortListRounds(g.rounds);
        var listLimit = 10;
        sortedGroup.slice(0, listLimit).forEach(function (r) {
          rowsEl.appendChild(buildListRowElement(r, g.kind));
        });
        if (g.rounds.length > listLimit) {
          var remainingList = g.rounds.length - listLimit;
          var listMoreCard = document.createElement('button');
          listMoreCard.type = 'button';
          listMoreCard.className = 'vn-deck-more-card';
          listMoreCard.innerHTML =
            '<span class="vn-more-card-ico">' + marker + '</span>' +
            '<span class="vn-more-card-copy">' +
              '<span class="vn-more-card-title">See ' + remainingList + ' more</span>' +
              '<span class="vn-more-card-sub">' + g.rounds.length + ' ' + esc(g.label) + ' · ' + esc(formatAmount(g.totalUsd)) + '</span>' +
            '</span>' +
            '<span class="vn-more-card-arr" aria-hidden="true"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg></span>';
          listMoreCard.addEventListener('click', function () { headBtn.click(); });
          rowsEl.appendChild(listMoreCard);
          sec.appendChild(rowsEl);
        } else {
          sec.appendChild(rowsEl);
          var listFoot = document.createElement('button');
          listFoot.type = 'button';
          listFoot.className = 'vn-deck-foot';
          listFoot.innerHTML = '<span>Open ' + esc(g.label) + ' (' + g.rounds.length + ')</span><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg>';
          listFoot.addEventListener('click', function () { headBtn.click(); });
          sec.appendChild(listFoot);
        }
        wrap.appendChild(sec);
      });
    } else {
      var flatSec = document.createElement('div');
      flatSec.className = 'vn-list-section';
      var flatRows = document.createElement('div');
      flatRows.className = 'vn-list-rows';
      var rowKind = (state.activeGroup && state.activeGroup.kind) || (state.groupBy === 'stage' ? 'stage' : 'sector');
      sortListRounds(rounds).forEach(function (r) {
        flatRows.appendChild(buildListRowElement(r, rowKind));
      });
      flatSec.appendChild(flatRows);
      wrap.appendChild(flatSec);
    }

    host.innerHTML = '';
    host.appendChild(wrap);
  }

  function renderFundingDeck(host, rounds, animate) {
    host.style.minHeight = '';
    host.style.height = 'auto';
    if (!rounds.length) {
      host.innerHTML =
        '<div class="vn-graph-empty">' +
          '<div class="vn-graph-empty-title">No rounds match this filter</div>' +
          '<div class="vn-graph-empty-sub">Clear your filter or widen the timeframe to 1M / All.</div>' +
        '</div>';
      return;
    }

    // When drilled into a single group, All Deals, Watchlist, or active search, show the crisp flat sortable list
    var grouped = !state.activeGroup && !state.query && (state.groupBy === 'stage' || state.groupBy === 'sector');
    if (!grouped) {
      renderFundingList(host, rounds, animate);
      return;
    }

    var groupsMap = {};
    var orderKeys = state.groupBy === 'stage' ? ['seed', 'series-a', 'series-b', 'growth'] : [];
    rounds.forEach(function (r) {
      var key = state.groupBy === 'stage' ? r.stageGroup : ((r.company && r.company.sector) || 'Other');
      if (!groupsMap[key]) {
        var sm = state.groupBy === 'stage' ? stageMeta(key) : null;
        groupsMap[key] = {
          kind: state.groupBy,
          key: key,
          label: sm ? sm.label : key,
          theme: sm,
          rounds: [],
          totalUsd: 0
        };
        if (orderKeys.indexOf(key) < 0) orderKeys.push(key);
      }
      groupsMap[key].rounds.push(r);
      groupsMap[key].totalUsd += (r.amountUsd || 0);
    });

    var groupList = orderKeys.map(function (k) { return groupsMap[k]; }).filter(Boolean);
    if (state.groupBy === 'sector') {
      groupList.sort(function (a, b) { return b.totalUsd - a.totalUsd; });
      groupList.forEach(function (g, idx) { g.theme = sectorTheme(g.key, idx); });
    }

    var grid = document.createElement('div');
    grid.className = 'vn-deck-grid' + (state.groupBy === 'stage' ? ' is-stages' : ' is-sectors') + (animate ? ' is-entering' : '');

    var arrowSvg = '<svg class="vn-deck-open-ico" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 7h10v10"/><path d="M7 17 17 7"/></svg>';

    groupList.forEach(function (g) {
      var th = g.theme || {};
      var col = document.createElement('section');
      col.className = 'vn-deck-col';
      col.style.setProperty('--b-color', th.color || '#3b49b8');
      col.style.setProperty('--b-border', th.border || '#dfe2ee');
      col.style.setProperty('--b-border-dark', th.borderDark || '#2a3350');
      col.style.setProperty('--b-ink', th.ink || '#2d3a9f');
      col.style.setProperty('--b-ink-dark', th.inkDark || '#9aaaff');
      col.style.setProperty('--b-soft', th.soft || '#f6f7fc');

      var head = document.createElement('button');
      head.type = 'button';
      head.className = 'vn-deck-head';
      head.title = 'Focus ' + g.label + ' (' + g.rounds.length + ' rounds · ' + formatAmount(g.totalUsd) + ')';
      var marker = g.kind === 'sector'
        ? '<span class="vn-deck-sec-ico" style="color:' + (th.ink || '#3b49b8') + '">' + sectorIconSvg(g.key, 13) + '</span>'
        : '<span class="vn-deck-sec-ico" style="color:' + (th.color || '#3b49b8') + '">' + stageIconSvg(g.key, 13) + '</span>';
      head.innerHTML =
        '<span class="vn-deck-head-left">' +
          marker +
          '<span class="vn-deck-title">' + esc(g.label) + '</span>' +
          '<span class="vn-deck-cnt">' + g.rounds.length + '</span>' +
        '</span>' +
        '<span class="vn-deck-head-right">' +
          '<span class="vn-deck-tot">' + esc(formatAmount(g.totalUsd)) + '</span>' +
          arrowSvg +
        '</span>';
      head.addEventListener('click', function () {
        var keepStage = g.kind === 'sector' ? state.filterStage : null;
        var keepSector = g.kind === 'stage' ? state.filterSector : null;
        state.focusedRound = null;
        state.focusedHistory = null;
        state.activeGroup = { kind: g.kind, key: g.key, label: g.label };
        state.filterStage = keepStage;
        state.filterSector = keepSector;
        state.subfilterOpen = false;
        syncUrlState('push');
        if (state.payload) {
          drawFundingGraph(state.payload, true);
          renderRoundsTable(activeWindowRounds());
        }
      });
      col.appendChild(head);

      var body = document.createElement('div');
      body.className = 'vn-deck-list';
      var sorted = sortListRounds(g.rounds);
      var deckLimit = 10;
      sorted.slice(0, deckLimit).forEach(function (r) {
        var sm = stageMeta(r.stageGroup);
        var sectorLabel = (r.company && r.company.sector) || 'Startup';
        var lead = (r.leadInvestors && r.leadInvestors.length) ? r.leadInvestors[0] : '';
        var shortDesc = (r.company && r.company.shortDescription) || '';
        var desc = (r.company && r.company.description) || shortDesc || r.summary || '';
        var splitDesc = shortDesc || desc;
        var subBadgeHtml = g.kind === 'stage'
          ? sectorBadgeHtml(sectorLabel, shortSectorLabel(sectorLabel), 'is-deck', 10)
          : stageBadgeHtml(r.stageGroup, sm.short, 'is-deck', 10);
        var subTail = (lead && lead !== 'Undisclosed') ? lead : '';
        var dateStr = r.announcedDate ? formatShortDate(r.announcedDate) : '';

        var row = document.createElement('div');
        row.setAttribute('role', 'button');
        row.tabIndex = 0;
        row.className = 'vn-deck-item' + (r.id === state.selectedRoundId ? ' is-selected' : '');
        row.dataset.roundId = r.id;
        row.style.setProperty('--b-ink', sm.ink);
        row.style.setProperty('--b-ink-dark', sm.inkDark || '#9aaaff');
        row.innerHTML =
          '<div class="vn-deck-item-top">' +
            faviconImgHtml(r.company && r.company.faviconUrl, r.company && r.company.name, 'is-xs') +
            '<div class="vn-deck-item-id">' +
              '<span class="vn-deck-item-name">' + esc((r.company && r.company.name) || '') + '</span>' +
              '<span class="vn-deck-item-sub">' +
                subBadgeHtml +
                (subTail ? '<span class="vn-deck-sub-tail">' + esc(subTail) + '</span>' : '') +
              '</span>' +
            '</div>' +
            '<span class="vn-deck-item-right">' +
              '<span class="vn-deck-item-amt">' + esc(r.amountDisplay) + '</span>' +
              (dateStr ? '<span class="vn-deck-item-date">' + esc(dateStr) + '</span>' : '') +
            '</span>' +
          '</div>' +
          (splitDesc ? '<div class="vn-deck-item-short">' + esc(splitDesc) + '</div>' : '') +
          (desc ? '<div class="vn-deck-item-desc">' + esc(desc) + '</div>' : '') +
          companyUrlRowHtml(r.company, 'is-deck');
        row.addEventListener('click', function (ev) {
          if (ev.target && ev.target.closest && ev.target.closest('a.vn-item-url')) return;
          popIntoCompany(r, null, null, sm.color, false);
        });
        row.addEventListener('keydown', function (ev) {
          if ((ev.key === 'Enter' || ev.key === ' ') && ev.target === row) {
            ev.preventDefault();
            popIntoCompany(r, null, null, sm.color, false);
          }
        });
        body.appendChild(row);
      });
      if (g.rounds.length > deckLimit) {
        col.classList.add('has-more-card');
        var remaining = g.rounds.length - deckLimit;
        var moreCard = document.createElement('button');
        moreCard.type = 'button';
        moreCard.className = 'vn-deck-more-card';
        moreCard.innerHTML =
          '<span class="vn-more-card-ico">' + marker + '</span>' +
          '<span class="vn-more-card-copy">' +
            '<span class="vn-more-card-title">See ' + remaining + ' more</span>' +
            '<span class="vn-more-card-sub">' + g.rounds.length + ' ' + esc(g.label) + ' · ' + esc(formatAmount(g.totalUsd)) + '</span>' +
          '</span>' +
          '<span class="vn-more-card-arr" aria-hidden="true"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg></span>';
        moreCard.addEventListener('click', function () { head.click(); });
        body.appendChild(moreCard);
      }
      col.appendChild(body);
      var foot = document.createElement('button');
      foot.type = 'button';
      foot.className = 'vn-deck-foot';
      var footLabel = g.rounds.length > deckLimit
        ? ('See ' + (g.rounds.length - deckLimit) + ' more')
        : ('Open ' + g.label + ' (' + g.rounds.length + ')');
      foot.innerHTML = '<span>' + esc(footLabel) + '</span><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg>';
      foot.addEventListener('click', function () { head.click(); });
      col.appendChild(foot);
      grid.appendChild(col);
    });

    host.innerHTML = '';
    host.appendChild(grid);
  }

  function drawFundingGraph(payload, animate) {
    var host = el('venture-graph'); if (!host) return;
    var allRounds = (payload && payload.rounds) || [];
    var rounds = activeWindowRounds();

    updateBubbleBreadcrumbs(rounds);

    var legacyDossier = el('venture-dossier');
    if (legacyDossier) legacyDossier.classList.add('noshow');

    if (!allRounds.length && !state.focusedRound) {
      host.style.height = 'auto';
      host.innerHTML =
        '<div class="vn-graph-empty">' +
          '<div class="vn-graph-empty-title">No funding rounds logged in ' + esc((payload && payload.windowLabel) || 'this window') + '</div>' +
          '<div class="vn-graph-empty-sub">Step back a week with ← Prev or widen the range to 1M / 3M to explore earlier deals.</div>' +
        '</div>';
      return;
    }

    // LEVEL 2: In-canvas Rounded-Square Company Dossier beside contrasting dark-slate ← Back rectangle
    if (state.focusedRound) {
      var fr = state.focusedRound;
      var smFocus = stageMeta(fr.stageGroup);
      var backSub = (state.activeGroup && !state.query && state.groupBy !== 'all' && state.groupBy !== 'watchlist')
        ? state.activeGroup.label
        : (state.groupBy === 'watchlist' ? 'Watchlist' : state.groupBy === 'sector' ? 'Sectors' : state.groupBy === 'all' ? 'All Deals' : 'Stages');
      host.style.minHeight = '';
      host.style.height = 'auto';
      host.innerHTML =
        '<div class="vn-focus-layout' + (animate ? ' is-entering' : '') + '">' +
          '<button type="button" class="vn-back-tile is-focus-rail" id="vn-canvas-back-btn" title="Back to ' + esc(backSub) + '">' +
            '<span class="vn-back-arrow">←</span>' +
            '<span class="vn-back-word">Back</span>' +
            '<span class="vn-back-parent">' + esc(backSub) + '</span>' +
          '</button>' +
          '<div class="vn-focused-card" style="--b-color:' + smFocus.color + ';--b-bg:' + smFocus.bg + '">' +
            buildDossierInnerHtml(fr, state.focusedHistory) +
          '</div>' +
        '</div>';

      var canvasBack = el('vn-canvas-back-btn');
      if (canvasBack) canvasBack.addEventListener('click', popBackOneLevel);
      wireDossierEvents(host, fr);
      return;
    }

    var W = Math.max(280, Math.round(host.clientWidth || 540));
    var isNarrow = W < 420;

    if (state.viewMode === 'deck') {
      renderFundingDeck(host, rounds, animate);
      return;
    }
    if (state.viewMode === 'list') {
      renderFundingList(host, rounds, animate, W);
      return;
    }

    var showOverview = !state.activeGroup && !hasCrossFilter() && !state.query && state.groupBy !== 'all' && state.groupBy !== 'watchlist';

    // LEVEL 0: Proportional Stage / Sector Rounded-Rectangle Treemap
    if (showOverview) {
      var groupsMap = {};
      var orderKeys = state.groupBy === 'stage' ? ['seed', 'series-a', 'series-b', 'growth'] : [];

      allRounds.forEach(function (r) {
        var key = state.groupBy === 'stage' ? r.stageGroup : (r.company.sector || 'Other');
        if (!groupsMap[key]) {
          var sm = state.groupBy === 'stage' ? stageMeta(key) : null;
          groupsMap[key] = {
            kind: state.groupBy,
            key: key,
            label: sm ? sm.label : key,
            theme: sm,
            rounds: [],
            totalUsd: 0
          };
          if (orderKeys.indexOf(key) < 0) orderKeys.push(key);
        }
        groupsMap[key].rounds.push(r);
        groupsMap[key].totalUsd += (r.amountUsd || 0);
      });

      var groupList = orderKeys.map(function (k) { return groupsMap[k]; }).filter(Boolean);
      if (state.groupBy === 'sector') {
        groupList.sort(function (a, b) { return b.totalUsd - a.totalUsd; });
        groupList.forEach(function (g, idx) { g.theme = sectorTheme(g.key, idx); });
      }

      var windowTotal = groupList.reduce(function (s, g) { return s + (g.totalUsd || 0); }, 0) || 1;
      var rawWeights = groupList.map(function (g) { return Math.pow(Math.max(5e6, g.totalUsd), 0.34); });
      var maxW = Math.max.apply(null, [1].concat(rawWeights));
      var weighted = groupList.map(function (g, i) {
        return { group: g, weight: Math.max(rawWeights[i], maxW * 0.42) };
      });

      var H = Math.round(groupList.length <= 4
        ? (W >= 1000 ? 680 : (allRounds.length > 14 ? 640 : 580))
        : Math.max(W >= 1000 ? 680 : 600, Math.ceil(groupList.length / (W >= 1000 ? 3 : 2)) * 230));

      if (isNarrow) {
        host.style.minHeight = '';
        host.style.height = 'auto';
        host.innerHTML = '<div class="vn-bento-grid' + (animate ? ' is-entering' : '') + '"></div>';
        var bento = host.querySelector('.vn-bento-grid');
        weighted.slice().sort(function (a, b) { return b.weight - a.weight; }).forEach(function (entry) {
          var g = entry.group, th = g.theme;
          var sharePct = Math.round((g.totalUsd / windowTotal) * 100);
          var topCos = g.rounds.slice().sort(function (a, b) { return (b.amountUsd || 0) - (a.amountUsd || 0); }).slice(0, 3);
          var btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'vn-tile vn-tile-group' + (entry.weight >= maxW * 0.72 ? ' is-wide' : '');
          btn.style.setProperty('--b-color', th.color);
          btn.style.setProperty('--b-border', th.border || '#dfe2ee');
          btn.style.setProperty('--b-border-dark', th.borderDark || '#303952');
          btn.style.setProperty('--b-bg', th.bg);
          btn.style.setProperty('--b-ink', th.ink);
          btn.style.setProperty('--b-ink-dark', th.inkDark || '#93a4ff');
          btn.style.setProperty('--b-soft', th.soft || th.bg);
          btn.innerHTML =
            '<div class="vn-tg-top">' +
              '<span class="vn-tg-title">' + esc(g.label) + '</span>' +
            '</div>' +
            '<div class="vn-tg-amt">' + esc(formatAmount(g.totalUsd)) + ' <span class="vn-tg-share">' + g.rounds.length + 'r · ' + sharePct + '%</span></div>' +
            '<div class="vn-tg-favicons">' + topCos.map(function (r) { return faviconImgHtml(r.company.faviconUrl, r.company.name, 'is-xs'); }).join('') + '</div>';
          btn.addEventListener('click', function () { popIntoGroup({ kind: g.kind, key: g.key, label: g.label }); });
          bento.appendChild(btn);
        });
        return;
      }

      var rects = layoutTreemap(weighted, 0, 0, W, H, 8);
      host.style.minHeight = H + 'px';
      host.style.height = H + 'px';
      host.innerHTML = '<div class="vn-treemap-stage' + (animate ? ' is-entering' : '') + '" style="height:' + H + 'px"></div>';
      var stageEl = host.querySelector('.vn-treemap-stage');

      rects.forEach(function (rect) {
        var g = rect.item.group, th = g.theme;
        var w = Math.round(rect.w), h = Math.round(rect.h);
        var topCos = g.rounds.slice().sort(function (a, b) { return (b.amountUsd || 0) - (a.amountUsd || 0); });

        var box = document.createElement('div');
        box.className = 'vn-group-box';
        box.style.left = Math.round(rect.x) + 'px';
        box.style.top = Math.round(rect.y) + 'px';
        box.style.width = w + 'px';
        box.style.height = h + 'px';
        box.style.setProperty('--b-color', th.color);
        box.style.setProperty('--b-border', th.border || '#dfe2ee');
        box.style.setProperty('--b-border-dark', th.borderDark || '#303952');
        box.style.setProperty('--b-bg', th.bg);
        box.style.setProperty('--b-ink', th.ink);
        box.style.setProperty('--b-ink-dark', th.inkDark || '#93a4ff');
        box.style.setProperty('--b-more-bg', th.key === 'seed' || g.key === 'seed' ? '#c25e00' : (th.color || '#3b49b8'));
        box.dataset.groupKey = g.key;

        var headH = 30;
        var headBtn = document.createElement('button');
        headBtn.type = 'button';
        headBtn.className = 'vn-group-box-head';
        headBtn.title = 'Expand ' + g.label + ' (' + g.rounds.length + ' rounds · ' + formatAmount(g.totalUsd) + ')';
        var headMarker = g.kind === 'sector'
          ? '<span class="vn-gb-sec-ico" style="color:' + th.color + '">' + sectorIconSvg(g.label, 14) + '</span>'
          : '<span class="vn-tg-dot" style="background:' + th.color + '"></span>';
        headBtn.innerHTML =
          '<span class="vn-gb-left">' +
            headMarker +
            '<span class="vn-gb-title">' + esc(g.label) + '</span>' +
            (w >= 145 ? '<span class="vn-gb-cnt">' + g.rounds.length + '</span>' : '') +
          '</span>' +
          '<span class="vn-gb-right">' +
            '<span class="vn-gb-amt">' + esc(formatAmount(g.totalUsd)) + '</span>' +
            '<span class="vn-gb-arrow" aria-hidden="true">↗</span>' +
          '</span>';
        headBtn.addEventListener('click', function () {
          popIntoGroup({ kind: g.kind, key: g.key, label: g.label });
        });
        box.appendChild(headBtn);

        var pad = 5;
        var innerW = Math.max(40, w - pad * 2);
        var fullInnerH = Math.max(48, h - headH - pad - 4);

        // Subdivide this Stage/Sector box into readable proportional company tiles,
        // guaranteeing every rendered tile meets strict minimum width & height so
        // no card ever gets squeezed into a tiny sliver. Overflow goes to the
        // dedicated full-width "+N more →" button below the sub-tiles.
        var MIN_SUB_W = 92;
        var MIN_SUB_H = 70;
        function buildSubRects(slice, availH) {
          var raw = slice.map(function (r) { return Math.pow(Math.max(4e6, r.amountUsd || 4e6), 0.34); });
          var maxWLocal = Math.max.apply(null, [1].concat(raw));
          var floorLocal = maxWLocal * 0.45;
          var items = slice.map(function (r, idx) {
            return { kind: 'round', round: r, weight: Math.max(raw[idx], floorLocal) };
          });
          return layoutTreemap(items, 0, 0, innerW, availH, 5);
        }
        function allTilesComfortable(listRects) {
          if (!listRects.length) return true;
          for (var ri = 0; ri < listRects.length; ri++) {
            if (listRects[ri].w < MIN_SUB_W || listRects[ri].h < MIN_SUB_H) return false;
          }
          return true;
        }

        var innerH = fullInnerH;
        var shownCos = topCos;
        var subRects = buildSubRects(topCos, fullInnerH);
        if (!allTilesComfortable(subRects) && topCos.length > 1) {
          var moreBarH = 35;
          innerH = Math.max(48, fullInnerH - moreBarH);
          var maxByArea = Math.max(1, Math.min(topCos.length - 1, Math.floor((innerW * innerH) / (MIN_SUB_W * MIN_SUB_H * 0.85)) + 1));
          shownCos = topCos.slice(0, 1);
          subRects = buildSubRects(shownCos, innerH);
          for (var k = maxByArea; k >= 1; k--) {
            var candSlice = topCos.slice(0, k);
            var candRects = buildSubRects(candSlice, innerH);
            if (allTilesComfortable(candRects) || k === 1) {
              shownCos = candSlice;
              subRects = candRects;
              break;
            }
          }
        }
        var hiddenCount = topCos.length - shownCos.length;

        var subStage = document.createElement('div');
        subStage.className = 'vn-group-substage';
        subStage.style.width = innerW + 'px';
        subStage.style.height = innerH + 'px';
        subRects.forEach(function (sr) {
          var sw = Math.round(sr.w), sh = Math.round(sr.h);
          var r = sr.item.round;
          var rsm = stageMeta(r.stageGroup);
          var isTiny = sw < 92 || sh < 66;
          var isNarrowSub = sw < 84 && sh >= 92;
          var showFav = sw >= 78 && sh >= 56;
          var lead = r.leadInvestors && r.leadInvestors[0] ? r.leadInvestors[0] : (r.investors && r.investors[0] ? r.investors[0] : '');
          var desc = r.company.description || r.summary || '';
          var descLines = (sw >= 122 && sh >= 122) ? Math.max(1, Math.min(3, Math.floor((sh - 94) / 17))) : 0;
          var showLead = sw >= 132 && sh >= 84 && !!lead;
          var sectorLabel = r.company.sector || 'Startup';

          // Context-aware cross-dimension hint:
          // - Inside By Stage -> show Sector pill (colored Lucide icon + text on roomy cards, colored Lucide icon pill on compact cards)
          // - Inside By Sector -> show Stage badge (Seed / Ser A / Ser B / C+ or Seed / A / B / C+)
          var metaHintHtml = '';
          var botLeftHtml = '';
          if (g.kind === 'sector') {
            var stageText = sw >= 120 ? rsm.short : rsm.mini;
            botLeftHtml = sh >= 58 ? stageBadgeHtml(r.stageGroup, stageText, 'is-xs') : '<span></span>';
            if (showLead) {
              metaHintHtml = '<div class="vn-sub-meta"><span class="vn-sub-lead">' + esc(lead) + '</span></div>';
            }
          } else {
            var showSecRow = sw >= 108 && sh >= 78;
            if (showSecRow) {
              var secTxt = sw >= 148 ? sectorLabel : shortSectorLabel(sectorLabel);
              metaHintHtml = '<div class="vn-sub-meta-row">' + sectorBadgeHtml(sectorLabel, secTxt, 'is-sub', 12) + '</div>';
              botLeftHtml = showLead ? '<span class="vn-sub-lead">' + esc(lead) + '</span>' : '<span></span>';
            } else if (sh >= 62 && sw >= 68) {
              botLeftHtml = sectorIconBadgeHtml(sectorLabel, 12, 'vn-sub-sec-ico');
            } else {
              botLeftHtml = '<span></span>';
            }
          }

          var subBtn = document.createElement('button');
          subBtn.type = 'button';
          subBtn.className = 'vn-subtile' + (isTiny ? ' is-tiny' : '') + (isNarrowSub ? ' is-narrow' : '') + (r.id === state.selectedRoundId ? ' is-selected' : '');
          subBtn.dataset.roundId = r.id;
          subBtn.title = r.company.name + ' · ' + r.amountDisplay + ' ' + r.stage + ' · ' + sectorLabel;
          subBtn.style.left = Math.round(sr.x) + 'px';
          subBtn.style.top = Math.round(sr.y) + 'px';
          subBtn.style.width = sw + 'px';
          subBtn.style.height = sh + 'px';
          subBtn.style.setProperty('--b-color', rsm.color);
          subBtn.style.setProperty('--b-border', rsm.border || '#dfe2ee');
          subBtn.style.setProperty('--b-border-dark', rsm.borderDark || '#303952');
          subBtn.style.setProperty('--b-ink', rsm.ink);
          subBtn.style.setProperty('--b-ink-dark', rsm.inkDark || '#93a4ff');

          subBtn.innerHTML =
            '<div class="vn-sub-top">' +
              '<div class="vn-sub-head">' +
                (showFav ? faviconImgHtml(r.company.faviconUrl, r.company.name, 'is-xs') : '') +
                '<span class="vn-sub-name">' + esc(r.company.name) + '</span>' +
              '</div>' +
              metaHintHtml +
            '</div>' +
            (descLines > 0 && desc ? '<div class="vn-sub-desc" style="-webkit-line-clamp:' + descLines + '">' + esc(desc) + '</div>' : '') +
            '<div class="vn-sub-bot">' +
              botLeftHtml +
              '<span class="vn-sub-amt">' + esc(r.amountDisplay) + '</span>' +
            '</div>';

          subBtn.addEventListener('click', function () {
            popIntoCompany(r, null, null, rsm.color, false);
          });
          subStage.appendChild(subBtn);
        });

        box.appendChild(subStage);
        if (hiddenCount > 0) {
          var moreBar = document.createElement('button');
          moreBar.type = 'button';
          moreBar.className = 'vn-group-more-btn';
          moreBar.title = 'View all ' + g.rounds.length + ' rounds in ' + g.label;
          var moreText = w >= 210 ? ('+' + hiddenCount + ' more in ' + g.label) : ('+' + hiddenCount + ' more');
          moreBar.innerHTML =
            '<span class="vn-group-more-label">' + esc(moreText) + '</span>' +
            '<span class="vn-group-more-arr" aria-hidden="true">→</span>';
          moreBar.addEventListener('click', function () {
            popIntoGroup({ kind: g.kind, key: g.key, label: g.label });
          });
          box.appendChild(moreBar);
        }
        stageEl.appendChild(box);
      });
      return;
    }

    // LEVEL 1 / ALL DEALS / WATCHLIST: Proportional Company Rounded-Rectangle Treemap
    if (!rounds.length) {
      host.style.height = 'auto';
      host.innerHTML =
        '<div class="vn-graph-empty">' +
          '<div class="vn-graph-empty-title">No rounds match this filter</div>' +
          '<div class="vn-graph-empty-sub">Click ← Back or clear your search filter to see all deals.</div>' +
        '</div>';
      return;
    }

    var hasBackTile = !!((state.activeGroup || hasCrossFilter()) && !state.query && state.groupBy !== 'all' && state.groupBy !== 'watchlist');
    var parentLabel = (state.activeGroup && hasCrossFilter())
      ? state.activeGroup.label
      : (state.groupBy === 'sector' ? 'Sectors' : 'Stages');
    var visibleRounds = rounds.slice();
    var rawCoWeights = visibleRounds.map(function (r) { return Math.pow(Math.max(4e6, r.amountUsd || 4e6), 0.32); });
    var maxCoW = Math.max.apply(null, [1].concat(rawCoWeights));
    var floorRatio = visibleRounds.length > 18 ? 0.45 : 0.36;
    var weightedCos = visibleRounds.map(function (r, i) {
      return { round: r, weight: Math.max(rawCoWeights[i], maxCoW * floorRatio) };
    });

    if (isNarrow) {
      host.style.minHeight = '';
      host.style.height = 'auto';
      var backBarHtml = hasBackTile
        ? '<button type="button" class="vn-back-tile is-mobile-bar" id="vn-canvas-back-btn"><span class="vn-back-arrow">←</span><span class="vn-back-word">Back to ' + esc(parentLabel) + '</span></button>'
        : '';
      host.innerHTML = backBarHtml + '<div class="vn-bento-grid' + (animate ? ' is-entering' : '') + '"></div>';
      var mBack = el('vn-canvas-back-btn');
      if (mBack) mBack.addEventListener('click', popBackOneLevel);
      var bentoEl = host.querySelector('.vn-bento-grid');
      weightedCos.slice().sort(function (a, b) { return b.weight - a.weight; }).forEach(function (entry) {
        var r = entry.round, sm = stageMeta(r.stageGroup);
        var isWide = entry.weight >= maxCoW * 0.72 && visibleRounds.length > 2;
        var built = buildCompanyTileContent(r, isWide ? 300 : 155, isWide ? 132 : 104);
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'vn-tile vn-tile-company' + (isWide ? ' is-wide' : '') + (r.id === state.selectedRoundId ? ' is-selected' : '');
        btn.dataset.roundId = r.id;
        btn.style.setProperty('--b-color', sm.color);
        btn.style.setProperty('--b-bg', sm.bg);
        btn.style.setProperty('--b-ink', sm.ink);
        btn.style.setProperty('--t-logo-sz', built.logoSz + 'px');
        btn.style.setProperty('--t-name-fs', built.nameFs.toFixed(1) + 'px');
        btn.style.setProperty('--t-amt-fs', built.amtFs.toFixed(1) + 'px');
        btn.innerHTML = built.html;
        btn.addEventListener('click', function () { popIntoCompany(r, null, null, sm.color, false); });
        bentoEl.appendChild(btn);
      });
      return;
    }

    var backW = hasBackTile ? 78 : 0;
    var backGap = hasBackTile ? 8 : 0;
    var mapW = Math.max(220, W - backW - backGap);
    var cols = Math.max(2, Math.floor(mapW / 148));
    var H = Math.round(visibleRounds.length <= 6
      ? 460
      : visibleRounds.length <= 16
        ? Math.max(480, Math.ceil(visibleRounds.length / cols) * 116)
        : Math.ceil(visibleRounds.length / cols) * 112);

    var rects = layoutTreemap(weightedCos, 0, 0, mapW, H, 7);
    host.style.minHeight = H + 'px';
    host.style.height = H + 'px';

    var railH = Math.min(H - 8, 380);
    var backTileHtml = hasBackTile
      ? '<button type="button" class="vn-back-tile is-map-rail" id="vn-canvas-back-btn" style="width:' + backW + 'px;height:' + railH + 'px" title="Back to All ' + esc(parentLabel) + '">' +
          '<span class="vn-back-arrow">←</span>' +
          '<span class="vn-back-word">Back</span>' +
          '<span class="vn-back-parent">' + esc(parentLabel) + '</span>' +
        '</button>'
      : '';

    host.innerHTML =
      '<div class="vn-level1-shell' + (animate ? ' is-entering' : '') + '" style="min-height:' + H + 'px">' +
        backTileHtml +
        '<div class="vn-treemap-stage" style="width:' + mapW + 'px;height:' + H + 'px"></div>' +
      '</div>';

    var stageEl = host.querySelector('.vn-treemap-stage');
    var canvasBack = el('vn-canvas-back-btn');
    if (canvasBack) canvasBack.addEventListener('click', popBackOneLevel);

    rects.forEach(function (rect) {
      var r = rect.item.round, sm = stageMeta(r.stageGroup);
      var w = rect.w, h = rect.h;
      var built = buildCompanyTileContent(r, w, h);
      var selected = r.id === state.selectedRoundId;

      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'vn-tile vn-tile-company' + (built.compact ? ' is-compact' : '') + (selected ? ' is-selected' : '');
      btn.dataset.roundId = r.id;
      btn.style.left = Math.round(rect.x) + 'px';
      btn.style.top = Math.round(rect.y) + 'px';
      btn.style.width = Math.round(w) + 'px';
      btn.style.height = Math.round(h) + 'px';
      btn.style.setProperty('--b-color', sm.color);
      btn.style.setProperty('--b-border', sm.border || '#dfe2ee');
      btn.style.setProperty('--b-border-dark', sm.borderDark || '#303952');
      btn.style.setProperty('--b-bg', sm.bg);
      btn.style.setProperty('--b-ink', sm.ink);
      btn.style.setProperty('--b-ink-dark', sm.inkDark || '#93a4ff');
      btn.style.setProperty('--t-logo-sz', built.logoSz + 'px');
      btn.style.setProperty('--t-name-fs', built.nameFs.toFixed(1) + 'px');
      btn.style.setProperty('--t-amt-fs', built.amtFs.toFixed(1) + 'px');
      btn.innerHTML = built.html;

      btn.addEventListener('click', function () {
        popIntoCompany(r, rect.x + w / 2, rect.y + h / 2, sm.color, false);
      });
      stageEl.appendChild(btn);
    });
  }

  function buildDossierInnerHtml(round, fullHistory) {
    var co = round.company || {};
    var sm = stageMeta(round.stageGroup);
    var watched = isWatched(round.companySlug);

    var foundersHtml = (round.founders && round.founders.length)
      ? round.founders.map(function (f) {
          return '<span class="vn-person-chip"><strong>' + esc(f.name) + '</strong>' + (f.role ? ' <span>' + esc(f.role) + '</span>' : '') + '</span>';
        }).join('')
      : '<span class="vn-muted">Leadership details pending deep dive</span>';

    var leads = round.leadInvestors || [];
    var others = (round.investors || []).filter(function (inv) { return leads.indexOf(inv) < 0; });
    var investorsHtml =
      leads.map(function (inv) { return '<span class="vn-inv-chip is-lead">★ ' + esc(inv) + ' <em>Lead</em></span>'; }).join('') +
      others.map(function (inv) { return '<span class="vn-inv-chip">' + esc(inv) + '</span>'; }).join('');
    if (!investorsHtml) investorsHtml = '<span class="vn-muted">Undisclosed investors</span>';

    var linksHtml = '';
    if (co.website) {
      linksHtml += '<a class="vn-link-btn is-primary" href="' + esc(co.website) + '" target="_blank" rel="noopener" data-click-kind="company_website" data-click-slug="' + esc(round.companySlug) + '">Visit ' + esc(co.domain || 'website') + ' ↗</a>';
    }
    (round.newsLinks || []).forEach(function (nl) {
      linksHtml += '<a class="vn-link-btn" href="' + esc(nl.url) + '" target="_blank" rel="noopener" data-click-kind="round_news" data-click-slug="' + esc(round.companySlug) + '">' + esc(nl.source || hostname(nl.url) || 'Funding news') + ' ↗</a>';
    });
    if (round.companySlug) {
      linksHtml += '<a class="vn-link-btn" href="/startup/' + encodeURIComponent(round.companySlug) + '">Dossier page</a>';
    }

    var historyHtml = '';
    if (fullHistory && fullHistory.length > 1) {
      historyHtml = '<div class="vn-dossier-history">' +
        '<div class="vn-dossier-subhead">Funding history (' + fullHistory.length + ' rounds)</div>' +
        '<div class="vn-history-list">' +
        fullHistory.map(function (hr) {
          var hsm = stageMeta(hr.stageGroup);
          return '<span class="vn-history-item' + (hr.id === round.id ? ' is-current' : '') + '">' +
            '<span class="vn-stage-dot" style="background:' + hsm.bg + ';color:' + hsm.ink + '">' + esc(hr.stage) + '</span> ' +
            '<strong>' + esc(hr.amountDisplay) + '</strong> · ' + esc(formatShortDate(hr.announcedDate)) +
          '</span>';
        }).join('') +
        '</div></div>';
    }

    return '<div class="vn-dossier-head">' +
        '<div class="vn-dossier-ident">' +
          faviconImgHtml(co.faviconUrl, co.name, 'is-lg') +
          '<div class="vn-dossier-titles">' +
            '<div class="vn-dossier-name-row">' +
              '<h3 class="vn-dossier-name">' + esc(co.name) + '</h3>' +
              '<span class="vn-stage-pill" style="background:' + sm.bg + ';color:' + sm.ink + '">' + esc(round.amountDisplay + ' · ' + round.stage) + '</span>' +
              (round.valuationDisplay ? '<span class="vn-val-pill">' + esc(round.valuationDisplay) + ' val</span>' : '') +
            '</div>' +
            '<div class="vn-dossier-meta">' +
              (co.sector ? sectorBadgeHtml(co.sector, co.sector, 'is-dossier', 12) : '') +
              (co.sector && (co.hq || round.announcedDate) ? ' · ' : '') +
              esc([co.hq, formatShortDate(round.announcedDate)].filter(Boolean).join(' · ')) +
            '</div>' +
          '</div>' +
        '</div>' +
        '<button type="button" class="market-company-pin' + (watched ? ' is-pinned' : '') + '" data-watch-slug="' + esc(round.companySlug) + '" data-watch-style="pill">' + (watched ? (LUCIDE_STAR_FILLED + '<span>Watching</span>') : (LUCIDE_STAR + '<span>Watch</span>')) + '</button>' +
      '</div>' +
      (co.description ? '<p class="vn-dossier-desc">' + esc(co.description) + '</p>' : '') +
      (round.summary ? '<p class="vn-dossier-summary">' + esc(round.summary) + '</p>' : '') +
      '<div class="vn-dossier-grid">' +
        '<div class="vn-dossier-block">' +
          '<div class="vn-dossier-subhead">Investors</div>' +
          '<div class="vn-chip-wrap">' + investorsHtml + '</div>' +
        '</div>' +
        '<div class="vn-dossier-block">' +
          '<div class="vn-dossier-subhead">Founders &amp; People</div>' +
          '<div class="vn-chip-wrap">' + foundersHtml + '</div>' +
        '</div>' +
      '</div>' +
      (linksHtml ? '<div class="vn-dossier-links">' + linksHtml + '</div>' : '') +
      historyHtml;
  }

  function wireDossierEvents(container, round) {
    var co = round.company || {};
    var watchBtn = container.querySelector('[data-watch-slug]');
    if (watchBtn) watchBtn.addEventListener('click', function () { toggleWatch(round.companySlug, co.name); });
    container.querySelectorAll('[data-click-kind]').forEach(function (a) {
      a.addEventListener('click', function () {
        fetch('/venture-click?slug=' + encodeURIComponent(a.dataset.clickSlug) + '&kind=' + encodeURIComponent(a.dataset.clickKind), { credentials: 'same-origin', keepalive: true }).catch(function () {});
      });
    });
  }

  function selectRound(round, ensureVisible) {
    if (!round) return;
    popIntoCompany(round, null, null, stageMeta(round.stageGroup).color, true);
    if (state.payload) renderRoundsTable(activeWindowRounds());
    if (ensureVisible) {
      var strip = el('venture-strip');
      if (strip) strip.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }

  function loadCompanyBySlug(slug) {
    fetchCompanyDossier(slug).then(function (data) {
      if (data && data.ok && data.rounds && data.rounds.length) {
        state.focusedHistory = data.rounds;
        selectRound(data.rounds[0], true);
      }
    }).catch(function () {});
  }

  function sortRoundsList(rounds) {
    var dir = state.sortDir === 'asc' ? 1 : -1;
    return rounds.slice().sort(function (a, b) {
      if (state.sort === 'company') return a.company.name.localeCompare(b.company.name) * dir;
      if (state.sort === 'amount') return ((a.amountUsd || 0) - (b.amountUsd || 0)) * dir;
      if (state.sort === 'stage') return a.stage.localeCompare(b.stage) * dir;
      if (state.sort === 'lead') return (a.leadInvestors[0] || '').localeCompare(b.leadInvestors[0] || '') * dir;
      var cmp = String(a.announcedDate).localeCompare(String(b.announcedDate));
      return (cmp !== 0 ? cmp : ((a.amountUsd || 0) - (b.amountUsd || 0))) * dir;
    });
  }

  function renderRoundsTable(rounds) {
    var target = el('venture-rounds-list'); if (!target) return;
    var sorted = sortRoundsList(rounds || []);
    text('venture-rounds-count', sorted.length + ' round' + (sorted.length === 1 ? '' : 's'));
    target.innerHTML = '';
    if (!sorted.length) {
      target.innerHTML = '<div class="vn-table-empty">No matching rounds in this time window.</div>';
      return;
    }
    sorted.forEach(function (r) {
      var sm = stageMeta(r.stageGroup);
      var row = document.createElement('div');
      row.className = 'vn-round-row' + (r.id === state.selectedRoundId ? ' is-selected' : '');
      row.dataset.roundId = r.id;
      row.tabIndex = 0; row.setAttribute('role', 'button');
      var watched = isWatched(r.companySlug);
      row.innerHTML =
        '<span class="vn-row-company">' +
          '<button type="button" class="market-row-pin' + (watched ? ' is-pinned' : '') + '" data-watch-slug="' + esc(r.companySlug) + '" title="' + (watched ? 'Remove from watchlist' : 'Add to watchlist') + '">' + (watched ? '★' : '☆') + '</button>' +
          faviconImgHtml(r.company.faviconUrl, r.company.name, 'is-sm') +
          '<span class="vn-row-ident">' +
            '<span class="vn-row-name">' + esc(r.company.name) + '</span>' +
            '<span class="vn-row-sector">' + esc(r.company.sector) + '</span>' +
          '</span>' +
        '</span>' +
        '<span class="vn-row-amount">' + esc(r.amountDisplay) + '</span>' +
        '<span class="vn-row-stage"><span class="vn-stage-dot" style="background:' + sm.bg + ';color:' + sm.ink + '">' + esc(r.stage) + '</span></span>' +
        '<span class="vn-row-lead">' + esc(r.leadInvestors[0] || r.investors[0] || '—') + '</span>' +
        '<span class="vn-row-date">' + esc(formatShortDate(r.announcedDate)) + '</span>';
      var pinBtn = row.querySelector('[data-watch-slug]');
      if (pinBtn) pinBtn.addEventListener('click', function (ev) { ev.stopPropagation(); toggleWatch(r.companySlug, r.company.name); });
      row.addEventListener('click', function () { selectRound(r, false); });
      row.addEventListener('keydown', function (ev) { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); selectRound(r, false); } });
      target.appendChild(row);
    });
  }

  function hasCustomDates() {
    return !!(state.customFrom || state.customTo);
  }

  function formatCustomDateButtonLabel() {
    var f = state.customFrom, t = state.customTo;
    if (!f && !t) return '';
    if (f && t && f === t) return formatShortDate(f);
    if (f && t) {
      var fs = formatShortDate(f), ts = formatShortDate(t);
      var fp = fs.split(' '), tp = ts.split(' ');
      if (fp.length === 2 && tp.length === 2 && fp[0] === tp[0]) return fp[0] + ' ' + fp[1] + '–' + tp[1];
      return fs + '–' + ts;
    }
    if (f) return 'From ' + formatShortDate(f);
    return 'To ' + formatShortDate(t);
  }

  function formatCustomWindowLabel() {
    var f = state.customFrom, t = state.customTo;
    if (f && t && f === t) return formatShortDate(f);
    if (f && t) return formatShortDate(f) + ' – ' + formatShortDate(t);
    if (f) return 'Since ' + formatShortDate(f);
    if (t) return 'Through ' + formatShortDate(t);
    return '';
  }

  function setDatePickerOpen(open) {
    state.datePickerOpen = !!open;
    var pop = el('venture-date-popover');
    var btn = el('venture-date-btn');
    if (pop) pop.classList.toggle('noshow', !state.datePickerOpen);
    if (btn) btn.setAttribute('aria-expanded', state.datePickerOpen ? 'true' : 'false');
    if (state.datePickerOpen) {
      var fromIn = el('venture-date-from');
      var toIn = el('venture-date-to');
      if (fromIn && !fromIn.value && state.customFrom) fromIn.value = state.customFrom;
      if (toIn && !toIn.value && state.customTo) toIn.value = state.customTo;
      if (fromIn && toIn && !fromIn.value && !toIn.value && state.payload && state.payload.rounds && state.payload.rounds.length) {
        var dates = state.payload.rounds.map(function (r) { return r.announcedDate || ''; }).filter(Boolean).sort();
        if (dates.length) {
          fromIn.value = dates[0];
          toIn.value = dates[dates.length - 1];
        }
      }
    }
  }

  function applyCustomDateFilter(payload) {
    if (!hasCustomDates() || !payload) return payload;
    var f = state.customFrom || '';
    var t = state.customTo || '';
    var filtered = (payload.rounds || []).filter(function (r) {
      var d = String(r.announcedDate || '').slice(0, 10);
      if (!d) return false;
      if (f && d < f) return false;
      if (t && d > t) return false;
      return true;
    });
    var sc = { seed: 0, 'series-a': 0, 'series-b': 0, growth: 0 };
    var totalUsd = 0;
    filtered.forEach(function (r) {
      totalUsd += (r.amountUsd || 0);
      if (sc[r.stageGroup] != null) sc[r.stageGroup]++;
    });
    return {
      ok: true,
      range: 'custom',
      windowLabel: formatCustomWindowLabel(),
      totalUsd: totalUsd,
      totalDisplay: formatAmount(totalUsd),
      roundCount: filtered.length,
      stageCounts: sc,
      hasPrev: false,
      hasNext: false,
      rounds: filtered
    };
  }

  function updateRadarControls(payload) {
    var customOn = hasCustomDates();
    document.querySelectorAll('.vn-range-btn').forEach(function (b) {
      b.classList.toggle('is-selected', !customOn && b.dataset.range === state.range);
    });
    var dateBtn = el('venture-date-btn');
    var dateLbl = el('venture-date-btn-label');
    if (dateBtn) {
      dateBtn.classList.toggle('is-selected', customOn);
      dateBtn.title = customOn ? ('Custom dates: ' + formatCustomWindowLabel()) : 'Custom date range';
    }
    if (dateLbl) {
      var shortLbl = formatCustomDateButtonLabel();
      dateLbl.textContent = shortLbl;
      dateLbl.classList.toggle('noshow', !shortLbl);
    }
    document.querySelectorAll('.vn-group-btn').forEach(function (b) {
      b.classList.toggle('is-selected', b.dataset.stage === state.groupBy);
    });
    text('venture-window-label', payload ? payload.windowLabel : '');
    text('venture-total-pill', payload ? (payload.totalDisplay + ' · ' + payload.roundCount + ' round' + (payload.roundCount === 1 ? '' : 's')) : 'Loading…');
    if (payload) {
      updateStageBreadth(payload.stageCounts);
      var sc = payload.stageCounts || {};
      var metaLine = (payload.windowLabel ? payload.windowLabel + ' · ' : '') +
        payload.totalDisplay + ' across ' + payload.roundCount + ' round' + (payload.roundCount === 1 ? '' : 's') +
        ' (' + (sc.seed || 0) + ' Seed · ' + (sc['series-a'] || 0) + ' Ser A · ' + (sc['series-b'] || 0) + ' Ser B · ' + (sc.growth || 0) + ' C+)';
      text('venture-source-foot', metaLine);
    }
  }

  function loadRadarWindow(keepSelection) {
    var tok = ++state.token;
    saveView();
    var reqRange = hasCustomDates() ? 'all' : state.range;
    var reqOffset = hasCustomDates() ? 0 : state.offset;
    fetchRounds(reqRange, reqOffset, 'all', state.query)
      .then(function (rawPayload) {
        if (tok !== state.token) return;
        var payload = applyCustomDateFilter(rawPayload);
        state.payload = payload;
        if (!keepSelection && !historyCtrl.pendingStartupSlug) {
          state.focusedRound = null;
          state.focusedHistory = null;
        }
        // If active popped group has no rounds in the new time window, return cleanly to overview
        if (state.activeGroup && !activeWindowRounds().length && !historyCtrl.pendingStartupSlug) state.activeGroup = null;
        updateRadarControls(payload);
        var rounds = activeWindowRounds();
        if (keepSelection && state.selectedRoundId) {
          var match = (payload.rounds || []).find(function (r) { return r.id === state.selectedRoundId; });
          if (match) state.focusedRound = match;
        }
        if (historyCtrl.pendingStartupSlug) {
          openPendingStartupIfReady();
        }
        drawFundingGraph(payload, true);
        renderRoundsTable(rounds);
      })
      .catch(function () {
        if (tok !== state.token) return;
        text('venture-total-pill', 'Cache warming');
      });
  }

  /* Left Pane Unified Boards: All | Opinions | Funding | Technical | Podcasts */
  var VN_BOARD_CFG = {
    opinions:  { only: 'opinion',   pill: 'Opinion',   pillCls: 'is-opinion',   fallbackSub: 'Essay',     title: 'Opinions & Company Building', sub: 'Deep essays on markets, product, strategy, and company building from founders, operators, VCs, and independent writers.' },
    technical: { only: 'technical', pill: 'Technical', pillCls: 'is-technical', fallbackSub: 'Deep Dive', title: 'Technical Deep Dives',        sub: 'AI systems, chips, infrastructure, biotech, robotics, and engineering postmortems behind category-defining startups.' },
    podcasts:  { only: 'podcast',   pill: 'Podcast',   pillCls: 'is-podcast',   fallbackSub: 'Episode',   title: 'Venture & Founder Podcasts',  sub: 'High-signal interviews and deep dives with builders, operators, and investors.' }
  };

  var vnCorpusCache = { articles: null, promise: null, savedAt: 0 };
  var uf = { q: '', date: 'all', sector: 'all', geo: 'all', stage: 'all', entity: '', source: 'all', tag: 'all', sort: 'default', open: false };

  function inferGeoRegion(hq, tags) {
    var s = String(hq || '').trim().toLowerCase();
    if (!s && Array.isArray(tags)) {
      for (var i = 0; i < tags.length; i++) {
        var t = String(tags[i] || '').toLowerCase();
        if (t.indexOf('geo:') === 0) {
          var slug = t.slice(4);
          var map = {
            'us-bay-area': 'US — Bay Area', 'us-nyc': 'US — NYC', 'us-other': 'US — Other',
            'uk': 'UK', 'europe': 'Europe', 'india': 'India', 'israel': 'Israel',
            'asia-pacific': 'Asia-Pacific', 'canada': 'Canada', 'latam': 'LATAM',
            'middle-east-africa': 'Middle East & Africa', 'global': 'Global'
          };
          if (map[slug]) return map[slug];
        }
      }
    }
    if (!s) return '';
    if (/san francisco|palo alto|mountain view|menlo park|sunnyvale|redwood city|san mateo|berkeley|oakland|san jose|cupertino|santa clara|bay area|silicon valley/.test(s)) return 'US — Bay Area';
    if (/new york|nyc|brooklyn|manhattan/.test(s)) return 'US — NYC';
    if (/london|cambridge, uk|oxford|manchester|edinburgh|bristol|united kingdom|, uk|britain|england|scotland/.test(s)) return 'UK';
    if (/tel aviv|jerusalem|herzliya|haifa|israel/.test(s)) return 'Israel';
    if (/bengaluru|bangalore|mumbai|delhi|gurugram|gurgaon|hyderabad|chennai|pune|noida|india/.test(s)) return 'India';
    if (/paris|berlin|munich|zurich|stockholm|amsterdam|dublin|madrid|barcelona|milan|lisbon|helsinki|copenhagen|oslo|warsaw|prague|vienna|brussels|tallinn|ljubljana|france|germany|switzerland|sweden|netherlands|ireland|spain|italy|portugal|finland|denmark|norway|poland|estonia|slovenia|austria|belgium|czech|greece|hungary|romania|croatia|slovakia|lithuania|latvia|luxembourg|europe/.test(s)) return 'Europe';
    if (/singapore|tokyo|seoul|sydney|melbourne|hong kong|shanghai|beijing|shenzhen|jakarta|taipei|auckland|japan|korea|australia|china|vietnam|indonesia|asia/.test(s)) return 'Asia-Pacific';
    if (/toronto|vancouver|montreal|waterloo|ottawa|canada/.test(s)) return 'Canada';
    if (/sao paulo|são paulo|mexico city|bogota|bogotá|buenos aires|santiago|brazil|mexico|colombia|argentina|chile|latam/.test(s)) return 'LATAM';
    if (/dubai|abu dhabi|riyadh|cairo|lagos|nairobi|cape town|johannesburg|uae|saudi|egypt|nigeria|kenya|africa/.test(s)) return 'Middle East & Africa';
    if (/boston|cambridge, ma|austin|seattle|los angeles|san diego|chicago|miami|denver|boulder|atlanta|washington|dallas|houston|philadelphia|pittsburgh|portland|salt lake|phoenix|united states|usa|, us|, ca|, tx|, ma|, wa|, ny|, co|, fl|, il|, pa|, ga|, va|, nc|, ut|, az/.test(s)) return 'US — Other';
    return 'Global';
  }

  function vnDateCutoffEpoch(dateKey) {
    var days = dateKey === '1d' ? 1 : dateKey === '7d' ? 7 : dateKey === '30d' ? 30 : dateKey === '90d' ? 90 : 0;
    return days ? Math.floor(Date.now() / 1000) - days * 86400 : 0;
  }
  function vnActiveFilterCount() {
    var n = 0;
    if (uf.date !== 'all') n++;
    if (uf.sector !== 'all') n++;
    if (uf.geo !== 'all') n++;
    if (uf.stage !== 'all') n++;
    if (uf.entity.trim()) n++;
    if (uf.source !== 'all') n++;
    if (uf.tag !== 'all') n++;
    if (uf.sort !== 'default') n++;
    return n;
  }
  function vnHasAnyFilter() {
    return !!uf.q.trim() || vnActiveFilterCount() > 0;
  }
  function ensureVnCorpus(force) {
    if (!force && vnCorpusCache.articles && (Date.now() - vnCorpusCache.savedAt) < 180000) {
      return Promise.resolve(vnCorpusCache.articles);
    }
    if (vnCorpusCache.promise) return vnCorpusCache.promise;
    vnCorpusCache.promise = fetch('/articles.json?limit=500', { credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw Error('HTTP ' + r.status); return r.json(); })
      .then(function (data) {
        var list = Array.isArray(data.articles) ? data.articles : [];
        vnCorpusCache.articles = list;
        vnCorpusCache.savedAt = Date.now();
        vnCorpusCache.promise = null;
        populateVnFilterOptions();
        return list;
      })
      .catch(function (err) { vnCorpusCache.promise = null; throw err; });
    return vnCorpusCache.promise;
  }
  var ufOptions = { sectors: [], geos: [], sources: [], tags: [], entities: [] };
  var ufController = null;
  var VN_DATE_LABELS = { 'all': 'Any time', '1d': 'Today (24h)', '7d': 'Past 7 days', '30d': 'Past 30 days', '90d': 'Past 90 days' };
  var VN_SORT_LABELS = { 'default': 'Ranked / Default', 'newest': 'Newest first', 'votes': 'Most upvoted', 'amount': 'Largest round' };
  var VN_BOARD_LABELS = { 'all': 'All content', 'opinions': 'Opinions', 'funding': 'Funding', 'technical': 'Technical', 'podcasts': 'Podcasts' };

  function populateVnFilterOptions() {
    var sectors = {}, geos = {}, sources = {}, tags = {}, entities = {}, entCounts = {};
    (state.allRoundsCache || []).forEach(function (r) {
      if (r.company && r.company.sector) sectors[r.company.sector] = (sectors[r.company.sector] || 0) + 1;
      var reg = (r.company && (r.company.region || inferGeoRegion(r.company.hq))) || '';
      if (reg) geos[reg] = (geos[reg] || 0) + 1;
      if (r.company && r.company.name) {
        entities[r.company.name] = r.company.name;
        entCounts[r.company.name] = (entCounts[r.company.name] || 0) + 1;
      }
      (r.leadInvestors || []).forEach(function (inv) {
        if (inv) {
          entities[inv] = inv;
          entCounts[inv] = (entCounts[inv] || 0) + 1;
        }
      });
    });
    (vnCorpusCache.articles || []).forEach(function (a) {
      var src = (a.source || '').trim();
      if (src) sources[src] = (sources[src] || 0) + 1;
      var aReg = inferGeoRegion('', a.tags);
      if (aReg && !geos[aReg]) geos[aReg] = (geos[aReg] || 0) + 1;
      (a.tags || []).forEach(function (t) {
        if (String(t).indexOf('geo:') === 0) return;
        if (['opinion','funding','technical','podcast','macro','company'].indexOf(t) < 0) {
          tags[t] = (tags[t] || 0) + 1;
        }
      });
    });
    ufOptions.sectors = Object.keys(sectors)
      .sort(function (a, b) { return (sectors[b] - sectors[a]) || a.localeCompare(b); })
      .map(function (s) { return { value: s, label: s, count: sectors[s] }; });
    ufOptions.geos = Object.keys(geos)
      .sort(function (a, b) { return (geos[b] - geos[a]) || a.localeCompare(b); })
      .map(function (g) { return { value: g, label: g, count: geos[g] }; });
    ufOptions.sources = Object.keys(sources)
      .sort(function (a, b) { return (sources[b] - sources[a]) || a.localeCompare(b); })
      .map(function (s) { return { value: s, label: s, count: sources[s] }; });
    ufOptions.tags = Object.keys(tags)
      .sort(function (a, b) { return (tags[b] - tags[a]) || a.localeCompare(b); })
      .map(function (t) { return { value: t, label: '#' + t, count: tags[t] }; });
    ufOptions.entities = Object.keys(entities)
      .sort(function (a, b) { return ((entCounts[b] || 0) - (entCounts[a] || 0)) || a.localeCompare(b); })
      .map(function (e) { return { value: e, label: e, count: entCounts[e] || 0 }; });
    if (ufController) ufController.refreshStage();
  }
  function vnArticleMatchesFilters(a) {
    var q = uf.q.trim().toLowerCase();
    var src = (a.source || hostname(a.url) || '').trim();
    var round = matchRoundForRow(a.title, a.url);
    var rowGeo = (round && round.company && (round.company.region || inferGeoRegion(round.company.hq))) || inferGeoRegion('', a.tags);
    var rowHq = (round && round.company && round.company.hq) || '';
    if (q) {
      var hay = [a.title || '', src, a.url || '', (a.tags || []).join(' '), rowGeo, rowHq, round ? (round.company.name + ' ' + round.company.sector + ' ' + round.stage + ' ' + (round.investors || []).join(' ')) : ''].join(' ').toLowerCase();
      if (hay.indexOf(q) < 0) return false;
    }
    var cutoff = vnDateCutoffEpoch(uf.date);
    if (cutoff && a.time && Number(a.time) < cutoff) return false;
    if (uf.sector !== 'all') {
      var secLow = uf.sector.toLowerCase();
      var rSec = round && round.company && round.company.sector ? round.company.sector.toLowerCase() : '';
      var tagMatch = (a.tags || []).some(function (t) { return secLow.indexOf(String(t).toLowerCase()) >= 0; });
      if (rSec !== secLow && !tagMatch && (a.title || '').toLowerCase().indexOf(shortSectorLabel(uf.sector).toLowerCase()) < 0) return false;
    }
    if (uf.geo !== 'all') {
      if (rowGeo !== uf.geo) return false;
    }
    if (uf.stage !== 'all') {
      if (!round || round.stageGroup !== uf.stage) return false;
    }
    var ent = uf.entity.trim().toLowerCase();
    if (ent) {
      var eHay = [a.title || '', src, round ? (round.company.name + ' ' + (round.investors || []).join(' ')) : ''].join(' ').toLowerCase();
      if (eHay.indexOf(ent) < 0) return false;
    }
    if (uf.source !== 'all' && src !== uf.source) return false;
    if (uf.tag !== 'all' && (!Array.isArray(a.tags) || a.tags.indexOf(uf.tag) < 0)) return false;
    return true;
  }
  function vnRoundMatchesFilters(r) {
    var q = uf.q.trim().toLowerCase();
    var rGeo = (r.company && (r.company.region || inferGeoRegion(r.company.hq))) || '';
    if (q) {
      var hay = (r.company.name + ' ' + (r.company.description || '') + ' ' + (r.company.sector || '') + ' ' + (r.company.hq || '') + ' ' + rGeo + ' ' + r.stage + ' ' + (r.investors || []).join(' ') + ' ' + (r.founders || []).map(function (f) { return f.name; }).join(' ')).toLowerCase();
      if (hay.indexOf(q) < 0) return false;
    }
    var cutoff = vnDateCutoffEpoch(uf.date);
    if (cutoff && r.announcedDate) {
      var ts = Date.parse(r.announcedDate) / 1000;
      if (isFinite(ts) && ts < cutoff) return false;
    }
    if (uf.sector !== 'all' && (r.company.sector || '') !== uf.sector) return false;
    if (uf.geo !== 'all' && rGeo !== uf.geo) return false;
    if (uf.stage !== 'all' && r.stageGroup !== uf.stage) return false;
    var ent = uf.entity.trim().toLowerCase();
    if (ent) {
      var eHay = (r.company.name + ' ' + (r.investors || []).join(' ') + ' ' + (r.founders || []).map(function (f) { return f.name; }).join(' ')).toLowerCase();
      if (eHay.indexOf(ent) < 0) return false;
    }
    if (uf.source !== 'all') {
      var src = (r.newsLinks && r.newsLinks[0] && r.newsLinks[0].source) || r.company.name || '';
      if (src !== uf.source) return false;
    }
    if (uf.tag !== 'all') {
      var tHay = ((r.company.sector || '') + ' ' + (r.company.description || '')).toLowerCase();
      if (tHay.indexOf(uf.tag.toLowerCase()) < 0) return false;
    }
    return true;
  }
  function vnSortArticles(list) {
    var out = (list || []).slice();
    if (uf.sort === 'newest') out.sort(function (a, b) { return (Number(b.time) || 0) - (Number(a.time) || 0); });
    else if (uf.sort === 'votes') out.sort(function (a, b) { return (Number(b.score) || 1) - (Number(a.score) || 1) || (Number(b.time) || 0) - (Number(a.time) || 0); });
    return out;
  }
  function getVnFilterDimensions() {
    var entDisp = uf.entity.trim();
    return [
      {
        id: 'sector', label: 'Sector', tokenLabel: 'Sector', emptyLabel: 'All sectors',
        value: uf.sector, defaultValue: 'all', showCountInRoot: true,
        displayValue: uf.sector !== 'all' ? uf.sector : 'All sectors',
        tokenDisplay: uf.sector !== 'all' ? shortSectorLabel(uf.sector) : '',
        placeholder: 'Filter sectors…', options: ufOptions.sectors
      },
      {
        id: 'geo', label: 'Geography', tokenLabel: 'Geo', emptyLabel: 'All regions',
        value: uf.geo, defaultValue: 'all', showCountInRoot: true,
        placeholder: 'Filter regions…', options: ufOptions.geos
      },
      {
        id: 'stage', label: 'Stage', tokenLabel: 'Stage', emptyLabel: 'All stages',
        value: uf.stage, defaultValue: 'all',
        displayValue: uf.stage !== 'all' ? stageMeta(uf.stage).label : 'All stages',
        tokenDisplay: uf.stage !== 'all' ? stageMeta(uf.stage).label : '',
        options: [
          { value: 'seed', label: 'Seed' },
          { value: 'series-a', label: 'Series A' },
          { value: 'series-b', label: 'Series B' },
          { value: 'growth', label: 'Series C+' }
        ]
      },
      {
        id: 'date', label: 'Date', tokenLabel: 'Date', emptyLabel: 'Any time',
        value: uf.date, defaultValue: 'all', displayValue: VN_DATE_LABELS[uf.date] || uf.date,
        tokenDisplay: uf.date === '1d' ? 'Today' : uf.date,
        options: [
          { value: '1d', label: 'Today (24h)' },
          { value: '7d', label: 'Past 7 days' },
          { value: '30d', label: 'Past 30 days' },
          { value: '90d', label: 'Past 90 days' }
        ]
      },
      {
        id: 'entity', label: 'Company / Investor', tokenLabel: 'Entity', emptyLabel: 'Any company or VC',
        value: uf.entity, defaultValue: '', displayValue: entDisp, tokenDisplay: entDisp,
        freeText: true, placeholder: 'Type startup or investor (e.g. Embo, a16z)…',
        options: ufOptions.entities
      },
      {
        id: 'source', label: 'Source', tokenLabel: 'Source', emptyLabel: 'All sources',
        value: uf.source, defaultValue: 'all', showCountInRoot: true,
        placeholder: 'Filter sources…', options: ufOptions.sources
      },
      {
        id: 'tag', label: 'Topic Tag', tokenLabel: 'Tag', tokenPrefix: '', emptyLabel: 'All tags',
        value: uf.tag, defaultValue: 'all', showCountInRoot: true, compactOptions: true,
        displayValue: uf.tag !== 'all' ? ('#' + uf.tag) : 'All tags',
        tokenDisplay: '#' + uf.tag,
        placeholder: 'Filter tags…', options: ufOptions.tags
      },
      {
        id: 'type', label: 'Content', tokenLabel: 'Board', emptyLabel: 'All content',
        value: state.feedMode, defaultValue: 'all', omitToken: true,
        displayValue: VN_BOARD_LABELS[state.feedMode] || 'All content',
        options: [
          { value: 'all', label: 'All content' },
          { value: 'opinions', label: 'Opinions' },
          { value: 'funding', label: 'Funding' },
          { value: 'technical', label: 'Technical' },
          { value: 'podcasts', label: 'Podcasts' }
        ]
      },
      {
        id: 'sort', label: 'Sort', tokenLabel: 'Sort', emptyLabel: 'Ranked / Default',
        value: uf.sort, defaultValue: 'default', omitToken: uf.sort === 'newest',
        displayValue: VN_SORT_LABELS[uf.sort] || uf.sort,
        options: [
          { value: 'default', label: 'Ranked / Default' },
          { value: 'newest', label: 'Newest first' },
          { value: 'votes', label: 'Most upvoted' },
          { value: 'amount', label: 'Largest round' }
        ]
      }
    ];
  }
  function syncVnFilterChrome(matchCount) {
    if (ufController) ufController.sync(matchCount, 'items');
    var newBtn = el('uf-sort-new');
    if (newBtn) {
      var isNew = uf.sort === 'newest';
      newBtn.classList.toggle('is-active', isNew);
      newBtn.setAttribute('aria-pressed', isNew ? 'true' : 'false');
    }
  }
  function renderVnArticleCardHtml(a, overrideCfg) {
    var cat = (a.category || '').toLowerCase();
    var cfg = overrideCfg || (cat === 'podcast' ? VN_BOARD_CFG.podcasts : cat === 'technical' ? VN_BOARD_CFG.technical : VN_BOARD_CFG.opinions);
    var round = matchRoundForRow(a.title, a.url);
    var dom = hostname(a.url);
    var fav = (round && round.company && round.company.faviconUrl) || (dom ? 'https://www.google.com/s2/favicons?domain=' + encodeURIComponent(dom) + '&sz=64' : '');
    var ageStr = formatRelativeAge(a.time);
    var exactDate = a.time ? new Date(a.time * 1000).toLocaleString() : '';
    var rawSrc = (a.source || '').trim();
    var cleanSrc = rawSrc && rawSrc.toLowerCase() !== (dom || '').toLowerCase() ? rawSrc : cfg.fallbackSub;
    var liveScore = (typeof a.score === 'number' && isFinite(a.score)) ? a.score : 1;
    if (a.id) {
      var scNode = document.getElementById('score_' + a.id);
      if (scNode) {
        var parsed = parseInt(scNode.textContent, 10);
        if (!isNaN(parsed)) liveScore = parsed;
      }
    }
    var boardKey = cfg.only === 'podcast' ? 'podcasts' : cfg.only === 'technical' ? 'technical' : 'opinions';
    var pillHtml = '<button type="button" class="feed-pill vn-feed-pill ' + cfg.pillCls + ' is-clickable" data-uf-board="' + boardKey + '" title="View ' + esc(cfg.pill) + ' board">' + esc(cfg.pill) + '</button>';
    var subHtml = rawSrc && rawSrc.toLowerCase() !== (dom || '').toLowerCase()
      ? '<button type="button" class="feed-meta-sub is-clickable" data-uf-source="' + esc(rawSrc) + '" title="Filter by ' + esc(rawSrc) + '">' + esc(rawSrc) + '</button>'
      : '<span class="feed-meta-sub">' + esc(cleanSrc) + '</span>';
    var geoMetaHtml = '';
    if (round && !overrideCfg) {
      var sm = stageMeta(round.stageGroup);
      var fullLabel = round.amountDisplay + ' · ' + round.stage;
      var compactLabel = fullLabel.length > 13 ? (round.amountDisplay + ' · ' + compactStageText(round.stage)) : fullLabel;
      pillHtml = '<button type="button" class="feed-pill is-stage-colored is-clickable" data-uf-stage="' + esc(round.stageGroup) + '" style="--st-bg:' + sm.bg + ';--st-bg-dark:' + sm.bgDark + ';--st-ink:' + sm.ink + ';--st-ink-dark:' + sm.inkDark + '" title="' + esc(fullLabel) + ' — click to filter by stage">' + esc(compactLabel) + '</button>';
      subHtml = round.company.sector
        ? '<button type="button" class="feed-meta-sub is-clickable" data-uf-sector="' + esc(round.company.sector) + '" title="Filter by ' + esc(round.company.sector) + '">' + esc(shortSectorLabel(round.company.sector)) + '</button>'
        : '<span class="feed-meta-sub">Startup</span>';
      var rr = (round.company && (round.company.region || inferGeoRegion(round.company.hq))) || '';
      var gl = (round.company && round.company.hq) || rr;
      if (gl && rr) {
        geoMetaHtml = '<button type="button" class="feed-meta-geo" data-uf-geo="' + esc(rr) + '" title="Filter by region: ' + esc(rr) + '">📍 ' + esc(gl) + '</button>';
      }
    }
    var topicTags = (a.tags || []).filter(function (t) {
      return String(t).indexOf('geo:') !== 0 && ['opinion','funding','technical','podcast','macro','company'].indexOf(t) < 0;
    }).slice(0, 2);
    var topicsHtml = topicTags.length
      ? '<span class="feed-topic-row">' + topicTags.map(function (t) {
          return '<button type="button" class="feed-topic-pill" data-uf-tag="' + esc(t) + '" title="Filter by #' + esc(t) + '">' + esc(t) + '</button>';
        }).join('') + '</span>'
      : '';
    var dispTitle = String(a.title || '');
    var rawBroadcaster = String(a.source || '').replace(/\s*\((?:youtube|apple(?:\s+podcasts)?|spotify|podcast|video|audio)\)\s*$/i, '').trim();
    var isPodOrGeneric = (cfg.only === 'podcast' || (a.category || '').toLowerCase() === 'podcast') || /^(?:youtube\.com|youtu\.be|podcasts\.apple\.com|open\.spotify\.com|spotify\.com|overcast\.fm|pocketcasts\.com|transistor\.fm|simplecast\.com|megaphone\.fm|omny\.fm|anchor\.fm|vimeo\.com|medium\.com|substack\.com)$/i.test(dom || '');
    if (isPodOrGeneric && rawBroadcaster && !/^(?:podcast|podcasts|episode|video|youtube|apple podcasts|spotify|substack|medium|venture news)$/i.test(rawBroadcaster)) {
      var tl0 = dispTitle.toLowerCase(), sl0 = rawBroadcaster.toLowerCase(), fw0 = sl0.split(/\s+/)[0] || '';
      if (tl0.indexOf(sl0) < 0 && !(fw0.length >= 5 && tl0.indexOf(fw0) === 0)) {
        dispTitle = rawBroadcaster + ': ' + dispTitle;
      }
    }
    return '<article class="feed-card vn-feed-card">' +
      upvoteControlHtml({ id: a.id, url: a.url, title: a.title, source: a.source || dom, tags: a.tags || [cfg.only], score: liveScore, voted: a.voted === true }) +
      '<div class="feed-card-inner">' +
        '<div class="feed-body">' +
          '<div class="feed-content">' +
            '<div class="feed-hl"><a href="' + esc(a.url) + '" target="_blank" rel="noopener">' + esc(dispTitle) + '</a></div>' +
            '<div class="feed-foot">' +
              feedFaviconHtml(fav, cleanSrc || dom) +
              (dom ? '<span class="feed-foot-domain">' + esc(dom) + '</span>' : '') +
              (a.id ? (dom ? '<span class="feed-dot"> · </span>' : '') + '<a class="feed-foot-link" href="/item?id=' + encodeURIComponent(a.id) + '">' + esc(formatCommentsLabel(a.comments)) + '</a>' : '') +
              topicsHtml +
            '</div>' +
          '</div>' +
        '</div>' +
        '<div class="feed-meta-col">' +
          pillHtml +
          '<div class="feed-meta-bot">' +
            subHtml +
            (ageStr ? '<span class="feed-meta-age" title="' + esc(exactDate) + '">' + esc(ageStr) + '</span>' : '') +
          '</div>' +
          geoMetaHtml +
        '</div>' +
      '</div>' +
    '</article>';
  }
  var VN_BOARD_PER_PAGE = 40;

  function buildClientPaginationHtml(total, page, perPage) {
    var pages = Math.max(1, Math.ceil(total / perPage));
    if (pages <= 1) return '';
    var cur = Math.min(pages, Math.max(1, page || 1));
    var start = (cur - 1) * perPage + 1;
    var stop = Math.min(total, cur * perPage);
    var nums = [];
    if (pages <= 7) {
      for (var i = 1; i <= pages; i++) nums.push(i);
    } else {
      var pts = [1, 2, cur - 1, cur, cur + 1, pages - 1, pages].filter(function (n, idx, arr) {
        return n >= 1 && n <= pages && arr.indexOf(n) === idx;
      }).sort(function (a, b) { return a - b; });
      for (var j = 0; j < pts.length; j++) {
        if (j > 0 && pts[j] - pts[j - 1] > 1) nums.push('gap');
        nums.push(pts[j]);
      }
    }
    var prevSvg = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg>';
    var nextSvg = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg>';
    var btns = '';
    btns += cur > 1
      ? '<button type="button" class="feed-pag-btn is-nav" data-board-page="' + (cur - 1) + '">' + prevSvg + '<span>Prev</span></button>'
      : '<span class="feed-pag-btn is-nav is-disabled" aria-disabled="true">' + prevSvg + '<span>Prev</span></span>';
    nums.forEach(function (tok) {
      if (tok === 'gap') btns += '<span class="feed-pag-gap" aria-hidden="true">…</span>';
      else if (tok === cur) btns += '<span class="feed-pag-btn is-page is-active" aria-current="page">' + tok + '</span>';
      else btns += '<button type="button" class="feed-pag-btn is-page" data-board-page="' + tok + '">' + tok + '</button>';
    });
    btns += cur < pages
      ? '<button type="button" class="feed-pag-btn is-nav" data-board-page="' + (cur + 1) + '"><span>Next</span>' + nextSvg + '</button>'
      : '<span class="feed-pag-btn is-nav is-disabled" aria-disabled="true"><span>Next</span>' + nextSvg + '</span>';
    return '<nav class="feed-pagination" aria-label="Board pagination">' +
      '<div class="feed-pag-controls">' + btns + '</div>' +
      '<span class="feed-pag-meta">' + start + '–' + stop + ' of ' + total + '</span>' +
    '</nav>';
  }

  function wireClientPagination(container, onPage) {
    if (!container) return;
    container.querySelectorAll('[data-board-page]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var next = parseInt(btn.getAttribute('data-board-page'), 10);
        if (!isNaN(next) && next >= 1) {
          state.boardPage = next;
          syncUrlState('push');
          onPage();
          var intro = el('feed-intro');
          if (intro && intro.scrollIntoView) intro.scrollIntoView({ behavior: 'smooth', block: 'start' });
          else window.scrollTo({ top: 0, behavior: 'smooth' });
        }
      });
    });
  }

  function renderVnFilteredAll() {
    var panel = el('venture-feed-panel'), box = el('bigbox'); if (!panel || !box) return;
    if (!vnHasAnyFilter()) {
      box.classList.remove('is-company-filtered');
      updateFeedTabs('Ranked blend of essays, funding, technical & podcasts');
      syncVnFilterChrome();
      return;
    }
    box.classList.add('is-company-filtered');
    if (!vnCorpusCache.articles) {
      panel.innerHTML = '<div class="company-articles-loading">Searching all stories…</div>';
      ensureVnCorpus(false).then(function () { if (state.feedMode === 'all') renderVnFilteredAll(); }).catch(function () {});
      return;
    }
    var filtered = vnSortArticles(vnCorpusCache.articles.filter(vnArticleMatchesFilters));
    var totalPages = Math.max(1, Math.ceil(filtered.length / VN_BOARD_PER_PAGE));
    if (state.boardPage > totalPages) state.boardPage = totalPages;
    if (state.boardPage < 1) state.boardPage = 1;
    var pageItems = filtered.slice((state.boardPage - 1) * VN_BOARD_PER_PAGE, state.boardPage * VN_BOARD_PER_PAGE);
    updateFeedTabs(filtered.length + ' matching ' + (filtered.length === 1 ? 'item' : 'items'));
    syncVnFilterChrome(filtered.length);
    var filteredHtml = '';
    if (pageItems.length) {
      var adAt = pageItems.length >= 5 ? 4 : (pageItems.length >= 3 ? 2 : -1);
      filteredHtml = pageItems.map(function (a, idx) {
        var h = renderVnArticleCardHtml(a, null);
        if (idx === adAt && typeof window.createSmallDocsInlineSlotHtml === 'function') {
          h += window.createSmallDocsInlineSlotHtml('venture', 0);
        }
        return h;
      }).join('');
    } else {
      filteredHtml = '<div class="vn-table-empty">No matching stories found. Try widening or resetting your filters.</div>';
    }
    var onlyNewest = uf.sort === 'newest' && !uf.q.trim() && uf.date === 'all' && uf.sector === 'all' && uf.geo === 'all' && uf.stage === 'all' && !uf.entity.trim() && uf.source === 'all' && uf.tag === 'all';
    panel.innerHTML =
      '<div class="vn-feed-head"><div><h2>' + (onlyNewest ? 'Newest stories (' : 'Filtered results (') + filtered.length + ')</h2></div></div>' +
      '<div class="vn-unified-list">' + filteredHtml + '</div>' +
      buildClientPaginationHtml(filtered.length, state.boardPage, VN_BOARD_PER_PAGE);
    wireUnifiedVotes(panel);
    wireClientPagination(panel, renderVnFilteredAll);
    applyVisitedClasses(panel);
    if (typeof window.mountSmallDocsAds === 'function') window.mountSmallDocsAds(panel);
  }
  function applyVnUniversalFilters() {
    state.boardPage = 1;
    syncVnFilterChrome();
    if (state.feedMode === 'all') renderVnFilteredAll();
    else if (state.feedMode === 'funding') renderFundingFeed();
    else renderArticleBoard(state.feedMode);
  }
  function resetVnUniversalFilters() {
    uf.q = ''; uf.date = 'all'; uf.sector = 'all'; uf.geo = 'all'; uf.stage = 'all'; uf.entity = ''; uf.source = 'all'; uf.tag = 'all'; uf.sort = 'default';
    var searchEl = el('uf-search'); if (searchEl) searchEl.value = '';
    applyVnUniversalFilters();
  }
  function bindVnUniversalFilterBar() {
    if (typeof window.createNativeFilterController === 'function') {
      ufController = window.createNativeFilterController({
        getDimensions: getVnFilterDimensions,
        isOpen: function () { return uf.open; },
        setOpen: function (v) { uf.open = !!v; },
        onBeforeOpen: function () {
          if (!vnCorpusCache.articles) ensureVnCorpus(false).catch(function () {});
        },
        setSearchValue: function (v) {
          uf.q = v || '';
          applyVnUniversalFilters();
        },
        onSelect: function (dimId, val) {
          if (dimId === 'type') {
            if (val === 'all') showAllStoriesFeed();
            else if (val === 'funding') showFundingFeed();
            else showArticleBoard(val);
            return;
          }
          if (dimId === 'date') uf.date = val;
          else if (dimId === 'sector') uf.sector = val;
          else if (dimId === 'geo') uf.geo = val;
          else if (dimId === 'stage') uf.stage = val;
          else if (dimId === 'entity') uf.entity = val;
          else if (dimId === 'source') uf.source = val;
          else if (dimId === 'tag') uf.tag = val;
          else if (dimId === 'sort') uf.sort = val;
          applyVnUniversalFilters();
        },
        onReset: resetVnUniversalFilters
      });
    }
    var sortNewBtn = el('uf-sort-new');
    if (sortNewBtn) {
      sortNewBtn.addEventListener('click', function () {
        uf.sort = (uf.sort === 'newest') ? 'default' : 'newest';
        applyVnUniversalFilters();
      });
    }
    document.addEventListener('click', function (ev) {
      var geoBtn = ev.target && ev.target.closest ? ev.target.closest('[data-uf-geo]') : null;
      if (geoBtn) {
        var g = geoBtn.getAttribute('data-uf-geo') || '';
        uf.geo = (uf.geo === g) ? 'all' : g;
        applyVnUniversalFilters();
        return;
      }
      var tagBtn = ev.target && ev.target.closest ? ev.target.closest('[data-uf-tag]') : null;
      if (tagBtn) {
        var t = tagBtn.getAttribute('data-uf-tag') || '';
        uf.tag = (uf.tag === t) ? 'all' : t;
        applyVnUniversalFilters();
        return;
      }
      var srcBtn = ev.target && ev.target.closest ? ev.target.closest('[data-uf-source]') : null;
      if (srcBtn) {
        var s = srcBtn.getAttribute('data-uf-source') || '';
        uf.source = (uf.source === s) ? 'all' : s;
        applyVnUniversalFilters();
        return;
      }
      var secBtn = ev.target && ev.target.closest ? ev.target.closest('[data-uf-sector]') : null;
      if (secBtn) {
        var sec = secBtn.getAttribute('data-uf-sector') || '';
        uf.sector = (uf.sector === sec) ? 'all' : sec;
        applyVnUniversalFilters();
        return;
      }
      var stgBtn = ev.target && ev.target.closest ? ev.target.closest('[data-uf-stage]') : null;
      if (stgBtn) {
        var stg = stgBtn.getAttribute('data-uf-stage') || '';
        uf.stage = (uf.stage === stg) ? 'all' : stg;
        applyVnUniversalFilters();
        return;
      }
      var boardBtn = ev.target && ev.target.closest ? ev.target.closest('[data-uf-board]') : null;
      if (boardBtn) {
        var b = boardBtn.getAttribute('data-uf-board');
        if (b === 'all') showAllStoriesFeed();
        else if (b === 'funding') showFundingFeed();
        else if (VN_BOARD_CFG[b]) showArticleBoard(b);
      }
    });
  }

  function updateFeedTabs(statusText) {
    ['all', 'opinions', 'funding', 'technical', 'podcasts'].forEach(function (mode) {
      var btn = el('feed-mode-' + mode);
      if (btn) {
        btn.classList.toggle('is-active', state.feedMode === mode);
        btn.setAttribute('aria-pressed', state.feedMode === mode ? 'true' : 'false');
      }
    });
    if (statusText) text('feed-mode-status', statusText);
    var box = el('bigbox');
    if (box) box.classList.toggle('is-company-filtered', state.feedMode !== 'all' || vnHasAnyFilter());
  }

  function showAllStoriesFeed(opts) {
    state.feedMode = 'all';
    state.boardPage = 1;
    saveView();
    if (!(opts && opts.skipHistory)) syncUrlState('push');
    if (vnHasAnyFilter()) {
      renderVnFilteredAll();
    } else {
      updateFeedTabs('Ranked blend of essays, funding, technical & podcasts');
      syncVnFilterChrome();
    }
  }

  function renderArticleBoard(mode) {
    var panel = el('venture-feed-panel'); if (!panel) return;
    var cfg = VN_BOARD_CFG[mode] || VN_BOARD_CFG.opinions;
    var items = boardCaches[cfg.only] || [];
    var filtered = vnSortArticles(items.filter(vnArticleMatchesFilters));
    var totalPages = Math.max(1, Math.ceil(filtered.length / VN_BOARD_PER_PAGE));
    if (state.boardPage > totalPages) state.boardPage = totalPages;
    if (state.boardPage < 1) state.boardPage = 1;
    var pageItems = filtered.slice((state.boardPage - 1) * VN_BOARD_PER_PAGE, state.boardPage * VN_BOARD_PER_PAGE);

    updateFeedTabs(filtered.length + ' ' + cfg.pill.toLowerCase() + (filtered.length === 1 ? ' item' : ' items'));
    syncVnFilterChrome(filtered.length);

    var boardHtml = '';
    if (pageItems.length) {
      var adAt = pageItems.length >= 5 ? 4 : (pageItems.length >= 3 ? 2 : -1);
      boardHtml = pageItems.map(function (a, idx) {
        var h = renderVnArticleCardHtml(a, cfg);
        if (idx === adAt && typeof window.createSmallDocsInlineSlotHtml === 'function') {
          h += window.createSmallDocsInlineSlotHtml('venture', 0);
        }
        return h;
      }).join('');
    } else {
      boardHtml = '<div class="vn-table-empty">' + (items.length ? 'No matching items for these filters. Try resetting filters above.' : 'No items yet — run the daily deep research pipeline to populate this board.') + '</div>';
    }
    panel.innerHTML =
      '<div class="vn-feed-head">' +
        '<div><h2>' + esc(cfg.title) + '</h2><p class="vn-feed-sub">' + esc(cfg.sub) + '</p></div>' +
      '</div>' +
      '<div class="vn-unified-list">' + boardHtml + '</div>' +
      buildClientPaginationHtml(filtered.length, state.boardPage, VN_BOARD_PER_PAGE);

    wireUnifiedVotes(panel);
    wireClientPagination(panel, function () { renderArticleBoard(mode); });
    applyVisitedClasses(panel);
    if (typeof window.mountSmallDocsAds === 'function') window.mountSmallDocsAds(panel);
  }

  function showArticleBoard(mode, opts) {
    var cfg = VN_BOARD_CFG[mode] || VN_BOARD_CFG.opinions;
    state.feedMode = mode;
    state.boardPage = (opts && opts.page >= 1) ? opts.page : 1;
    saveView();
    if (!(opts && opts.skipHistory)) syncUrlState('push');
    updateFeedTabs('Loading ' + cfg.pill.toLowerCase() + '…');
    syncVnFilterChrome();
    fetchBoardCache(cfg.only).then(function () { renderArticleBoard(mode); }).catch(function () {
      var p = el('venture-feed-panel'); if (p) p.textContent = cfg.title + ' temporarily unavailable.';
    });
  }
  function showOpinionsFeed(opts) { showArticleBoard('opinions', opts); }

  function renderFundingFeed() {
    var panel = el('venture-feed-panel'); if (!panel) return;
    var rounds = state.allRoundsCache || [];
    var filtered = rounds.filter(vnRoundMatchesFilters);
    if (uf.sort === 'amount') {
      filtered = filtered.slice().sort(function (a, b) { return (b.amountUsd || 0) - (a.amountUsd || 0); });
    } else if (uf.sort === 'newest') {
      filtered = filtered.slice().sort(function (a, b) { return String(b.announcedDate || '').localeCompare(String(a.announcedDate || '')); });
    }
    var totalPages = Math.max(1, Math.ceil(filtered.length / VN_BOARD_PER_PAGE));
    if (state.boardPage > totalPages) state.boardPage = totalPages;
    if (state.boardPage < 1) state.boardPage = 1;
    var pageRounds = filtered.slice((state.boardPage - 1) * VN_BOARD_PER_PAGE, state.boardPage * VN_BOARD_PER_PAGE);

    var totalUsd = filtered.reduce(function (sum, r) { return sum + (r.amountUsd || 0); }, 0);
    updateFeedTabs(filtered.length + ' funding rounds · ' + formatAmount(totalUsd));
    syncVnFilterChrome(filtered.length);

    var fundingAdAt = pageRounds.length >= 5 ? 4 : (pageRounds.length >= 3 ? 2 : -1);
    panel.innerHTML =
      '<div class="vn-feed-head">' +
        '<div><h2>Funding Rounds Tracker</h2><p class="vn-feed-sub">Every startup round logged with company description, founders, lead investors, website, and press links.</p></div>' +
      '</div>' +
      '<div class="vn-unified-list">' +
        (pageRounds.length ? pageRounds.map(function (r, idx) {
          var sm = stageMeta(r.stageGroup);
          var watched = isWatched(r.companySlug);
          var leadStr = r.leadInvestors.length ? 'Led by ' + r.leadInvestors.join(', ') : (r.investors.slice(0, 2).join(', ') || 'Undisclosed backers');
          var newsLink = r.newsLinks && r.newsLinks[0];
          var headline = (newsLink && newsLink.title) ? newsLink.title : (r.company.name + ' raises ' + r.amountDisplay + ' ' + r.stage);
          var primaryUrl = (newsLink && newsLink.url) || r.company.website || '#';
          var pressDom = newsLink ? (newsLink.source || hostname(newsLink.url)) : (r.company.domain || '');
          var storyId = null;
          var liveScore = null;
          // Match story id from All feed or saved URL votes so upvoting & comments persist on Funding too
          document.querySelectorAll('tr.athing').forEach(function (tr) {
            if (storyId) return;
            var a = tr.querySelector('.titleline > a');
            if (a && ((newsLink && a.getAttribute('href') === newsLink.url) || a.textContent.toLowerCase().indexOf(r.company.name.toLowerCase()) >= 0)) {
              storyId = tr.id;
              var scNode = document.getElementById('score_' + tr.id);
              if (scNode) {
                var parsed = parseInt(scNode.textContent, 10);
                if (!isNaN(parsed)) liveScore = parsed;
              }
            }
          });
          if (!storyId && primaryUrl) {
            var uSaved = readVnVotes(VN_URL_VOTE_KEY)[primaryUrl.toLowerCase()];
            if (uSaved && uSaved.id) storyId = String(uSaved.id);
          }
          var fullLabel = r.amountDisplay + ' · ' + r.stage;
          var compactLabel = fullLabel.length > 13 ? (r.amountDisplay + ' · ' + compactStageText(r.stage)) : fullLabel;
          var coDom = r.company.domain || hostname(r.company.website) || '';
          var showPressDom = pressDom && pressDom.toLowerCase() !== coDom.toLowerCase();
          var relAge = formatShortDate(r.announcedDate) || formatRelativeAge(r.announcedDate);
          var rRegion = (r.company && (r.company.region || inferGeoRegion(r.company.hq))) || '';
          var geoLabel = (r.company && r.company.hq) || rRegion;
          var hasDetails = !!(r.company.description || leadStr);
          return '<article class="feed-card vn-feed-card" data-deal-id="' + esc(r.id) + '">' +
            upvoteControlHtml({ id: storyId, url: primaryUrl, title: headline, source: r.company.name, tags: ['funding', (r.company.sector || '').toLowerCase()].filter(Boolean), score: liveScore == null ? 1 : liveScore }) +
            '<div class="feed-card-inner">' +
              '<div class="feed-body">' +
                '<div class="feed-content">' +
                  '<div class="feed-hl"><a href="' + esc(primaryUrl) + '" target="_blank" rel="noopener">' + esc(headline) + '</a></div>' +
                  '<div class="feed-foot">' +
                    feedFaviconHtml(r.company.faviconUrl, r.company.name) +
                    (showPressDom ? '<span class="feed-foot-domain">' + esc(pressDom) + '</span><span class="feed-dot"> · </span>' : '') +
                    (storyId ? '<a class="feed-foot-link" href="/item?id=' + encodeURIComponent(storyId) + '">comments</a><span class="feed-dot"> · </span>' : '') +
                    '<span class="vn-inline-actions">' +
                      (r.company.website ? '<a class="vn-sub-link" href="' + esc(r.company.website) + '" target="_blank" rel="noopener"><span>Visit ' + esc(coDom || 'site') + '</span>' + LUCIDE_ARROW_UP_RIGHT + '</a>' : '') +
                      '<button type="button" class="vn-sub-radar-btn" data-focus-round="' + esc(r.id) + '"><span>On radar</span>' + LUCIDE_ARROW_RIGHT + '</button>' +
                      (hasDetails ? '<button type="button" class="feed-desc-toggle" data-toggle-desc="1" aria-expanded="false"><span>Details</span>' + LUCIDE_CHEV_DOWN + '</button>' : '') +
                      '<button type="button" class="vn-sub-watch-btn' + (watched ? ' is-pinned' : '') + '" data-watch-slug="' + esc(r.companySlug) + '" data-watch-style="pill">' + (watched ? (LUCIDE_STAR_FILLED + '<span>Watching</span>') : (LUCIDE_STAR + '<span>Watch</span>')) + '</button>' +
                    '</span>' +
                  '</div>' +
                  (hasDetails
                    ? '<div class="feed-desc-panel noshow">' +
                        (r.company.description ? '<div class="feed-desc">' + esc(r.company.description) + '</div>' : '') +
                        (leadStr ? '<div class="feed-desc-meta">' + esc(leadStr) + (r.company.hq ? ' · ' + esc(r.company.hq) : '') + '</div>' : '') +
                      '</div>'
                    : '') +
                '</div>' +
              '</div>' +
              '<div class="feed-meta-col">' +
                '<button type="button" class="feed-pill is-stage-colored is-clickable" data-uf-stage="' + esc(r.stageGroup) + '" style="--st-bg:' + sm.bg + ';--st-bg-dark:' + sm.bgDark + ';--st-ink:' + sm.ink + ';--st-ink-dark:' + sm.inkDark + '" title="' + esc(fullLabel) + ' — click to filter by stage">' + esc(compactLabel) + '</button>' +
                '<div class="feed-meta-bot">' +
                  (r.company.sector
                    ? '<button type="button" class="feed-meta-sub is-clickable" data-uf-sector="' + esc(r.company.sector) + '" title="Filter by ' + esc(r.company.sector) + '">' + esc(shortSectorLabel(r.company.sector)) + '</button>'
                    : '<span class="feed-meta-sub">Startup</span>') +
                  '<span class="feed-meta-age" title="' + esc(formatShortDate(r.announcedDate)) + '">' + esc(relAge) + '</span>' +
                '</div>' +
                (geoLabel && rRegion ? '<button type="button" class="feed-meta-geo" data-uf-geo="' + esc(rRegion) + '" title="Filter by region: ' + esc(rRegion) + '">📍 ' + esc(geoLabel) + '</button>' : '') +
              '</div>' +
            '</div>' +
          '</article>' +
          (idx === fundingAdAt && typeof window.createSmallDocsInlineSlotHtml === 'function'
            ? window.createSmallDocsInlineSlotHtml('venture', 0)
            : '');
        }).join('') : '<div class="vn-table-empty">No matching funding rounds found.</div>') +
      '</div>' +
      buildClientPaginationHtml(filtered.length, state.boardPage, VN_BOARD_PER_PAGE);

    wireUnifiedVotes(panel);
    wireClientPagination(panel, renderFundingFeed);
    applyVisitedClasses(panel);
    if (typeof window.mountSmallDocsAds === 'function') window.mountSmallDocsAds(panel);

    panel.querySelectorAll('[data-toggle-desc]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var content = btn.closest('.feed-content');
        var box = content && content.querySelector('.feed-desc-panel');
        if (!box) return;
        var collapsed = box.classList.toggle('noshow');
        btn.innerHTML = collapsed ? ('<span>Details</span>' + LUCIDE_CHEV_DOWN) : ('<span>Hide</span>' + LUCIDE_CHEV_UP);
        btn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
      });
    });

    var byId = {};
    rounds.forEach(function (r) { byId[r.id] = r; });
    panel.querySelectorAll('[data-focus-round]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        focusRoundInRadar(byId[btn.dataset.focusRound], btn.closest('.feed-card, tr.athing'));
      });
    });
    panel.querySelectorAll('[data-watch-slug]').forEach(function (btn) {
      btn.addEventListener('click', function (ev) {
        ev.stopPropagation();
        toggleWatch(btn.dataset.watchSlug);
      });
    });
  }

  function showFundingFeed(opts) {
    state.feedMode = 'funding';
    state.boardPage = (opts && opts.page >= 1) ? opts.page : 1;
    saveView();
    if (!(opts && opts.skipHistory)) syncUrlState('push');
    updateFeedTabs('Loading funding rounds…');
    fetchAllRoundsCache().then(renderFundingFeed).catch(function () {
      var p = el('venture-feed-panel'); if (p) p.textContent = 'Funding rounds are temporarily unavailable.';
    });
  }

  function bindControls() {
    var toggle = el('venture-toggle');
    if (toggle) toggle.addEventListener('click', function () {
      var strip = el('venture-strip');
      setCollapsed(!strip.classList.contains('is-collapsed'), true);
    });
    var slimBtn = el('venture-slim');
    if (slimBtn) slimBtn.addEventListener('click', function () {
      var layout = document.querySelector('.trader-layout');
      setSlim(!(layout && layout.classList.contains('is-market-slim')), true);
    });
    try {
      if (localStorage.getItem('venture-news.pane-slim.v1') === '1') setSlim(true, false);
    } catch (_) {}
    var expandBtn = el('venture-expand');
    if (expandBtn) expandBtn.addEventListener('click', function () {
      var layout = document.querySelector('.trader-layout');
      setExpanded(!(layout && layout.classList.contains('is-market-expanded')), { pushHistory: true });
    });
    var previewExpand = el('venture-preview-expand');
    if (previewExpand) previewExpand.addEventListener('click', function () { setCollapsed(false, true); });

    document.querySelectorAll('.vn-range-btn').forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.range = btn.dataset.range;
        state.customFrom = '';
        state.customTo = '';
        var fIn = el('venture-date-from'), tIn = el('venture-date-to');
        if (fIn) fIn.value = '';
        if (tIn) tIn.value = '';
        setDatePickerOpen(false);
        state.offset = 0;
        loadRadarWindow(false);
      });
    });
    var dateBtn = el('venture-date-btn');
    var datePop = el('venture-date-popover');
    var dateApply = el('venture-date-apply');
    var dateClear = el('venture-date-clear');
    var dateFromIn = el('venture-date-from');
    var dateToIn = el('venture-date-to');
    function submitCustomDates() {
      var f = dateFromIn ? (dateFromIn.value || '').trim() : '';
      var t = dateToIn ? (dateToIn.value || '').trim() : '';
      if (f && t && f > t) { var tmp = f; f = t; t = tmp; if (dateFromIn) dateFromIn.value = f; if (dateToIn) dateToIn.value = t; }
      state.customFrom = f;
      state.customTo = t;
      setDatePickerOpen(false);
      loadRadarWindow(false);
    }
    if (dateBtn) dateBtn.addEventListener('click', function (ev) {
      ev.stopPropagation();
      setDatePickerOpen(!state.datePickerOpen);
    });
    if (datePop) datePop.addEventListener('click', function (ev) { ev.stopPropagation(); });
    if (dateApply) dateApply.addEventListener('click', submitCustomDates);
    if (dateClear) dateClear.addEventListener('click', function () {
      state.customFrom = '';
      state.customTo = '';
      if (dateFromIn) dateFromIn.value = '';
      if (dateToIn) dateToIn.value = '';
      setDatePickerOpen(false);
      loadRadarWindow(false);
    });
    [dateFromIn, dateToIn].forEach(function (inp) {
      if (inp) inp.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter') { ev.preventDefault(); submitCustomDates(); }
      });
    });
    document.addEventListener('click', function () {
      if (state.datePickerOpen) setDatePickerOpen(false);
    });
    document.querySelectorAll('.vn-group-btn').forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.groupBy = btn.dataset.stage;
        state.activeGroup = null;
        clearCrossFilters();
        state.subfilterOpen = false;
        state.focusedRound = null;
        state.focusedHistory = null;
        saveView();
        syncUrlState('push');
        renderWatchBar();
        if (state.payload) {
          updateRadarControls(state.payload);
          drawFundingGraph(state.payload, true);
          renderRoundsTable(activeWindowRounds());
        }
      });
    });
    var subfilterBtn = el('venture-subfilter-btn');
    if (subfilterBtn) subfilterBtn.addEventListener('click', function () {
      state.subfilterOpen = !state.subfilterOpen;
      renderSubfilterControls();
    });
    var viewDeckBtn = el('venture-view-deck');
    var viewSqBtn = el('venture-view-squares');
    var viewLiBtn = el('venture-view-list');
    if (viewDeckBtn) viewDeckBtn.addEventListener('click', function () {
      if (state.viewMode === 'deck') return;
      state.viewMode = 'deck';
      syncUrlState('replace');
      if (state.payload) drawFundingGraph(state.payload, true);
    });
    if (viewSqBtn) viewSqBtn.addEventListener('click', function () {
      if (state.viewMode === 'squares') return;
      state.viewMode = 'squares';
      syncUrlState('replace');
      if (state.payload) drawFundingGraph(state.payload, true);
    });
    if (viewLiBtn) viewLiBtn.addEventListener('click', function () {
      if (state.viewMode === 'list') return;
      state.viewMode = 'list';
      syncUrlState('replace');
      if (state.payload) drawFundingGraph(state.payload, true);
    });
    var backBtn = el('venture-bubble-back');
    if (backBtn) backBtn.addEventListener('click', popBackOneLevel);
    document.querySelectorAll('.vn-inline-sort-btn').forEach(function (sb) {
      sb.addEventListener('click', function () {
        state.listSort = sb.dataset.lsort || 'date';
        if (state.payload) drawFundingGraph(state.payload, false);
      });
    });
    document.addEventListener('keydown', function (ev) {
      if (ev.key !== 'Escape') return;
      var tag = ev.target && ev.target.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA') return;
      if (state.datePickerOpen) {
        setDatePickerOpen(false);
      } else if (state.subfilterOpen) {
        state.subfilterOpen = false;
        renderSubfilterControls();
      } else if (state.focusedRound || hasCrossFilter() || state.activeGroup || state.query) {
        popBackOneLevel();
      } else {
        var layout = document.querySelector('.trader-layout');
        if (layout && layout.classList.contains('is-market-expanded')) setExpanded(false, { pushHistory: true });
      }
    });
    window.addEventListener('popstate', function () {
      applyUrlState(window.location.search, false);
      if (!state.focusedRound && mobileFeedReturn && isCompactViewport()) {
        returnToMobileFeed();
      }
    });
    var resizeTimer = null;
    window.addEventListener('resize', function () {
      window.clearTimeout(resizeTimer);
      resizeTimer = window.setTimeout(function () {
        if (state.payload) drawFundingGraph(state.payload, false);
      }, 160);
    });
    var prevBtn = el('venture-step-prev'), nextBtn = el('venture-step-next'), latestBtn = el('venture-step-latest');
    if (prevBtn) prevBtn.addEventListener('click', function () { state.offset++; loadRadarWindow(false); });
    if (nextBtn) nextBtn.addEventListener('click', function () { if (state.offset > 0) { state.offset--; loadRadarWindow(false); } });
    if (latestBtn) latestBtn.addEventListener('click', function () { state.offset = 0; loadRadarWindow(false); });

    var searchEl = el('venture-search'), searchTimer = null;
    if (searchEl) searchEl.addEventListener('input', function () {
      window.clearTimeout(searchTimer);
      searchTimer = window.setTimeout(function () {
        state.query = searchEl.value || '';
        loadRadarWindow(false);
      }, 150);
    });

    document.querySelectorAll('.vn-sort-btn').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var key = btn.dataset.sort;
        if (state.sort === key) state.sortDir = state.sortDir === 'asc' ? 'desc' : 'asc';
        else { state.sort = key; state.sortDir = key === 'company' || key === 'lead' ? 'asc' : 'desc'; }
        document.querySelectorAll('.vn-sort-btn').forEach(function (b) {
          b.classList.toggle('is-active', b.dataset.sort === state.sort);
        });
        if (state.payload) renderRoundsTable(activeWindowRounds());
      });
    });

    var tipDismiss = el('feed-tip-dismiss'), tipAlert = el('feed-tip-alert');
    try { if (tipAlert && localStorage.getItem('venture-news.tip-dismissed.v1') === '1') tipAlert.classList.add('noshow'); } catch (_) {}
    if (tipDismiss && tipAlert) tipDismiss.addEventListener('click', function () {
      tipAlert.classList.add('noshow');
      try { localStorage.setItem('venture-news.tip-dismissed.v1', '1'); } catch (_) {}
    });

    var algoToggle = el('feed-algo-toggle'), algoPanel = el('feed-algo-panel');
    if (algoToggle && algoPanel) algoToggle.addEventListener('click', function () {
      var closed = algoPanel.classList.toggle('noshow');
      algoToggle.textContent = closed ? 'How ranking works ▾' : 'How ranking works ▴';
      algoToggle.setAttribute('aria-expanded', closed ? 'false' : 'true');
    });

    var bAll = el('feed-mode-all'), bOp = el('feed-mode-opinions'), bFund = el('feed-mode-funding'), bTech = el('feed-mode-technical'), bPod = el('feed-mode-podcasts');
    if (bAll) bAll.addEventListener('click', function () { showAllStoriesFeed(); });
    if (bOp) bOp.addEventListener('click', function () { showOpinionsFeed(); });
    if (bFund) bFund.addEventListener('click', function () { showFundingFeed(); });
    if (bTech) bTech.addEventListener('click', function () { showArticleBoard('technical'); });
    if (bPod) bPod.addEventListener('click', function () { showArticleBoard('podcasts'); });
  }

  function init() {
    initVisitedTracking();
    if (!el('venture-strip')) {
      setupTopBar();
      return;
    }
    setupVentureLayout();
    bindControls();

    var saved = savedView();
    if (['1d','5d','1w','1mo','3mo','all'].indexOf(saved.range) >= 0) state.range = saved.range;
    if (['stage','sector','all','watchlist'].indexOf(saved.groupBy) >= 0) {
      state.groupBy = (saved.groupBy === 'watchlist' && !readWatchlist().length) ? 'stage' : saved.groupBy;
    }

    var startCollapsed = isCompactViewport() ? true : false;
    setCollapsed(startCollapsed, false);

    if (isHomeFeedPage()) {
      bindVnUniversalFilterBar();
      ensureVnCorpus(false).catch(function () {});
      applyUrlState(window.location.search, true);
    }

    loadRadarWindow(!!historyCtrl.pendingStartupSlug);
    fetchAllRoundsCache().then(function () {
      populateVnFilterOptions();
      openPendingStartupIfReady();
    }).catch(function () {});
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();

/* Podcast quick-jump pills: open any podcast episode on Spotify or Apple Podcasts. */
(function () {
  var SPOTIFY_SVG = '<svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm4.58 14.42a.75.75 0 0 1-1.03.25c-2.82-1.72-6.37-2.11-10.55-1.15a.75.75 0 1 1-.33-1.46c4.57-1.05 8.5-.6 11.66 1.33a.75.75 0 0 1 .25 1.03zm1.22-2.72a.94.94 0 0 1-1.29.31c-3.23-1.98-8.15-2.56-11.97-1.4a.94.94 0 1 1-.55-1.8c4.36-1.32 9.79-.68 13.5 1.6a.94.94 0 0 1 .31 1.29zm.1-2.83C14.03 8.57 7.64 8.36 3.94 9.48a1.12 1.12 0 1 1-.65-2.15c4.25-1.29 11.31-1.04 15.77 1.61a1.12 1.12 0 0 1-1.16 1.93z"/></svg>';
  var APPLE_SVG = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="11" r="2.2"/><path d="M12 13.5V21"/><path d="M7.5 16.2a7 7 0 1 1 9 0"/><path d="M9.6 13.8a3.8 3.8 0 1 1 4.8 0"/></svg>';
  var POD_HOST_RE = /(?:^|\.)(?:podcasts\.apple\.com|open\.spotify\.com|omny\.fm|transistor\.fm|megaphone\.fm|simplecast\.com|overcast\.fm|pocketcasts\.com|acquired\.fm)$/i;

  function cleanPodcastQuery(title, showName) {
    var t = String(title || '').replace(/\s+/g, ' ').trim();
    if (t.indexOf(' | ') > 18) t = t.split(' | ')[0].trim();
    t = t.replace(/\s+[—–-]\s+(?:podcast|episode)$/i, '').replace(/["“”]/g, '').trim();
    var show = String(showName || '').replace(/\s*\((?:youtube|apple(?:\s+podcasts)?|spotify|podcast|video|audio)\)\s*$/i, '').replace(/\s+/g, ' ').trim();
    if (show && /^(?:episode|podcast|startup|essay|deep dive|show)$/i.test(show)) show = '';
    var q = t;
    if (show && t.toLowerCase().indexOf(show.toLowerCase()) < 0) {
      q = show + ' ' + t;
    }
    if (q.length > 74) {
      var cut = q.slice(0, 74);
      var sp = cut.lastIndexOf(' ');
      q = (sp > 35 ? cut.slice(0, sp) : cut).trim();
    }
    return q;
  }

  var EXT_SVG = '<svg class="pod-listen-ext" width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 7h10v10"/><path d="M7 17 17 7"/></svg>';
  var podLinksCache = {};

  function escAttr(s) {
    return String(s || '').replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }

  function isPodcastUrl(href) {
    if (!href) return false;
    try {
      var u = new URL(href, window.location.origin);
      if (u.hostname.indexOf('open.spotify.com') >= 0) {
        return /^\/(?:episode|show)\//i.test(u.pathname);
      }
      return POD_HOST_RE.test(u.hostname);
    } catch (_) { return false; }
  }

  function renderListenPills(row, info) {
    var sp = info && info.spotifyUrl && /^https:\/\/open\.spotify\.com\/(?:episode|show)\//i.test(info.spotifyUrl) ? info.spotifyUrl : '';
    var ap = info && info.appleUrl && /^https:\/\/podcasts\.apple\.com\//i.test(info.appleUrl) ? info.appleUrl : '';
    if (!sp && !ap) {
      row.style.display = 'none';
      row.innerHTML = '';
      return;
    }
    row.style.display = '';
    var spTitle = (info && info.spotifyMatch === 'episode') ? 'Listen to episode on Spotify' : 'Open show on Spotify';
    var html = '<span class="pod-listen-lbl">Listen:</span>';
    if (sp) {
      html += '<a class="pod-listen-pill is-spotify" href="' + escAttr(sp) + '" target="_blank" rel="noopener" title="' + escAttr(spTitle) + '">' +
        SPOTIFY_SVG + '<span>Spotify</span>' + EXT_SVG + '</a>';
    }
    if (ap) {
      html += '<a class="pod-listen-pill is-apple" href="' + escAttr(ap) + '" target="_blank" rel="noopener" title="Listen on Apple Podcasts">' +
        APPLE_SVG + '<span>Apple Podcasts</span>' + EXT_SVG + '</a>';
    }
    row.innerHTML = html;
  }

  function seedInfoFromHref(href) {
    var isApple = /podcasts\.apple\.com\/[^?\s]+\/id\d+/i.test(href || '');
    var isSpotify = /open\.spotify\.com\/(?:episode|show)\/[A-Za-z0-9]{22}/i.test(href || '');
    return {
      spotifyUrl: isSpotify ? href : '',
      spotifyMatch: /open\.spotify\.com\/episode\//i.test(href || '') ? 'episode' : (isSpotify ? 'show' : 'none'),
      appleUrl: isApple ? href : '',
      appleMatch: isApple ? 'episode' : 'none'
    };
  }

  function resolvePendingRows(pending) {
    if (!pending.length) return;
    var toFetch = [];
    var byUrl = {};
    for (var i = 0; i < pending.length; i++) {
      var p = pending[i];
      if (podLinksCache[p.url]) {
        renderListenPills(p.row, podLinksCache[p.url]);
      } else {
        if (!byUrl[p.url]) {
          byUrl[p.url] = [];
          toFetch.push({ url: p.url, title: p.title, source: p.source });
        }
        byUrl[p.url].push(p.row);
      }
    }
    if (!toFetch.length) return;
    fetch('/podcast-links', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ items: toFetch })
    })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (data) {
        if (!data || !data.ok || !data.links) return;
        Object.keys(data.links).forEach(function (u) {
          podLinksCache[u] = data.links[u];
          var rows = byUrl[u] || [];
          for (var j = 0; j < rows.length; j++) {
            renderListenPills(rows[j], data.links[u]);
          }
        });
      })
      .catch(function () {});
  }

  function buildListenRow(title, showName, href, pending) {
    var row = document.createElement('div');
    row.className = 'pod-listen-row';
    var seed = seedInfoFromHref(href);
    renderListenPills(row, podLinksCache[href] || seed);
    if (pending && (!seed.spotifyUrl || !seed.appleUrl)) {
      pending.push({ row: row, url: href, title: String(title || '').trim(), source: String(showName || '').trim() });
    }
    return row;
  }

  function enhancePodcastCards(scope) {
    var root = scope || document;
    var cards = root.querySelectorAll ? root.querySelectorAll('.feed-card') : [];
    var pending = [];
    for (var i = 0; i < cards.length; i++) {
      var card = cards[i];
      if (card.dataset.podLinksDone === '1') continue;
      var hl = card.querySelector('.feed-hl a');
      if (!hl) continue;
      var href = hl.getAttribute('href') || '';
      var isPod = !!card.querySelector('.feed-pill.is-podcast') || isPodcastUrl(href);
      if (!isPod) continue;
      card.dataset.podLinksDone = '1';
      var showEl = card.querySelector('.feed-meta-sub');
      var showName = showEl ? showEl.textContent : '';
      var row = buildListenRow(hl.textContent, showName, href, pending);
      var foot = card.querySelector('.feed-foot');
      if (row && foot) {
        row.classList.add('is-inline-foot');
        var moreBtn = foot.querySelector('.mob-more-btn');
        var mobAge = foot.querySelector('.mob-age');
        var anchor = mobAge || moreBtn;
        if (anchor && anchor.parentNode === foot) {
          foot.insertBefore(row, anchor);
        } else {
          foot.appendChild(row);
        }
      } else {
        var host = card.querySelector('.feed-content') || card.querySelector('.feed-body');
        if (row && host) host.appendChild(row);
      }
    }
    // Also enhance /item?id=... pages when the discussion story is a podcast
    var fat = root.querySelector ? root.querySelector('table.fatitem') : null;
    if (fat && fat.dataset.podLinksDone !== '1') {
      var itemLink = fat.querySelector('.titleline > a');
      var itemHref = itemLink ? (itemLink.getAttribute('href') || '') : '';
      if (itemLink && isPodcastUrl(itemHref)) {
        fat.dataset.podLinksDone = '1';
        var itemRow = buildListenRow(itemLink.textContent, '', itemHref, pending);
        var subTd = fat.querySelector('td.subtext');
        if (itemRow && subTd) subTd.appendChild(itemRow);
      }
    }
    resolvePendingRows(pending);
  }

  function bootPodcastPills() {
    enhancePodcastCards(document);
    var target = document.getElementById('hnmain') || document.body;
    if (!target || typeof MutationObserver === 'undefined') return;
    var scheduled = false;
    var mo = new MutationObserver(function () {
      if (scheduled) return;
      scheduled = true;
      window.requestAnimationFrame(function () {
        scheduled = false;
        enhancePodcastCards(target);
      });
    });
    mo.observe(target, { childList: true, subtree: true });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bootPodcastPills);
  else bootPodcastPills();
})();

/* Related stories & startup dossier bridge on /item?id=... pages to reduce single-page bounces. */
(function () {
  if (window.location.pathname !== '/item') return;
  function esc(s) {
    return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }
  function tokenize(s) {
    return String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim().split(/\s+/).filter(function (w) { return w.length >= 4; });
  }
  function run() {
    if (document.querySelector('.item-related-ssr')) return;
    var fat = document.querySelector('table.fatitem');
    if (!fat || document.getElementById('vn-item-related')) return;
    var titleEl = fat.querySelector('.titleline > a');
    var curTitle = titleEl ? titleEl.textContent.trim() : '';
    var curHref = titleEl ? (titleEl.getAttribute('href') || '') : '';
    var params = new URLSearchParams(window.location.search);
    var curId = params.get('id') || '';
    var words = tokenize(curTitle);

    fetch('/articles.json?limit=90', { credentials: 'same-origin' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (data) {
        if (!data || !Array.isArray(data.articles)) return;
        var scored = data.articles.filter(function (a) {
          if (!a || !a.title) return false;
          if (curId && String(a.id) === curId) return false;
          if (curHref && a.url === curHref) return false;
          return true;
        }).map(function (a) {
          var s = 0;
          var aWords = tokenize(a.title + ' ' + (a.tags || []).join(' ') + ' ' + (a.source || ''));
          for (var i = 0; i < words.length; i++) {
            if (aWords.indexOf(words[i]) >= 0) s += 3;
          }
          if (a.category === 'funding') s += 0.3;
          return { item: a, score: s };
        });
        scored.sort(function (x, y) { return (y.score - x.score) || ((y.item.time || 0) - (x.item.time || 0)); });
        var picks = scored.slice(0, 5).map(function (x) { return x.item; });
        if (!picks.length) return;

        var box = document.createElement('section');
        box.id = 'vn-item-related';
        box.className = 'item-related-box';
        box.innerHTML =
          '<div class="item-related-head">' +
            '<h3>Keep reading on Venture News</h3>' +
            '<div class="item-related-links"><a href="/">Live Radar</a> · <a href="/biggest-rounds">Biggest Rounds</a> · <a href="/regions">Regions</a> · <a href="/sectors">Sectors</a></div>' +
          '</div>' +
          '<div class="item-related-list">' +
          picks.map(function (a) {
            var href = a.id ? ('/item?id=' + encodeURIComponent(a.id)) : (a.url || '/');
            var cat = a.category ? ('<span class="item-related-cat">' + esc(a.category) + '</span>') : '';
            var src = a.source ? ('<span>' + esc(a.source) + '</span>') : '';
            return '<a class="item-related-row" href="' + esc(href) + '">' +
              '<span class="item-related-title">' + esc(a.title) + '</span>' +
              '<span class="item-related-meta">' + cat + src + '</span>' +
            '</a>';
          }).join('') +
          '</div>';
        var bigboxTd = document.querySelector('#bigbox > td') || fat.parentNode;
        if (bigboxTd) bigboxTd.appendChild(box);
      })
      .catch(function () {});
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run);
  else run();
})();
