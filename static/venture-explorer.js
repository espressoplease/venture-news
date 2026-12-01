/* Venture News interactive funding radar, favicon graph, and dual VC feed. */
(function () {
  var state = {
    range: '1w',
    offset: 0,
    groupBy: 'stage', // stage | sector | all
    activeGroup: null, // Level 1: { kind, key, label } when popped into a stage/sector
    focusedRound: null, // Level 2: full round object when popped into a company card
    focusedHistory: null,
    query: '',
    sort: 'date',
    sortDir: 'desc',
    feedMode: 'all', // all | opinions | funding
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
  var STAGE_META = {
    'seed': { label: 'Seed', short: 'Seed', color: '#d97706', bg: '#fef3c7', ink: '#92400e', soft: 'rgba(217, 119, 6, 0.13)' },
    'series-a': { label: 'Series A', short: 'Ser A', color: '#0f766e', bg: '#ccfbf1', ink: '#115e59', soft: 'rgba(15, 118, 110, 0.13)' },
    'series-b': { label: 'Series B', short: 'Ser B', color: '#3b49b8', bg: '#e0e7ff', ink: '#2d3a9f', soft: 'rgba(59, 73, 184, 0.13)' },
    'growth': { label: 'Series C+', short: 'Growth', color: '#7c3aed', bg: '#ede9fe', ink: '#5b21b6', soft: 'rgba(124, 58, 237, 0.13)' }
  };
  var SECTOR_PALETTE = [
    { color: '#3b49b8', bg: '#e0e7ff', ink: '#273287', soft: 'rgba(59, 73, 184, 0.13)' },
    { color: '#0f766e', bg: '#ccfbf1', ink: '#115e59', soft: 'rgba(15, 118, 110, 0.13)' },
    { color: '#d97706', bg: '#fef3c7', ink: '#92400e', soft: 'rgba(217, 119, 6, 0.13)' },
    { color: '#7c3aed', bg: '#ede9fe', ink: '#5b21b6', soft: 'rgba(124, 58, 237, 0.13)' },
    { color: '#be185d', bg: '#fce7f3', ink: '#9d174d', soft: 'rgba(190, 24, 93, 0.12)' },
    { color: '#0369a1', bg: '#e0f2fe', ink: '#075985', soft: 'rgba(3, 105, 161, 0.12)' },
    { color: '#4d7c0f', bg: '#ecfccb', ink: '#3f6212', soft: 'rgba(77, 124, 15, 0.12)' }
  ];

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
      if (btn.dataset.watchStyle === 'pill') btn.textContent = on ? '★ Watching' : '☆ Watch';
      else btn.textContent = on ? '★' : '☆';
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
    if (brandSpan) {
      var hnName = brandSpan.querySelector('.hnname');
      if (hnName) left.appendChild(hnName);
      while (brandSpan.firstChild) navWrap.appendChild(brandSpan.firstChild);
    } else {
      var fb = document.createElement('b'); fb.className = 'hnname';
      var fa = document.createElement('a'); fa.href = '/'; fa.textContent = 'Venture News';
      fb.appendChild(fa); left.appendChild(fb);
      var hl = document.createElement('a'); hl.href = '/'; hl.textContent = 'home';
      navWrap.appendChild(hl);
      var miniLabel = headerRow.querySelector('td:nth-child(2) .pagetop');
      if (miniLabel && miniLabel.textContent.trim()) {
        navWrap.appendChild(document.createTextNode(' | '));
        while (miniLabel.firstChild) navWrap.appendChild(miniLabel.firstChild);
      }
    }
    inner.appendChild(left);
    inner.appendChild(navWrap);
    if (accountSpan) {
      var sep = document.createElement('span'); sep.className = 'trader-topbar-sep'; sep.textContent = '|'; sep.setAttribute('aria-hidden', 'true');
      var acctWrap = document.createElement('span'); acctWrap.className = 'trader-topbar-account';
      while (accountSpan.firstChild) acctWrap.appendChild(accountSpan.firstChild);
      inner.appendChild(sep);
      inner.appendChild(acctWrap);
    }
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

  function setCollapsed(collapsed, persist) {
    var strip = el('venture-strip'); if (!strip) return;
    strip.classList.toggle('is-collapsed', !!collapsed);
    var toggle = el('venture-toggle');
    if (toggle) {
      toggle.textContent = collapsed ? 'Expand ▾' : 'Collapse ▴';
      toggle.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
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
      var cname = (rk.company.name || '').toLowerCase();
      if (cname.length >= 3 && titleLow.indexOf(cname) >= 0) return rk;
    }
    return null;
  }

  /* Enrich funding rows on the main "All" feed with company favicons, stage pills, Website ↗ & On radar → */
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
      pill.textContent = round.amountDisplay + ' · ' + round.stage;
      pill.style.background = sm.bg;
      pill.style.color = sm.ink;
      pill.style.borderColor = sm.color;
      // Swap favicon to the company's own favicon if available
      var favImg = tr.querySelector('.vn-row-fav img');
      var favFb = tr.querySelector('.vn-row-fav .vn-logo-fallback');
      if (round.company.faviconUrl && favImg) {
        favImg.style.display = '';
        favImg.src = round.company.faviconUrl;
      }
      if (favFb && round.company.name) favFb.textContent = round.company.name.charAt(0).toUpperCase();
      // Add Website ↗ + On radar → links into the subline directly below
      var subTr = tr.nextElementSibling;
      var subline = subTr && subTr.querySelector('.subline');
      if (subline && !subline.querySelector('.vn-inline-actions')) {
        var wrap = document.createElement('span');
        wrap.className = 'vn-inline-actions';
        var html = '';
        if (round.company.website) {
          html += ' | <a class="vn-sub-link" href="' + esc(round.company.website) + '" target="_blank" rel="noopener noreferrer">Visit ' + esc(round.company.domain || 'site') + ' ↗</a>';
        }
        var press = round.newsLinks && round.newsLinks[0];
        if (press && press.url && press.url !== link.getAttribute('href')) {
          html += ' | <a class="vn-sub-link" href="' + esc(press.url) + '" target="_blank" rel="noopener noreferrer">' + esc(press.source || 'Funding info') + ' ↗</a>';
        }
        html += ' | <button type="button" class="vn-sub-radar-btn">On radar →</button>';
        wrap.innerHTML = html;
        var radarBtn = wrap.querySelector('.vn-sub-radar-btn');
        if (radarBtn) radarBtn.addEventListener('click', function () { focusRoundInRadar(round); });
        subline.appendChild(wrap);
      }
    });
  }

  function focusRoundInRadar(r) {
    if (!r) return;
    if (!isCompactViewport()) setCollapsed(false, false);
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
      loadRadarWindow(true);
      if (isCompactViewport()) {
        setCollapsed(false, true);
        var st2 = el('venture-strip'); if (st2) st2.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    }
  }

  function upvoteControlHtml(storyId) {
    if (!storyId) {
      return '<span class="vn-u-vote-spacer" aria-hidden="true"></span>';
    }
    var voted = false;
    try {
      var map = JSON.parse(localStorage.getItem('venture-news.anon-votes.v1') || '{}');
      voted = !!map[String(storyId)];
    } catch (_) {}
    return '<a class="vote-btn vn-u-vote' + (voted ? ' is-voted' : '') + '" data-vn-vote-id="' + esc(storyId) + '" href="/vote?id=' + encodeURIComponent(storyId) + '&how=up" title="' + (voted ? 'Remove upvote' : 'Upvote') + '" aria-label="Upvote"><div class="votearrow"></div></a>';
  }

  function wireUnifiedVotes(container) {
    container.querySelectorAll('[data-vn-vote-id]').forEach(function (a) {
      a.addEventListener('click', function (ev) {
        ev.preventDefault();
        var id = a.dataset.vnVoteId;
        var isVoted = a.classList.contains('is-voted');
        var how = isVoted ? 'un' : 'up';
        fetch('/vote?id=' + encodeURIComponent(id) + '&how=' + how, { credentials: 'same-origin' })
          .then(function () {
            a.classList.toggle('is-voted', !isVoted);
            try {
              var map = JSON.parse(localStorage.getItem('venture-news.anon-votes.v1') || '{}');
              if (!isVoted) map[String(id)] = 1;
              else delete map[String(id)];
              localStorage.setItem('venture-news.anon-votes.v1', JSON.stringify(map));
            } catch (_) {}
          }).catch(function () {});
      });
    });
  }

  function fetchOpinionsCache() {
    if (state.opinionsCache) return Promise.resolve(state.opinionsCache);
    return fetch('/articles.json?only=opinion&limit=200', { credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw Error('HTTP ' + r.status); return r.json(); })
      .then(function (data) {
        state.opinionsCache = data.articles || [];
        return state.opinionsCache;
      });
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
      tab.textContent = '★ Watchlist (' + pins.length + ')';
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
    var h = 0, s = String(sector || '');
    for (var i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
    return SECTOR_PALETTE[(typeof index === 'number' ? index : h) % SECTOR_PALETTE.length];
  }

  function activeWindowRounds() {
    if (state.groupBy === 'watchlist') return watchedRoundsList();
    var rounds = (state.payload && state.payload.rounds) || [];
    if (!state.activeGroup) return rounds;
    return rounds.filter(function (r) {
      if (state.activeGroup.kind === 'stage') return r.stageGroup === state.activeGroup.key;
      if (state.activeGroup.kind === 'sector') return (r.company.sector || 'Other') === state.activeGroup.key;
      return true;
    });
  }

  function packCircles(nodes, W, H, options) {
    options = options || {};
    var padL = options.padL != null ? options.padL : (options.padX || 12);
    var padR = options.padR != null ? options.padR : (options.padX || 12);
    var padTop = options.padTop || 14, padBot = options.padBot || 24;
    var usableW = Math.max(150, W - padL - padR);
    var usableH = Math.max(140, H - padTop - padBot);
    var cx = padL + usableW / 2;
    var cy = padTop + usableH / 2;

    // Auto-scale radii if total area exceeds ~46% of available area so circles never crowd
    var rawArea = nodes.reduce(function (s, n) { return s + Math.PI * n.r * n.r; }, 0);
    var maxArea = usableW * usableH * (options.fillRatio || 0.46);
    if (rawArea > maxArea && rawArea > 0) {
      var scale = Math.sqrt(maxArea / rawArea);
      nodes.forEach(function (n) { n.r = Math.max(options.minR || 20, n.r * scale); });
    }

    // Initial placement
    nodes.forEach(function (n, i) {
      if (options.moneyX) {
        n.x = n.tx;
        var rowJitter = ((i % 3) - 1) * 32;
        n.y = cy + rowJitter;
      } else {
        var angle = i * 2.3999632; // golden angle
        var rad = 28 + Math.sqrt(i + 0.5) * 34;
        n.x = cx + Math.cos(angle) * rad * 1.3;
        n.y = cy + Math.sin(angle) * rad * 0.85;
      }
    });

    var gap = options.gap || 7;
    var totalIters = 95;
    for (var iter = 0; iter < totalIters; iter++) {
      // Gravity tapers smoothly to 0 in the final 35 iterations so collision separation wins cleanly
      var grav = iter < 60 ? (1 - iter / 60) : 0;
      for (var i = 0; i < nodes.length; i++) {
        if (grav > 0) {
          if (options.moneyX) {
            nodes[i].x += (nodes[i].tx - nodes[i].x) * (0.14 * grav);
            nodes[i].y += (cy - nodes[i].y) * (0.06 * grav);
          } else {
            nodes[i].x += (cx - nodes[i].x) * (0.06 * grav);
            nodes[i].y += (cy - nodes[i].y) * (0.07 * grav);
          }
        }
        for (var j = i + 1; j < nodes.length; j++) {
          var a = nodes[i], b = nodes[j];
          var dx = b.x - a.x, dy = b.y - a.y;
          var dist = Math.sqrt(dx * dx + dy * dy) || 0.01;
          var minDist = a.r + b.r + gap;
          if (dist < minDist) {
            var push = (minDist - dist) * 0.54;
            var ux = dx / dist, uy = dy / dist;
            if (Math.abs(dx) < 0.2 && Math.abs(dy) < 0.2) {
              ux = ((i + j) % 2 === 0 ? 1 : -1) * 0.85;
              uy = (i % 2 === 0 ? -1 : 1) * 0.52;
            }
            a.x -= ux * push; a.y -= uy * push;
            b.x += ux * push; b.y += uy * push;
          }
        }
        nodes[i].x = Math.max(padL + nodes[i].r, Math.min(W - padR - nodes[i].r, nodes[i].x));
        nodes[i].y = Math.max(padTop + nodes[i].r, Math.min(H - padBot - nodes[i].r, nodes[i].y));
      }
    }
    return nodes;
  }

  function updateBubbleBreadcrumbs(rounds) {
    var crumbs = el('venture-bubble-crumbs');
    var backBtn = el('venture-bubble-back');
    var hint = el('venture-bubble-hint');
    var allRounds = state.groupBy === 'watchlist' ? watchedRoundsList() : ((state.payload && state.payload.rounds) || []);
    var allTotal = allRounds.reduce(function (s, r) { return s + (r.amountUsd || 0); }, 0);
    var rootLabel = state.groupBy === 'watchlist' ? '★ Watchlist' : state.groupBy === 'sector' ? 'All Sectors' : state.groupBy === 'all' ? 'All Bubbles' : 'All Stages';

    if (crumbs) {
      if (state.focusedRound) {
        var r = state.focusedRound;
        var hasMid = !!(state.activeGroup && !state.query && state.groupBy !== 'all');
        crumbs.innerHTML =
          '<button type="button" class="vn-crumb-root" id="vn-crumb-root">' + esc(rootLabel) + '</button>' +
          (hasMid
            ? '<span class="vn-crumb-sep">›</span><button type="button" class="vn-crumb-root" id="vn-crumb-group">' + esc(state.activeGroup.label) + '</button>'
            : '') +
          '<span class="vn-crumb-sep">›</span>' +
          '<span class="vn-crumb-current">' + esc(r.company.name) + ' <em>' + esc(r.amountDisplay + ' · ' + r.stage) + '</em></span>';
        var rb = el('vn-crumb-root');
        if (rb) rb.addEventListener('click', popOutToOverview);
        var gb = el('vn-crumb-group');
        if (gb) gb.addEventListener('click', popBackOneLevel);
      } else if (state.activeGroup && !state.query && state.groupBy !== 'all') {
        var grpTotal = rounds.reduce(function (s, r) { return s + (r.amountUsd || 0); }, 0);
        crumbs.innerHTML =
          '<button type="button" class="vn-crumb-root" id="vn-crumb-root">' + esc(rootLabel) + '</button>' +
          '<span class="vn-crumb-sep">›</span>' +
          '<span class="vn-crumb-current">' + esc(state.activeGroup.label) + ' <em>' + esc(formatAmount(grpTotal) + ' · ' + rounds.length + ' round' + (rounds.length === 1 ? '' : 's')) + '</em></span>';
        var rootBtn = el('vn-crumb-root');
        if (rootBtn) rootBtn.addEventListener('click', popOutToOverview);
      } else if (state.query) {
        crumbs.innerHTML = '<span class="vn-crumb-current">Matches for "' + esc(state.query) + '" <em>' + rounds.length + ' round' + (rounds.length === 1 ? '' : 's') + '</em></span>';
      } else {
        crumbs.innerHTML = '<span class="vn-crumb-current">' + esc(rootLabel) + ' <em>' + esc(formatAmount(allTotal) + ' · ' + allRounds.length + ' round' + (allRounds.length === 1 ? '' : 's')) + '</em></span>';
      }
    }
    var isNested = !!(state.focusedRound || (state.activeGroup && !state.query && state.groupBy !== 'all'));
    if (backBtn) backBtn.classList.toggle('noshow', !isNested);
    if (hint) {
      if (state.focusedRound) {
        hint.textContent = 'Click the Back circle or press Esc to return to bubbles';
      } else if (state.activeGroup || state.query || state.groupBy === 'all') {
        hint.textContent = 'Click any company bubble to pop open its full card';
      } else {
        hint.textContent = 'Click any bubble to pop it open';
      }
    }
  }

  function popOutToOverview() {
    state.focusedRound = null;
    state.focusedHistory = null;
    state.activeGroup = null;
    state.popOrigin = null;
    if (state.payload) {
      drawFundingGraph(state.payload, true);
      renderRoundsTable(state.payload.rounds || []);
    }
  }

  function popBackOneLevel() {
    if (state.focusedRound) {
      state.focusedRound = null;
      state.focusedHistory = null;
      if (state.payload) {
        drawFundingGraph(state.payload, true);
        renderRoundsTable(activeWindowRounds());
      }
      return;
    }
    if (state.activeGroup) {
      popOutToOverview();
    }
  }

  function popIntoGroup(groupObj, originX, originY, color) {
    var host = el('venture-graph');
    if (host && typeof originX === 'number' && typeof originY === 'number') {
      var ring = document.createElement('span');
      ring.className = 'vn-pop-ring';
      ring.style.left = originX + 'px';
      ring.style.top = originY + 'px';
      ring.style.borderColor = color || '#3b49b8';
      host.appendChild(ring);
    }
    state.focusedRound = null;
    state.focusedHistory = null;
    state.activeGroup = groupObj;
    state.popOrigin = typeof originX === 'number' ? { x: originX, y: originY } : null;
    window.setTimeout(function () {
      if (!state.payload) return;
      var subset = activeWindowRounds();
      drawFundingGraph(state.payload, true);
      renderRoundsTable(subset);
    }, 95);
  }

  function popIntoCompany(round, originX, originY, color, immediate) {
    if (!round) return;
    var host = el('venture-graph');
    if (!immediate && host && typeof originX === 'number' && typeof originY === 'number') {
      var ring = document.createElement('span');
      ring.className = 'vn-pop-ring';
      ring.style.left = originX + 'px';
      ring.style.top = originY + 'px';
      ring.style.borderColor = color || stageMeta(round.stageGroup).color;
      host.appendChild(ring);
    }
    state.selectedRoundId = round.id;
    state.selectedSlug = round.companySlug;
    state.focusedRound = round;
    state.focusedHistory = null;
    var open = function () {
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
    };
    if (immediate) open();
    else window.setTimeout(open, 95);
  }

  function showBubbleTooltip(host, tip, htmlContent, targetEl) {
    if (!tip || !host || !targetEl) return;
    tip.innerHTML = htmlContent;
    tip.classList.remove('noshow');
    var hRect = host.getBoundingClientRect();
    var tRect = targetEl.getBoundingClientRect();
    var cx = tRect.left - hRect.left + tRect.width / 2;
    var topY = tRect.top - hRect.top;
    var tipW = Math.min(260, hRect.width - 16);
    var left = Math.max(8, Math.min(hRect.width - tipW - 8, cx - tipW / 2));
    var placeAbove = topY > 105;
    tip.style.width = tipW + 'px';
    tip.style.left = left + 'px';
    tip.style.top = placeAbove ? Math.max(6, topY - tip.offsetHeight - 8) + 'px' : Math.min(hRect.height - tip.offsetHeight - 6, topY + tRect.height + 8) + 'px';
  }

  function clampNum(lo, hi, v) { return Math.max(lo, Math.min(hi, v)); }

  function drawFundingGraph(payload, animate) {
    var host = el('venture-graph'); if (!host) return;
    var allRounds = (payload && payload.rounds) || [];
    var rounds = activeWindowRounds();

    updateBubbleBreadcrumbs(rounds);

    // Always hide the legacy standalone dossier box below; Level 2 lives in-canvas!
    var legacyDossier = el('venture-dossier');
    if (legacyDossier) legacyDossier.classList.add('noshow');

    if (!allRounds.length && !state.focusedRound) {
      host.style.height = '220px';
      host.innerHTML =
        '<div class="vn-graph-empty">' +
          '<div class="vn-graph-empty-title">No funding rounds logged in ' + esc((payload && payload.windowLabel) || 'this window') + '</div>' +
          '<div class="vn-graph-empty-sub">Step back a week with ← Prev or widen the range to 1M / 3M to explore earlier deals.</div>' +
        '</div>';
      return;
    }

    // LEVEL 2: Popped into a specific Company Card with circular ← Back bubble on the left!
    if (state.focusedRound) {
      var fr = state.focusedRound;
      var smFocus = stageMeta(fr.stageGroup);
      var backSub = (state.activeGroup && !state.query && state.groupBy !== 'all' && state.groupBy !== 'watchlist')
        ? state.activeGroup.label
        : (state.groupBy === 'watchlist' ? 'Watchlist' : state.groupBy === 'sector' ? 'Sectors' : state.groupBy === 'all' ? 'Bubbles' : 'Stages');
      host.style.height = 'auto';
      host.innerHTML =
        '<div class="vn-focus-layout' + (animate ? ' is-entering' : '') + '">' +
          '<button type="button" class="vn-bubble-back-circle" id="vn-canvas-back-btn" title="Back to ' + esc(backSub) + '">' +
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

    var W = Math.max(300, Math.round(host.clientWidth || 540));
    var H = W < 420 ? 380 : Math.round(clampNum(450, 540, (window.innerHeight || 900) * 0.56));
    host.style.height = H + 'px';

    // Determine whether to show Level 0 (Stage/Sector Overview Bubbles) or Level 1 (Company Bubbles)
    var showOverview = !state.activeGroup && !state.query && state.groupBy !== 'all' && state.groupBy !== 'watchlist';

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

      var maxScore = Math.max.apply(null, [1].concat(groupList.map(function (g) {
        return Math.sqrt(Math.max(1e6, g.totalUsd)) * 0.6 + Math.sqrt(g.rounds.length) * 4500;
      })));

      var nodes = groupList.map(function (g) {
        var score = Math.sqrt(Math.max(1e6, g.totalUsd)) * 0.6 + Math.sqrt(g.rounds.length) * 4500;
        var ratio = score / maxScore;
        var minR = groupList.length <= 4 ? 68 : 50;
        var maxR = groupList.length <= 4 ? 104 : 84;
        return { group: g, r: minR + ratio * (maxR - minR) };
      });

      packCircles(nodes, W, H, { padX: 14, padTop: 14, padBot: 14, gap: 11, fillRatio: 0.48, minR: 40 });

      host.innerHTML = '<div class="vn-bubble-stage"></div><div id="vn-graph-tooltip" class="vn-graph-tooltip noshow"></div>';
      var stageEl = host.querySelector('.vn-bubble-stage');
      var tip = el('vn-graph-tooltip');

      nodes.forEach(function (n, idx) {
        var g = n.group, th = g.theme;
        var topCos = g.rounds.slice().sort(function (a, b) { return (b.amountUsd || 0) - (a.amountUsd || 0); }).slice(0, 4);
        var diam = Math.round(n.r * 2);
        var longScale = g.label.length > 17 ? 0.80 : g.label.length > 11 ? 0.90 : 1;
        var longestWord = Math.max.apply(null, g.label.split(/\s+/).map(function (w) { return w.length; }));
        var maxWordFs = longestWord > 0 ? (diam * 0.80) / (longestWord * 0.62) : 16.5;
        var titleFs = clampNum(8.2, Math.min(16.5, maxWordFs), diam * 0.094 * longScale);
        var amtFs = clampNum(9.5, 16, diam * 0.095);
        var subFs = clampNum(8, 12, diam * 0.070);
        var favSz = Math.round(clampNum(14, 24, diam * 0.14));
        var padPx = Math.round(clampNum(6, 16, diam * 0.085));
        var favLimit = diam >= 148 ? 4 : diam >= 106 ? 3 : 2;

        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'vn-bubble vn-bubble-group' + (animate ? ' is-entering' : '');
        btn.style.width = diam + 'px';
        btn.style.height = diam + 'px';
        btn.style.left = Math.round(n.x - n.r) + 'px';
        btn.style.top = Math.round(n.y - n.r) + 'px';
        btn.style.padding = padPx + 'px';
        btn.style.setProperty('--b-color', th.color);
        btn.style.setProperty('--b-bg', th.bg);
        btn.style.setProperty('--b-ink', th.ink);
        btn.style.setProperty('--b-soft', th.soft || th.bg);
        btn.style.setProperty('--b-title-fs', titleFs.toFixed(1) + 'px');
        btn.style.setProperty('--b-amt-fs', amtFs.toFixed(1) + 'px');
        btn.style.setProperty('--b-sub-fs', subFs.toFixed(1) + 'px');
        btn.style.setProperty('--b-fav-sz', favSz + 'px');
        btn.style.animationDelay = Math.min(70, idx * 14) + 'ms';
        btn.dataset.groupKey = g.key;

        var favStack = topCos.slice(0, favLimit).map(function (r) {
          return faviconImgHtml(r.company.faviconUrl, r.company.name, 'is-dyn');
        }).join('');

        btn.innerHTML =
          '<span class="vn-bg-favicons">' + favStack + '</span>' +
          '<span class="vn-bg-title">' + esc(g.label) + '</span>' +
          '<span class="vn-bg-amt">' + esc(formatAmount(g.totalUsd)) + '</span>' +
          '<span class="vn-bg-count">' + g.rounds.length + ' round' + (g.rounds.length === 1 ? '' : 's') + '</span>';

        var previewList = topCos.slice(0, 3).map(function (r) {
          return '<div class="vn-tip-row">' + faviconImgHtml(r.company.faviconUrl, r.company.name, 'is-xs') + '<span><strong>' + esc(r.company.name) + '</strong> · ' + esc(r.amountDisplay) + '</span></div>';
        }).join('');
        var tipHtml =
          '<div class="vn-tip-head"><strong>' + esc(g.label) + '</strong><span class="vn-stage-pill" style="background:' + th.bg + ';color:' + th.ink + '">' + esc(formatAmount(g.totalUsd)) + '</span></div>' +
          '<div class="vn-tip-list">' + previewList + '</div>' +
          '<div class="vn-tip-cta">Click to pop open ' + g.rounds.length + ' compan' + (g.rounds.length === 1 ? 'y' : 'ies') + ' →</div>';

        btn.addEventListener('mouseenter', function () { showBubbleTooltip(host, tip, tipHtml, btn); });
        btn.addEventListener('mouseleave', function () { if (tip) tip.classList.add('noshow'); });
        btn.addEventListener('click', function () {
          if (tip) tip.classList.add('noshow');
          btn.classList.add('is-popping');
          popIntoGroup({ kind: g.kind, key: g.key, label: g.label }, n.x, n.y, th.color);
        });
        stageEl.appendChild(btn);
      });
      return;
    }

    // LEVEL 1: Popped Company Bubbles distributed horizontally by round size!
    if (!rounds.length) {
      host.innerHTML =
        '<div class="vn-graph-empty">' +
          '<div class="vn-graph-empty-title">No rounds match this filter</div>' +
          '<div class="vn-graph-empty-sub">Click ← Back or clear your search filter to see all bubbles.</div>' +
        '</div>';
      return;
    }

    var hasBackCircle = !!(state.activeGroup && !state.query && state.groupBy !== 'all' && state.groupBy !== 'watchlist');
    var backDiam = W < 420 ? 64 : 84;
    var leftReserve = hasBackCircle ? (backDiam + 20) : 14;
    var rightPad = 14;

    var capped = rounds.slice(0, 48);
    var amts = capped.map(function (r) { return r.amountUsd && r.amountUsd > 0 ? r.amountUsd : 4e6; });
    var minA = Math.min.apply(null, amts), maxA = Math.max.apply(null, amts);
    var logMin = Math.log10(Math.max(500000, minA));
    var logMax = Math.log10(Math.max(minA * 2, maxA));

    var nodes = capped.map(function (r) {
      var val = r.amountUsd && r.amountUsd > 0 ? r.amountUsd : 4e6;
      var lv = Math.log10(Math.max(500000, val));
      var frac = logMax > logMin ? (lv - logMin) / (logMax - logMin) : 0.5;
      var baseR = capped.length <= 6 ? (46 + frac * 34) : capped.length <= 16 ? (38 + frac * 30) : (29 + frac * 25);
      return {
        round: r,
        r: baseR,
        tx: leftReserve + baseR + frac * Math.max(40, W - leftReserve - rightPad - baseR * 2)
      };
    });

    packCircles(nodes, W, H, { padL: leftReserve, padR: rightPad, padTop: 14, padBot: 30, gap: 8, fillRatio: 0.48, minR: 25, moneyX: true });

    // Money distribution axis labels along bottom (aligned under the company bubbles)
    var axisHtml =
      '<div class="vn-money-axis" style="left:' + leftReserve + 'px">' +
        '<span>' + esc(formatAmount(minA)) + '</span>' +
        '<span class="vn-money-axis-mid">← Round Size Distribution →</span>' +
        '<span>' + esc(formatAmount(maxA)) + '</span>' +
      '</div>';

    var parentLabel = state.groupBy === 'sector' ? 'Sectors' : 'Stages';
    var backCircleHtml = hasBackCircle
      ? '<button type="button" class="vn-bubble-back-circle is-nested-left' + (animate ? ' is-entering' : '') + '" id="vn-canvas-back-btn" style="width:' + backDiam + 'px;height:' + backDiam + 'px;margin-top:-' + Math.round(backDiam / 2) + 'px" title="Back to All ' + esc(parentLabel) + '">' +
          '<span class="vn-back-arrow">←</span>' +
          '<span class="vn-back-word">Back</span>' +
          '<span class="vn-back-parent">' + esc(parentLabel) + '</span>' +
        '</button>'
      : '';

    host.innerHTML = '<div class="vn-bubble-stage">' + backCircleHtml + '</div>' + axisHtml + '<div id="vn-graph-tooltip" class="vn-graph-tooltip noshow"></div>';
    var stageEl = host.querySelector('.vn-bubble-stage');
    var tip = el('vn-graph-tooltip');
    var canvasBack = el('vn-canvas-back-btn');
    if (canvasBack) canvasBack.addEventListener('click', popBackOneLevel);

    nodes.forEach(function (n, idx) {
      var r = n.round, sm = stageMeta(r.stageGroup);
      var diam = Math.round(n.r * 2);
      var selected = r.id === state.selectedRoundId;
      var nameScale = r.company.name.length > 14 ? 0.84 : r.company.name.length > 9 ? 0.92 : 1;
      var logoSz = Math.round(clampNum(16, 38, diam * 0.28));
      var nameFs = clampNum(8.5, 13.5, diam * 0.105 * nameScale);
      var amtFs = clampNum(8.5, 14, diam * 0.112);
      var padPx = Math.round(clampNum(4, 12, diam * 0.075));

      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'vn-bubble vn-bubble-company' + (selected ? ' is-selected' : '') + (animate ? ' is-entering' : '');
      btn.dataset.roundId = r.id;
      btn.style.width = diam + 'px';
      btn.style.height = diam + 'px';
      btn.style.left = Math.round(n.x - n.r) + 'px';
      btn.style.top = Math.round(n.y - n.r) + 'px';
      btn.style.padding = padPx + 'px';
      btn.style.setProperty('--b-color', sm.color);
      btn.style.setProperty('--b-bg', sm.bg);
      btn.style.setProperty('--b-ink', sm.ink);
      btn.style.setProperty('--b-logo-sz', logoSz + 'px');
      btn.style.setProperty('--b-name-fs', nameFs.toFixed(1) + 'px');
      btn.style.setProperty('--b-amt-fs', amtFs.toFixed(1) + 'px');
      btn.style.animationDelay = Math.min(90, idx * 10) + 'ms';

      var showName = diam >= 58;
      btn.innerHTML =
        faviconImgHtml(r.company.faviconUrl, r.company.name, 'is-co-dyn') +
        (showName ? '<span class="vn-bc-name">' + esc(r.company.name) + '</span>' : '') +
        '<span class="vn-bc-amt">' + esc(r.amountDisplay) + '</span>';

      var descShort = r.company.description ? (r.company.description.length > 115 ? r.company.description.slice(0, 112) + '…' : r.company.description) : '';
      var tipHtml =
        '<div class="vn-tip-head">' +
          faviconImgHtml(r.company.faviconUrl, r.company.name, 'is-xs') +
          '<strong>' + esc(r.company.name) + '</strong>' +
          '<span class="vn-stage-pill" style="background:' + sm.bg + ';color:' + sm.ink + '">' + esc(r.amountDisplay + ' · ' + r.stage) + '</span>' +
        '</div>' +
        (descShort ? '<div class="vn-tip-desc">' + esc(descShort) + '</div>' : '') +
        '<div class="vn-tip-sub">' + esc((r.leadInvestors[0] ? 'Led by ' + r.leadInvestors[0] + ' · ' : '') + r.company.sector + ' · ' + formatShortDate(r.announcedDate)) + '</div>' +
        '<div class="vn-tip-cta">Click to open company card →</div>';

      btn.addEventListener('mouseenter', function () { showBubbleTooltip(host, tip, tipHtml, btn); });
      btn.addEventListener('mouseleave', function () { if (tip) tip.classList.add('noshow'); });
      btn.addEventListener('click', function () {
        if (tip) tip.classList.add('noshow');
        btn.classList.add('is-popping');
        popIntoCompany(r, n.x, n.y, sm.color, false);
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
      linksHtml += '<a class="vn-link-btn is-primary" href="' + esc(co.website) + '" target="_blank" rel="noopener noreferrer" data-click-kind="company_website" data-click-slug="' + esc(round.companySlug) + '">Visit ' + esc(co.domain || 'website') + ' ↗</a>';
    }
    (round.newsLinks || []).forEach(function (nl) {
      linksHtml += '<a class="vn-link-btn" href="' + esc(nl.url) + '" target="_blank" rel="noopener noreferrer" data-click-kind="round_news" data-click-slug="' + esc(round.companySlug) + '">' + esc(nl.source || hostname(nl.url) || 'Funding news') + ' ↗</a>';
    });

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
              esc([co.sector, co.hq, formatShortDate(round.announcedDate)].filter(Boolean).join(' · ')) +
            '</div>' +
          '</div>' +
        '</div>' +
        '<button type="button" class="market-company-pin' + (watched ? ' is-pinned' : '') + '" data-watch-slug="' + esc(round.companySlug) + '" data-watch-style="pill">' + (watched ? '★ Watching' : '☆ Watch') + '</button>' +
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
    if (!state.activeGroup && state.groupBy === 'stage') {
      var sm = stageMeta(round.stageGroup);
      state.activeGroup = { kind: 'stage', key: round.stageGroup, label: sm.label };
    }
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

  function updateRadarControls(payload) {
    document.querySelectorAll('.vn-range-btn').forEach(function (b) {
      b.classList.toggle('is-selected', b.dataset.range === state.range);
    });
    document.querySelectorAll('.vn-group-btn').forEach(function (b) {
      b.classList.toggle('is-selected', b.dataset.stage === state.groupBy);
    });
    text('venture-window-label', payload ? payload.windowLabel : '');
    text('venture-total-pill', payload ? (payload.totalDisplay + ' · ' + payload.roundCount + ' round' + (payload.roundCount === 1 ? '' : 's')) : 'Loading…');
    var prevBtn = el('venture-step-prev'), nextBtn = el('venture-step-next'), latestBtn = el('venture-step-latest');
    if (prevBtn) prevBtn.disabled = !(payload && payload.hasPrev);
    if (nextBtn) nextBtn.disabled = !(payload && payload.hasNext);
    if (latestBtn) latestBtn.classList.toggle('noshow', !(payload && payload.hasNext));
    if (payload) {
      updateStageBreadth(payload.stageCounts);
      text('venture-source-foot', 'Tracking ' + payload.totalTrackedRounds + ' verified rounds · pop any stage or sector bubble to explore companies');
    }
  }

  function loadRadarWindow(keepSelection) {
    var tok = ++state.token;
    saveView();
    fetchRounds(state.range, state.offset, 'all', state.query)
      .then(function (payload) {
        if (tok !== state.token) return;
        state.payload = payload;
        if (!keepSelection) {
          state.focusedRound = null;
          state.focusedHistory = null;
        }
        // If active popped group has no rounds in the new time window, return cleanly to overview
        if (state.activeGroup && !activeWindowRounds().length) state.activeGroup = null;
        updateRadarControls(payload);
        var rounds = activeWindowRounds();
        if (keepSelection && state.selectedRoundId) {
          var match = (payload.rounds || []).find(function (r) { return r.id === state.selectedRoundId; });
          if (match) state.focusedRound = match;
        }
        drawFundingGraph(payload, true);
        renderRoundsTable(rounds);
      })
      .catch(function () {
        if (tok !== state.token) return;
        text('venture-total-pill', 'Cache warming');
      });
  }

  /* Left Pane Dual-Feed Views: All | VC Opinions | Funding Stories */
  function updateFeedTabs(statusText) {
    ['all', 'opinions', 'funding'].forEach(function (mode) {
      var btn = el('feed-mode-' + mode);
      if (btn) {
        btn.classList.toggle('is-active', state.feedMode === mode);
        btn.setAttribute('aria-pressed', state.feedMode === mode ? 'true' : 'false');
      }
    });
    if (statusText) text('feed-mode-status', statusText);
    var box = el('bigbox');
    if (box) box.classList.toggle('is-company-filtered', state.feedMode !== 'all');
  }

  function showAllStoriesFeed() {
    state.feedMode = 'all';
    saveView();
    updateFeedTabs('Ranked blend of VC essays & funding rounds');
  }

  function renderOpinionsFeed() {
    var panel = el('venture-feed-panel'); if (!panel) return;
    var items = state.opinionsCache || [];
    var sources = {};
    items.forEach(function (a) {
      var src = (a.source || hostname(a.url) || 'VC Blog').trim();
      sources[src] = (sources[src] || 0) + 1;
    });
    var sourceList = Object.keys(sources).sort(function (a, b) { return sources[b] - sources[a]; });

    var q = state.opinionSearch.trim().toLowerCase();
    var filtered = items.filter(function (a) {
      var src = (a.source || hostname(a.url) || 'VC Blog').trim();
      if (state.opinionSource !== 'all' && src !== state.opinionSource) return false;
      if (q) {
        var hay = (a.title + ' ' + src + ' ' + a.url + ' ' + (a.tags || []).join(' ')).toLowerCase();
        if (hay.indexOf(q) < 0) return false;
      }
      return true;
    });

    updateFeedTabs(filtered.length + ' VC essays & memos');

    panel.innerHTML =
      '<div class="vn-feed-head">' +
        '<div><h2>VC Opinions &amp; Essays</h2><p class="vn-feed-sub">Daily partner memos, founder essays, and market commentary from AVC, a16z, Sequoia, Tomasz Tunguz, Benedict Evans &amp; more.</p></div>' +
      '</div>' +
      '<div class="company-search-bar">' +
        '<input id="vn-opinion-search" type="search" class="company-search-input" placeholder="Search VC essays by topic, author, or fund…" value="' + esc(state.opinionSearch) + '">' +
      '</div>' +
      '<div class="vn-source-chips">' +
        '<button type="button" class="ticker-chip' + (state.opinionSource === 'all' ? ' is-active' : '') + '" data-op-src="all">All VCs <span class="ticker-chip-count">' + items.length + '</span></button>' +
        sourceList.slice(0, 14).map(function (src) {
          return '<button type="button" class="ticker-chip' + (state.opinionSource === src ? ' is-active' : '') + '" data-op-src="' + esc(src) + '">' + esc(src) + ' <span class="ticker-chip-count">' + sources[src] + '</span></button>';
        }).join('') +
      '</div>' +
      '<div class="vn-unified-list">' +
        (filtered.length ? filtered.map(function (a) {
          var dom = hostname(a.url);
          var fav = dom ? 'https://www.google.com/s2/favicons?domain=' + encodeURIComponent(dom) + '&sz=64' : '';
          var dateStr = a.time ? new Date(a.time * 1000).toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) : '';
          var tags = (a.tags || []).filter(function (t) { return t !== 'opinion'; }).slice(0, 3);
          return '<article class="vn-unified-row">' +
            '<div class="vn-u-left">' +
              upvoteControlHtml(a.id) +
              faviconImgHtml(fav, a.source || dom, 'is-sm') +
            '</div>' +
            '<div class="vn-u-body">' +
              '<div class="vn-u-titleline">' +
                '<span class="vn-feed-pill is-opinion">VC Opinion</span>' +
                '<a class="vn-u-title" href="' + esc(a.url) + '" target="_blank" rel="noopener noreferrer">' + esc(a.title) + '</a>' +
                (dom ? ' <span class="vn-u-domain">(' + esc(dom) + ')</span>' : '') +
              '</div>' +
              '<div class="vn-u-meta">' +
                '<span class="vn-opinion-author">' + esc(a.source || dom) + '</span>' +
                (dateStr ? ' · ' + esc(dateStr) : '') +
                (a.id ? ' · <a class="vn-u-discuss" href="/item?id=' + encodeURIComponent(a.id) + '">discuss</a>' : '') +
                tags.map(function (t) { return ' <span class="vn-topic-tag">' + esc(t) + '</span>'; }).join('') +
              '</div>' +
            '</div>' +
          '</article>';
        }).join('') : '<div class="vn-table-empty">No matching VC essays found.</div>') +
      '</div>';

    wireUnifiedVotes(panel);

    var inp = el('vn-opinion-search');
    if (inp) {
      inp.addEventListener('input', function () { state.opinionSearch = inp.value; renderOpinionsFeed(); });
      if (state.opinionSearch) { inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); }
    }
    panel.querySelectorAll('[data-op-src]').forEach(function (btn) {
      btn.addEventListener('click', function () { state.opinionSource = btn.dataset.opSrc; renderOpinionsFeed(); });
    });
  }

  function showOpinionsFeed() {
    state.feedMode = 'opinions';
    saveView();
    updateFeedTabs('Loading VC opinions…');
    fetchOpinionsCache().then(renderOpinionsFeed).catch(function () {
      var p = el('venture-feed-panel'); if (p) p.textContent = 'VC opinions are temporarily unavailable.';
    });
  }

  function renderFundingFeed() {
    var panel = el('venture-feed-panel'); if (!panel) return;
    var rounds = state.allRoundsCache || [];
    var q = state.fundingSearch.trim().toLowerCase();
    var filtered = rounds.filter(function (r) {
      if (state.fundingStageFilter !== 'all' && r.stageGroup !== state.fundingStageFilter) return false;
      if (q) {
        var hay = (r.company.name + ' ' + r.company.description + ' ' + r.company.sector + ' ' + r.stage + ' ' + r.investors.join(' ') + ' ' + r.founders.map(function (f) { return f.name; }).join(' ')).toLowerCase();
        if (hay.indexOf(q) < 0) return false;
      }
      return true;
    });

    var totalUsd = filtered.reduce(function (sum, r) { return sum + (r.amountUsd || 0); }, 0);
    updateFeedTabs(filtered.length + ' funding rounds · ' + formatAmount(totalUsd));

    panel.innerHTML =
      '<div class="vn-feed-head">' +
        '<div><h2>Funding Rounds Tracker</h2><p class="vn-feed-sub">Every startup round logged with company description, founders, lead investors, website, and press links.</p></div>' +
      '</div>' +
      '<div class="company-search-bar">' +
        '<input id="vn-funding-search" type="search" class="company-search-input" placeholder="Search funded startups, investors, founders, or sectors…" value="' + esc(state.fundingSearch) + '">' +
      '</div>' +
      '<div class="vn-source-chips">' +
        [['all', 'All stages'], ['seed', 'Seed'], ['series-a', 'Series A'], ['series-b', 'Series B'], ['growth', 'Series C+']].map(function (pair) {
          return '<button type="button" class="ticker-chip' + (state.fundingStageFilter === pair[0] ? ' is-active' : '') + '" data-fs-stage="' + pair[0] + '">' + pair[1] + '</button>';
        }).join('') +
      '</div>' +
      '<div class="vn-unified-list">' +
        (filtered.length ? filtered.map(function (r) {
          var sm = stageMeta(r.stageGroup);
          var watched = isWatched(r.companySlug);
          var leadStr = r.leadInvestors.length ? 'Led by ' + r.leadInvestors.join(', ') : (r.investors.slice(0, 2).join(', ') || 'Undisclosed backers');
          var newsLink = r.newsLinks && r.newsLinks[0];
          var headline = (newsLink && newsLink.title) ? newsLink.title : (r.company.name + ' raises ' + r.amountDisplay + ' ' + r.stage);
          var primaryUrl = (newsLink && newsLink.url) || r.company.website || '#';
          var pressDom = newsLink ? (newsLink.source || hostname(newsLink.url)) : (r.company.domain || '');
          var storyId = null;
          // Match story id from All feed if present so upvoting works right inside Funding Rounds too
          document.querySelectorAll('tr.athing').forEach(function (tr) {
            if (storyId) return;
            var a = tr.querySelector('.titleline > a');
            if (a && ((newsLink && a.getAttribute('href') === newsLink.url) || a.textContent.toLowerCase().indexOf(r.company.name.toLowerCase()) >= 0)) {
              storyId = tr.id;
            }
          });
          return '<article class="vn-unified-row" data-deal-id="' + esc(r.id) + '">' +
            '<div class="vn-u-left">' +
              upvoteControlHtml(storyId) +
              faviconImgHtml(r.company.faviconUrl, r.company.name, 'is-sm') +
            '</div>' +
            '<div class="vn-u-body">' +
              '<div class="vn-u-titleline">' +
                '<span class="vn-feed-pill" style="background:' + sm.bg + ';color:' + sm.ink + ';border:1px solid ' + sm.color + '">' + esc(r.amountDisplay + ' · ' + r.stage) + '</span>' +
                '<a class="vn-u-title" href="' + esc(primaryUrl) + '" target="_blank" rel="noopener noreferrer">' + esc(headline) + '</a>' +
                (pressDom ? ' <span class="vn-u-domain">(' + esc(pressDom) + ')</span>' : '') +
              '</div>' +
              (r.company.description ? '<div class="vn-u-desc">' + esc(r.company.description) + '</div>' : '') +
              '<div class="vn-u-meta">' +
                '<span>' + esc([leadStr, r.company.sector, formatShortDate(r.announcedDate)].filter(Boolean).join(' · ')) + '</span>' +
                (r.company.website ? ' · <a class="vn-sub-link" href="' + esc(r.company.website) + '" target="_blank" rel="noopener noreferrer">Website (' + esc(r.company.domain || 'link') + ') ↗</a>' : '') +
                (newsLink ? ' · <a class="vn-sub-link" href="' + esc(newsLink.url) + '" target="_blank" rel="noopener noreferrer">Funding info ↗</a>' : '') +
                ' · <button type="button" class="vn-sub-radar-btn" data-focus-round="' + esc(r.id) + '">On radar →</button>' +
                ' · <button type="button" class="vn-sub-watch-btn' + (watched ? ' is-pinned' : '') + '" data-watch-slug="' + esc(r.companySlug) + '">' + (watched ? '★ Watching' : '☆ Watch') + '</button>' +
              '</div>' +
            '</div>' +
          '</article>';
        }).join('') : '<div class="vn-table-empty">No matching funding rounds found.</div>') +
      '</div>';

    wireUnifiedVotes(panel);

    var inp = el('vn-funding-search');
    if (inp) {
      inp.addEventListener('input', function () { state.fundingSearch = inp.value; renderFundingFeed(); });
      if (state.fundingSearch) { inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); }
    }
    panel.querySelectorAll('[data-fs-stage]').forEach(function (btn) {
      btn.addEventListener('click', function () { state.fundingStageFilter = btn.dataset.fsStage; renderFundingFeed(); });
    });
    var byId = {};
    rounds.forEach(function (r) { byId[r.id] = r; });
    panel.querySelectorAll('[data-focus-round]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        focusRoundInRadar(byId[btn.dataset.focusRound]);
      });
    });
    panel.querySelectorAll('[data-watch-slug]').forEach(function (btn) {
      btn.addEventListener('click', function (ev) {
        ev.stopPropagation();
        toggleWatch(btn.dataset.watchSlug);
      });
    });
  }

  function showFundingFeed() {
    state.feedMode = 'funding';
    saveView();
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
    var previewExpand = el('venture-preview-expand');
    if (previewExpand) previewExpand.addEventListener('click', function () { setCollapsed(false, true); });

    document.querySelectorAll('.vn-range-btn').forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.range = btn.dataset.range;
        state.offset = 0;
        loadRadarWindow(false);
      });
    });
    document.querySelectorAll('.vn-group-btn').forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.groupBy = btn.dataset.stage;
        state.activeGroup = null;
        state.focusedRound = null;
        state.focusedHistory = null;
        saveView();
        renderWatchBar();
        if (state.payload) {
          updateRadarControls(state.payload);
          drawFundingGraph(state.payload, true);
          renderRoundsTable(activeWindowRounds());
        }
      });
    });
    var backBtn = el('venture-bubble-back');
    if (backBtn) backBtn.addEventListener('click', popBackOneLevel);
    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape' && (state.focusedRound || state.activeGroup)) popBackOneLevel();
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

    var bAll = el('feed-mode-all'), bOp = el('feed-mode-opinions'), bFund = el('feed-mode-funding');
    if (bAll) bAll.addEventListener('click', showAllStoriesFeed);
    if (bOp) bOp.addEventListener('click', showOpinionsFeed);
    if (bFund) bFund.addEventListener('click', showFundingFeed);
  }

  function init() {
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
    if (['all','opinions','funding'].indexOf(saved.feedMode) >= 0) state.feedMode = saved.feedMode;

    var startCollapsed = isCompactViewport() ? true : (typeof saved.collapsed === 'boolean' ? saved.collapsed : false);
    setCollapsed(startCollapsed, false);

    loadRadarWindow(false);
    fetchAllRoundsCache().catch(function () {});

    if (isHomeFeedPage()) {
      if (state.feedMode === 'opinions') showOpinionsFeed();
      else if (state.feedMode === 'funding') showFundingFeed();
      else showAllStoriesFeed();
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
