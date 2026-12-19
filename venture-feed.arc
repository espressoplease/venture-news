; Loopback proxy to the Python Venture Funding SQLite service.
; Browser traffic stays same-origin and never talks to third-party APIs directly.

(def venture-service-body (endpoint)
  (let url (string "http://127.0.0.1:" (readenv "VENTURE_DATA_PORT" 8767)
                   "/" endpoint "?range=" (urlencode (or arg!range "1w"))
                   "&offset=" (urlencode (or arg!offset "0"))
                   "&stage=" (urlencode (or arg!stage "all"))
                   "&q=" (urlencode (or arg!q ""))
                   "&anchor=" (urlencode (or arg!anchor ""))
                   "&slug=" (urlencode (or arg!slug "")))
    (aif (errsafe (http-response url (obj timeout 3 maxtime 5)))
         it!body
         (tostring
           (to-json (obj ok nil status "unavailable" rounds 'empty dailyTotals 'empty
                         error "Venture funding service is temporarily unavailable."))))))

(def venture-service-output (endpoint)
  (responding type-header*!json
    (prheader "Cache-Control" "no-store")
    (prn)
    (pr (venture-service-body endpoint))))

(defopr venture-rounds (venture-service-output "venture-rounds"))
(defopr venture-company (venture-service-output "venture-company"))
(defopr venture-health (venture-service-output "venture-health"))

(def venture-upsert-submitted-round (company website sector stage amount hq leads desc title url source)
  (when (and company (~blank company))
    (let endpoint (string "http://127.0.0.1:" (readenv "VENTURE_DATA_PORT" 8767) "/venture-round-upsert")
      (let payload
           (obj company company
                website (or website "")
                sector (if (~blank sector) sector "AI & Software")
                stage (if (~blank stage) stage "Seed")
                amount (or amount "")
                amount_display (or amount "")
                hq (or hq "")
                lead_investors (or leads 'empty)
                investors (or leads 'empty)
                description (or desc "")
                summary (if (~blank desc) desc (or title ""))
                source (or source "Community")
                news_links (if (~blank url)
                               (list (obj title (or title company)
                                          url url
                                          source (or source "Community")))
                               'empty))
        (errsafe
          (http-response endpoint
            (obj method "POST"
                 headers (list (list "Content-Type" "application/json"))
                 body (as-json payload)
                 timeout 3
                 maxtime 5)))))))

(= venture-click-ledger* (string newsdir* "venture-clicks"))

(def venture-click-kind? (kind)
  (in kind "company_website" "round_news" "opinion_read"))

(def venture-click-slug? (slug)
  (and slug (~blank slug) (< (len slug) 64)
       (all [or (alphadig _) (in _ #\- #\_ #\.)] slug)))

(def venture-click-record (slug kind)
  (when (and (venture-click-slug? slug) (venture-click-kind? kind))
    (w/appendfile stream venture-click-ledger*
      (write (list (seconds) slug kind) stream)
      (disp #\newline stream))))

(defopr venture-click
  (venture-click-record arg!slug arg!kind)
  (responding type-header*!json
    (prn)
    (prjson (obj ok t))))

; First-party, cookie-free analytics beacon (/p) and summary proxy (/stats-data).
; Uses a neutral route name so ad-blockers do not strip real human traffic.
(defopr p
  (let endpoint (string "http://127.0.0.1:" (readenv "VENTURE_DATA_PORT" 8767) "/analytics-ingest")
    (let payload
         (obj event_type (or (arg "ev") (arg "t") "pageview")
              p          (or (arg "p") "/")
              tab        (or (arg "tab") "")
              r          (or (arg "r") "")
              us         (or (arg "us") "")
              um         (or (arg "um") "")
              uc         (or (arg "uc") "")
              u          (or (arg "u") "")
              l          (or (arg "l") "")
              w          (or (arg "w") "0")
              cid        (or (arg "cid") "")
              d          (or (arg "d") "0")
              wd         (or (arg "wd") "0")
              si         (if (me) 1 0)
              ip         (or (the visitor-ip) (ip) "")
              ua         (or (the visitor-agent) ""))
      (errsafe
        (http-response endpoint
          (obj method "POST"
               headers (list (list "Content-Type" "application/json"))
               body (as-json payload)
               timeout 2
               maxtime 3)))))
  (responding type-header*!json
    (prheader "Cache-Control" "no-store")
    (prn)
    (pr "{\"ok\":true}")))

(defopr stats-data
  (let url (string "http://127.0.0.1:" (readenv "VENTURE_DATA_PORT" 8767)
                   "/analytics-summary?range=" (urlencode (or (arg "range") "7d")))
    (responding type-header*!json
      (prheader "Cache-Control" "no-store")
      (prn)
      (pr (aif (errsafe (http-response url (obj timeout 4 maxtime 6)))
               it!body
               "{\"ok\":false,\"error\":\"Analytics service unavailable\"}")))))

; Programmatic SEO, sitemap, robots.txt, RSS, and IndexNow proxy fallback
; (production nginx routes these directly to Python; this hook keeps local dev identical).
(def venture-seo-path? (p)
  (or (in p "robots.txt" "sitemap.xml" "llms.txt" "llms-full.txt" "rss" "feed" "feed.xml"
            "startups" "investors" "sectors" "stages" "regions" "biggest-rounds")
      (begins p "rss/")
      (begins p "startup/")
      (begins p "investor/")
      (begins p "sector/")
      (begins p "stage/")
      (begins p "region/")
      (begins p "funding/")
      (begins p "indexnow-")))

(= seo-proxy-hook*
   (fn (str path args)
     (when (venture-seo-path? path)
       (let url (string "http://127.0.0.1:" (readenv "VENTURE_DATA_PORT" 8767) "/" path)
         (aif (errsafe (http-response url (obj timeout 4 maxtime 6)))
              (let st (or it!status 200)
                (let ct (or (alref it!headers "content-type")
                            (alref it!headers "Content-Type")
                            "text/html; charset=utf-8")
                  (w/stdout str
                    (prn "HTTP/1.0 " st (if (is st 200) " OK" (is st 404) " Not Found" " Status"))
                    (prn "Content-Type: " ct)
                    (prn "Cache-Control: public, max-age=120")
                    (prn "Connection: close")
                    (prn)
                    (pr (or it!body "")))
                  t))
              nil)))))
