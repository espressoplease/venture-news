; Curated Venture News backlog (VC Opinions + Funding Stories) and publishing loop.
;
; Populated daily by `scripts/discover_vc_opinions.py` and
; `scripts/discover_funding_rounds.py` via `scripts/venture-import.mjs`.
; Runtime state lives under arc/news/.

(= market-backlog-seed* nil)

(= market-backlog-file* (+ newsdir* "backlog")
   market-backlog-published-file* (+ newsdir* "backlog-published")
   market-backlog-last-file* (+ newsdir* "backlog-last-published")
   market-backlog-recent-cats-file* (+ newsdir* "backlog-recent-cats")
   market-backlog-inbox-dir* (+ newsdir* "inbox/")
   market-article-tags-file* (+ newsdir* "article-tags")
   market-backlog-author* "venturebot"
   market-backlog-initial-count* 30
   market-backlog-drip-secs* (* 40 min*)
   market-backlog-drip-min-secs* (* 15 min*)
   market-backlog-drip-max-secs* (* 45 min*)
   market-backlog-day-window-secs* (* (or (errsafe (int (readenv "MARKET_DRIP_WINDOW_HOURS" "16"))) 16) hour*)
   frontpage-new-story-grace-secs* (* 12 hour*)
   frontpage-max-age-secs* (* 30 day*)
   frontpage-new-story-slots* 18)

(or= market-backlog-lock* (make-lock 11 "market-backlog"))

(diskvar market-backlog* market-backlog-file* market-backlog-seed*)
(disktable market-backlog-published* market-backlog-published-file*)
(disktable market-article-tags* market-article-tags-file*)
(diskvar market-backlog-last-published* market-backlog-last-file* 0)
(diskvar market-backlog-recent-cats* market-backlog-recent-cats-file* nil)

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
(def backlog-url-source (url)
  (when url
    (let key (canonical-url url)
      (aand (find [is (backlog-key _) key] market-backlog*)
            (let src (backlog-source it)
              (unless (blank src) src))))))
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
  (ensure-dir market-backlog-inbox-dir*)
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
  (unless (readenv "MARKET_BACKLOG_IMPORT" nil)
    (errsafe (backlog-ingest-inbox)))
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
(def backlog-entry-category (entry)
  (let tags (backlog-tags entry)
    (if (mem "podcast" tags)   "podcast"
        (mem "funding" tags)   "funding"
        (mem "technical" tags) "technical"
        "opinion")))

(def backlog-article-result (entry)
  (let id (market-backlog-published* (backlog-key entry))
    (let story (and id (item id))
      (when (or (no id) (and story (shown story)))
        (let is-voted (and story (if (me) (voted story) (anon-voted story)))
          (obj id id
               title (backlog-title entry)
               url (backlog-url entry)
               source (backlog-source entry)
               category (backlog-entry-category entry)
               symbols (or (backlog-symbols entry) 'empty)
               tags (or (backlog-tags entry) 'empty)
               score (if story (scoreof story) 1)
               comments (if story (max 0 (- (visible-family story) 1)) 0)
               voted (if is-voted t 'false)
               status (if (or id (backlog-company-posted-at entry)) "published" "queued")
               time (or (and story story!time) (backlog-company-posted-at entry))))))))

(def backlog-article-matches (entry symbol query (o only nil))
  (let cat (backlog-entry-category entry)
    (let tags (backlog-tags entry)
      (and (or (no symbol) (mem symbol (backlog-symbols entry)))
           (or (no only)
               (is only "all")
               (and (is only "company") (backlog-symbols entry))
               (and (is only "opinion") (is cat "opinion"))
               (and (is only "funding") (mem "funding" tags))
               (and (is only "technical") (mem "technical" tags))
               (and (is only "podcast") (mem "podcast" tags)))
           (or (no query)
               (findsubseq query (downcase (backlog-title entry)))
               (findsubseq query (downcase (backlog-source entry)))
               (findsubseq query (downcase (backlog-url entry)))
               (some [findsubseq query (downcase _)] (backlog-symbols entry))
               (some [findsubseq query (downcase _)] tags))))))

(def backlog-entry-live? (entry)
  (or (market-backlog-published* (backlog-key entry))
      (backlog-company-posted-at entry)))

(def article-index-data (symbol query limit (o only nil) (o include-queued nil))
  (with (articles nil symbol-counts (table) tag-counts (table) category-counts (table) company-total 0 live-total 0)
    (each entry market-backlog*
      (when (or include-queued (backlog-entry-live? entry))
        (++ live-total)
        (let cat (backlog-entry-category entry)
          (= (category-counts cat) (+ 1 (or (category-counts cat) 0))))
        (when (backlog-symbols entry)
          (++ company-total))
        (each s (backlog-symbols entry)
          (= (symbol-counts s) (+ 1 (or (symbol-counts s) 0))))
        (each tag (backlog-tags entry)
          (= (tag-counts tag) (+ 1 (or (tag-counts tag) 0))))
        (when (and (< (len articles) limit)
                   (backlog-article-matches entry symbol query only))
          (whenlet article (backlog-article-result entry)
            (push article articles)))))
    (obj total live-total
         companyTotal company-total
         count (len articles)
         categoryCounts category-counts
         symbolCounts symbol-counts
         tagCounts tag-counts
         drip (obj pending (len (backlog-pending))
                   cadenceSecs (backlog-current-drip-secs)
                   nextDripSecs (backlog-next-drip-secs)
                   lastPublished market-backlog-last-published*)
         articles (or (rev articles) 'empty))))

(newsopr articles.json ()
  (let symbol (and arg!symbol (upcase arg!symbol))
    (let query (and arg!q (downcase arg!q))
      (let only (and arg!only (downcase arg!only))
        (let limit (min 500 (or (safe-posint arg!limit) 30))
          (let include-queued (is arg!queued "1")
            (responding type-header*!json
              (prheader "Cache-Control" "no-store")
              (prn)
              (prjson (article-index-data symbol query limit only include-queued)))))))))

; Ensure any curated URL (funding round, opinion, technical, podcast)
; has a real Arc story item so upvoting & comments work identically on ALL boards.
(def ensure-story-for-url (url title (o source "") (o symbols nil) (o tags nil))
  (when (valid-url url)
    (w/lock market-backlog-lock*
      (let key (canonical-url url)
        (aif (market-backlog-published* key)
             (item it)
             (live-story-w/url url)
             (do (= (market-backlog-published* key) it!id)
                 (todisk market-backlog-published*)
                 it)
             (let entry (or (find [is (backlog-key _) key] market-backlog*)
                            (do (backlog-save-tags url symbols tags)
                                (let e (list (if (~blank title) title url) url source)
                                  (push e market-backlog*)
                                  (todisk market-backlog*)
                                  e)))
               (let story (create-backlog-story entry)
                 (= (market-backlog-published* key) story!id)
                 (todisk market-backlog-published*)
                 story)))))))

(newsopr vote-url (url title source how)
  (let how-sym (or (saferead how) 'up)
    (if (no (in how-sym 'up 'un))
        (responding type-header*!json
          (prheader "Cache-Control" "no-store")
          (prn)
          (prjson (obj ok 'false error "Invalid vote direction")))
        (and (no user) (no (anon-vote-allowed? t)))
         (responding type-header*!json
           (prheader "Cache-Control" "no-store")
           (prn)
           (prjson (obj ok 'false error "POST required for anonymous votes")))
        (let syms (and arg!symbols (keep [~blank _] (map [upcase:trim _] (tokens arg!symbols #\,))))
          (let tags (and arg!tags (keep [~blank _] (map [downcase:trim _] (tokens arg!tags #\,))))
            (iflet i (ensure-story-for-url url title (or source "") syms tags)
              (do (if (no user)
                      (if (is how-sym 'up) (anon-vote-for i) (anon-unvote-for i))
                      (if (is how-sym 'un) (unvote-for i) (when (canvote i 'up) (vote-for i 'up))))
                  (logvote i)
                  (vote-json-response i (is how-sym 'up)))
              (responding type-header*!json
                (prheader "Cache-Control" "no-store")
                (prn)
                (prjson (obj ok 'false error "Invalid URL")))))))))

(or= visited-lock* (make-lock 19 "visited-lock*"))

(def norm-visited-url (u)
  (when (and u (isa u 'string))
    (let s (downcase (trim u))
      (while (and (> (len s) 1) (is (s (- (len s) 1)) #\/))
        (= s (cut s 0 (- (len s) 1))))
      (when (and (> (len s) 0)
                 (<= (len s) 500)
                 (or (headmatch "http://" s)
                     (headmatch "https://" s)
                     (headmatch "/" s)))
        s))))

(def user-record-visited (u urls)
  (when (and u urls)
    (ensure-news-user u)
    (w/lock visited-lock*
      (let cur (or (uvar u visited) nil)
        (let changed nil
          (each raw urls
            (whenlet k (norm-visited-url raw)
              (unless (mem k cur)
                (push k cur)
                (= changed t))))
          (when changed
            (when (> (len cur) 800)
              (= cur (firstn 800 cur)))
            (= (uvar u visited) cur)
            (save-prof u))))
      (uvar u visited))))

(newsopr visited.json ()
  (let raw-urls (keep idfn
                  (+ (if arg!url (list arg!url))
                     (if arg!urls (tokens arg!urls [in _ #\newline #\return]))))
    (if (no user)
        (responding type-header*!json
          (prheader "Cache-Control" "no-store")
          (prn)
          (prjson (obj ok t signedIn 'false urls 'empty)))
        (let saved (if raw-urls
                       (user-record-visited user raw-urls)
                       (or (uvar user visited) nil))
          (responding type-header*!json
            (prheader "Cache-Control" "no-store")
            (prn)
            (prjson (obj ok t
                         signedIn t
                         user user
                         urls (or saved 'empty))))))))

(or= saved-lock* (make-lock 20 "saved-lock*"))

(def saved-record-url (rec)
  (when (and rec (isa rec 'string))
    (let tpos (pos #\tab rec)
      (norm-visited-url (if tpos (cut rec 0 tpos) rec)))))

(def user-update-saved (u action raw-lines (o remove-url nil))
  (when u
    (ensure-news-user u)
    (w/lock saved-lock*
      (let cur (or (uvar u saved) nil)
        (let changed nil
          (if (is action "clear")
               (when cur
                 (= cur nil)
                 (= changed t))
              (is action "remove")
               (whenlet rk (norm-visited-url remove-url)
                 (let nxt (rem [is (saved-record-url _) rk] cur)
                   (when (~is (len nxt) (len cur))
                     (= cur nxt)
                     (= changed t))))
              (each rec raw-lines
                (when (and (isa rec 'string) (<= (len rec) 900))
                  (whenlet rk (saved-record-url rec)
                    (unless (some [is (saved-record-url _) rk] cur)
                      (push rec cur)
                      (= changed t))))))
          (when changed
            (when (> (len cur) 250)
              (= cur (firstn 250 cur)))
            (= (uvar u saved) cur)
            (save-prof u))))
      (uvar u saved))))

(newsopr saved.json ()
  (let action (downcase (or arg!action ""))
    (let raw-lines (keep idfn
                     (+ (if arg!item (list arg!item))
                        (if arg!items (tokens arg!items [in _ #\newline #\return]))))
      (if (no user)
          (responding type-header*!json
            (prheader "Cache-Control" "no-store")
            (prn)
            (prjson (obj ok t signedIn 'false items 'empty)))
          (let saved (if (or raw-lines (is action "remove") (is action "clear"))
                         (user-update-saved user action raw-lines arg!url)
                         (or (uvar user saved) nil))
            (responding type-header*!json
              (prheader "Cache-Control" "no-store")
              (prn)
              (prjson (obj ok t
                           signedIn t
                           user user
                           items (or saved 'empty)))))))))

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

; Register a human-submitted story with full metadata so it immediately appears
; on category boards (/articles.json) and matches Universal Filter Bar queries.
(def backlog-register-submitted-story (story source symbols tags)
  (when story
    (w/lock market-backlog-lock*
      (let clean-src (trim (string (or source "")))
        (let clean-syms (dedup (keep [~blank _] (map [upcase:trim:string _] (or symbols nil))))
          (let clean-tags (dedup (keep [~blank _] (map [downcase:trim:string _] (or tags nil))))
            (when (~blank clean-src) (= story!source clean-src))
            (when clean-syms (= story!symbols clean-syms))
            (when clean-tags (= story!tags clean-tags))
            (save-item story)
            (when (and story!url (~blank story!url))
              (let key (canonical-url story!url)
                (backlog-save-tags story!url clean-syms clean-tags)
                (unless (some (fn (entry) (is (backlog-key entry) key)) market-backlog*)
                  (push (list story!title story!url clean-src) market-backlog*)
                  (todisk market-backlog*))
                (= (market-backlog-published* key) story!id)
                (todisk market-backlog-published*)))
            story))))))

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
        (backlog-publish-balanced missing)))))

(def backlog-cat-priority (cat)
  ; Lower priority number = more recently used. Unseen categories win first.
  (aif (pos cat market-backlog-recent-cats*)
       it
       999))

(def backlog-pick-balanced-entry (pending)
  (when pending
    (with (best (car pending)
           best-score (backlog-cat-priority (backlog-entry-category (car pending))))
      (each entry (cdr pending)
        (let sc (backlog-cat-priority (backlog-entry-category entry))
          (when (> sc best-score)
            (= best entry
               best-score sc))))
      best)))

(def backlog-note-published-cat (cat)
  (when cat
    (= market-backlog-recent-cats*
       (firstn 6 (cons cat (rem [is _ cat] market-backlog-recent-cats*))))
    (todisk market-backlog-recent-cats*)))

(def backlog-publish-balanced ((o n 1))
  (let published nil
    (let base-time (seconds)
      (for idx 0 (- n 1)
        (whenlet entry (backlog-pick-balanced-entry (backlog-pending))
          (let cat (backlog-entry-category entry)
            (whenlet id (backlog-publish-entry entry)
              (when (and (> n 1) (item id))
                (let s (item id)
                  (= s!time (- base-time (* idx 120)))
                  (save-item s)
                  (adjust-rank s)))
              (backlog-note-published-cat cat)
              (push id published))))))
    (when published
      (= market-backlog-last-published* (seconds))
      (todisk market-backlog-last-published*))
    (rev published)))

; Publish all pending funding rounds immediately (ASAP) so new rounds hit
; the live feed right away while opinions, technical posts, and podcasts drip.
(def backlog-publish-pending-funding ()
  (let published nil
    (each entry (keep [is (backlog-entry-category _) "funding"] (backlog-pending))
      (whenlet id (backlog-publish-entry entry)
        (backlog-note-published-cat "funding")
        (push id published)))
    (rev published)))

(def backlog-current-drip-secs ()
  (let pending (len (backlog-pending))
    (if (<= pending 0)
        market-backlog-drip-max-secs*
        (max market-backlog-drip-min-secs*
             (min market-backlog-drip-max-secs*
                  (trunc (/ market-backlog-day-window-secs* pending)))))))

(def backlog-next-drip-secs ()
  (if (no (backlog-pending))
      0
      (max 0 (- (backlog-current-drip-secs) (since market-backlog-last-published*)))))

(def backlog-ready-to-drip ()
  (>= (since market-backlog-last-published*) (backlog-current-drip-secs)))

(def backlog-ingest-inbox ()
  (when (dir-exists market-backlog-inbox-dir*)
    (let files (sort < (keep [endmatch ".json" _] (dir market-backlog-inbox-dir*)))
      (let ingested 0
        (each name files
          (let path (+ market-backlog-inbox-dir* name)
            (let parsed (errsafe (load-json path))
              (when parsed
                (with (items (if (isa parsed 'table) (or parsed!articles parsed!stories nil) parsed)
                       pub-now (if (isa parsed 'table) (or (safe-posint (string (or parsed!publishNow ""))) 0) 0))
                  (each item items
                    (when (isa item 'table)
                      (with (title  (trim (string (or item!title "")))
                             url    (trim (string (or item!url "")))
                             source (trim (string (or item!source "")))
                             syms   (keep [~blank _] (map [upcase:trim:string _] (or item!symbols nil)))
                             tags   (keep [~blank _] (map [downcase:trim:string _] (or item!tags nil))))
                        (when (and (~blank title) (valid-url url))
                          (backlog-add title url source syms tags)
                          (++ ingested)))))
                  (errsafe (rmfile path))
                  (when (> pub-now 0)
                    (backlog-publish-balanced pub-now)))))))
        ingested))))

(defbg market-backlog-drip (* 30 sec*)
  (errsafe (backlog-ingest-inbox))
  (when (and (backlog-ready-to-drip) (backlog-pending))
    (backlog-publish-balanced 1)))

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

; Ensure the `All` frontpage stays a balanced editorial mix (Opinions, Technical,
; Podcasts, and notable Funding) instead of letting a burst of funding rounds
; bury non-funding pieces. Keeps relative order within funding and non-funding
; pools and prevents more than 1 funding item in a row whenever non-funding
; stories are available in the recent window.
(def story-is-funding-cat (s)
  (when s
    (let tags (or s!tags (and s!url (backlog-url-tags s!url)))
      (and (mem "funding" tags)
           (~mem "podcast" tags)
           (~mem "opinion" tags)
           (~mem "technical" tags)))))

(def mix-frontpage-stories (items (o window 60))
  (if (no items)
      nil
      (with (head (firstn window items)
             tail (if (> (len items) window) (cut items window) nil))
        (with (funding (keep story-is-funding-cat head)
               editorial (rem story-is-funding-cat head))
          (if (or (no funding) (no editorial))
              items
              (with (acc nil
                     consec-funding 0
                     consec-ed 0)
                (while (or funding editorial)
                  (with (e-item (car editorial)
                         f-item (car funding))
                    (with (e-time (if e-item (or e-item!time 0) 0)
                           f-time (if f-item (or f-item!time 0) 0))
                      (if (and e-item
                               (or (no f-item)
                                   (>= consec-funding 1)
                                   (and (< consec-ed 2)
                                        (>= e-time f-time))))
                          (do (push e-item acc)
                              (= editorial (cdr editorial))
                              (= consec-funding 0)
                              (++ consec-ed))
                          (do (push f-item acc)
                              (= funding (cdr funding))
                              (= consec-ed 0)
                              (++ consec-funding))))))
                (+ (rev acc) tail)))))))

; The normal score threshold remains honest. Fresh stories get a meaningful
; discovery allocation before the ranked list fills the remaining slots, and
; remaining visible archive stories follow on deeper pages (?p=2, ?p=3, ...).
(def home-stories ((o n maxend*))
  (let ranked (keep fresh-frontpage-story (topstories nil))
    (let ranked-ids (memtable (map !id ranked))
      (let fresh (rem (fn (item) (ranked-ids item!id))
                      (frontpage-new-stories frontpage-new-story-slots*))
        (let front-base (+ fresh ranked)
          (let seen (memtable (map !id front-base))
            (let rest (rem (fn (item) (seen item!id))
                           (newstories nil))
              (let combined (+ front-base rest)
                (let mixed (mix-frontpage-stories (or combined (topstories nil)))
                  (if n (firstn n mixed) mixed))))))))))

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

(def backlog-pending-summary ()
  (let counts (table)
    (each entry (backlog-pending)
      (let cat (backlog-entry-category entry)
        (= (counts cat) (+ 1 (or (counts cat) 0)))))
    (if (empty counts)
        "none"
        (apply string (intersperse " · "
                        (map (fn (k) (string k ": " (counts k)))
                             (sort < (keys counts))))))))

(def backlog-page ((o msg nil))
  (errsafe (backlog-ingest-inbox))
  (let pending (backlog-pending)
    (pagemessage msg)
    (para "Queue: @(len pending) pending (" (backlog-pending-summary) "), "
          "@(len:keys market-backlog-published*) published. "
          "Adaptive daytime drip: 1 balanced story every @(trunc (/ (backlog-current-drip-secs) 60)) min "
          (if pending
              (string "(next drip in " (trunc (/ (+ (backlog-next-drip-secs) 59) 60)) " min).")
              "(queue empty — waiting for morning research batch)."))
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
    (ulink "publish next balanced story now"
      (backlog-publish-balanced 1)
      "backlog")
    (pr " · ")
    (ulink "publish one at random now"
      (backlog-publish-random 1)
      "backlog")
    (br2)
    (whenlet upcoming (firstn 30 pending)
      (tag (table class "backlog-table")
        (each entry upcoming
          (row (backlog-entry-category entry)
               (link (backlog-title entry) (backlog-url entry))
               (backlog-source entry)))))))

(defopa backlog
  (backlog-page))
