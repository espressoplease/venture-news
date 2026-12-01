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
