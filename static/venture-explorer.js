/* Venture News interactive funding radar, favicon graph, and dual VC feed. */
(function () {
  var state = {
    range: '1w',
    offset: 0,
    stage: 'all',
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
    token: 0
  };

  var viewKey = 'venture-news.view.v1';
  var watchKey = 'venture-news.watchlist.v1';
  var STAGE_META = {
    'seed': { label: 'Seed', short: 'Seed', color: '#d97706', bg: '#fef3c7', ink: '#92400e' },
    'series-a': { label: 'Series A', short: 'Ser A', color: '#0f766e', bg: '#ccfbf1', ink: '#115e59' },
    'series-b': { label: 'Series B', short: 'Ser B', color: '#3b49b8', bg: '#e0e7ff', ink: '#2d3a9f' },
    'growth': { label: 'Series C+', short: 'Growth', color: '#7c3aed', bg: '#ede9fe', ink: '#5b21b6' }
  };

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
        stage: state.stage,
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
    renderWatchBar();
    updateWatchButtons();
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
      return state.allRoundsCache;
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

  function renderWatchBar() {
    var bar = el('venture-watch-bar'); if (!bar) return;
    var pins = readWatchlist();
    bar.innerHTML = '';
    if (!pins.length) { bar.classList.add('noshow'); return; }
    bar.classList.remove('noshow');
    var lbl = document.createElement('span'); lbl.className = 'market-pinned-label'; lbl.textContent = 'Watchlist';
    bar.appendChild(lbl);
    var lookup = {};
    (state.allRoundsCache || (state.payload && state.payload.rounds) || []).forEach(function (r) {
      if (!lookup[r.companySlug]) lookup[r.companySlug] = r;
    });
    pins.forEach(function (slug) {
      var r = lookup[slug];
      var chip = document.createElement('button');
      chip.type = 'button'; chip.className = 'market-pinned-chip';
      chip.innerHTML = '<span class="market-pinned-sym">★ ' + esc(r ? r.company.name : slug) + '</span>' +
        (r ? '<span class="vn-watch-amt">' + esc(r.amountDisplay) + '</span>' : '');
      chip.addEventListener('click', function () {
        if (r) selectRound(r, true);
        else loadCompanyBySlug(slug);
      });
      bar.appendChild(chip);
    });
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

  /* Visual Favicon Funding Graph (SVG log-scale scatter + daily capital bars) */
  function drawFundingGraph(payload) {
    var host = el('venture-graph'); if (!host) return;
    var rounds = (payload && payload.rounds) || [];
    var daily = (payload && payload.dailyTotals) || [];

    if (!rounds.length) {
      host.innerHTML =
        '<div class="vn-graph-empty">' +
          '<div class="vn-graph-empty-title">No funding rounds logged in ' + esc((payload && payload.windowLabel) || 'this window') + '</div>' +
          '<div class="vn-graph-empty-sub">Step back a week or widen the range to 1M / 3M to explore earlier deals.</div>' +
        '</div>';
      return;
    }

    var W = 640, H = 246;
    var padL = 48, padR = 24, padT = 24, padB = 30;
    var plotW = W - padL - padR;
    var plotH = H - padT - padB;

    var startMs = Date.parse((payload.startDate || rounds[rounds.length - 1].announcedDate) + 'T00:00:00Z');
    var endMs = Date.parse((payload.endDate || rounds[0].announcedDate) + 'T00:00:00Z');
    var daySpan = Math.max(1, Math.round((endMs - startMs) / 86400000));

    // Logarithmic Y scale from $1M to max round (at least $250M)
    var amounts = rounds.map(function (r) { return r.amountUsd && r.amountUsd > 0 ? r.amountUsd : 5e6; });
    var maxAmt = Math.max(250e6, Math.max.apply(null, amounts) * 1.45);
    var minAmt = Math.min(1e6, Math.min.apply(null, amounts) * 0.7);
    var logMin = Math.log10(Math.max(250000, minAmt));
    var logMax = Math.log10(maxAmt);

    function xForDate(iso) {
      var ms = Date.parse(iso + 'T00:00:00Z');
      if (daySpan <= 0 || !isFinite(ms)) return padL + plotW / 2;
      var ratio = Math.max(0, Math.min(1, (ms - startMs) / (daySpan * 86400000)));
      return padL + 14 + ratio * (plotW - 28);
    }
    function yForAmt(usd) {
      var val = usd && usd > 0 ? usd : 5e6;
      var lv = Math.log10(Math.max(250000, val));
      var ratio = Math.max(0, Math.min(1, (lv - logMin) / Math.max(0.5, logMax - logMin)));
      return padT + (1 - ratio) * plotH;
    }
    function radiusForAmt(usd) {
      if (!usd || usd <= 0) return 13;
      if (usd >= 500e6) return 19;
      if (usd >= 100e6) return 17;
      if (usd >= 30e6) return 15;
      if (usd >= 10e6) return 13.5;
      return 12;
    }

    // Build nodes + gentle collision-avoidance pass so favicons never bury each other
    var nodes = rounds.slice(0, 65).map(function (r, idx) {
      var tx = xForDate(r.announcedDate);
      var ty = yForAmt(r.amountUsd);
      // Slight deterministic horizontal spread when single-day view
      if (daySpan <= 1) {
        var frac = rounds.length > 1 ? idx / (rounds.length - 1) : 0.5;
        tx = padL + 36 + frac * (plotW - 72);
      }
      return {
        round: r,
        x: tx,
        y: ty,
        tx: tx,
        ty: ty,
        r: radiusForAmt(r.amountUsd)
      };
    });

    for (var iter = 0; iter < 18; iter++) {
      for (var i = 0; i < nodes.length; i++) {
        for (var j = i + 1; j < nodes.length; j++) {
          var a = nodes[i], b = nodes[j];
          var dx = b.x - a.x, dy = b.y - a.y;
          var dist = Math.sqrt(dx * dx + dy * dy) || 0.01;
          var minDist = a.r + b.r + 4;
          if (dist < minDist) {
            var push = (minDist - dist) * 0.45;
            var ux = dx / dist, uy = dy / dist;
            if (Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5) {
              ux = ((i + j) % 2 === 0 ? 1 : -1) * 0.85;
              uy = ((i % 2 === 0 ? -1 : 1)) * 0.52;
            }
            a.x -= ux * push; a.y -= uy * push * 0.65;
            b.x += ux * push; b.y += uy * push * 0.65;
          }
        }
        // Pull softly back toward target X/Y and clamp inside plot
        nodes[i].x += (nodes[i].tx - nodes[i].x) * 0.08;
        nodes[i].y += (nodes[i].ty - nodes[i].y) * 0.08;
        nodes[i].x = Math.max(padL + nodes[i].r + 2, Math.min(W - padR - nodes[i].r - 2, nodes[i].x));
        nodes[i].y = Math.max(padT + nodes[i].r + 2, Math.min(H - padB - nodes[i].r - 2, nodes[i].y));
      }
    }

    // Background daily capital histogram bars
    var maxDaily = Math.max.apply(null, [1].concat(daily.map(function (d) { return d.totalUsd || 0; })));
    var barW = Math.max(4, Math.min(22, (plotW - 20) / Math.max(1, daily.length) * 0.55));
    var barsSvg = daily.map(function (d) {
      if (!d.totalUsd || d.totalUsd <= 0) return '';
      var bh = Math.max(4, (d.totalUsd / maxDaily) * (plotH * 0.42));
      var bx = xForDate(d.date) - barW / 2;
      var by = padT + plotH - bh;
      return '<rect class="vn-graph-bar" x="' + bx.toFixed(1) + '" y="' + by.toFixed(1) +
        '" width="' + barW.toFixed(1) + '" height="' + bh.toFixed(1) + '" rx="2" />';
    }).join('');

    // Horizontal log grid ticks
    var tickCandidates = [1e6, 5e6, 20e6, 100e6, 500e6, 2e9];
    var gridSvg = tickCandidates.filter(function (v) { return v >= minAmt * 0.8 && v <= maxAmt * 1.05; }).map(function (v) {
      var gy = yForAmt(v);
      return '<line class="vn-graph-grid" x1="' + padL + '" y1="' + gy.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + gy.toFixed(1) + '" />' +
        '<text class="vn-graph-ylabel" x="' + (padL - 6) + '" y="' + (gy + 3).toFixed(1) + '" text-anchor="end">' + formatAmount(v) + '</text>';
    }).join('');

    // X-axis date labels (up to 6 evenly spaced dates)
    var xLabelsSvg = '';
    if (daily.length) {
      var step = Math.max(1, Math.ceil((daily.length - 1) / 5));
      var chosen = [];
      for (var k = 0; k < daily.length; k += step) chosen.push(daily[k].date);
      if (chosen[chosen.length - 1] !== daily[daily.length - 1].date && daily.length > 1) {
        chosen[chosen.length - 1] = daily[daily.length - 1].date;
      }
      xLabelsSvg = chosen.map(function (iso) {
        var lx = xForDate(iso);
        return '<text class="vn-graph-xlabel" x="' + lx.toFixed(1) + '" y="' + (H - 9) + '" text-anchor="middle">' + esc(formatShortDate(iso)) + '</text>';
      }).join('');
    }

    // SVG defs for circular favicon clipPaths + drop shadow
    var defs = '<defs>' +
      '<filter id="vn-node-shadow" x="-30%" y="-30%" width="160%" height="160%">' +
        '<feDropShadow dx="0" dy="1.5" stdDeviation="2" flood-color="#1e2444" flood-opacity="0.14"/>' +
      '</filter>' +
      nodes.map(function (n, idx) {
        var cr = Math.max(7, n.r - 3.2);
        return '<clipPath id="vn-clip-' + idx + '"><circle cx="' + n.x.toFixed(1) + '" cy="' + n.y.toFixed(1) + '" r="' + cr.toFixed(1) + '"/></clipPath>';
      }).join('') +
      '</defs>';

    // Draw unselected nodes first, selected node last so it sits on top
    var ordered = nodes.map(function (n, idx) { return { node: n, idx: idx }; }).sort(function (a, b) {
      var sa = a.node.round.id === state.selectedRoundId ? 1 : 0;
      var sb = b.node.round.id === state.selectedRoundId ? 1 : 0;
      return sa - sb;
    });

    var nodesSvg = ordered.map(function (entry) {
      var n = entry.node, idx = entry.idx, r = n.round;
      var sm = stageMeta(r.stageGroup);
      var selected = r.id === state.selectedRoundId;
      var imgSize = (n.r - 3.2) * 2;
      var letter = esc((r.company.name || '?').charAt(0).toUpperCase());
      return '<g class="vn-graph-node' + (selected ? ' is-selected' : '') + '" data-round-id="' + esc(r.id) + '" tabindex="0" role="button" aria-label="' + esc(r.company.name + ' ' + r.amountDisplay + ' ' + r.stage) + '">' +
        (selected ? '<circle class="vn-node-halo" cx="' + n.x.toFixed(1) + '" cy="' + n.y.toFixed(1) + '" r="' + (n.r + 5).toFixed(1) + '" fill="' + sm.color + '" fill-opacity="0.18" />' : '') +
        '<circle class="vn-node-bg" cx="' + n.x.toFixed(1) + '" cy="' + n.y.toFixed(1) + '" r="' + n.r.toFixed(1) + '" fill="#ffffff" stroke="' + sm.color + '" stroke-width="' + (selected ? '2.8' : '2') + '" filter="url(#vn-node-shadow)" />' +
        '<text class="vn-node-letter" x="' + n.x.toFixed(1) + '" y="' + (n.y + 3.8).toFixed(1) + '" text-anchor="middle" fill="' + sm.ink + '">' + letter + '</text>' +
        (r.company.faviconUrl ? '<image href="' + esc(r.company.faviconUrl) + '" x="' + (n.x - imgSize / 2).toFixed(1) + '" y="' + (n.y - imgSize / 2).toFixed(1) + '" width="' + imgSize.toFixed(1) + '" height="' + imgSize.toFixed(1) + '" clip-path="url(#vn-clip-' + idx + ')" preserveAspectRatio="xMidYMid slice" />' : '') +
        (selected ? '<g class="vn-node-callout" pointer-events="none"><rect x="' + Math.max(padL, Math.min(W - padR - 126, n.x - 63)).toFixed(1) + '" y="' + Math.max(4, n.y - n.r - 24).toFixed(1) + '" width="126" height="18" rx="9" fill="#1e2444" /><text x="' + (Math.max(padL, Math.min(W - padR - 126, n.x - 63)) + 63).toFixed(1) + '" y="' + (Math.max(4, n.y - n.r - 24) + 12.2).toFixed(1) + '" text-anchor="middle" fill="#ffffff" font-size="9.5" font-weight="600">' + esc(r.company.name.slice(0, 14) + ' · ' + r.amountDisplay) + '</text></g>' : '') +
      '</g>';
    }).join('');

    host.innerHTML =
      '<div class="vn-graph-stage">' +
        '<svg class="vn-graph-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Startup funding timeline graph">' +
          defs +
          '<g>' + gridSvg + '</g>' +
          '<g>' + barsSvg + '</g>' +
          '<g>' + xLabelsSvg + '</g>' +
          '<g>' + nodesSvg + '</g>' +
        '</svg>' +
        '<div id="vn-graph-tooltip" class="vn-graph-tooltip noshow"></div>' +
      '</div>';

    var byId = {};
    rounds.forEach(function (r) { byId[r.id] = r; });
    var tip = el('vn-graph-tooltip');

    host.querySelectorAll('.vn-graph-node').forEach(function (g) {
      var round = byId[g.getAttribute('data-round-id')];
      if (!round) return;
      function showTip(ev) {
        if (!tip) return;
        var sm = stageMeta(round.stageGroup);
        tip.innerHTML =
          '<div class="vn-tip-head">' +
            faviconImgHtml(round.company.faviconUrl, round.company.name, 'is-xs') +
            '<strong>' + esc(round.company.name) + '</strong>' +
            '<span class="vn-stage-pill" style="background:' + sm.bg + ';color:' + sm.ink + '">' + esc(round.amountDisplay + ' ' + round.stage) + '</span>' +
          '</div>' +
          '<div class="vn-tip-sub">' + esc((round.leadInvestors[0] ? 'Led by ' + round.leadInvestors[0] + ' · ' : '') + round.company.sector + ' · ' + formatShortDate(round.announcedDate)) + '</div>';
        tip.classList.remove('noshow');
        var rect = host.getBoundingClientRect();
        var relX = ev.clientX - rect.left;
        var relY = ev.clientY - rect.top;
        var left = Math.max(8, Math.min(rect.width - 230, relX - 110));
        var top = relY > 90 ? relY - 68 : relY + 18;
        tip.style.left = left + 'px';
        tip.style.top = top + 'px';
      }
      g.addEventListener('mouseenter', showTip);
      g.addEventListener('mousemove', showTip);
      g.addEventListener('mouseleave', function () { if (tip) tip.classList.add('noshow'); });
      g.addEventListener('click', function () { selectRound(round, false); });
      g.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); selectRound(round, false); }
      });
    });
  }

  function renderDossier(round, fullHistory) {
    var box = el('venture-dossier'); if (!box) return;
    if (!round) {
      box.classList.add('noshow');
      return;
    }
    box.classList.remove('noshow');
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

    box.innerHTML =
      '<div class="vn-dossier-head">' +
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

    var watchBtn = box.querySelector('[data-watch-slug]');
    if (watchBtn) watchBtn.addEventListener('click', function () { toggleWatch(round.companySlug, co.name); });
    box.querySelectorAll('[data-click-kind]').forEach(function (a) {
      a.addEventListener('click', function () {
        fetch('/venture-click?slug=' + encodeURIComponent(a.dataset.clickSlug) + '&kind=' + encodeURIComponent(a.dataset.clickKind), { credentials: 'same-origin', keepalive: true }).catch(function () {});
      });
    });
  }

  function selectRound(round, ensureVisible) {
    if (!round) return;
    state.selectedRoundId = round.id;
    state.selectedSlug = round.companySlug;
    if (state.payload) drawFundingGraph(state.payload);
    renderDossier(round, null);
    document.querySelectorAll('.vn-round-row').forEach(function (row) {
      row.classList.toggle('is-selected', row.dataset.roundId === round.id);
    });
    if (round.historyCount > 1) {
      fetchCompanyDossier(round.companySlug).then(function (data) {
        if (data && data.ok && state.selectedRoundId === round.id) {
          renderDossier(round, data.rounds || []);
        }
      }).catch(function () {});
    }
    if (ensureVisible) {
      var strip = el('venture-strip');
      if (strip && isCompactViewport()) strip.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }

  function loadCompanyBySlug(slug) {
    fetchCompanyDossier(slug).then(function (data) {
      if (data && data.ok && data.rounds && data.rounds.length) {
        state.selectedRoundId = data.rounds[0].id;
        state.selectedSlug = slug;
        if (state.payload) drawFundingGraph(state.payload);
        renderDossier(data.rounds[0], data.rounds);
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
    document.querySelectorAll('.vn-stage-btn').forEach(function (b) {
      b.classList.toggle('is-selected', b.dataset.stage === state.stage);
    });
    text('venture-window-label', payload ? payload.windowLabel : '');
    text('venture-total-pill', payload ? (payload.totalDisplay + ' · ' + payload.roundCount + ' round' + (payload.roundCount === 1 ? '' : 's')) : 'Loading…');
    var prevBtn = el('venture-step-prev'), nextBtn = el('venture-step-next'), latestBtn = el('venture-step-latest');
    if (prevBtn) prevBtn.disabled = !(payload && payload.hasPrev);
    if (nextBtn) nextBtn.disabled = !(payload && payload.hasNext);
    if (latestBtn) latestBtn.classList.toggle('noshow', !(payload && payload.hasNext));
    if (payload) {
      updateStageBreadth(payload.stageCounts);
      text('venture-source-foot', 'Tracking ' + payload.totalTrackedRounds + ' verified rounds · click any favicon on the graph to inspect founders, investors & coverage');
    }
  }

  function loadRadarWindow(keepSelection) {
    var tok = ++state.token;
    saveView();
    fetchRounds(state.range, state.offset, state.stage, state.query)
      .then(function (payload) {
        if (tok !== state.token) return;
        state.payload = payload;
        updateRadarControls(payload);
        var rounds = payload.rounds || [];
        var match = keepSelection && state.selectedRoundId ? rounds.find(function (r) { return r.id === state.selectedRoundId; }) : null;
        if (!match && rounds.length) {
          // Pick the highest-dollar round in the window as default highlight
          match = rounds.slice().sort(function (a, b) { return (b.amountUsd || 0) - (a.amountUsd || 0); })[0];
        }
        state.selectedRoundId = match ? match.id : null;
        state.selectedSlug = match ? match.companySlug : null;
        drawFundingGraph(payload);
        renderDossier(match, null);
        renderRoundsTable(rounds);
        if (match && match.historyCount > 1) {
          fetchCompanyDossier(match.companySlug).then(function (data) {
            if (data && data.ok && state.selectedRoundId === match.id) renderDossier(match, data.rounds || []);
          }).catch(function () {});
        }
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
      '<div class="vn-opinion-list">' +
        (filtered.length ? filtered.map(function (a) {
          var dom = hostname(a.url);
          var fav = dom ? 'https://www.google.com/s2/favicons?domain=' + encodeURIComponent(dom) + '&sz=64' : '';
          var dateStr = a.time ? new Date(a.time * 1000).toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) : '';
          var tags = (a.tags || []).filter(function (t) { return t !== 'opinion'; }).slice(0, 3);
          return '<article class="vn-opinion-card">' +
            faviconImgHtml(fav, a.source || dom, 'is-sm') +
            '<div class="vn-opinion-body">' +
              '<a class="vn-opinion-title" href="' + esc(a.url) + '" target="_blank" rel="noopener noreferrer">' + esc(a.title) + '</a>' +
              '<div class="vn-opinion-meta">' +
                '<span class="vn-opinion-author">' + esc(a.source || dom) + '</span>' +
                (dom ? ' <span>(' + esc(dom) + ')</span>' : '') +
                (dateStr ? ' · ' + esc(dateStr) : '') +
                tags.map(function (t) { return ' <span class="vn-topic-tag">' + esc(t) + '</span>'; }).join('') +
              '</div>' +
            '</div>' +
          '</article>';
        }).join('') : '<div class="vn-table-empty">No matching VC essays found.</div>') +
      '</div>';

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
      '<div class="vn-funding-cards">' +
        (filtered.length ? filtered.map(function (r) {
          var sm = stageMeta(r.stageGroup);
          var watched = isWatched(r.companySlug);
          var leadStr = r.leadInvestors.length ? 'Led by ' + r.leadInvestors.join(', ') : (r.investors.slice(0, 2).join(', ') || 'Undisclosed backers');
          var newsLink = r.newsLinks && r.newsLinks[0];
          return '<article class="vn-deal-card" data-deal-id="' + esc(r.id) + '">' +
            '<div class="vn-deal-top">' +
              '<div class="vn-deal-ident">' +
                faviconImgHtml(r.company.faviconUrl, r.company.name, 'is-md') +
                '<div>' +
                  '<div class="vn-deal-title-row">' +
                    '<strong class="vn-deal-name">' + esc(r.company.name) + '</strong>' +
                    '<span class="vn-stage-pill" style="background:' + sm.bg + ';color:' + sm.ink + '">' + esc(r.amountDisplay + ' ' + r.stage) + '</span>' +
                    (r.valuationDisplay ? '<span class="vn-val-pill">' + esc(r.valuationDisplay) + '</span>' : '') +
                  '</div>' +
                  '<div class="vn-deal-meta">' + esc([leadStr, r.company.sector, formatShortDate(r.announcedDate)].filter(Boolean).join(' · ')) + '</div>' +
                '</div>' +
              '</div>' +
              '<div class="vn-deal-actions">' +
                '<button type="button" class="company-group-pin market-row-pin' + (watched ? ' is-pinned' : '') + '" data-watch-slug="' + esc(r.companySlug) + '">' + (watched ? '★' : '☆') + '</button>' +
                '<button type="button" class="company-group-chart-btn" data-focus-round="' + esc(r.id) + '">On graph →</button>' +
              '</div>' +
            '</div>' +
            (r.company.description ? '<p class="vn-deal-desc">' + esc(r.company.description) + '</p>' : '') +
            '<div class="vn-deal-foot">' +
              (r.founders.length ? '<span class="vn-deal-people">People: ' + esc(r.founders.map(function (f) { return f.name; }).join(', ')) + '</span>' : '') +
              '<span class="vn-deal-links">' +
                (r.company.website ? '<a href="' + esc(r.company.website) + '" target="_blank" rel="noopener noreferrer">Website ↗</a>' : '') +
                (newsLink ? '<a href="' + esc(newsLink.url) + '" target="_blank" rel="noopener noreferrer">' + esc(newsLink.source || 'Coverage') + ' ↗</a>' : '') +
              '</span>' +
            '</div>' +
          '</article>';
        }).join('') : '<div class="vn-table-empty">No matching funding rounds found.</div>') +
      '</div>';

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
        var r = byId[btn.dataset.focusRound];
        if (!r) return;
        if (!isCompactViewport()) setCollapsed(false, false);
        // Ensure round is visible in the graph by switching to 3M/All if outside active window
        var inCur = state.payload && (state.payload.rounds || []).some(function (x) { return x.id === r.id; });
        if (inCur) {
          selectRound(r, true);
        } else {
          state.range = '3mo'; state.offset = 0; state.stage = 'all'; state.query = '';
          state.selectedRoundId = r.id;
          var searchEl = el('venture-search'); if (searchEl) searchEl.value = '';
          loadRadarWindow(true);
          if (isCompactViewport()) {
            setCollapsed(false, true);
            var st = el('venture-strip'); if (st) st.scrollIntoView({ behavior: 'smooth', block: 'start' });
          }
        }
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
    document.querySelectorAll('.vn-stage-btn').forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.stage = btn.dataset.stage;
        loadRadarWindow(false);
      });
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
        if (state.payload) renderRoundsTable(state.payload.rounds || []);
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
    if (['all','seed','series-a','series-b','growth'].indexOf(saved.stage) >= 0) state.stage = saved.stage;
    if (['all','opinions','funding'].indexOf(saved.feedMode) >= 0) state.feedMode = saved.feedMode;

    var startCollapsed = typeof saved.collapsed === 'boolean' ? saved.collapsed : isCompactViewport();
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
