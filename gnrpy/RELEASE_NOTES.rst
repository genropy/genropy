Release 26.12.17
================

Security
--------

* sys: the error detail page (``sys/ep_error``) was served without
  authentication; it now requires the ``_DEV_`` or ``admin`` tag
  (#2012, #2019)

Bug fixes
---------

* ``sys/ep_table`` urls, such as attachment file urls and the download
  link of the page itself, carry the dbstore of their record as first
  path segment: opening one for a record of a dbstore no longer fails
  with ``RecordNotExistingError``. Urls of root store records, of
  instances without dbstores and of multidomain sites are unchanged
  (#2049)
* sql: the Python columns of a query or record read with an explicit
  ``_storename`` are evaluated in that store instead of the current one
  (#2049)


Release 26.11.30
================

Hotfix release
--------------

* Fixed template editor palette which showed empty (refs #1989, #1990)


Release 26.11.23
================

Bug fixes
---------

* adm: login redirects a user assigned to a store to that store's path
  and start page again, also when the application is served under a
  URL prefix (#1944)
* attachmanager: only the element of the selected preview page requests
  the url. A hidden image no longer poisons the browser cache for
  PDF.js, which left the viewer empty on the first click on PDFs stored
  on S3 (#1921, #1922)

Docker
------

* Images carry the framework version, source commit and UTC build time
  as ``org.genropy.version``, ``org.genropy.revision`` and
  ``org.genropy.build_timestamp``, plus the OCI version and revision
  labels. Images derived from them may override the OCI keys, so read
  the ``org.genropy.*`` labels on an application image. The nightly
  image has version ``develop`` (#1896)

Release 26.11.16.1
==================

Hotfix release:

- an onUploadingMethod that reads the file no longer makes the upload fail as empty (#1894)
  
Release 26.11.16
================

Hotfix release:

- storage: storage urls whose path contains ``..`` segments or resolves
  to an absolute node path are no longer served and answer not found
  (#1873)
- widgets: a dialog restored after a mobile keyboard closes fits its
  current content; the size saved while the window was shrunk is now a
  floor, so content that grew meanwhile (e.g. a login field shown after
  the avatar check) is no longer clipped (#1885, #1886)

Release 26.11.11
================

Upgrade notes
-------------

Please read these before upgrading: this release closes several
authentication flaws and removes the tinyMCE widget.

* **Security fixes in login, RPC dispatch and the page store**:
  upgrading is strongly recommended (see Security below). Changes that
  can affect downstream code:

  - RPCs of a login-protected page require a session. Before login,
    only the calls the login page itself declares (its
    ``LoginComponent`` rpcs, the ``rootenvForm`` fields, the buttons of
    extension packages) are served; a method can also declare itself
    with ``@public_method(sessionless=True)`` (#1828).
  - A page method called over the websocket must be decorated with
    ``public_method`` or ``websocket_method``: undecorated methods are
    refused.
  - A client changes the rootenv only on a ``serverpath`` the page
    declared, and never writes server-only page-store paths; a refused
    change is logged as a warning (#1830, #1851).
  - At login, rootenv keys sent by the client that no
    ``onUserSelected`` hook set and no login form field edits are
    dropped, and their names are logged (#1828, #1851).

* **tinyMCE widget removed** (#1793): ``tinyMCE`` and
  ``ExtendedTinyMCE`` are gone together with the vendored TinyMCE
  bundle; ``joditEditor`` is the only HTML editor (#1728) and the
  ``theme.tinymce_beta`` sys preference is removed. Stored widget tags
  that still name ``tinyMCE`` (e.g. survey questions) must be migrated
  to ``joditEditor`` before upgrading.
* **New default palette**: with no color variant selected, mimi and
  joanna use a Carbon Cool Gray palette with a blue accent; it can
  also be chosen explicitly as color variant ``gray``. Existing color
  variants and custom variant files are unchanged.
* ``tbl.sql()`` / ``pkg.sql()`` model scripts are named ``sqlCode()``;
  they run on PostgreSQL only, and a model declaring them stops the
  migration on other adapters.
* **Dependencies**: ``weasyprint`` capped below 66, whose versions up
  to 69 can paginate forever when Arial Narrow falls back to a wide
  font (#1825); the ``sys`` package requires ``watchdog`` below 7
  (#1844).

New features
------------

Database and audit
~~~~~~~~~~~~~~~~~~

* External audit (new package ``gnrcore:audit``): ``audit='external'``
  on a table installs PostgreSQL triggers that version records and
  queue every change; ``gnr @<instance> audit batch`` turns the queue
  into audit events, Bag columns diffed path by path. Field rules via
  column ``audit=True/False`` and table ``audit_whitelist`` /
  ``audit_blacklist``. Record History and Table History palettes on the
  TH form and list.
* SQL scripts in the model: ``tbl.sqlCode()`` and ``pkg.sqlCode()``
  declare inline or file-based PostgreSQL scripts, with ``{name}``
  placeholders for model properties; the migrator applies them in a
  final phase when their md5 changes, one per tenant schema on
  multi-tenant tables.
* Multidb: hosting preferences on the storetable record override the
  workspace preferences key by key, shown read-only in the workspace
  preference page; PostgreSQL dbstore provisioning is resumable across
  workers.

Inline documentation (experimental)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Enabled with ``<experimental><gui inlinedoc="true"/></experimental>``.

* Docs as MyST Markdown files in the private ``inlinedoc`` storage (a
  folder of the instance when not configured), addressed by convention
  (``field:``, ``grouplet:``, ``page:``, ``table:``, ``package:``) and
  edited in place by users with the documenter tags.
* The "?" of pages, views, forms, fields, cards and blocks opens the
  doc in a popup or the matching section of the published Sphinx
  manual in a resizable help panel; "Open in the manual" opens a
  window of its own. The pages of a session share the doc icon states.

Grids and table handlers
~~~~~~~~~~~~~~~~~~~~~~~~

* External queries: a page can open a table page with conditions
  loaded in its query editor (topic ``th_external_query``), with
  order, limit, caption, search mode, a grid view or a grouped view,
  and optionally the save query dialog open.
* Customizable query menu: ``th_handlePyQueries``,
  ``th_handleCustomQueryActions`` and the ``queryMenuItem`` hook.
* A package can scope its ``_packages`` table handler overrides to its
  own context with ``th_override_scope='context'``, in its
  ``config_attributes`` or on its tag in ``instanceconfig.xml``
  (#1299).
* Column value filter: values in descending order, a period selector
  on date columns (#1725); works on aggregated columns.
* Row dragging in the grouped view grid.
* A literal ``rowTemplate`` keeps its handlers (#1456).

Grouplets
~~~~~~~~~

* ``groupletCard``: a grouplet with a chrome band (chevron, title, doc
  icon, kebab, checkbox), standalone or inside a ``groupletGrid``;
  collapsible, tinted when a field inside is in error.
* ``groupletGrid``: copy and paste of rows (tab-separated, with
  header), file-list-like selection on rows and cards across grids,
  drag with a drop slot, Export Excel and Print presets for the
  selected rows, ``defaultRow`` values from a datapath or ``==``
  expressions, ``additem_focus``, ``fillRow`` and wide cards in a
  responsive grid, tab label template and ordering, Italian catalogue.
* ``groupletWizardForm``: ``keepToolbar`` keeps the th top bar.

Forms and widgets
~~~~~~~~~~~~~~~~~

* ``joditEditor`` brought to parity with tinyMce (#1721).
* dbSelect ``auxColumns`` menu switches to a multiline layout when too
  wide (``auxColumns_multiline``) (#1767).
* ``genro.dlg.prompt`` and dynamic forms can use a formlet layout
  (``formlet=True``, default from ``<gui use_formlets="true"/>``)
  (#1700, #1701).
* ``multiUploaderDialog`` opens on a large drop area and lists files
  like a file browser, with progress bars.
* ``dynamicFieldsPane``: ``fld_*`` kwargs become defaults of every
  dynamic field; placeholder when empty.
* Validation error tooltip appears after 1.5s on hover.
* Frameindex: New Window button next to the menu search box.

Site, services and printing
~~~~~~~~~~~~~~~~~~~~~~~~~~~

* A package providing ``not_logged_redirect`` can redirect a page
  without a logged user instead of showing the login dialog.
* ``kajennprint`` htmltopdf implementation rendering on a kajenn print
  server, selected by ``KAJENN_PRINT_URL`` (#1707).
* The weasyprint service logs once when "Arial Narrow" falls back to a
  font that is not metric-compatible, with the fix
  (``fonts-liberation-sans-narrow``, as in the Docker image) (#1825).
* Optional genro-storage backend for local, raw and aws_s3 mounts,
  behind ``<experimental><storage use_genro_storage="true"/>`` and the
  ``genro_storage`` extra (#1238).

Security
--------

* Login: the user status (banned, new, waiting, invited) and 2FA are
  enforced server side; ``login_confirmUser`` acts only on the user
  verified by ``login_checkAvatar``; ``login_createNewUser`` honors
  the ``new_user`` preference and accepts only the form fields;
  password recovery mail goes to the stored address.
* Login form calls (#1828, #1845): before ``doLogin`` only the calls
  the login page declares are served; dbSelect fields run with the
  recorded table, columns and condition, and condition parameters
  that read the rootenv take their value from the server; rootenv
  values derived by the form are read on the server.
* 2FA (#1769): the "remember this device" cookie is signed and expires
  after the configured days, re-enrolling or disabling 2FA revokes it;
  ``confirmOTP`` writes only the logged user's record.
* RPCs of a login-protected page require a session; without a session
  only already used components, of the same package, can be mixed in.
* Websocket calls follow the same auth rule and reach only public
  methods.
* Page store (#1830, #1837): client changes never reach server-only
  paths (2FA state, the user to confirm, the mixin set, user local
  tags); the rootenv changes only on declared serverpaths, so a
  client can no longer pick a partition or identity key outside what
  the server allowed; ``rpc_setInServer`` applies the same guard;
  store changes and pings reach only pages of the caller's
  connection.
* Window messages that load data, queries or grid structures are
  accepted only from the page's own origin (#1847).
* ``api_keys.private`` kept server side in ``rpc_main`` (#1534).
* prosemirror-view bumped to 1.42.9 (paste XSS, GHSA-c8x8-7fp4-3x9w).
* inlinedoc: documenter tags resolved server side, private storage,
  validated uploads.

Bugfixes
--------

SQL and database

* Migration creates indexes declared with ``tbl.index()`` (#1806).
* Db-events are recorded again for every table, so ``autoCommit``
  batches commit their writes (e.g. ``email.message.newMessage``)
  (#1821).
* Store-local table caches keyed on the current dbstore (#1794);
  storetable query skipped when no store database exists (#1775);
  store discovery ignores the user's partition (#1816); workspace
  discovery locks released before migration; deleted workspace
  register stopped only after commit; a multidomain store without its
  ``_mainpref_`` row reads as empty preferences, so
  ``gnr db migrate '<instance>.*' -u`` no longer fails on it (#1838).
* Multidb sync handles tables with deferred foreign keys.
* ``adm.userobject`` reads on sqlite (#1373); an empty Bag column is
  copied in the old record so in-place changes reach
  ``fieldsChanged``; ``sysRecord`` creates on the current connection
  inside a transaction (#1625); attachment tables work in
  ``gnr app cleanup`` (#1792).

Forms, grids and widgets

* Widgets bound to ``path?attr`` write only that attribute (#1827).
* Widgets: a filteringSelect re-resolves its value when its values
  change (#1812); a typed datetime keeps its value on blur (#1785); a
  comboMenu does not open on a readOnly or disabled field (#1786).
* Formlet: an unlabeled checkbox gets a placeholder label only beside
  a labeled field, keeps its colspan and shows its own doc button
  (#1850).
* Grid: column filter on values columns, empty values and Select all;
  the filter icon opens on every click and is never a resize or drag
  area (#1722, #1742); a removed row no longer moves the selection;
  treeGrid scroller off the last row (#1774); grouped view export from
  its frozen selection (#1773).
* Forms: a removed node takes its invalid fields with it; dynamic
  required fields no longer block groupletGrid entry rows; a hidden
  calculated field keeps its formula value (#1719); wizard steps
  follow ``avoidPendingChangesDialog``; the linkerBox template wraps
  again (#1404).
* Stores: a selection store queues one reload while its query runs
  (#1740); a node bound to a container recomputes on row insert or
  delete (#1712).
* A prompt opened while another closes keeps its data; prompt buttons
  translated; searchbox filters on any text change; tooltipPane
  follows its opener while scrolling (#1737); Dates from another
  window stay Dates; dialog ``autoSize`` padding (#1704); labledbox
  no longer double-wrapped; jodit loads values over ``maxLength``
  (#1727); many theme and border fixes.

Site, web and services

* Remote content (lazy forms, dialogs) subscribes the serverpaths it
  declares (#1851).
* A failed upload is reported instead of treated as success (#1814);
  uploaded files kept out of page registration (#1710); multipart
  files closed with the response (#1684).
* ``getRelatedSelection`` passes its columns to the query (#1374);
  ``page.exception`` knows the sql exceptions (#1747); GnrException
  messages localized with the given localizer (#1744) and their
  warnings stay until closed; ``statusText`` correct over HTTP/2
  (#1741); polling left to the root page (#1597).
* Storage path segments with several ``:`` answer 404 (#1699); a
  storage record changed by another process is reloaded (#1682);
  relative storages rebuilt when the parent service changes.
* Task scheduler starts when ``gnrcore:sys`` is reached only through
  the package closure (#1612); ``gnrtaskworker --code`` honored again
  (#1718); the development server reloads again with watchdog 7
  (#1844).
* Email: proxy record forgotten before retry (#1804), missing
  attachment files fail fast (#1800), ``proxy_sync`` idle when
  mailproxy is disabled (#1790), missing default account reported
  (#1751).
* Login: new window skips an empty dialog (#1743); ``loginExtra``
  hooks run only on an actual login (#1732); the "Expired session"
  dialog shows on the login page too (#1828).
* Undeclared packages report and boot warnings clarified.

Other

* Bag XML entities decoded once; hyphenated locales normalized in
  ``gnrlocale``; Bag ``_template_kwargs`` expanded in file sources
  (#1660); data cleanup launched from the Data retention page (#1650);
  an empty Custom Retention removes the override.

Infrastructure
--------------

* Docker images: release images are built only from ``release-*``
  tags (version and ``latest``), the ``develop`` image nightly at
  04:00 UTC or on demand; both are built only when the Python and
  JavaScript test suites pass, and a release reaches PyPI only after
  its image is built.
* PostgreSQL test database names are unique per run (#1366); pytest
  pinned in CI; async fixture wrapper forwards ``delattr``.
* wkhtmltopdf install and test removed.

Release 26.10.28
================

Upgrade notes
-------------

Please read these before upgrading: some changes need a configuration
update.

* **Experimental switches moved to instanceconfig.xml** (#1235, #1236,
  #1308, #1409): the opt-in switches no longer live in the sys
  preferences (``experimental.*``) and the Developer tab of the sys
  preferences is gone. They are now read from a new ``<experimental>``
  tag of ``instanceconfig.xml``, once at startup::

      <experimental>
          <page no_mako="True" page_class_cache="True"
                dojo_xhr_patch="fetch" remoteForm="onEnter"/>
          <db next_sql_compiler="True"/>
      </experimental>

  There is no fallback to the old preferences: an instance that had a
  switch on must set it again in ``instanceconfig.xml``. The
  ``wsk_disabled`` switch is dropped (``site.wsk`` alone decides).
  ``gnr web serve --xpr group.name[=value],...`` turns switches on for
  a single run (#1414).
* **Package declarations**: every loaded package should be declared in
  the ``<packages>`` section of ``instanceconfig.xml`` (#1058). The boot
  still loads the packages reached through ``required_packages()`` and
  reports once, in a pasteable form, what the section is missing.
  ``required_packages`` is now read statically from ``main.py`` /
  ``custom.py``; ``gnr app checkdep`` walks the full dependency closure
  and gains ``--requirements`` and ``--strict`` (#1410).
* **ckEditor deprecated**: ``ckEditor`` and ``ExtendedCkeditor`` emit a
  deprecation warning; use the new ``joditEditor`` (#1413).
* **Daemon provider override**: an installed ``gnr.web:daemon`` entry
  point replaces the classic daemon only when the
  ``GNR_DAEMON_PROVIDER`` environment variable names it (#1070).
* **flib uploads** now default to the ``home:`` storage instead of the
  ephemeral ``site:`` storage (#976).
* **test15 package retired** (#1616): its example pages were migrated
  to the ``test`` package. ``gnrcore:test15`` survives as an empty
  package that logs a warning at startup; remove it from
  ``instanceconfig.xml``.
* **tmsh** duplicate package removed from gnrcore.
* **Dependencies**: ``paste`` removed (#958); ``watchgod`` replaced by
  ``watchfiles``, lifting the ``anyio<4`` ceiling (#1087);
  ``smart_open`` pinned below 8.0 (#972).
* ``site.writeException`` / ``writeError`` are back as deprecated
  aliases of ``errorHandler`` (#1426).

New features
------------

Grids and table handlers
~~~~~~~~~~~~~~~~~~~~~~~~

* Column value filter: a cell with ``filterField`` gets a filter icon
  in its header that lists the column's distinct values with their
  counts; checking values filters the grid (#1638, #1645).
  ``grid_filterFieldDefault`` turns the filter on for every plain
  column. Prints, exports and batch actions act on the visible rows.
* A first column with ``hierarchical='<separator>'`` shows the grid as
  a tree (#1637).
* Grouped view: automatic hierarchical grouping, one tree level per
  path segment, with totals rolled up (#1536, #1606).
* queryBySample fields in an expandable toolbar row.
* A warning is logged when two tableHandlers collide on the same
  datapath.
* Automatic per-cell row-height estimation in grid prints (#981).

Grouplets
~~~~~~~~~

* ``groupletWizardForm``: the wizard as the mode of a th form, with
  per-step remotes, silent saves, Back button, left stepper, step
  summaries (``stepSummary``), saves on named steps (``saveOnNext``),
  ``resumeStepField`` to reopen a saved record on the step it was left
  on, draft confirm / back to draft, and reopening a confirmed record
  on a given step (#1497, #1506).
* ``groupletChoice``: choice tiles bound to a field, optionally grouped
  and tinted, that can act as a self-advancing wizard step (#1533).
* ``groupletGrid``: phantom row, entry row and read-only template rows
  (``additem='phantom'|'entry'``, ``rowTemplate``), paste of delimited
  text as rows, required-field markers on the entry row, card mode
  with ``formulas=`` and a ``totals=`` band with row count (#1440,
  #1473, #1544), drop on the "+" to append, focus on the first editor
  of an added row, lazy tab mounting (``lazyTabs``).
* ``groupletPanel``: mandatory grouplets (``mandatory`` in
  ``__info__``) marked in the menu and blocking the outer form save;
  ``startResource`` to open on a group.
* ``groupletChunk``: record mode through ``record_id``; selectable
  summary content.

Forms and widgets
~~~~~~~~~~~~~~~~~

* ``joditEditor``: new WYSIWYG HTML editor (Jodit) with a CodeMirror 6
  source view (#1413).
* ``proseMirrorEditor`` widget and vendored ProseMirror bundle (#869).
* Numeric keypad and calculator popup on numeric fields
  (``keypad=True``, ``keypad_calculator=True``).
* Date/time pickers can open on a ``start_date`` / ``start_time``
  reference when empty (#1484).
* ``dialog_autoSize`` fits a form dialog to the loaded content (#1482).
* linkerBox: ``flex=True`` flow box and ``alwaysOpen`` option (#1548).
* Formlet: responsive ``wrap`` and ``col_min_width`` modes, alignment
  of unlabeled buttons and checkboxes, ``excludeCols`` support as in
  the formbuilder; dynamic forms can render on the formlet backend
  (``df_formlet``).
* ``multiButton(minimal=True)`` for the light text-button look (#1577);
  menudiv token look and checkstrip toggle strip in the base theme.
* Tab skips a field whose value is kept (keepable); animated drawer
  transitions.
* ``onEnter_shiftNewline`` option; the event is passed to the
  ``onEnter`` callback (#844).

Application and administration
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

* ``adm.api_token`` may carry a user: ``validate_token`` then returns
  the user identity and tags, with an ``onApiTokenValidation``
  broadcast for packages (#1580, #1581).
* Notification preview on each recipient (#1335).
* Menu: handler badges, row display attributes and ``refreshOnTables``
  on ``tableBranch`` (#1640); docpage entries for public stored
  documents (#1059).
* User deployment group (``adm.xgroup``: ALPHA / CANARY / BETA /
  STANDARD / LTS) exposed on the avatar, with a developer-only UI.
* Templates: a symbol can be resolved through a value map server-side
  (#1056).
* Print: generic ``_default`` resource to print a record through a
  named template (#1045); ``sys.pdf_render`` default margins restored
  and applied with every htmltopdf implementation (#1120).
* Email: the composed body is shown in the message UI (#1191); SMTP
  account fields become mandatory when ``smtp_host`` is set (#737,
  #948); transient mail proxy errors are retried.
* attachmentGrid forwards ``uploader_*`` kwargs to the uploader (#933).
* Handbooks: self-healing 301 redirects, public-url media links, own
  storage and Sphinx export from the grid selection (#1085, #1115,
  #1142).

Services and storage
~~~~~~~~~~~~~~~~~~~~

* Public (non-presigned) URL support for storage services (#990).
* DNS manager service, starting with AWS Route53 (#1183).
* ``service_disabled`` status in the service definition (#959).

Command line and deployment
~~~~~~~~~~~~~~~~~~~~~~~~~~~

* ``gnr web serve --collect`` records HTTP requests and site register
  calls (#1161).
* ``gnr db shell -s/--storename`` (#995).
* ``initgenropy --skip-existing`` (#938, #939).
* k8s generator: ``--no-tls`` and ``--namespace`` options (#1020).
* Docker builds: ``apt-dependencies.txt`` adds system packages to the
  image (#946); OCI labels on the base and instance images.

Experimental features
---------------------

PLEASE NOTE: these features are experimental, YMMV. Use at your own risk.
All of them are switched on in the ``<experimental>`` tag described
above.

* ``page_class_cache``: reuse the page class per ``page_id`` instead of
  rebuilding it on every RPC (#1065, #1066).
* ``no_mako``: render the root page from a Python struct template.
* ``dojo_xhr_patch="fetch"``: fetch transport for asynchronous Dojo
  requests (#1280, #1308).
* ``next_sql_compiler``: an alternative query compiler
  (``compiler_next``) that receives new work, plus an alternative app
  handler (#1354, #1361, #1409).
* An optional WebSocket handler from the provider selected with
  ``GNR_DAEMON_PROVIDER`` (#1396).
* Gramlot pages with a single browser bundle (#1304).

Performance
-----------

* Client: path-indexed trigger dispatch, per-handler caches and faster
  Bag hot paths (#1152).
* Site register: parent -> children links held on the register items,
  no more full scans when walking the hierarchy (#1106).
* Broadcast db-events are filtered at write time on the subscribed
  tables (#968, #969); ``sendAllEvents`` defaults to false (#950).

Security
--------

* Constant-time signature check and guarded expiry in ``verify_url``
  (#1053).
* The workdate capability is enforced on the server at login (#1379).
* The ``sanitize_js`` switch is readable again and stripping is no
  longer silent (#1143).
* The forbidden redirect no longer loops on a forbidden target (#1596).
* Local credential configuration is no longer tracked in the
  repository.

Bugfixes
--------

SQL and database

* Wildcard join conditions compile their column references (#1371,
  #1397); relationDict placeholders resolved in record join conditions
  (#1326); ``#THIS`` expanded before relation placeholders in
  ``sql_formula``.
* An empty ``IN`` filter matches nothing; non-convertible filter values
  raise a typed error; missing SQL bindings resolve to NULL.
* ``rollback`` rolls back every connection of a multi-store selection
  (#1202); the system connection is rolled back after read-only access
  (#1600, #1603).
* ``vacuum`` honours ``full`` and runs in autocommit (#1305);
  ``batchUpdate`` / ``touchRecords`` no longer swallow calls with no
  selection (#1055).
* Virtual columns: declared on a colgroup (#1642), redefined with
  another kind, inheriting attributes in the relation tree (#1027);
  ``subQueryColumn`` xml/json under ``SELECT DISTINCT`` (#1026).
* Hierarchical tables reject cycles; no phantom table when a model file
  name differs from the table name (#1029).
* Migration: column uniqueness dropped by its real names (#1425); over-
  long upgrade file names rejected (#1054); ``gnr migrate -u`` keeps
  going on upgrade failures (#1024); archived userobjects skipped
  (#1001) and resource userobjects installed after the full upgrade
  broadcast (#1068, #1072).

Forms, grids and widgets

* Forms: failed load/save/delete RPCs are treated as failures (#1311,
  #1447); memory forms keep Bag attributes and write back only what
  changed (#1420, #1465); torn-down or rebuilt widgets no longer keep
  the form invalid (#1477, #1479); Bag fields saved after child
  deletion (#1608); nested forms show the refused-save message
  (#1160, #1164).
* Selects: a single change event on typed or emptied values (#1541,
  #1547); stale identity lookups ignored (#1422, #1278).
* Grids: ``selectedId`` in legacy included views (#1130), hidden
  columns with relation paths (#1010), export of an empty grid (#1041),
  batch assign on the selected row (#1632).
* Template editor builds again (#1579); ``draftMarker=False`` hides
  every draft indication (#1322); dynamic ``_class`` removal (#1489);
  numerous theme, dialog and linker layout fixes.
* Client stability: a failed build no longer freezes the page;
  subscriptions of discarded nodes are dropped (#1207, #1301); remote
  content lock taken before re-entrant code (#1437); expired RPCs no
  longer loop through dialog translations (#1598).

Site, daemon and register

* Connection and page cleanup: ages measured with ``total_seconds``
  (#1566, #1571), folders kept inside the workspace and the domain
  carried into the cleanup thread (#1564, #1565).
* Site register: datachanges matched on path segment boundaries (#1276),
  popped nodes announced as deletes (#1249, #1252), autocreated parents
  not announced (#1230, #1248); register link sets kept consistent
  (#1217 – #1227); one Pyro proxy per process (#1081, #1083).
* Task scheduler: one legacy scheduler per site, kept running after a
  failed pass, whole-day frequency check, local wall-clock schedules
  (#1071, #1584, #1586, #1587, #1627).
* Web: dotted usernames escaped in registries and chat (#1062, #1100);
  login dialog works on pages guarding every RPC (#1599); a folder URL
  no longer shadows its pages (#1462); catch-all page answers 404
  (#1012); several app handler defects (#1388, #1391).

Other

* Storage: ``md5hash`` always hashes the content, S3 multipart ETags
  handled (#1330, #1429); S3 uploads routing (#1434); relative storage
  usable (#1182).
* Print and PDF: ``joinPdf`` page order (#1137), explicit
  ``pageMargin`` wins over ``@page`` (#1052), AFM font metrics (#1294),
  doc-mode totals only on the last page (#1438).
* Localization: symbol-only captions (#1111), scanner coverage
  (#1372), edge spaces and base language preserved in automatic
  translation.
* Email: each received email in its own transaction (#1189).
* ``toDHZ`` resolves zones with ``zoneinfo`` (#1089); single-file
  PostgreSQL backups handled in deletion and dump; ``psql -l`` output
  decoded (#943).

Infrastructure
--------------

* Test suite: test15 example pages triaged and migrated to the ``test``
  package with render-sweep and frameCode ratchets (#1132, #1133,
  #1502, #1522, #1563, #1616); hand-maintained test menus removed
  (#1128); PostgreSQL fixtures no longer kill concurrent runs (#1061).
* ``GnrDummySite`` can be built without a gnrdaemon (#1049).
* CI no longer installs wkhtmltopdf, not available on ubuntu-latest;
  CODEOWNERS covers gnrpy (#1093).

Release 26.10.26
================

Hotfix release:

- webtools: new health endpoints for liveness and readiness probes,
  so a newly deployed container receives traffic only once the
  application is fully bootstrapped (#1755)
- dockerize: ``gnr app dockerize`` now exits with an error when the
  docker build, tag or push fails, instead of always exiting 0 (#1754)
- resources: ``css_requires`` declared on a component mixed in at
  runtime now loads every same-named css file across the resource
  cascade, not only the first match (#1706, #1713)

Release 26.10.19
================

Hotfix release:

- localization: the core localization.xml is now shipped inside the
  gnr package, so installations from a distribution (pip install
  genropy) get the core translations again (#1417, #1442)
- mdeditor: loading a record no longer marks the form as changed
  (#1416, #1423)
- Python 3.11 is deprecated: a FutureWarning is now emitted at import,
  and support will be dropped in the 2027Q1 release (#1467, #1481)

Release 26.09.29
================

Hotfix release: backport for service implementation resolver (#1395)

Release 26.09.18
================

Hotfix release: Configurable captions for the notification dialog (#1332)

Release 26.09.07
================

Hotfix release: cherry-picked fixes for #1270 (PR #1271), where a
non-existing dialect caused clevercsv to fail, and handling doubled
line terminators parsing.

Release 26.09.04
================

Hotfix release: fixed attachmentPane grid drop, where the uploads was
successfull but the record wasn't created.

Release 26.09.01
================

Hotfix release: disclosed security policy via SECURITY.md.

Release 26.08.28
================

This is an hotfix release which solves:
glbl - added the ISO 3166-1 missing codes assigned since the country list was compiled (#1199)
migrate: keep column commands when the table also needs a pkey rebuild (#1198)


Release 26.08.26
================

Hotfix release: adm.notification - align notification audience on both
paths, with static/dynamic lists (#1179)


Release 26.08.19.1
==================

Hotfix release: fixed Dockerfile creation for projects with
repositories organized in nested subfolders.

Release 26.08.19
================

Hotfix release: fixed image configuration builder, which was skipping
the framework repository using a keyword that matches also other repos.

Release 26.07.31
================

Hotfix release: fixed docker build when the main application project
resides in a subfolder of the repository (#1016)


Release 26.07.30
================

Hotfix release: fixed docker build definition for repository
with subprojects folder (#1015)


Release 26.07.29
================

This is an hotfix release, fixed regression in flatfiles with xlsx
file handling (#1002, #1002)


Release 26.07.15
================

This is an hotfix release, restore grid vertical scrollbar when
a view uses a columnset. (#957, #955)

Release 26.07.06
================

This is an hotfix release, to correct Draft ribbon with centered
toolbar badge #(934, #966)


Release 26.06.30
================

This is an hotfix release, fixing the CodeMirror6 loading which broke the
handbook feature. Refs #962


Release 26.05.08
================

New features
------------

* Connection cleanup is now a single on-event mechanism instead of
  two parallel ones. When a page closes on the client a lottery
  (``cleanup_threshold``, default 5%) gates an attempt to spawn a
  background cleanup pass; the daemon ``claim_cleanup`` primitive
  ensures only one pass runs per ``cleanup_interval_minutes``
  (default 240). The pass walks ``data/_connections/`` once, drops
  stale pages and connections from the in-memory register, and
  ``rmtree``\s their filesystem folders. The legacy
  ``SiteRegister.cleanup()`` (which ran on every request and only
  expired the in-memory register, leaving folders behind) is
  removed. The legacy ``--noclean`` / ``--counter`` CLI flags and
  the init-time folder purge are removed too — folders are kept
  across restarts and cleaned by the on-event pass. (#874)

  Config keys (under ``<cleanup>`` in siteconfig):

  - ``cleanup.threshold`` — lottery percentage [0..100], default 5
  - ``cleanup.interval_minutes`` — claim min gap, default 240
  - ``cleanup.connection_max_age`` — default raised from 600s to 7200s
  - ``cleanup.page_max_age`` — unchanged
  - ``cleanup.guest_connection_max_age`` — unchanged
  - ``cleanup.interval`` (legacy 120s gate) — removed

* ApiEngine — programmatic DB facade - A new application-level class,
  ``gnr.app.api_engine.ApiEngine``, provides a unified, JSON-safe
  interface for introspecting and querying a GenroPy database without
  going through the web layer:

  * ``package_names()`` / ``table_names()`` — enumerate packages and
    tables.
  * ``table_schema()`` — relation-tree introspection with configurable
    depth.
  * ``table_columns()`` — flat per-column typing (dtype, python_type, openapi_type).
  * ``openapi_schema()`` — synthesise an OpenAPI 3.0 schema for any table or package.
  * ``run_query()`` — JSON-safe selection with paging, partitioning,
    counting and a cap-based truncation flag (probe-limit pattern
    avoids false positives).

  All row values are coerced to JSON-safe types (``Decimal`` → string,
  dates → ISO 8601, ``Bag`` → ``toJson()``, etc.) before being
  returned.

* Bearer authentication — A new ``adm.api_token`` table enables
  stateless Bearer token authentication for REST clients.  Tokens are
  generated via ``secrets.token_urlsafe(48)`` (384 bits of entropy)
  and stored as a SHA-256 hex digest; the plain-text value is shown
  exactly once on creation and never persisted.

  The admin form has been reworked with a lifecycle bar and status
  badge:

  * Status ``formulaColumn`` displayed as a coloured-dot cell in the view.
  * Editable formlet on top; passive info strip with a token hint below.
  * Actions — *Activate*, *Revoke*, *Reactivate* — exposed as toolbar
    buttons with server-side guards; an ``activated_ts`` column is set
    on first activation.

* Multidb dashboard - A new superadmin dashboard at
  ``/multidb/multidomain_dashboard`` enables pushing content from the
  root store to any configured secondary dbstore:

  * **Tables** tab — pick any propagable table (``multidb='*'``,
    startup-data or whitelist); drag rows with copyRows or bulk-push
    with *Propagate to all stores*.
  * **User Objects** tab — same UX, fixed on ``adm.userobject``, with
    extra filters by table, type and user.

  Row colouring marks ``toprop`` (primary only), ``localonly``
  (secondary only) and ``diff`` (present on both sides, mismatched).
  ``propagateToAllStores`` uses ``raw_insert`` / ``raw_update`` so
  derived unique columns (e.g.  ``adm.userobject.identifier``) are
  written byte-for-byte without recomputation.

* ``groupletGrid`` improvements
  * **fillParent** — new opt-in ``fillParent=True`` kwarg.  The grid
    claims 100 % of its dijit ancestor's height via plain CSS and
    scrolls internally.  Works with ``tabs``, ``vtabs`` and ``cards``
    layouts.
  * **Themeable tab palette** — the tab/vtab colour scheme is now
    exposed as ``--gg-tab-*`` CSS custom properties on
    ``.grouplet_grid--tabs``, so consumers can recolour chips and the
    active panel by overriding three or four variables on a scoped
    ancestor — no ``!important``, no selector duplication.  Defaults
    reproduce the historical chrome exactly.
  * **Loading dimmer** — ``_setLoading()`` toggles the canonical
    ``.dimmed`` class on the body while a row template resolves via RPC.

* ``ComboBox`` — validation pipeline and ``addMissingValue``
  * The Genro validation pipeline (``validate_case``,
    ``validate_regex``, ``validate_call``, …) is now wired into
    ``gnr.widgets.ComboBox``, which previously silently ignored all
    validators.
  * New opt-in ``addMissingValue`` flag: when a ComboBox is backed by
    a local ``storepath``, any value typed by the user (or arriving
    via a datapath binding) is consolidated into the underlying
    ``GnrBag`` store.  Auto-added nodes are tagged
    ``__autoadded=True`` to allow selective purge.  Particularly
    useful when several comboboxes share the same store.

Enhancements
------------

* Print resources now emit a baseline ``body { font-family: sans-serif; }``
  rule from ``BagToHtml.defineStandardStyles`` (covering
  ``TableScriptToHtml``, ``TableTemplateToHtml`` and any other
  ``BagToHtml`` subclass) and from the ``RecordToHtmlPage`` /
  ``RecordToHtml`` hierarchy, so HTML/PDF prints default to a neutral
  sans-serif when no ``font_family`` is set and no body
  ``font-family`` is declared by the project. Setting ``font_family``
  on the print class still overrides the baseline as before;
  project-level styles that declare their own body ``font-family`` are
  unaffected. **Backward compatibility:** prints that previously relied
  on the implicit serif fallback (Times) will now render in sans-serif
  by default. Projects that want the old serif rendering can declare
  it explicitly in their own styles. (#881)

 

Experimental features
---------------------

PLEASE NOTE: these feature are experimental, YMMV. Use at your own risk.

* Column-level encryption - Transparent encryption is now available
  for any ``dtype='T'`` column by adding an ``encrypted`` kwarg to the
  column definition:

  * ``encrypted='R'`` (*Reversible*) — Fernet AES-128-CBC; suitable for reusable
    secrets that must be read back in plain text.
  * ``encrypted='Q'`` (*Queryable*) — AES-SIV deterministic
    encryption; suitable for searchable personal-data fields.
    ``whereTranslator`` auto-encrypts the search term so existing
    queries work unchanged.
  * ``encrypted='X'`` (*one-shot hash*) — SHA-256; suitable for issued
    tokens and other values that never need to be decrypted.

  
Security
--------

* **SQL injection blacklist in ApiEngine** (``feat/app``): ``run_query`` now
  rejects SQL fragments (``columns``, ``where``, ``having``, ``order_by``,
  ``group_by``) that match injection-style patterns — statement injection,
  DDL/DML keywords, privilege keywords, system catalogs, reconnaissance
  functions, encoding bypass tricks, sleep/DoS primitives and tautologies.
  Patterns are word-boundary anchored so legitimate identifiers such as
  ``updated_at`` or ``selection_id`` pass through.  ``sqlparams`` (bind
  parameters) are not subject to the blacklist.
* **API token hashing**: ``adm.api_token`` now stores only the SHA-256 hex
  digest of the issued token.  The plain-text value is returned to the caller
  exactly once and never written to the database.


Infrastructure
--------------

* **gnr_d20 JS directory removed**: the ``gnrjs/gnr_d20/`` tree — a full
  duplicate of ``gnrjs/gnr_d11/`` kept for a paused future port — has been
  deleted.  It had no runtime consumers but was inflating repository size and
  full-text search results.  The configuration machinery in ``gnrdeploy.py`` and
  the ``<gnr_20>`` nodes in the example ``environment.xml`` files are intentionally
  preserved so the option to ship a second JS bundle remains open.
* **ep_sourcerer rewritten on ApiEngine**: the Sourcerer MCP endpoint now
  delegates introspection and query execution to ``ApiEngine``, removing ~62
  lines of inline helpers that duplicated framework-level logic.
* **``statement_timeout_ms`` removed from ApiEngine**: the parameter was dropped
  because ``gnrsql`` has no native primitive for per-query timeouts and a
  ``SET SESSION`` workaround does not survive across the transactional boundary.
  Per-query timeout support is tracked in issue #919.


Bugfixes
--------

* 'gnr dev mkthresource' refression fix
* **groupletGrid — orphan form registrations** (``fix/grouplet``): tile widgets
  built from a detached template clone cached a falsy ``this.form`` and were never
  de-registered on teardown, breaking ``setLastSavedValues`` on autosave.
  ``_reproxyForm`` (on mount) and ``_unproxyForm`` (on teardown) now keep the
  form register clean.
* **groupletGrid — stale tiles on record load** (``fix/grouplet``): switching to a
  record with a different grouplet structure could reuse tiles from the previous
  record.  A full ``_clearBody()`` teardown is now performed on every record load
  and whole-Bag swap.
* **dbstores — instanceconfig store resolution** (``fix/dbstores``): stores
  declared in ``<dbstores>`` inside ``instanceconfig`` are loaded into
  ``auxstores``, but ``SqlTable.dbImplementation`` only looked at
  ``db.dbstores``, raising ``KeyError`` on any query against such a package.
  Additionally, ``add_auxstore`` was silently dropping the ``implementation``
  and ``dbbranch`` attributes, causing the resolved connection to fall back to
  the root database.  Both issues are fixed.
* **multidb — identifier collision on cross-store sync**: ``copyRows`` and
  ``propagateToAllStores`` now look up the target row by the ``identifier``
  business key (when present) before falling back to pkey, avoiding
  ``UniqueViolation`` when the same logical record carries different pkeys across
  stores.
* **rpc_query — structured kwargs decoding**: JSON-string kwargs
  (``sqlparams``, ``partition_kwargs``) arriving over HTTP are now decoded before
  being forwarded to ``ApiEngine``.
* **rpc_query — countOnly envelope**: the ``totalrows`` value is now lifted into
  ``rowcount`` so callers read a plain integer regardless of query mode.
* **ApiEngine — truncation flag false positive**: switched to the probe-limit-plus-one
  pattern; ``truncated`` is only set when the result genuinely exceeds the cap.
* **ApiEngine — unknown / invalid dtype columns**: columns with an unrecognised
  dtype are now silently skipped rather than aborting introspection of the entire
  table.
* **ApiEngine — orphan FK on unloaded package**: ``AttributeError`` from
  ``relatedColumn()`` is caught and the FK entry silently omitted; the column
  itself is still described.
* PDF watermark service: fix ``code=4: source object number out of
  range`` when ``watermarkedPDF`` is applied to PDFs saved with
  multiple incremental xref generations (e.g. macOS Preview
  annotations, PAdES signatures). The source PDF is now normalized
  with ``garbage=4, clean=True, deflate=True`` before the watermark
  is composed, following the official PyMuPDF workaround. No
  backward-compatibility impact: PDFs that already had a single xref
  generation are unaffected. (#872)
* dbSelect: the ``notnull`` parameter is now honored client-side. It
  was silently overwritten by ``validate_notnull`` in
  ``DynamicBaseCombo.creating()``, coupling the two flags and forcing
  callers who only wanted to suppress the empty option row to also
  make the field mandatory. With the fix, ``notnull=True`` on the
  widget removes the empty row without triggering required-field
  validation, as documented in the server-side handler. No
  backward-compatibility impact: when only ``validate_notnull`` is
  set the behavior is unchanged. (#883)

  
Release 26.05.05
================

New features
------------

* paramiko based sftp service now implementes remove()/unlink() method
  in order to remove remote files. (#848,#868)

Release 26.04.30
================

New Features
------------

* New ftp/sftp service based on paramiko, deprecation pysftp
  (abandoware). This new service is a drop-in replacement for the old
  pysftp service, which is now deprecated. Supports modern key
  formats. (#845,#849)

Bugfixes
--------

* Allow shift+wheel vertical scroll on grids (#826,#851): holding shift while
  scrolling the wheel no longer freezes the grid viewport on Windows
* TimeTextBox popup styling and time cell alignment fixes (#833)
* Checkbox visibility toggle in _ask dialogs (#829, #831): ensure
  layout recalculation and consistent visibility handling with other
  widgets types.
* Allow shift key on pasteOnGrid onkeydown (#826,#830): The onkeydown
  handler on pasteOnGrid grids only allowed metaKey and ctrlKey
  through, blocking all Shift-only key events. After the DOM/CSS
  restructuring in PR #671, the contenteditable node receives keyboard
  focus more readily, making the Shift-scroll block manifest during
  normal range-selection interactions.

Release 26.04.22
================

Bugfix release.

* fix: Allow the iframe form handler to forward the table attribute to
the form page (#822)

Release 26.04.21
================

Bugfix release.

* fix: initialize rootenv in pageStore at page registration (#806)
* fix(#805): restore normal flow for grid edit widgets (#808)
* fix: use viewResource instead of gridId in userobject view flags (#814)

Release 26.04.13
================

Bugfix release.

Introduce distinct visual styling for readonly fields (subtle border,
white background) to clearly differentiate them from normal editable
and disabled fields (#790)


Release 26.04.09
================

Bugfix release.

* guard against showHider race condition in lockScreen (#785)
* fix validation error indicator not showing on readonly fields (#783)
* allow textarea resize in both directions (#784)


Release 26.04.07.1
==================

Bugfix release, fixed regression in upload procedure (#776)


Release 26.04.07
================

New Features
------------

Mail Proxy and Email Queue
~~~~~~~~~~~~~~~~~~~~~~~~~~

A complete email dispatch subsystem has been introduced:

* A ``message_to_send`` queue table stores outgoing emails together with
  their sending status.  A dedicated dashboard lets operators monitor the
  queue in real time.
* A mail-proxy integration layer routes messages through the queue, using
  the ``message_to_send`` formula as the single gatekeeper that decides
  whether a message is actually sent.
* The new architecture decouples email generation from delivery, making
  retry logic and auditing straightforward.

GnrListener - event-driven handler system
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

A new ``GnrListener`` class (``gnr.app.gnrlistener``) provides a
declarative, database-backed publish/subscribe mechanism:

* Handlers are registered with the ``@listen`` decorator and are
  auto-discovered at start-up both at module level and on package classes.
* An optional thread-pool executor enables parallel handler execution for
  high-throughput workloads.
* Notification payloads are automatically enriched with ``user``,
  ``page_id``, and ``ts`` fields and serialised with ``toTypedJSON``.
* The polling loop has been delegated to the adapter layer, keeping the
  core listener free of database-specific code.

Centralised Error Handler
~~~~~~~~~~~~~~~~~~~~~~~~~

A new centralised ``errorHandler`` (PR #677) replaces the scattered
per-page error handling:

* Errors are broadcast via ``pkgBroadcast`` so every open page is
  notified simultaneously.
* Toast notifications provide immediate, non-intrusive feedback.
* A traceback viewer allows developers to inspect the full Python
  stack trace directly in the browser.

REST API Dispatcher (``_api``)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

A new ``_api`` dispatcher has been added to the web layer, providing
first-class routing for REST API endpoints without requiring a dedicated
WSGI application.

ExpandBox Widget
~~~~~~~~~~~~~~~~

A new ``expandbox`` widget based on the HTML5 ``<details>``/``<summary>``
elements has been added to the grouplet system.  It provides
zero-JavaScript collapsible sections and integrates with the existing
grouplet panel infrastructure.

GnrToast Improvements
~~~~~~~~~~~~~~~~~~~~~~

``GnrToast`` has been extended with two new options:

* **persistent** - the toast stays visible until the user explicitly
  dismisses it.
* **copyable** - a copy-to-clipboard button is added to the toast body,
  useful for error messages or reference codes.

``gnr.web.widgets`` Package
~~~~~~~~~~~~~~~~~~~~~~~~~~~

A new Python package ``gnr.web.widgets`` has been introduced.  Every
widget exposes an ``@element`` method that returns its Bag-based
descriptor, providing a programmatic API for widget introspection and
documentation generation.

Sourcerer Integration
~~~~~~~~~~~~~~~~~~~~~

GenroPy now ships a built-in service adapter for Sourcerer, registered
through the standard service declaration mechanism.


Improvements and Refactoring
-----------------------------

CSS / Theme System Modernisation
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

An extensive CSS overhaul (PR #671 and follow-up commits) affects the
entire UI:

* A **design-token system** replaces ad-hoc colour literals.  All colours
  are now expressed through a numbered seven-step gray scale
  (``--gray-1`` - ``--gray-7``) and semantic aliases
  (``--border-light``, ``--border-strong``, etc.).
* Border-radius values are centralised in CSS custom properties; the
  ``--palette-*`` namespace has been retired in favour of the new tokens.
* ``color-mix()`` calls have been replaced with explicit hex values to
  maximise browser compatibility.
* The theme selection mechanism is unified: the ``GNR_CSS_THEME``
  environment variable now controls the default theme consistently in both
  ``default.xml`` and the Dockerfile.
* CSS variables have been added for ``--multibutton-selected-bg``,
  ``--button-in-grid-bg``, ``--frameindex-tablist-*`` sizing, and the
  ``deletingButton`` specialisation.

Grid Enhancements
~~~~~~~~~~~~~~~~~

* Flex grid columns now enforce an automatic minimum width so that column
  headers are never truncated below their natural size.
* Widget-in-cell rendering has been overhauled: text centering, the
  invalid-cell icon, and style-attribute conflicts have all been fixed.
* The ``required_columns`` parameter is now honoured in print-resource
  grid queries.
* ``drawFiller`` width calculation has been restored to its pre-PR #749
  behaviour.

Grouplet Panel
~~~~~~~~~~~~~~

* ``GroupletForm`` now maintains a strict datapath separation between the
  grouplet's own data and the host page's store, preventing cross-page
  data leaks.
* The error indicator is now shown only when there are actual validation
  errors, not on every field change.
* The inline ``_onRemote`` pattern has been replaced with a proper
  ``gnrwdg`` method, improving reusability.
* A double-load on the preference page has been eliminated.

Authentication Module
~~~~~~~~~~~~~~~~~~~~~

Auth verifiers have been extracted from ``gnrwebpage`` into a dedicated
module (PR #700), improving separation of concerns and making it easier
to swap or extend the verification strategy.

Daemon Package
~~~~~~~~~~~~~~

Daemon initialisation logic has been moved into ``gnr.web.daemon.service``
(PR #695, #688), reducing coupling between the CLI entry points and the
runtime service objects.  The ``DataCollector`` (register analyser) has
similarly been moved out of the CLI layer.

``gnrdeploy`` Refactoring
~~~~~~~~~~~~~~~~~~~~~~~~~~

The deployment helper has been refactored (PR #706) to separate
configuration parsing from execution.  A typo that mapped ``column.type``
instead of ``column.dtype`` was fixed as part of this work.

Siteregisters Module Organisation
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Siteregisters modules have been reorganised (PR #733) to follow a clearer
package structure, making it easier to locate and extend individual
register implementations.

Database Migration Extensions
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The ``gnr db migrate`` command now accepts a ``-e``/``--extension``
option with possible values ``txt``, ``json``, or ``sql``, giving
operators control over the format of generated migration scripts.

PostgreSQL Extension Handling
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The ``gnr`` database layer now uses ``CREATE EXTENSION IF NOT EXISTS``
instead of the previous ``DROP - CREATE`` sequence, making migrations
idempotent and safe to re-run.

Werkzeug ProxyFix
~~~~~~~~~~~~~~~~~

The ``ProxyFix`` WSGI middleware is now automatically applied when the
application is running inside Kubernetes, ensuring that ``REMOTE_ADDR``,
``HTTP_HOST``, and scheme headers are correctly resolved behind a
reverse proxy.

Frameindex Top Hook
~~~~~~~~~~~~~~~~~~~~

The ``frameindex`` top hook is now decorated with ``@customizable``,
allowing projects to override the default rendering without monkey-patching.
``functools.wraps`` is applied so that the decorated function retains its
original ``__name__``.

K8S Generator
~~~~~~~~~~~~~

``K8SGenerator`` now accepts an optional ``initContainers`` argument for
providing accessory init containers to the generated Kubernetes manifests.

Services Declarations
~~~~~~~~~~~~~~~~~~~~~

Missing ``name`` and ``protocol`` fields in service declarations have been
added, and ``last_refresh_ts`` availability in new connections has been
fixed.

Autoreload Browser-Open Fix
~~~~~~~~~~~~~~~~~~~~~~~~~~~

When Werkzeug autoreload is active together with the ``-o`` (open browser)
option, the browser is now opened only once by the main monitor process,
preventing duplicate tabs on every file change.


Removals and Clean-up
---------------------

* **Legacy Dojo 1.8 library** (``dojo_libs/dojo_18``) has been
  removed.  The framework now targets a new Dojo internal fork in a
  non-exclusive way, coexisting with old Dojo 11.
* **``legacy_packages/gnr``** has been removed.
* **``example_configuration/demo_site``** has been removed.
* Dead WSGI code has been deleted (PR #739).
* The ``name_full`` fallback from preference caption resolution has been
  removed; callers must supply an explicit caption.
* Tree branch PNG icons have been replaced by pure-CSS triangles,
  eliminating several image assets.


Bug Fixes
---------

Email
~~~~~

* The ``sendMessage`` method now consults ``message_to_send`` as its sole
  gating condition, preventing duplicate sends and race conditions.

Storage / S3
~~~~~~~~~~~~

* ``S3`` multipart upload ETags (which contain a ``-<partcount>`` suffix)
  are now correctly detected via a ``len`` check rather than a fragile
  string scan.  The ``md5hash`` helper returns ``None`` for multipart
  ETags instead of raising.

CKEditor
~~~~~~~~

* The ``disabled vs readOnly`` regression introduced in a previous release
  has been fixed.  Disabled CKEditor instances are now visually distinct
  from read-only ones.

DateTimeTextBox
~~~~~~~~~~~~~~~

* ``DateTimeTextBox`` no longer clears its value on blur when the field
  contains a valid date/time.

Login Form
~~~~~~~~~~

* The ``login_newUser`` form has been converted from ``frameForm`` to
  ``boxForm`` so that it auto-sizes correctly on all viewport sizes.

Document Store
~~~~~~~~~~~~~~

* The custom ``rpcmethod`` in ``load_document`` and the handler rpcmethod
  chain in ``load_record``, ``save_record``, and ``save_document`` have
  been restored after being lost in a previous refactoring.

Web Page
~~~~~~~~

* ``userLocalTags`` now returns a safe empty value instead of ``None``
  when called from a ``remoteBuilder`` context, preventing ``AttributeError``
  downstream.
* The ``--nodebug`` command-line flag is now correctly evaluated and no
  longer silently ignored.
* Debug-level evaluation order has been corrected so that the intended
  log level is applied from the very first log statement.

Record / BoxForm
~~~~~~~~~~~~~~~~

* The ``record`` property has been extended to be compatible with
  ``BoxForm``, removing an incompatibility introduced when grouplet panels
  were redesigned.

Batch Handler
~~~~~~~~~~~~~

* Schedulable batches that do not define a ``table_script_parameters_pane``
  now correctly show their parameters dialog (PR #679).
* Batch handler CSS now uses ``em`` units and CSS custom properties for
  consistent scaling; the thermoline label is flex-centred.

Theme / CSS Fixes
~~~~~~~~~~~~~~~~~

* ``css_theme`` default value is now consistent between ``default.xml``
  and the Dockerfile entry point.
* The theme editor has been fixed after the CSS variable renaming.
* Obsolete ``--radius-*`` and ``--palette-*`` variable references in
  project and resource CSS files have been updated to the new token names.
* The ``framedindex_tablist`` now uses ``min-height`` instead of
  ``padding`` to avoid layout collisions.
* ``hiderLayer`` and ``hiderMessage`` readability has been improved.
* The draft-marker ribbon position is now configurable via a ``draftMarker``
  option.
* Duplicate CSS triangle chevrons in the mobile menu are hidden when
  ``branchiconright`` is active.
* Toolbar background and ``border-strong`` colours have been darkened for
  better contrast.
* ``grouplet_chunk_box`` ``position: relative`` has been moved from
  hardcoded Python into the CSS file.
* ``NumberTextBox`` and other right-aligned inputs now have symmetric
  ``padding-right``.
* The quickgrid toolbar ``contentPane`` now has a base height so it is
  always visible.
* ``TabContainer`` border-radius is applied only to the top-right corner
  to preserve the visual tab-line continuation.
* The linker error tooltip is now always visible and the scrollable-table
  header sync issue has been resolved.
* XSS sanitisation has been added to the dojo_20 toast output.
* ``ping_semaphore`` CSS visibility and ``TimeTextBox`` popup styling have
  been corrected.
* The ``ext_`` column handler mechanism now correctly supports multiple
  handlers on the same column (PR #698).

``mkthresource``
~~~~~~~~~~~~~~~~

* Cross-package foreign key relation errors in ``mkthresource`` have been
  fixed (PR #684).

Wizard / Formlet
~~~~~~~~~~~~~~~~

* Wizard ``onLoading`` of the main form has been fixed.
* Formlet fields now correctly display error, focus, and disabled visual
  states.

Preferences
~~~~~~~~~~~

* The preference page no longer triggers a double load on initialisation.
* ``GroupletForm`` preference indicator now shows only on error conditions.

Miscellaneous
~~~~~~~~~~~~~

* ``_th_mixinResource`` now operates in safe mode for tables that have no
  ``th_`` resource, and multidomain error URLs are handled correctly
  (PR #716).
* ``display: flex`` has been removed from ``cellContent`` to restore
  correct template grid column widths.
* ``inline-flex`` is now used for formbuilder cells inside toolbars.
* Minor hider background fix removing an unwanted box shadow.


Release 26.04.01
================

Bugfix release: FDs leaking in S3 storage node, causing easily reach of
upper limits for open files in batches. (#760)

Release 26.03.24.1
==================

Backport release for handling reverse-proxy/ssl termination correctly
in a K8S enviroment, and to provide an easy way (with default path or
env-var provided path) custom configuration for gunicorn backend.

Release 26.03.24
================

This is a bugfix release to provide in docker image the needed
fonts for default printing templates.

Release 26.03.18
================

This is a bugfix release to address a regression on the task scheduler
time computing, introduced with the tz-aware timestamp in the relative model.


Release 26.03.09
================

This release includes significant refactor in code organization,
removal and/or deprecation of old modules, and visual enhancement in
the user interface regarding menus and modular form fragments. It also
includes new PGVector related macros, with a newly organized macro
registry. 

New Features
~~~~~~~~~~~~

- **SQL — Automatic NOTIFY on table changes**: ``adapter.notify()``
  now automatically triggers PostgreSQL NOTIFY on table
  modifications. (#663, #664)
- **gnrstring — cleanRst() utility**: New ``cleanRst()`` function
  added to the gnrstring module for cleaning RST-formatted
  strings. (#665)
- **XML Transform service**: New ``xmltransform`` service for
  converting XML to HTML via XSLT stylesheets. (#656)
- **SQL — Complete addMacro registry**: All SQL macros are now
  registered in the addMacro registry. (#617, #650)
- **SQL — pgvector macros**: Added ``VECQUERY`` and ``VECRANK`` macros
  for pgvector similarity search. (#584)
- **Menu — iconClass support and improved tree arrows**: Menu
  component now supports ``iconClass`` and has improved tree arrow
  rendering. (#615)
- **Menu — empty branch visual feedback and badge improvements**:
  Visual feedback for empty menu branches and enhanced badge
  display. (#641)
- **Grouplet system**: New grouplet system for modular form fragments,
  including topic grids, wizard, panel and template auto-discovery,
  and mobile app connection. (#560, #587)
- **Grouplet — dedicated folder and mobile app connection**: Component
  moved to dedicated folder with mobile app support added.
- **Multidomain Workspace Mode**: Isolated tenant support under a
  single instance. (#426)
- **Dependencies — replace webob with werkzeug exceptions**: Migrated
  from ``webob`` to ``werkzeug`` for HTTP exception handling. (#612)
- **Web — apphandler split into sub-package**: ``apphandler.py``
  refactored into a class-based sub-package. (#543)
- **GnrApp — db_attrs parameter**: New ``db_attrs`` parameter added to
  ``GnrApp.init()``. (#553)
- **Auto-GIN index for TSV columns**: Migration system now
  automatically creates GIN indexes for TSV (full-text search)
  columns. (#629)

Bug Fixes
~~~~~~~~~

- **Migration — clear error on unreachable DB server**: Error state is
  now cleared when the database server becomes reachable again. (#654,
  #655)
- **Migration packages bugs**: Applied fixes for bugs in migration
  packages. (#508, #534)
- **SQL — macro registry premature copy**: Removed premature copy of
  macro registry to expander. (#617)
- **SQLite adapter**: Suppressed deprecation warnings via timestamp
  converter; added no-op ``setLocale`` method.
- **SQL — RE_SQL_PARAMS skips PostgreSQL cast syntax**: Parameter
  regex no longer incorrectly matches ``::`` cast notation. (#586)
- **SQL — BETWEEN macro renamed to IN_RANGE**: ``#BETWEEN`` macro
  renamed to ``#IN_RANGE`` for clarity. (#644)
- **SQL — guessPkey method restored**: Method lost during
  ``gnrsqltable`` split has been restored. (#568)
- **SQLite — IS NOT TRUE rewrite**: NULL values are now handled
  correctly. (#550)
- **Formbuilder — spurious labeledbox wrapper**: Removed unwanted
  labeledbox wrapper in formlet mode. (#639)
- **phonelink — cosmetic fixes**: Style and ``__info__`` pattern
  alignment improvements.
- **Menu — tableBranch badge fallthrough**: Prevented badge from
  falling through to RPC path on dbchanges. (#657)
- **Menu — whitespace preservation in tree search highlight**: Fixed
  inline-flex labels losing whitespace in highlighted search
  results. (#646)
- **Menu — menuLineBadge propagation**: Badge now correctly propagates
  to package branches. (#645)
- **Menu — badge sizing, alignment and shape**: Multiple fixes for
  circular badge rendering, spacing, border, and vertical stretching
  on mobile. (#various)
- **Thread-safe relation tree**: Relation tree now uses ``currentEnv``
  cache for thread safety. (#578)
- **Locale handling**: Unknown or invalid locales are now handled
  gracefully. (#566, #581)
- **quickDialog — rootNode scoping issue**: Fixed scoping issue in
  ``close_action``. (#582)
- **Unique constraint on composite primary key columns**: Unique
  constraint is now correctly preserved. (#576, #580)
- **required_columns for pyColumns**: Resolved resolution of required
  columns for ``th_hiddencolumns``. (#577, #579)
- **CKEditor — disabled when no layout area selected**: CKEditor is
  now properly disabled in this scenario. (#10, #573)
- **Page max age increased**: Default ``page_max_age`` increased from
  120s to 600s. (#569, #570)
- **dbo — hardcoded table reference removed**: Removed hardcoded
  ``srvy.question`` reference in hierarchical update trigger. (#561)
- **USER-DEFINED type mapping in migrator**: Resolved mapping error
  for USER-DEFINED column types. (#556, #558)
- **adm — email formlet hidden from user preferences**. (#559)

- **S3 — inject client instead of session**. (#554)
- **DOM — guard against undefined headers in scrollableTable**. (#555)
- **attachmanager — fit-to-container mode for image preview**. (#545)
- **Parametric query dialog interference in nested forms**: Fixed
  dialog interfering with nested form state. (#505)
- **Email message column**: Removed incorrect ``indexed=True`` from
  ``email.message`` ``to_address`` column. (#503)

Refactoring
~~~~~~~~~~~

- **SQL sub-packages**: Split ``gnrsql.py``, ``gnrsqlmodel.py``,
  ``gnrsqltable.py``, ``gnrsqldata.py``, and ``gnrsqlmigration.py``
  into class-based sub-packages for improved maintainability. (#490,
  #501, #502, #506, #528)
- **Typing — TYPE_CHECKING base classes**: Added ``TYPE_CHECKING``
  base classes for mixin modules. (#635, #637)
- **Removed legacy modules**: Removed modules related to ``suds``,
  ``gnrpdf``, ``reportlab``, and ``platypus``. (#574)
- **Removed 4D references**: All references to the 4D database system
  have been removed from the framework. (#562, #575)
- **Removed uWSGI support**: uWSGI support has been deprecated and
  removed. (#423, #500)
- **btcmail — dead code removed**: Removed dead code referencing
  non-existing ``adm.doctemplate``. (#640)
- **Test code duplication refactor**: Reduced duplication across test
  modules. (#571)

Tests
~~~~~

- **SQL compiler coverage**: Coverage raised to 92% with dead code
  annotations. (#647)
- **SQL model structural tests**: 162 exhaustive tests for gnrsqlmodel
  structure. (#552)
- **SQL compiler coverage suite**: 252-test suite covering partition,
  subtable, and staff scenarios. (#551)
- **Test teardown improvements**: Improved test teardown and pytest
  configuration. (#533)
- **pytest plugins**: Added missing pytest plugins and configured
  ``asyncio_default_fixture_loop_scope``.

Project / Infrastructure
~~~~~~~~~~~~~~~~~~~~~~~~

- **chardet pinned**: Pinned ``chardet`` to version 5.2.0 to avoid
  test breakage.


Release 26.02.16
================

This release includes significant improvements to the task scheduling
system, email handling, database administration tools, and migration
utilities. Notable additions include deferred email sending, enhanced
dbadmin functionality with unused element detection, and improved
locale/language handling throughout the codebase.

This release removes support for Python < 3.11. Please upgrade to
Python 3.11 or later before upgrading to this release.

Breaking changes
----------------

* REMOVED SUPPORT FOR PYTHON < 3.11
* Removed SOAP functionality from test15 package
* Removed ``dest_user_id`` concept and ``ViewMobile`` class from email.message

  
Enhancements
------------

* Added get_json method to Request object to automatically parse JSON
  payloads based on request mime type (#408)
* DbAdmin now can show the orphaned entities in the databases and
  offer a cleanup method (#319)
* Generalized use of '{}' to support environment variables in bags
* Added 'insertToolbarItems' parameters for TinyMCE widget (#418)
* K8S extensive metadata labeling for custom resource tagging
* Deferred email sending support, backward compatible.
* Opt-in preference for collecting message_address to reduce database
  size, including a new retention policy to help keeping the db tidy.
* Implementend smart type conversion in migration for Postgres,
  supporting 3 distinct modes to handle conversion. Added support for
  missing DHZ type conversions (timestamp with timezone)
* New test invoice sample application provided (#467, #468), to
  support more complex tests related to complex database structures.
* Removed XML LoadModel from sql tests, structures are now Python-based.
* Added support for empty to_address in email, allowing sending email
  just using BCC recipients.
  
Fixes
-----

* Sqlite structure creation fixes (#478) upon ALTER COLUMN SET NOT NULL.
* pyColumn_full_external_url now always computes URL directly via
  'filepath_endpoint_url()', simplifying logic and eliminating
  inter-column dependencies. (#443)
* DbModelObj (column, table, relation) wrappers now always evalute to
  truthy when they exist, to fix logical bug where empty Bag are
  evaluated. (#453)
* Fixed Excel export with DHZ content as string (#419)
* remoteRowController on empty rows is no longer triggered
  automatically, need to opt-in via 'remoteRowController_onEmptyRow'
  attribute.
* menuLineBadge fixes using virtual columns, including edge case
  handling for undefined or empty string content. (#444)
* Extension creation on managed postgresql services now works
  correctly (#415)
* Fixed regression for task scheduling due to timezone-aware
  comparisons (#434)
* Task scheduling and execution tracking fixes.
* Locale detection for localized columns fixes, and added a global
  default for non-compliant environments.
* File encoding detection improvements, with test coverage.
* Docker image build fixes when cleaning up cloned git repositories
* Fixed to handle correctly empty to_address in mail service (#406)
* Minor fixes on storage parameters
* Fix with tz-aware timestamp in XLSX export (#419)
* Stale test-based Postgresql instances cleanup in test infrastructure.
* Centralized mobile app config access, improviing code organization
  for mobile app configuration (#439)
  

  
Release 26.01.15
================

WARNING: This will be the last release supporting Python 3.8

Enhancements
------------

* Introduced a new experimental aiohttp-based task scheduler/worker, not enabled by
  default. It needs a new deployment if activated, YMMV.
* Introduce a localization attribute for table columns.
* Support for multidb backup/restore for storetable-based architecture (#402)
 
Fixes
-----

* Localization scanner regex and dialog strings locations fixed (#391,#393)
* Password recovery is now providing more insights when message
  deliveries occurs (#121)
* Current page/request/aux instance thread-based tracker memory leak
  fixed (#379)
* Project builder/dockerize now is capable of building a project
  without the dependencies installed, provided a valid build.json is
  avilable for the instance (#404)
  

Release 26.01.09
================

Enhancements
------------

* Added support for camera selection on image acquisition on mobile
  devices (#301)
* Introduing AuthTagStruct, a new declarative system for defining
  hierarchical permission structures in applications. It's fully
  retro-compatible.
* Added a new 'variantColumn_masked' method to sqlTable for securely
  displaying sensitive data by masking portions of it, like credit
  cards numbers, email addresses etc
* Docker images and Kubernetes deployer now support labels allowing
  multi-FQDNs deployments
* Retetion policies have been upgraded to allow tables to provide more
  complex cutoff queries.
* MDEditor improvements: Drag & Drop support, custom toolbar buttons,
  color syntax plugin, hidden preview mode, and bag mode support to
  store mardown text into nested Bag structures.
* TinyMCE is now available as new text editor (#219)
* Postgres database dump is now correctly monitored for runtime
  errors, like server version mismatches
* Storage handling logic has been refactored and moved out of
  GnrWsgiSite, to be handled by a dedicated storage handler proxy
  module.
* 'gnr app checkdep -i' installation process now have better control
  over subprocess execution to collect errors and provide useful
  informations to debug issues (#343)
* new contentEditor in docu_components which supports multiple text
  editors. (#344)
* New 'gnr core bagedit' CLI tool which allows to manipulate
  (get/add/set/update/delete) entities inside bag files using the
  command line
* Bag's update() method now include a 'preservePattern' parameters
  (a compiled regex) which will prevent to update matching values
  or attributes, preserving the original value.

Deprecations
------------

* the 'gnr app update' cli command has been marked as deprecated
* The "site in maintenance" feature has been deprecated and removed.
* getVolumeService() and legacy volumes configuration have been
  deprecated in favor of section 'services'
* the subdomain concept from wsgisite and gnrwebpage has been dropped (#334)
* contentText component in docu_components has been deprecated by
  contentEditor which supports multiple text editors.

Fixes
-----

* Fixed issue with multiButtonForm, now we force norecord in order to
  hide former selected record values after record is changed
* Improved checks on genropy's packages relations and dependencies (#178, #279)
* remoteRowController handling for new rows fixes
* Mobile deployment checks retrieve the correct URL from configuration
* GLBL data is loaded automatically via upgrade script
* Directory creation for existing directory now fails silently to have tidy logs
* Improvements in app template loader
* Fixed regression on docker images labels where the main application
  repository went missing
* The python dependency loader now get the list of packages from the
  loaded app, rather than parsing the instanceconfig, since more
  package can be applied from other sources (like
  instanceconfig/default.xml), so no dependency is going missing.
* The fullcalendar widget now resizes correctly upon viewport adjustments
* DB Migrate handles correctly varchar fields with min/max sizes used
  in validation, but not supported by RDBMS.
* 'gnr' cli command now correctly handle errors in sub-commands loading (#322)

  
Release 25.10.27
================

Overview
--------

This release includes the introduction of several deployment utilities, and several
enhancement and fixes throughout the whole framework.

PLEASE NOTE: We've started dropping support for Python version prior
to 3.10, this release introduces a preliminary warning. So you're
being warned.

Enhancements
------------

* Support for 'security.txt' and 'robots.txt' WKUs through instanceconfig
* Introduced 'deferAfterCommit' method in GnrSqlDb to executed
  callables *after* a commit
* Introduced new 'gnr web serveprod' cli command, which start a
  production grade application server. Currently based on gunicorn.
* New FAQ models and backoffice tool from docu package
* A new data retention framework has been introduced, allowing tables
  to specify a retention period, which can be overriden in specific
  deployments, and provided schedulable tasks and CLI command to
  execute the retention cutoff. Introduced an initial retention policy
  in sys.error and sys.task_execution tables. Please note that the
  policy is not effecting if a task or a cron job for the cli command
  is created, it doesn't work out-of-the-box.
* Introduced support for database adapters subclassing, to extend the
  current framework adapters with custom ones.
* Introduced 'dbbranch' db connection attributes, for database
  backends that supports branching.
* boto3 client parameters now supports regions, retro-compatible.
* Added support for multiple sub-table in the ORM.
* Removed dependency from backports.zoneinfo, which is handled directly by
  stdlib's datetime.timezone
* Improvements to 2FA and validation handling at login.
* Bag can now export to JSON format.
* Formhandler support a dismissrow event publising for grid delete
  operations.
* Code cleanup for past/future references
* App stores utilities to correctly handle integrations with native
  mobile apps (Android/iOS)
  
Develop & Deployment changes
----------------------------

* Added support for debugpy, installed via 'developer' profile.
* Introduce a self-test procedure to verify if the deployment is
  finalized for mobile app usage.
* Introduced new 'sys maintanance' instance cli command to
  enable/disable maintenance mode
* Reduced Docker image footprint by disabling local cache
* Introduced switch to 'gnr app dockerize' to create images based on development version
  of the framework, and new switch to specify a different image name
* New deployment tool to Kubernetes cluster has been introduced
  (EXPERIMENTAL), allowing also splitted container deployments.
* New commodity CLI command 'gnr web stack' is provided to run the
  entire stack with a single command.
* Package dependency installer ('gnr app checkdep') has a new '-n'
  option to disable package caching.
* Package dependencies solver/installer can now automatically
  upgrade/downgrade version in order to fix the environment,
  by using 'gnr app checkdep -f <instanceName>'.
* Test suite for package has been added, automating invocation via
  'gnr dev tests' CLI command.
* A project builder framework has been introduce to manage multi-repositoy projects.
  - **New module:** ``gnr.dev.builder``
    - Manages ``build.json`` configuration.
    - Handles Git operations (clone, checkout, update) for dependencies.
    - Provides methods to rebuild or synchronize project state.
  - **New CLI:** ``gnr dev builder``
    - Commands: ``check``, ``generate``, ``regenerate``, ``show``, ``repositories``, ``update``, ``checkout``.
  - **Integration:**
    - ``gnrdockerize`` command now uses the new builder for build context creation.
    - Simplified Docker image build pipeline with automatic repository checkout.
  - Provides groundwork for future automated build and CI/CD pipelines.

Fixes & Minor Adjustments
-----------------------------

* Updated werkzeug max_form_memory_size limit to 100M, to deal with new
  hardcoded limit in recent werkzeug releases.
* Fixed several regressions in menu resolver behavior, simplified
  methods and fixes issue with single item menus.
* Improved error handling in menu source loading.
* Refined package branch expansion and flattening logic.
* Cleaned up redundant imports and improved log consistency.
* Added stricter executable dependency checks for builder and dockerization tools.
* Handling duplicaes tables views related to user object.s
* Aws translation service regressions fixes.
* Bag file system loaders avois journal/backups files when globbing.
* Picker building issues fixes, which was ignoring disable flag
* Logging cleanup

Migration Notes
-----------------------------

* Review and adjust data retention policies under ``/sys/dataretention``.
* Validate custom menu or branch logic against the simplified menu resolver.


Version 25.09.17
================

Bug fixing release, properly handle database connection close on raw
database executions.

Version 25.08.12
================

Bug fixing release, correct malformed publish action in app preferences

Version 25.04.10
================

Overview
--------

This release delivers major improvements across the database migration
tooling, PostgreSQL adapter, Docker tooling, UI components (especially
attachment and media handling), and the web server infrastructure. It
also introduces a WSGI testing framework, endpoint handling for
tables, fixes to ensure compatibility with various Python versions.

Enhancements
------------

* **General Code Improvements**:
  * Introduced SQL comment decorators for better traceability in SQL execution.
  * Standardized decorator patterns across the codebase for clarity.
  * `_documentation` storage is now used for **locally generated** documentation files, improving file management.
  * **Removed `httplib2`**, replacing it with `requests`, which is more actively maintained. 
  * **Removed `future` dependency**, since Python 3 is now the baseline. 
  * Eliminated **redundant** runtime imports to **reduce startup overhead**.
  * Removed **`simplejson`**, since `json` is part of Python’s standard library.
  - Removed **unused imports** across multiple files.
    
* **SQL Improvements**:
  * Enhanced database migration logic by improving error handling for relation-based exceptions.
  * The `GNR_GLOBAL_DEBUG` flag was removed, and `gnr db migrate` now defaults to **INFO** log level instead of DEBUG.
  * Improved `checkRelationIndex()` to log more descriptive errors when an invalid relation is encountered.
  * Improved handling of deferred relations and indexing for tenant schemas.
  * **New `#BETWEEN` syntax** added for SQL queries, supporting range
    filtering (e.g., dates, integers), which include the **upper
    bound** by default.
  * Excluded unique constraints that overlap with primary keys.
  * Added support for PostgreSQL extensions in migrations, including:
    * Commands to create extensions.
    * Integration with the migration framework.
  * Added event triggers to the migration structure.
  * **New `--inspect` flag for `gnr db migrate`**. Outputs a zip file
    with SQL schema, DB structure in JSON, ORM state, and planned SQL
    changes.
  * Added support to avoid table creation if columns are empty.
  * Centralized UNIQUE constraint generation (`addColumnUniqueConstraint()` method).
  * Improved diff and handler mechanism with default fallback for missing handlers.
  * New test cases covering unique columns and empty tables.

* **PostgreSQL Utilities**:
  * Introduced new utilities for monitoring PostgreSQL performance:
    * Queries for most-used indexes and sequential scans.
    * Autovacuum status monitoring.
    * Top and least-efficient queries statistics.

* **Database Schema**:
  * Added support for extension management in migration commands.
  * Introduced structured column grouping (`colgroup_label`, `colgroup_name_long`) for better schema organization.
  * Refactored column width estimation logic to use **a lookup table** for improved accuracy.
  * Enhanced column width calculations when handling **empty tables**. 
  * Injected column group metadata into table models to improve **attribute management**. 

* **Database adapters**:
  * Updated PostgreSQL adapter to handle `DEFERRABLE` and `INITIALLY DEFERRED` constraints.
  * Added support for capabilities declaration inside of database
    adapter, in order to conditionally execute specific tasks base on such
    specific capabilities.
  * Introduced 'postgres3' database adapter which uses the psycopg3 driver.
  * Aligned adapters inheritance method and added test coverage for it
  * Improved FK detection with ordering preserved.
  * Extended constraint introspection logic for better diff generation.
  * Multikey sort support for foreign keys.
  * Ordered foreign key extraction for better reproducibility.
  - The `gnr db migrate` command recognizes adapter-specific
    capabilities, ensuring better database compatibility.

* **Logging infrastructure**:
  * Introduced a consistent usage of python logging inside the framework.
  * All CLI commands provide a `--loglevel` options to set the logging level.
  * Logging levels can be also defined using `GNR_LOGLEVEL` env var.
  * `sys` package provide a minimale UI to control levels for each
    package of the framework.
  * Logging captures **all** exceptions for model relation validation errors.
    
* Added 'gnr dev bugreport <instance name>' to create a report of
  the current environment the instance is using, for more complete
  bug reports - please see `--help` for possible usage

* **Sphinx Export Enhancements**
  * Improved **error handling** when exporting documentation to **Sphinx**.
  * Missing images will **no longer break** the export process. 
  * Removed redundant configuration settings for **handbook preferences**. 
  * Instead of spawning an **external** Sphinx process, the framework now calls the **Sphinx build API directly**.

* **AttachManager Enhancements**:
  - Supports inline preview for images with zoom-in feature.
  - Conditional PDF viewer usage based on file extension.
  - Reworked iframe viewer logic for better handling of images/videos/docs.

* **Login Reload Fix**:
  * Removed `gnrtoken` from reload URLs to avoid state duplication.

- **PDF/Image Preview Detection Logic**:
  - Refined JS detection of when to use PDF viewer vs inline display.

- **GnrWsgiSite refactoring**:
  - Safer fallback on bad URLs or missing packages.
  - Better modularity in `UrlInfo` routing logic.
  - Handles edge cases like `..//etc/passwd` to harden path traversal.

- **Werkzeug Compatibility Patch**:
  - Fix for subcommand CLI trick used by `gnr` that breaks Python 3.8 autoreloader.

Docker Tooling
--------------

* Introducing a new docker image creation, based on the instance configuration
* Image creation and pushing towards registry
* Images are labeled with the details of all packages/repositoty involved.

Test Infrastructure
-------------------

* Added a **minimal `instanceconfig.xml`** with **framework-only packages** for unit testing.
* Expanded SQL **common tests** by adding a new `location` table definition. 
* Improved **test suite structure** to follow a **package-based layout**. 
* Enhanced unit tests for SQL migration features and removed obsolete test cases.
* Introduced `WSGITestClient` and `ExternalProcess` for end-to-end daemon testing.
* Test coverage for API key management, storage paths, routing logic, and page serving.
* Test coverage on unique constraints, foreign keys, and empty table handling.
* Test for print endpoint and variant column handler behavior.

Bug Fixes
---------

* Resolved issues with unused imports that caused linting errors.
* Fixed PostgreSQL unique constraint overlaps with primary keys.
* Eliminated runtime import artifacts and unused decorators.
* Removed deprecated mobile meta attributes.
* Corrected unique removal syntax from test fixtures.
* **MDEditor Focus Issue**
  * Fixed an issue where **MDEditor** would **lose focus**, leading to unsaved changes. 
  * Implemented an **event listener** to save changes upon focus loss.

* **SQL Query Fixes**
  * Fixed incorrect **column width calculations** in `ThResourceMaker`. :contentReference[oaicite:33]{index=33}
  * Ensured `#BETWEEN` syntax correctly handles **blank values**. :contentReference[oaicite:34]{index=34}
  * SQL **range comparisons** now consistently include the **upper bound**. :contentReference[oaicite:35]{index=35}



Removed / Deprecated / Breaking changes
---------------------------------------

- **Removed**: legacy `deepdiff` in favor of `dictdiffer`. Update your environment accordingly.
- **Removed**: obsolete Closure Compiler support.
- **Removed**: redundant iframe/viewer JS logic, refactored AttachManager handlers.

Upgrade Instructions
--------------------

* Recommended for every upgrade, to reinstall the framework using the original installation method in order to
  have dependencies working correctly.
* **Update your SQL queries** to properly utilize **`#BETWEEN`** syntax changes.
- **Review migration logs**, as error handling for relations has changed.
- **Reconfigure handbook settings**, as redundant preferences were removed.

Version 24.12.23
================

* Bugfix release, avoid deadlock on tasks 
  

Version 24.12.03
================

* introduce gnr.app.gnrutils module, for GnrApp utilities. First
  utility is GnrAppInsights, which retrieve statistical information
  about a specific GnrApp, with plugin support. Includes a new command
  line tool 'gnr app insights' to retrieve and show the statistics.

* all CLI tools have a common --timeit options that measure the
  execution time of the underlying command
  
Version 24.11.12
================

Enhancements
------------

* Introduce linting for F401, with a full code check and cleanup

* Tests can use a custom postgres database server using GNR_TEST_PG_*
  env variables (HOST, PORT, USER, PASSWORD)

Version 24.11.4
===============

Enhancements
------------

* **Bag Template System**: Introduced `_template_kwargs` in the `Bag`
  class to allow template expansion using environment variables, and
  updated tests for the `Bag` template system.

* **Docker Image Workflow**: Added Docker image tagging for `develop`
  and `master` branches using project versioning, modified the GitHub
  Actions workflow for Docker image builds, adding branch name
  extraction and version handling, fixed issues with tag formatting
  and added platform-specific build configurations (amd64 and arm64).

* **Python Version Compatibility**: Added support for Python 3.12 and
  3.13 in test matrices, ensuring compatibility with newer versions,
  updated package dependencies, adding `packaging` to support version
  management.

Bug Fixes
---------

* **Dependency Management**: Replaced `pkg_resources` with
  `importlib.metadata` for package version handling to resolve
  deprecation warnings on Python >= 3.12.

* **Various Typos and Formatting Issues**: Corrected numerous typos in
  code comments, log messages, and parameter documentation,
  standardized usage of raw string literals in regular expressions,
  addressed issues in the `gnrlocale.py` and `gnrlist_test.py` files
  related to locale and list handling.

* **GitHub Actions Updates**: Fixed issues in `set-output` commands to
  use the `GITHUB_ENV` for exporting environment variables, corrected
  misplaced steps and adjusted sequence in Docker and test workflows.

* **Code Documentation**: Standardized parameter formatting in
  documentation strings, ensuring compatibility with Sphinx and other
  documentation tools, improved documentation for public methods and
  their parameters.

* **General Code Cleanup**: Removed unused imports and cleaned up
  deprecated syntax, addressed escaping issues in code to enhance
  readability and avoid conflicts in syntax highlighting, adjusted the
  usage of `locale` in the `gnrlocale` module to resolve compatibility
  issues with Babel.

Testing and Validation
----------------------

* Enhanced GitHub Actions workflows to set environment variables for
  locale settings during test execution.

* Updated `pytest` configurations to include testing across modules
  `core`, `sql`, `web`, `app`, and `xtnd`.


Version 24.10.2
===============

Bug Fixes
---------

* Reverted recent warning suppression commit which introduced a regression
  in formuleColumns
  
Version 24.10.1
===============

New Features
------------

* **Service defaultPrompt and contentEditor**: Added `initialEditType`
  as a customizable parameter for `contentEditor` and `MDEditor`,
  allowing for more flexible configuration of the initial editing
  mode.
* **FrameIndex**: Introduced `fi_get_owner_name` method to allow
  dynamic retrieval of owner names in the frame index interface.
* **PickerViewSimple**: Simplified picker views, providing a basic
  picker layout without headers.
* **Multibutton Enhancements**: Improved the multibutton widget,
  adding support for customizable item widths and content overflow
  management.

Bug Fixes
---------

* **Pattern Fixes**: Corrected the masking behavior in SQL regular
  expressions to properly handle special characters such as
  parentheses, brackets, and backslashes across multiple SQL adapters
  (DB2, PostgreSQL, MSSQL).
* **Archive and Delete Fixes**: Enhanced the `archive_and_delete`
  functionality, allowing deletion of archived records and managing
  dependencies effectively.
* **Hidden Transaction Behavior**: Adjusted the `hidden_transaction`
  behavior to prevent triggering unwanted database event
  notifications, ensuring smoother background operations.
* **Smart Open Compatibility**: Resolved issues with smart file
  opening in AWS S3 services by ensuring the correct session and
  client parameters are passed.
* **Modal Panel in FrameIndex**: Added the option to open modal panels
  in the frame index, improving the flexibility of panel management
  within the UI.
* **MD Editor Fixes**: Resolved issues with the Markdown editor's
  viewer mode, toolbar item removal, and proper character counting for
  content limits.
* **Gridbox LabeledBox**: Fixed issues with `GridboxLabeledBox`
  alignment, ensuring proper layout behavior when used with flexbox
  and formlet components.

Cosmetic Improvements
---------------------

* **Gridbox**: Minor cosmetic adjustments for better handling of grid
  layouts and labeled boxes, including improved spacing and field
  background management.
* **Picker**: Enhanced the picker interface by improving conditions
  and subtable management in tree and grid-based picker views.
* **Attachment Manager**: Updated the attachment manager to support
  video previews for common formats like MP4 and AVI, providing a more
  comprehensive file handling experience.

Performance Improvements
------------------------

* **Fake Resize Handling**: Improved the window resizing mechanism to
  ensure it only triggers when a visibility change occurs, reducing
  unnecessary event dispatches and improving performance in
  resize-intensive scenarios.
* **Dependency Tree Fix**: Optimized dependency tree processing to
  handle foreign key relations more efficiently, especially when
  dealing with `setnull` on delete operations.

General Improvements
--------------------

* **Database Notifications**: Improved the database notification
  system to allow better control over event triggering during hidden
  transactions, avoiding unnecessary notifications.
* **Menu Generation**: Updated the table resource generation script
  (`gnrmkthresource`) to allow regeneration of menus even if resources
  already exist, ensuring the menu structure stays current, using the -m switch
* **Login Group Management**: Fixed an issue where users with multiple
  groups could not log in to their non-primary groups.
* **Monitoring**: Introduced support for Sentry.io monitoring
* deploybuilder will now create the 'config' subdirectory, to support
  older instances without it
  
Version 24.5.30.2
=================

Fixes
-----

* Fix in prometheus webtools which introduce a depending to a newer python
  version.
  
Version 24.5.30.1
=================


New Features
------------

* Focused and Blurred Window Feature: Implemented a feature to handle
  focused and blurred windows. Also, added genroLogo as a menu line
  for developers with useful commands. (Commit: 2ad349a3b)
* Webtools for Prometheus Metrics: Added new webtools to export
  Prometheus metrics of the running instance. (Commit: 1100cac6a)
* Content Form Review and Versioning Management: Enhanced the content
  form for better review and versioning management. (Commit:
  cbf5dc355)
* New deeplinking webtools to serve mandatory payload for
  deeplinking/universal links authorization.
* New 'gnr app checkdep' cli tool to verify and install packages
  python dependencies

Fixes
-----
* GnrWsgiSite Cleanup: Cleaned up GnrWsgiSite for better performance
  and maintenance. (Commit: ae152bd1f)
* Onclick URL Fetch: Fixed issues with URL fetching on click. (Commit:
  ce4a5fa0c)
* Notification and Menucode Fixes: Resolved issues with notifications
  and menu code. (Commit: 872ce9a4e)
* Genro Cordova Fixes: Fixed several issues related to Cordova,
  including handling external menu codes and general Cordova handler
  improvements. (Commits: 287e52ca2, e414f73fb, ff7f2c0ce)
* Modal Uploader Improvements: Addressed issues with the modal
  uploader, including fixing a regression and enhancing multipart
  watermark handling. (Commits: 7dceb29ad, 38603f3d8)
* Package Dependency Handling: Improved logging for package
  dependencies and fixed issues related to parsing
  requirements.txt. (Commits: 8a2e145f2, 85e52d5b0)
* Privacy Preference Fixes: Corrected issues with privacy preferences
  in the application. (Commit: 61970b472)
* Custom Workdate in Context Window: Fixed custom workdate handling in
  the context window. (Commit: 98654d793)
* Import Fixes: Resolved issues with imports, including
  GnrModuleFinder and general import placements. (Commits: 608a4dd8f,
  6b370ae18)
* Python3 Porting: Ported utility scripts to Python 3 for better
  compatibility and future-proofing. (Commit: 6098099ef)
* Code Cleanup: Removed unnecessary debug prints and cleaned up
  commented-out lines that were no longer needed. (Commits: b7af0a8ae,
  a05bd1aac)


Version 24.4.23
===============

New Features
------------

* Cordova framework detection, and payload loading into genro's js client
* New 'gnr web inspect' cli tool to inspect site registers, filterable.
* New 'gnr web serve' alias for 'gnr web wsgiserve'.
* New 'db' namespace for gnr CLI tool, to provide alias like 'gnr db setup'
  rather than 'gnr app dbsetup'.
* Added a '--version' option to all CLI command to retrive current framework
  version, useful for bug reporting
* New 'gnr db restore'
* Added iPython dependency to developer installation profile
* Workdate can be custom or current date  
* Grouped view static (for mobile use)

  
Fixes
-----

* Mobile Stylesheets fixes 
* PDFViewer opening fixes
* Fixed 'jedi import error' on all CLI commands
* Increased unit test coverage
* Code cleanup to remove deprecated references
* Possibility to print clean html if no template is required 
* Check invalid fields in dynamic form 
  
  
Version 24.3.8
==============

* Minimum Python version required: 3.8
* Support up to Python 3.12
* Removed usage of Paver for building and installation
* Building and installation now relies on pip/pyproject/setuptools
* Introduced profile installation
* Improved test coverage
* Introduced the generic 'gnr' command line tool to access all CLI
  functions. Old scripts are maintained for retrocompatibility.
  
