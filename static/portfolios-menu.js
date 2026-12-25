(function () {
  if (window.__vnPortfoliosMenuInit) return;
  window.__vnPortfoliosMenuInit = true;

  var ICON_CHEVRON_DOWN = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';
  var ICON_ARROW_RIGHT = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg>';
  var ICON_SHUFFLE = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m18 14 4 4-4 4"/><path d="m18 2 4 4-4 4"/><path d="M2 18h1.973a4 4 0 0 0 3.3-1.7l5.454-8.6a4 4 0 0 1 3.3-1.7H22"/><path d="M2 6h1.972a4 4 0 0 1 3.6 2.2"/><path d="M22 18h-6.041a4 4 0 0 1-3.3-1.8l-.359-.45"/></svg>';

  var CSS = [
    ".vn-pm-chev{display:inline-flex;align-items:center;margin-left:2px;opacity:.72;transition:transform 140ms ease,opacity 140ms ease;line-height:0;}",
    ".vn-pm-trigger.is-open .vn-pm-chev{transform:rotate(180deg);opacity:1;}",
    ".vn-pm-pop{position:fixed;z-index:9999;width:640px;max-width:calc(100vw - 20px);max-height:min(86vh,680px);overflow-y:auto;background:#ffffff;color:#111322;border:1px solid #d7dcf0;border-radius:13px;box-shadow:0 16px 40px rgba(17,19,34,0.14),0 2px 6px rgba(17,19,34,0.05);padding:12px;font-family:system-ui,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;box-sizing:border-box;display:none;}",
    ".vn-pm-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;align-items:start;}",
    ".vn-pm-col{min-width:0;}",
    ".vn-pm-newest-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:2px 14px;}",
    "@media (max-width:660px){.vn-pm-grid,.vn-pm-newest-grid{grid-template-columns:minmax(0,1fr);gap:8px;}}",
    ".vn-pm-pop.is-open{display:block;animation:vnPmIn 120ms ease-out;}",
    "@keyframes vnPmIn{from{opacity:0;transform:translateY(-4px);}to{opacity:1;transform:translateY(0);}}",
    ".vn-pm-all{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:10px 12px;border-radius:9px;background:#3b49b8;color:#ffffff !important;text-decoration:none !important;margin-bottom:10px;transition:background-color 130ms ease;}",
    ".vn-pm-all:hover{background:#2f3b9e;color:#ffffff !important;text-decoration:none !important;}",
    ".vn-pm-all-title{font-weight:700;font-size:13.5px;line-height:1.2;color:#ffffff;}",
    ".vn-pm-all-sub{font-size:11.5px;line-height:1.25;color:rgba(255,255,255,0.82);margin-top:2px;}",
    ".vn-pm-all-arrow{display:inline-flex;align-items:center;flex-shrink:0;color:#ffffff;}",
    ".vn-pm-sec{margin-top:8px;padding-top:8px;border-top:1px solid #eceff7;}",
    ".vn-pm-sec:first-of-type{margin-top:0;padding-top:0;border-top:0;}",
    ".vn-pm-head{display:flex;align-items:center;justify-content:space-between;padding:0 6px 5px;font-size:10.5px;font-weight:700;text-transform:uppercase;letter-spacing:0.055em;color:#65687a;}",
    ".vn-pm-shuffle{display:inline-flex;align-items:center;gap:4px;appearance:none;border:1px solid #dfe2ee;background:#fafbfe;color:#35384a;border-radius:6px;padding:3px 8px;font-family:inherit;font-size:11px;font-weight:600;cursor:pointer;text-transform:none;letter-spacing:0;line-height:1.2;}",
    ".vn-pm-shuffle:hover{border-color:#3b49b8;color:#273287;background:#eef1fc;}",
    ".vn-pm-list{display:flex;flex-direction:column;gap:2px;}",
    ".vn-pm-row{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 8px;border-radius:8px;text-decoration:none !important;color:#111322 !important;transition:background-color 110ms ease;}",
    ".vn-pm-row:hover{background:#f3f5fc;text-decoration:none !important;}",
    ".vn-pm-row-l{display:flex;align-items:center;gap:8px;min-width:0;flex:1;}",
    ".vn-pm-fav{width:18px;height:18px;border-radius:4px;border:1px solid #e4e7f2;background:#ffffff;object-fit:contain;flex-shrink:0;}",
    ".vn-pm-init{width:18px;height:18px;border-radius:4px;border:1px solid #e4e7f2;background:#eef1fc;color:#273287;font-size:10px;font-weight:700;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;}",
    ".vn-pm-name{font-weight:600;font-size:13px;color:#111322;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}",
    ".vn-pm-city{font-size:11px;color:#747990;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}",
    ".vn-pm-row-r{display:inline-flex;align-items:center;gap:6px;flex-shrink:0;}",
    ".vn-pm-pill{display:inline-flex;align-items:center;padding:2px 6px;border-radius:5px;font-size:10.5px;font-weight:600;line-height:1.2;white-space:nowrap;}",
    ".vn-pm-pill.is-seed{background:#fef7ec;color:#a85507;border:1px solid #f7dfba;}",
    ".vn-pm-pill.is-series-a{background:#ecfdf5;color:#0f766e;border:1px solid #c6f0e3;}",
    ".vn-pm-pill.is-series-b{background:#eef1fc;color:#273287;border:1px solid #cfd6f2;}",
    ".vn-pm-pill.is-growth{background:#f5f3ff;color:#6d28d9;border:1px solid #ddd6fe;}",
    ".vn-pm-cnt{font:600 11.5px/1 ui-monospace,SFMono-Regular,Menlo,monospace;color:#5b6075;min-width:22px;text-align:right;}",
    ".vn-pm-loading{padding:18px 8px;text-align:center;font-size:12.5px;color:#65687a;}",
    "html[data-theme='dark'] .vn-pm-pop{background:#161926;color:#eceff8;border-color:#2a3048;box-shadow:0 18px 44px rgba(0,0,0,0.48);}",
    "html[data-theme='dark'] .vn-pm-sec{border-top-color:#262b40;}",
    "html[data-theme='dark'] .vn-pm-head{color:#98a0bc;}",
    "html[data-theme='dark'] .vn-pm-row{color:#eceff8 !important;}",
    "html[data-theme='dark'] .vn-pm-row:hover{background:#21263a;}",
    "html[data-theme='dark'] .vn-pm-name{color:#eceff8;}",
    "html[data-theme='dark'] .vn-pm-city,html[data-theme='dark'] .vn-pm-cnt{color:#98a0bc;}",
    "html[data-theme='dark'] .vn-pm-shuffle{background:#1e2336;border-color:#2f3652;color:#d6dcf0;}",
    "html[data-theme='dark'] .vn-pm-shuffle:hover{border-color:#7482f2;color:#ffffff;background:#272e4a;}",
    "html[data-theme='dark'] .vn-pm-fav{background:#ffffff;border-color:#2f3652;}"
  ].join("");

  function esc(s) {
    return String(s || "").replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function pickRandom(pool, n) {
    var arr = (pool || []).slice();
    for (var i = arr.length - 1; i > 0; i--) {
      var j = Math.floor(Math.random() * (i + 1));
      var t = arr[i];
      arr[i] = arr[j];
      arr[j] = t;
    }
    return arr.slice(0, n);
  }

  function renderRow(item, metaMode) {
    var fav = item.favicon
      ? '<img class="vn-pm-fav" src="' + esc(item.favicon) + '" alt="" loading="lazy" referrerpolicy="no-referrer">'
      : '<span class="vn-pm-init">' + esc((item.name || "?").charAt(0).toUpperCase()) + "</span>";
    var sub = metaMode === "newest" && item.latest_date
      ? item.latest_date.slice(0, 7) + (item.city ? " · " + item.city : "")
      : (item.city || "");
    var pill = item.stage
      ? '<span class="vn-pm-pill ' + esc(item.stage_cls || "is-seed") + '">' + esc(item.stage) + "</span>"
      : "";
    return (
      '<a class="vn-pm-row" href="/investor/' + esc(item.slug) + '">' +
        '<span class="vn-pm-row-l">' +
          fav +
          '<span style="min-width:0;display:flex;flex-direction:column">' +
            '<span class="vn-pm-name">' + esc(item.name) + "</span>" +
            (sub ? '<span class="vn-pm-city">' + esc(sub) + "</span>" : "") +
          "</span>" +
        "</span>" +
        '<span class="vn-pm-row-r">' +
          pill +
          '<span class="vn-pm-cnt" title="' + esc(item.companies) + ' companies">' + esc(item.companies) + "</span>" +
        "</span>" +
      "</a>"
    );
  }

  function init() {
    var triggers = document.querySelectorAll(
      '.vn-nav a[href="/portfolios"], .pagetop a[href="/portfolios"], .seo-nav-links a[href="/portfolios"], nav a[href="/portfolios"]'
    );
    if (!triggers || !triggers.length) return;

    var style = document.createElement("style");
    style.textContent = CSS;
    document.head.appendChild(style);

    var pop = document.createElement("div");
    pop.className = "vn-pm-pop";
    pop.setAttribute("role", "menu");
    pop.setAttribute("aria-label", "VC Portfolios menu");
    pop.innerHTML = '<div class="vn-pm-loading">Loading VC portfolios…</div>';
    document.body.appendChild(pop);

    var activeTrigger = null;
    var cachedData = null;
    var loading = false;

    function renderMenu(data) {
      var topHtml = (data.top || []).slice(0, 5).map(function (x) { return renderRow(x, "top"); }).join("");
      var newestHtml = (data.newest || []).slice(0, 4).map(function (x) { return renderRow(x, "newest"); }).join("");
      var randItems = pickRandom(data.discover_pool || [], 5);
      var randHtml = randItems.map(function (x) { return renderRow(x, "discover"); }).join("");
      var tot = data.total_vcs ? Number(data.total_vcs).toLocaleString() : "";

      pop.innerHTML =
        '<a class="vn-pm-all" href="/portfolios">' +
          "<div>" +
            '<div class="vn-pm-all-title">View All VC Portfolios — Index View</div>' +
            '<div class="vn-pm-all-sub">Browse all ' + (tot ? tot + " tracked investors" : "funds") + " by stage, sector, region &amp; offices</div>" +
          "</div>" +
          '<span class="vn-pm-all-arrow">' + ICON_ARROW_RIGHT + "</span>" +
        "</a>" +
        '<div class="vn-pm-grid">' +
          '<div class="vn-pm-col">' +
            (topHtml
              ? '<div class="vn-pm-head"><span>Top Funds</span><span>Companies</span></div><div class="vn-pm-list">' + topHtml + "</div>"
              : "") +
          "</div>" +
          '<div class="vn-pm-col">' +
            (randHtml
              ? '<div class="vn-pm-head"><span>Discover (Random)</span><button type="button" class="vn-pm-shuffle" data-pm-shuffle="1">' + ICON_SHUFFLE + '<span>Shuffle</span></button></div><div class="vn-pm-list" id="vn-pm-rand-list">' + randHtml + "</div>"
              : "") +
          "</div>" +
        "</div>" +
        (newestHtml
          ? '<div class="vn-pm-sec"><div class="vn-pm-head"><span>Newest</span><span>Latest Activity</span></div><div class="vn-pm-newest-grid">' + newestHtml + "</div></div>"
          : "");
    }

    function positionPop(trigger) {
      var rect = trigger.getBoundingClientRect();
      var popW = Math.min(640, window.innerWidth - 20);
      var left = rect.left;
      if (left + popW > window.innerWidth - 10) {
        left = window.innerWidth - popW - 10;
      }
      if (left < 10) left = 10;
      pop.style.width = popW + "px";
      pop.style.left = Math.round(left) + "px";
      pop.style.top = Math.round(rect.bottom + 8) + "px";
    }

    function close() {
      pop.classList.remove("is-open");
      if (activeTrigger) {
        activeTrigger.classList.remove("is-open");
        activeTrigger.setAttribute("aria-expanded", "false");
        activeTrigger = null;
      }
    }

    function open(trigger) {
      if (activeTrigger === trigger && pop.classList.contains("is-open")) {
        close();
        return;
      }
      close();
      activeTrigger = trigger;
      trigger.classList.add("is-open");
      trigger.setAttribute("aria-expanded", "true");
      positionPop(trigger);
      pop.classList.add("is-open");
      if (cachedData) {
        renderMenu(cachedData);
      } else if (!loading) {
        loading = true;
        fetch("/portfolios-menu.json")
          .then(function (r) { return r.json(); })
          .then(function (d) {
            cachedData = d;
            loading = false;
            if (pop.classList.contains("is-open")) renderMenu(d);
          })
          .catch(function () {
            loading = false;
            pop.innerHTML =
              '<a class="vn-pm-all" href="/portfolios"><div><div class="vn-pm-all-title">View All VC Portfolios</div><div class="vn-pm-all-sub">Open full VC portfolios index</div></div><span class="vn-pm-all-arrow">→</span></a>';
          });
      }
    }

    triggers.forEach(function (a) {
      if (a.closest("footer, .site-footer, .vn-foot, .seo-foot, .vn-crumb, .seo-crumb")) return;
      a.classList.add("vn-pm-trigger");
      a.setAttribute("aria-haspopup", "menu");
      a.setAttribute("aria-expanded", "false");
      if (!a.querySelector(".vn-pm-chev")) {
        var chev = document.createElement("span");
        chev.className = "vn-pm-chev";
        chev.setAttribute("aria-hidden", "true");
        chev.innerHTML = ICON_CHEVRON_DOWN;
        a.appendChild(chev);
      }
      a.addEventListener("click", function (e) {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
        e.preventDefault();
        e.stopPropagation();
        open(a);
      });
    });

    pop.addEventListener("click", function (e) {
      var btn = e.target && e.target.closest ? e.target.closest("[data-pm-shuffle]") : null;
      if (btn && cachedData) {
        e.preventDefault();
        e.stopPropagation();
        var list = document.getElementById("vn-pm-rand-list");
        if (list) {
          list.innerHTML = pickRandom(cachedData.discover_pool || [], 5)
            .map(function (x) { return renderRow(x, "discover"); })
            .join("");
        }
      }
    });

    document.addEventListener("click", function (e) {
      if (!pop.classList.contains("is-open")) return;
      if (pop.contains(e.target)) return;
      if (activeTrigger && activeTrigger.contains(e.target)) return;
      close();
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && pop.classList.contains("is-open")) close();
    });
    window.addEventListener("resize", function () {
      if (activeTrigger && pop.classList.contains("is-open")) positionPop(activeTrigger);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
