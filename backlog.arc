; Curated Venture News backlog (VC Opinions + Funding Stories) and publishing loop.
;
; Populated daily by `scripts/discover_vc_opinions.py` and
; `scripts/discover_funding_rounds.py` via `scripts/venture-import.mjs`.
; Runtime state lives under arc/news/.

(= market-backlog-seed* nil)

(= market-backlog-file* (+ newsdir* "backlog")
   market-backlog-published-file* (+ newsdir* "backlog-published")
   market-backlog-last-file* (+ newsdir* "backlog-last-published")
   market-article-tags-file* (+ newsdir* "article-tags")
   market-backlog-author* "venturebot"
   market-backlog-initial-count* 30
   market-backlog-drip-secs* (* 40 min*)
   frontpage-new-story-grace-secs* (* 12 hour*)
   frontpage-max-age-secs* (* 30 day*)
   frontpage-new-story-slots* 18)

(or= market-backlog-lock* (make-lock 9 "market-backlog"))

(diskvar market-backlog* market-backlog-file* market-backlog-seed*)
(disktable market-backlog-published* market-backlog-published-file*)
(disktable market-article-tags* market-article-tags-file*)
(diskvar market-backlog-last-published* market-backlog-last-file* 0)

(def backlog-title (entry) (car entry))
(def backlog-url (entry) (cadr entry))
(def backlog-source (entry) (or (entry 2) ""))
(def backlog-key (entry) (canonical-url:backlog-url entry))
(def backlog-symbols (entry)
  (or (car (market-article-tags* (backlog-key entry))) nil))
(def backlog-tags (entry)
  (or (cadr (market-article-tags* (backlog-key entry))) nil))
(def backlog-url-tags (url)
  (and url (cadr (market-article-tags* (canonical-url url)))))
(def backlog-company-posted-at (entry)
  (let info (market-article-tags* (backlog-key entry))
    (and info (> (len info) 2) (info 2))))

(def backlog-save-tags (url symbols tags)
  (when (or symbols tags)
    (let key (canonical-url url)
      (let old (market-article-tags* key)
        (let merged-symbols (dedup (+ (or (car old) nil) (or symbols nil)))
          (= (market-article-tags* key)
             (list merged-symbols
                   (dedup (+ (or (cadr old) nil) (or tags nil)))
                   (or (and old (> (len old) 2) (old 2))
                       (and merged-symbols (seconds))))))
        (todisk market-article-tags*)
        (whenlet id (market-backlog-published* key)
          (whenlet story (item id)
            (= story!symbols (car (market-article-tags* key))
               story!tags (cadr (market-article-tags* key)))
            (save-item story)))))))

(def ensure-market-backlog ()
  ; CLI import processes must load durable accounts before checking the author.
  ; Otherwise an empty process can overwrite hpw/uids with just marketbot.
  (load-userinfo)
  (when (and (readenv "MARKET_BACKLOG_IMPORT" nil)
             (or (no (acct-exists market-backlog-author*))
                 (no (lookup-uid market-backlog-author*))))
    (err "Start the news server to initialize the publishing account before importing."))
  (unless (file-exists market-backlog-file*)
    (todisk market-backlog*))
  (unless (acct-exists market-backlog-author*)
    (create-acct market-backlog-author* (rand-string 64)))
  (unless (profile market-backlog-author*)
    (init-user market-backlog-author*))
  ; Release older company links into company news on first startup.
  (let changed nil
    (each entry market-backlog*
      (when (and (backlog-symbols entry) (no (backlog-company-posted-at entry)))
        (let key (backlog-key entry)
          (= (market-article-tags* key)
             (list (backlog-symbols entry) (backlog-tags entry) (seconds)))
          (= changed t))))
    (when changed (todisk market-article-tags*)))
  market-backlog*)

(def backlog-known-url (url)
  (let key (canonical-url url)
    (or (market-backlog-published* key)
        (some (fn (entry) (is (backlog-key entry) key)) market-backlog*))))

; Company links appear in company news immediately. General links use the
; paced backlog. A duplicate URL is never stored twice.
(def backlog-add (title url (o source "") (o symbols nil) (o tags nil))
  (unless (and (~blank title) (valid-url url))
    (err "Backlog entries need a title and a valid URL."))
  (w/lock market-backlog-lock*
    (backlog-save-tags url symbols tags)
    (unless (backlog-known-url url)
      (push (list title url source) market-backlog*)
      (todisk market-backlog*))
    market-backlog*))

(def backlog-pending ()
  (rem (fn (entry) (market-backlog-published* (backlog-key entry)))
       market-backlog*))

; Public, read-only coverage for the site and research agents. Counts describe
; curated general links in the queue and immediately posted company links.
(def backlog-article-result (entry)
  (let id (market-backlog-published* (backlog-key entry))
    (let story (and id (item id))
      (when (or (no id) (and story (shown story)))
        (obj id id
             title (backlog-title entry)
             url (backlog-url entry)
             source (backlog-source entry)
             symbols (or (backlog-symbols entry) 'empty)
             tags (or (backlog-tags entry) 'empty)
             status (if (or id (backlog-company-posted-at entry)) "published" "queued")
             time (or (and story story!time) (backlog-company-posted-at entry)))))))

(def backlog-article-matches (entry symbol query (o only nil))
  (and (or (no symbol) (mem symbol (backlog-symbols entry)))
       (or (no only)
           (and (is only "company") (backlog-symbols entry))
           (and (is only "opinion") (mem "opinion" (backlog-tags entry)))
           (and (is only "funding") (mem "funding" (backlog-tags entry))))
       (or (no query)
           (findsubseq query (downcase (backlog-title entry)))
           (findsubseq query (downcase (backlog-source entry)))
           (findsubseq query (downcase (backlog-url entry)))
           (some [findsubseq query (downcase _)] (backlog-symbols entry))
           (some [findsubseq query (downcase _)] (backlog-tags entry)))))

(def article-index-data (symbol query limit (o only nil))
  (with (articles nil symbol-counts (table) tag-counts (table) company-total 0)
    (each entry market-backlog*
      (when (backlog-symbols entry)
        (++ company-total))
      (each s (backlog-symbols entry)
        (= (symbol-counts s) (+ 1 (or (symbol-counts s) 0))))
      (each tag (backlog-tags entry)
        (= (tag-counts tag) (+ 1 (or (tag-counts tag) 0))))
      (when (and (< (len articles) limit)
                 (backlog-article-matches entry symbol query only))
        (whenlet article (backlog-article-result entry)
          (push article articles))))
    (obj total (len market-backlog*)
         companyTotal company-total
         count (len articles)
         symbolCounts symbol-counts
         tagCounts tag-counts
         articles (or (rev articles) 'empty))))

(newsopr articles.json ()
  (let symbol (and arg!symbol (upcase arg!symbol))
    (let query (and arg!q (downcase arg!q))
      (let only (and arg!only (downcase arg!only))
        (let limit (min 500 (or (safe-posint arg!limit) 30))
          (responding type-header*!json
            (prn)
            (prjson (article-index-data symbol query limit only))))))))

(def random-backlog-entries (n entries)
  (if (or (<= n 0) (no entries))
      nil
      (let entry (entries (rand (len entries)))
        (cons entry
              (random-backlog-entries (- n 1)
                                      (rem [ex _ entry] entries))))))

(def create-backlog-story (entry)
  (lets s (inst 'item 'type 'story 'id (new-item-id)
                      'url (backlog-url entry)
                      'title (process-title (backlog-title entry))
                      'by (user-id market-backlog-author*)
                      'ip "market-backlog"
                      'score 1
                      'keys (list 'backlog)
                      'symbols (backlog-symbols entry)
                      'tags (backlog-tags entry)
                      'source (backlog-source entry))
    (= (items* s!id) s)
    (save-item s)
    (register-story s)
    (add-item s stories*)
    (adjust-rank s)
    s))

; Market Bot stories start at 1 point (matching standard user submissions)
; while real votes still drive ranking on the front page.
(def backlog-publish-entry (entry)
  (w/lock market-backlog-lock*
    (let key (backlog-key entry)
      (or (market-backlog-published* key)
          (whenlet existing (live-story-w/url (backlog-url entry))
            (= (market-backlog-published* key) existing!id)
            (todisk market-backlog-published*)
            existing!id)
          (let story (create-backlog-story entry)
            (= (market-backlog-published* key) story!id)
            (todisk market-backlog-published*)
            story!id)))))

(def backlog-publish-random ((o n 1))
  (let published nil
    (each entry (random-backlog-entries n (backlog-pending))
      (whenlet id (backlog-publish-entry entry)
        (push id published)))
    (when published
      (= market-backlog-last-published* (seconds))
      (todisk market-backlog-last-published*))
    (rev published)))

(def backlog-publish-latest ((o n 1))
  (let published nil
    (each entry (firstn n (backlog-pending))
      (whenlet id (backlog-publish-entry entry)
        (push id published)))
    (when published
      (= market-backlog-last-published* (seconds))
      (todisk market-backlog-last-published*))
    (rev published)))

(def fresh-frontpage-story (item)
  (and item
       (metastory item)
       (shown item)
       (< (since item!time) frontpage-max-age-secs*)))

(def prime-market-backlog ()
  (each s stories*
    (when (and (backlog-story s) (fresh-frontpage-story s) (<= s!score 0))
      (= s!score 1)
      (save-item s)
      (adjust-rank s)))
  (let fresh-count (count fresh-frontpage-story stories*)
    (let missing (- market-backlog-initial-count* fresh-count)
      (when (and (> missing 0) (backlog-pending))
        (backlog-publish-latest missing)))))

(def backlog-ready-to-drip ()
  (>= (since market-backlog-last-published*) market-backlog-drip-secs*))

(defbg market-backlog-drip (* 1 min*)
  (when (and (backlog-ready-to-drip) (backlog-pending))
    (backlog-publish-latest 1)))

(def backlog-story (item) (mem 'backlog item!keys))

(def latest-backlog-stories (n)
  ; Backlog stories use synthetic negative IDs, so ID order is not publish
  ; order. Use the actual publication timestamp when filling the homepage.
  (firstn n
          (sort (compare > !time)
                (keep [and (fresh-frontpage-story _) (backlog-story _)]
                      stories*))))

(def frontpage-new-stories (n)
  ; Give fresh 0/1-point community and marketbot stories a real discovery
  ; window, without changing their stored score.
  (firstn n
         (sort (compare > !time)
               (keep (fn (item)
                       (and (fresh-frontpage-story item)
                            (or (~backlog-story item)
                                (is item!ip "market-backlog"))
                            (>= (realscore item) 0)
                            (<= (realscore item) 1)
                            (< (item-age item)
                               (/ frontpage-new-story-grace-secs* min*))))
                     stories*))))

; The normal score threshold remains honest. Fresh stories get a meaningful
; discovery allocation before the ranked list fills the remaining slots. This
; keeps the front page moving while voted stories still control the balance of
; the page and are never given fabricated points. Stories older than
; frontpage-max-age-secs* are flushed off the homepage while remaining in /past.
(def home-stories ((o n maxend*))
  (let want (or n perpage*)
    (let ranked (keep fresh-frontpage-story (topstories want))
      (let ranked-ids (memtable (map !id ranked))
        (let fresh (rem (fn (item) (ranked-ids item!id))
                        (frontpage-new-stories frontpage-new-story-slots*))
          (let base (firstn (max 0 (- want (len fresh))) ranked)
            (let ids (memtable (map !id (+ base fresh)))
              (let combined (+ fresh base
                               (firstn (max 0 (- want (+ (len base) (len fresh))))
                                       (rem (fn (item) (ids item!id))
                                            (latest-backlog-stories want))))
                (or combined (topstories want))))))))))

(def latest-home-stories ()
  (firstn 5 (or (keep fresh-frontpage-story (newstories))
                (newstories))))

(def latest-home-stories-section ()
  (whenlet items (latest-home-stories)
    ; display-items closes its feed table before this footer runs.  Keep these
    ; rows in a separate, full-width table so browsers do not repair them into
    ; a narrow, stray column.
    (tag (table border 0 cellpadding 0 cellspacing 0 width "100%"
                class "latest-market-table")
      (spacerow 12 "latest-market-spacer")
      (tr
        (tag (td colspan 3 class "latest-market-heading")
          (prbold "Latest new articles")
          (tag (span class "latest-market-note")
            (pr " shown even before they receive votes"))))
      (each story items
        (display-item nil story "news" t)
        (spacerow 5 "spacer")))))

(def backlog-page ((o msg nil))
  (pagemessage msg)
  (para "Queue: @(len:backlog-pending) pending, "
        "@(len:keys market-backlog-published*) published. "
        "One queued story is published every 40 minutes.")
  (urform
    (if (and (~blank arg!title) (valid-url arg!url))
        (do (backlog-add arg!title arg!url arg!source)
            "backlog")
        (flink {backlog-page "Enter a title and a valid URL."}))
    (tab
      (row "title" (input "title" "" 60))
      (row "url" (input "url" "" 60))
      (row "source" (input "source" "" 30))
      (row "" (submit "add to backlog"))))
  (br)
  (ulink "publish one at random now"
    (backlog-publish-random 1)
    "backlog")
  (br2)
  (whenlet pending (firstn 25 (backlog-pending))
    (tag (table class "backlog-table")
      (each entry pending
        (row (link (backlog-title entry) (backlog-url entry))
             (backlog-source entry))))))

(defopa backlog
  (backlog-page))
