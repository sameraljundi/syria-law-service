// Locale catalog + helpers for the National Law Service dashboard (EN / AR).

const STORAGE_KEY = "nls_dashboard_lang";

const INSTRUMENT_EN = {
  constitution: "Constitution",
  parliamentary_law: "Parliamentary Law",
  legislative_decree: "Legislative Decree",
  presidential_decree: "Presidential Decree",
  cabinet_resolution: "Cabinet Resolution",
  national_regulation: "National Regulation",
};

const INSTRUMENT_AR = {
  constitution: "دستور",
  parliamentary_law: "قانون برلماني",
  legislative_decree: "مرسوم تشريعي",
  presidential_decree: "مرسوم رئاسي",
  cabinet_resolution: "قرار مجلس الوزراء",
  national_regulation: "نظام وطني",
};

const STATUS_EN = {
  active: "active",
  modified: "modified",
  scheduled: "scheduled",
  suspended: "suspended",
  replaced: "replaced",
  cancelled: "cancelled",
  draft: "draft",
  unknown: "unknown",
};

const STATUS_AR = {
  active: "نافذ",
  modified: "معدّل",
  scheduled: "مجدول",
  suspended: "موقوف",
  replaced: "مستبدل",
  cancelled: "ملغى",
  draft: "مسودة",
  unknown: "غير معروف",
};

const IMPACT_EN = {
  aligned: "aligned",
  not_found: "not found",
  amended_superior: "amended superior",
  suspended_superior: "suspended superior",
  repealed_superior: "repealed superior",
  needs_legal_review: "needs legal review",
};

const IMPACT_AR = {
  aligned: "متوافق",
  not_found: "غير موجود",
  amended_superior: "عدّل المرجع الأعلى",
  suspended_superior: "أوقف المرجع الأعلى",
  repealed_superior: "ألغى المرجع الأعلى",
  needs_legal_review: "يحتاج مراجعة قانونية",
};

const EVENT_EN = {
  law_created: "New instrument registered",
  law_scheduled: "Scheduled",
  law_activated: "Entered into force",
  law_amended: "Article amended",
  article_status_changed: "Article repealed",
  law_suspended: "Suspended",
  law_resumed: "Resumed",
  law_cancelled: "Repealed / cancelled",
  law_replaced: "Replaced / superseded",
  record_corrected: "Record corrected",
  record_withdrawn: "Record withdrawn",
};

const EVENT_AR = {
  law_created: "تسجيل أداة جديدة",
  law_scheduled: "مجدول",
  law_activated: "دخل حيّز النفاذ",
  law_amended: "تعديل مادة",
  article_status_changed: "إلغاء مادة",
  law_suspended: "إيقاف",
  law_resumed: "استئناف",
  law_cancelled: "إلغاء / سحب",
  law_replaced: "استبدال / حلول محل",
  record_corrected: "تصحيح السجل",
  record_withdrawn: "سحب السجل",
};

const EN = {
  "doc.title": "National Law Service — Dashboard",
  "brand.title": "National Law Service",
  "brand.sub": "Module A · Stateful Legislative Truth & Lifecycle Monitor",
  "nav.aria": "Dashboard navigation",
  "nav.overview": "Overview",
  "nav.explorer": "Explorer",
  "nav.search": "Search Lab",
  "nav.entities": "Entities & Impact",
  "nav.admin": "Admin Console",
  "nav.changesBadge": "New lifecycle changes",
  "lang.switchToAr": "العربية",
  "lang.switchToEn": "English",
  "lang.label": "Language",
  "identity.demoLabel": "Demo Identity",
  "identity.demoTitle": "Switch demo identity",
  "identity.demoPlaceholder": "Demo identity…",
  "identity.apiPlaceholder": "X-API-Key (optional for public reads)",
  "identity.apiAria": "API Key",
  "identity.apply": "Apply",
  "identity.clear": "Clear",
  "identity.loading": "Loading…",
  "identity.unavailable": "Identity unavailable",
  "identity.write": "WRITE",
  "identity.readOnly": "READ-ONLY",
  "identity.authFailed": "Authentication failed ({status}): {detail}",
  "monitor.polling": "Polling (10s)",
  "monitor.paused": "Paused",
  "monitor.pause": "Pause",
  "monitor.resume": "Resume",
  "monitor.pollNow": "Poll now",
  "shell.loading": "Loading National Law Service Dashboard…",
  "common.loading": "Loading…",
  "common.refresh": "Refresh",
  "common.prev": "Prev",
  "common.next": "Next",
  "common.filter": "Filter",
  "common.remove": "Remove",
  "common.edit": "Edit",
  "common.delete": "Delete",
  "common.yes": "YES",
  "common.no": "no",
  "common.none": "—",
  "common.present": "present",
  "common.today": "today",
  "common.dismiss": "Dismiss",
  "common.noRecords": "No matching records.",
  "common.requestFailed": "Request failed ({status})",
  "common.error": "Error",
  "common.correlationId": "Correlation ID: {id}",
  "common.articleAbbr": "Art.{n}",
  "common.articleVer": "Art.{n} (v{v})",
  "common.score": "score {n}",
  "common.asOf": "as of {date}",
  "common.asOfShort": "as_of {date}",

  "overview.title": "Legislative Overview",
  "overview.subtitle": "As of {date} · Real-time state machine & WORM audit ledger monitor",
  "overview.pausePolling": "Pause polling",
  "overview.resumePolling": "Resume polling",
  "overview.loading": "Loading dashboard summary…",
  "overview.kpi.visibleLaws": "Visible Laws",
  "overview.kpi.inForce": "In Force",
  "overview.kpi.suspended": "Suspended",
  "overview.kpi.scheduled": "Scheduled",
  "overview.kpi.retired": "Replaced / Cancelled",
  "overview.kpi.articleVersions": "Article Versions",
  "overview.kpi.ledgerTip": "Ledger Tip",
  "overview.kpi.asOf": "as of {date}",
  "overview.kpi.inForceSub": "active {active} · modified {modified}",
  "overview.kpi.retiredSub": "replaced {replaced} · cancelled {cancelled}",
  "overview.chainVerified": "WORM chain verified",
  "overview.chainError": "Chain error: {error}",
  "overview.chainTamper": "tamper",
  "overview.byInstrument": "By Instrument Type",
  "overview.byStatus": "By Status (as of today)",
  "overview.noRecords": "No records.",
  "overview.entities": "Implementing Government Entities",
  "overview.openEntities": "Open Entities & Impact →",
  "overview.noEntities": "No implementing entities tagged yet.",
  "overview.feed": "Live Lifecycle Change Feed",
  "overview.feedHint": "Newest first · auto-updates every 10s",
  "overview.noEvents": "No lifecycle events recorded yet.",
  "overview.col.seq": "Seq",
  "overview.col.effective": "Effective",
  "overview.col.event": "Event",
  "overview.col.law": "Law / Decree",
  "overview.col.article": "Article",
  "overview.col.acting": "Acting Instrument",
  "overview.col.entities": "Affected Entities",
  "overview.col.reason": "Reason",

  "explorer.title": "Law & Decree Explorer",
  "explorer.subtitle": "Browse, filter, and inspect point-in-time status across all visible instruments",
  "explorer.queryPh": "ID, number, Arabic/English title…",
  "explorer.allInstruments": "All instruments",
  "explorer.allStatuses": "All statuses",
  "explorer.domainPh": "e.g. tax, investment",
  "explorer.entityPh": "e.g. ministry_of_finance",
  "explorer.includeDrafts": "Include drafts",
  "explorer.querying": "Querying catalog…",
  "explorer.col.lawId": "Law ID",
  "explorer.col.number": "Number",
  "explorer.col.title": "Title (AR / EN)",
  "explorer.col.instrument": "Instrument",
  "explorer.col.rank": "Rank",
  "explorer.col.status": "Status",
  "explorer.col.range": "Effective Range",
  "explorer.col.entities": "Entities",
  "explorer.col.articles": "Articles",
  "explorer.showing": "Showing {start}–{end} of {total} laws (as of {date})",
  "explorer.query": "Query",
  "explorer.instrument": "Instrument",
  "explorer.statusAsOf": "Status (as of)",
  "explorer.domain": "Domain",
  "explorer.entity": "Entity",
  "explorer.asOfDate": "As Of Date",

  "law.loading": "Loading {id} as of {date}…",
  "law.back": "← Back to Explorer",
  "repeal.badge": "Repeal not confirmed",
  "repeal.explain": "This law is recorded as in force, but it may have been repealed. The central legal authority has not confirmed this yet.",
  "repeal.source": "The page this law was taken from says it is not in force.",
  "repeal.by": "Possibly repealed by:",
  "law.rank": "Rank {n}",
  "law.issuing": "Issuing Authority",
  "law.range": "Effective Range",
  "law.currentSuperseded": "Current Status / Superseded By",
  "law.entities": "Implementing Entities",
  "law.pit": "Point-in-Time Reconstruction (as of {date})",
  "law.loadDate": "Load Date",
  "law.timelineJumps": "Timeline jumps:",
  "law.ribbon": "Lifecycle Status Ribbon",
  "law.articles": "Consolidated Articles in Force ({n})",
  "law.evaluated": "Evaluated on {date}",
  "law.noArticles": "No active articles are in force on {date} (status on date: {status}).",
  "law.versionHistory": "Version history",
  "law.loadingVersions": "Loading article versions…",
  "law.noVersions": "No historical versions available for this article.",
  "law.diffAr": "Diff vs v{n} (AR)",
  "law.diffEn": "Diff vs v{n} (EN)",
  "law.article": "Article {n}",
  "law.by": "by {id}",
  "law.enactedBy": "enacted by {id}",
  "law.hash": "hash: {h}",
  "law.sha": "sha256: {h}",
  "law.chainVerified": "WORM chain verified",
  "law.chainUnverified": "Chain unverified",
  "law.timeline": "Lifecycle Audit Timeline ({n})",
  "law.eff": "eff {date}",
  "law.acting": "acting: {id}",
  "law.actor": "actor: {id} · {prev} → {next}",
  "law.incoming": "Incoming Relations ({n})",
  "law.outgoing": "Outgoing Relations ({n})",
  "law.noneRecorded": "None recorded.",
  "law.arts": "arts: {list}",
  "law.verifyTitle": "Verify Citation Against This Law",
  "law.verifying": "Verifying…",
  "law.aligned": "Aligned.",
  "law.articleNum": "Article #",
  "law.pinnedVersion": "Pinned Version",
  "law.asOf": "As Of",
  "law.verifyBtn": "Verify Citation",
  "law.articlePh": "Article (optional)",
  "law.pinnedPh": "Pinned version (optional)",
  "law.todaySuffix": "{date} (today)",

  "search.title": "Search Lab",
  "search.subtitle": "Test temporal hybrid search (exact citation + bilingual FTS + dense vectors) and compare dates",
  "search.queryPh": "e.g. tax exemption, Law 18/2021 Art. 14, إعفاء ضريبي",
  "search.compareAsOfB": "Compare As Of (B)",
  "search.domainsPh": "comma-separated: investment, tax",
  "search.entityPh": "e.g. ministry_of_economy",
  "search.running": "Running temporal hybrid search…",
  "search.dateA": "Date A ({date})",
  "search.dateB": "Date B ({date})",
  "search.results": "Search Results",
  "search.noHits": "No matching articles in force on this date.",
  "search.notPresent": "Not present / inactive on other date",
  "search.differs": "Differs on other date (v{v} · {status})",
  "search.queryLabel": "Query (AR / EN / Citation)",
  "search.asOfDate": "As Of Date",
  "search.domains": "Domains",
  "search.entityId": "Entity ID",
  "search.limit": "Limit",
  "search.instrumentFilter": "Instrument Filter (optional)",
  "search.compareDates": "Compare dates side-by-side",
  "search.includeInactive": "Include inactive / repealed",
  "search.run": "Run Search",

  "entities.title": "Entities & Impact Watchlist",
  "entities.subtitle": "Monitor national laws & decrees affecting each entity and verify Module B Admin Decree legal_basis anchors",
  "entities.loading": "Loading entity overview…",
  "entities.entityPh": "Enter entity_id…",
  "entities.known": "Known Entities",
  "entities.orEnter": "Or Enter Entity ID",
  "entities.load": "Load Entity",
  "entities.noEvents": "No events recorded for this entity.",
  "entities.col.lawId": "Law ID",
  "entities.col.number": "Number",
  "entities.col.title": "Title",
  "entities.col.instrument": "Instrument",
  "entities.col.status": "Status",
  "entities.col.articles": "Articles",
  "entities.col.seq": "Seq",
  "entities.col.effective": "Effective",
  "entities.col.event": "Event",
  "entities.col.law": "Law",
  "entities.col.article": "Article",
  "entities.col.reason": "Reason",
  "entities.notChecked": "NOT CHECKED",
  "entities.needsReview": "NEEDS_LEGAL_REVIEW",
  "entities.aligned": "ALIGNED",
  "entities.superiorLaw": "Superior Law ID",
  "entities.articleNum": "Article #",
  "entities.pinnedVer": "Pinned Ver",
  "entities.artOptionalPh": "14 (optional)",
  "entities.decreeIdPh": "e.g. MOE-DEC-1",
  "entities.decreeTitlePh": "Ministerial order title",
  "entities.needAnchor": "Add at least one legal_basis anchor law_id",
  "entities.saved": "Saved watched decree {id}",
  "entities.impactFailed": "Impact check failed for {id}: {detail}",
  "entities.adminDecreeId": "Admin Decree ID",
  "entities.decreeTitle": "Title",
  "entities.addAnchor": "+ Add Anchor",
  "entities.saveDecree": "Save Admin Decree",
  "entities.watchlistTitle": "Module B Admin Decree Watchlist ({entity})",
  "entities.watchlistHint": "Stored in browser localStorage · re-checked automatically via POST /v1/laws/check-impacts on live changes",
  "entities.checkNow": "Check impacts now",
  "entities.noDecrees": "No watched admin decrees registered for {entity}.",
  "entities.col.anchor": "Anchor",
  "entities.col.impact": "Impact",
  "entities.col.review": "Review?",
  "entities.col.currentVer": "Current Ver",
  "entities.col.affecting": "Affecting Law",
  "entities.col.changeDate": "Change Date",
  "entities.col.detail": "Detail",
  "entities.anchors": "Anchors: {list}",
  "entities.lawsFor": "National Laws & Decrees for {entity} ({n})",
  "entities.recentEvents": "Recent Entity Lifecycle Events ({n})",

  "admin.title": "Central Legal Authority Console",
  "admin.subtitle": "Enact, amend, repeal, or transition national instruments (write plane restricted to central_authority)",
  "admin.authorized": "Authorized as {id} (central_authority). Mutations append to the SHA-256 WORM ledger.",
  "admin.readOnly": "Current identity ({id}, tier={tier}) is read-only. Use a central_authority key in the top bar to commit writes (submitting now will return HTTP 401/403).",
  "admin.submitting": "Submitting {label}…",
  "admin.committed": "{label} committed at ledger seq #{seq}",
  "admin.committedToast": "{label} committed ({id})",
  "admin.tab.enact": "1. Enact Law / Decree",
  "admin.tab.amend": "2. Amend Article",
  "admin.tab.repeal": "3. Repeal Article",
  "admin.tab.transition": "4. Lifecycle Transition",
  "admin.enactLabel": "Enact Law",
  "admin.amendLabel": "Amend Article",
  "admin.repealLabel": "Repeal Article",
  "admin.transitionLabel": "Transition ({act})",
  "admin.lawId": "Law ID *",
  "admin.lawNumber": "Law Number *",
  "admin.titleAr": "Title AR *",
  "admin.titleEn": "Title EN",
  "admin.year": "Year *",
  "admin.instrument": "Instrument Type *",
  "admin.issuer": "Issuing Authority *",
  "admin.effFrom": "Effective From *",
  "admin.initStatus": "Initial Status",
  "admin.domains": "Domains (CSV)",
  "admin.entities": "Implementing Entities (CSV)",
  "admin.clearance": "Clearance Level",
  "admin.supersedes": "Supersedes Law ID",
  "admin.aliases": "Aliases (CSV)",
  "admin.reason": "Reason",
  "admin.summaryAr": "Summary AR",
  "admin.summaryEn": "Summary EN",
  "admin.initialArticles": "Initial Articles",
  "admin.addArticle": "+ Add Article",
  "admin.articleNum": "Article #",
  "admin.textAr": "Text AR",
  "admin.textEn": "Text EN",
  "admin.submitEnact": "Submit Enactment",
  "admin.targetLaw": "Target Law ID *",
  "admin.articleStar": "Article # *",
  "admin.amendingLaw": "Amending Law ID *",
  "admin.amendingInst": "Amending Instrument *",
  "admin.effDate": "Effective Date *",
  "admin.amendNote": "Amendment Note",
  "admin.newTextAr": "New Text AR *",
  "admin.newTextEn": "New Text EN",
  "admin.submitAmend": "Submit Amendment",
  "admin.repealingLaw": "Repealing Law ID *",
  "admin.repealingInst": "Repealing Instrument *",
  "admin.submitRepeal": "Submit Article Repeal",
  "admin.action": "Action *",
  "admin.actingLaw": "Acting Law ID",
  "admin.actingInst": "Acting Instrument",
  "admin.effTo": "Effective To (suspend)",
  "admin.executeTransition": "Execute Transition",
  "admin.reasonDefault": "Official Gazette publication",
  "admin.issuerDefault": "People's Assembly",
  "admin.clearance10": "10 (public)",
  "admin.clearance20": "20 (semi_gov_restricted)",
  "admin.clearance30": "30 (gov_internal)",

  "toast.watchlistReview": "⚠ {n} watched admin decrees need legal review",
  "toast.changeEvent": "{label}: {law}{art} — entities: {entities}",
  "toast.entitiesNone": "none",
};

const AR = {
  "doc.title": "خدمة القانون الوطني — لوحة التحكم",
  "brand.title": "خدمة القانون الوطني",
  "brand.sub": "الوحدة أ · حقيقة تشريعية ذات حالة ومراقبة دورة الحياة",
  "nav.aria": "تنقل لوحة التحكم",
  "nav.overview": "نظرة عامة",
  "nav.explorer": "المستكشف",
  "nav.search": "مختبر البحث",
  "nav.entities": "الجهات والأثر",
  "nav.admin": "وحدة الإدارة",
  "nav.changesBadge": "تغييرات جديدة في دورة الحياة",
  "lang.switchToAr": "العربية",
  "lang.switchToEn": "English",
  "lang.label": "اللغة",
  "identity.demoLabel": "هوية تجريبية",
  "identity.demoTitle": "تبديل الهوية التجريبية",
  "identity.demoPlaceholder": "هوية تجريبية…",
  "identity.apiPlaceholder": "مفتاح X-API-Key (اختياري للقراءة العامة)",
  "identity.apiAria": "مفتاح واجهة البرمجة",
  "identity.apply": "تطبيق",
  "identity.clear": "مسح",
  "identity.loading": "جارٍ التحميل…",
  "identity.unavailable": "الهوية غير متاحة",
  "identity.write": "كتابة",
  "identity.readOnly": "قراءة فقط",
  "identity.authFailed": "فشل المصادقة ({status}): {detail}",
  "monitor.polling": "استطلاع (10 ث)",
  "monitor.paused": "متوقف",
  "monitor.pause": "إيقاف",
  "monitor.resume": "استئناف",
  "monitor.pollNow": "استطلاع الآن",
  "shell.loading": "جارٍ تحميل لوحة خدمة القانون الوطني…",
  "common.loading": "جارٍ التحميل…",
  "common.refresh": "تحديث",
  "common.prev": "السابق",
  "common.next": "التالي",
  "common.filter": "تصفية",
  "common.remove": "إزالة",
  "common.edit": "تعديل",
  "common.delete": "حذف",
  "common.yes": "نعم",
  "common.no": "لا",
  "common.none": "—",
  "common.present": "حتى الآن",
  "common.today": "اليوم",
  "common.dismiss": "إغلاق",
  "common.noRecords": "لا توجد سجلات مطابقة.",
  "common.requestFailed": "فشل الطلب ({status})",
  "common.error": "خطأ",
  "common.correlationId": "معرّف الارتباط: {id}",
  "common.articleAbbr": "م.{n}",
  "common.articleVer": "م.{n} (ن{v})",
  "common.score": "درجة {n}",
  "common.asOf": "اعتباراً من {date}",
  "common.asOfShort": "اعتباراً من {date}",

  "overview.title": "نظرة عامة تشريعية",
  "overview.subtitle": "اعتباراً من {date} · مراقبة آلة الحالة والسجل التدقيقي غير القابل للتعديل",
  "overview.pausePolling": "إيقاف الاستطلاع",
  "overview.resumePolling": "استئناف الاستطلاع",
  "overview.loading": "جارٍ تحميل ملخص اللوحة…",
  "overview.kpi.visibleLaws": "القوانين المرئية",
  "overview.kpi.inForce": "نافذة",
  "overview.kpi.suspended": "موقوفة",
  "overview.kpi.scheduled": "مجدولة",
  "overview.kpi.retired": "مستبدلة / ملغاة",
  "overview.kpi.articleVersions": "إصدارات المواد",
  "overview.kpi.ledgerTip": "رأس السجل",
  "overview.kpi.asOf": "اعتباراً من {date}",
  "overview.kpi.inForceSub": "نافذ {active} · معدّل {modified}",
  "overview.kpi.retiredSub": "مستبدل {replaced} · ملغى {cancelled}",
  "overview.chainVerified": "سلسلة WORM موثّقة",
  "overview.chainError": "خطأ في السلسلة: {error}",
  "overview.chainTamper": "تلاعب",
  "overview.byInstrument": "حسب نوع الأداة",
  "overview.byStatus": "حسب الحالة (اليوم)",
  "overview.noRecords": "لا سجلات.",
  "overview.entities": "الجهات الحكومية المنفّذة",
  "overview.openEntities": "← فتح الجهات والأثر",
  "overview.noEntities": "لا جهات منفّذة موسومة بعد.",
  "overview.feed": "بث تغييرات دورة الحياة المباشر",
  "overview.feedHint": "الأحدث أولاً · تحديث تلقائي كل 10 ثوانٍ",
  "overview.noEvents": "لا أحداث لدورة الحياة مسجّلة بعد.",
  "overview.col.seq": "تسلسل",
  "overview.col.effective": "السريان",
  "overview.col.event": "الحدث",
  "overview.col.law": "القانون / المرسوم",
  "overview.col.article": "المادة",
  "overview.col.acting": "الأداة الفاعلة",
  "overview.col.entities": "الجهات المتأثرة",
  "overview.col.reason": "السبب",

  "explorer.title": "مستكشف القوانين والمراسيم",
  "explorer.subtitle": "تصفح وتصفية وفحص الحالة عند نقطة زمنية لجميع الأدوات المرئية",
  "explorer.queryPh": "المعرّف، الرقم، العنوان عربي/إنجليزي…",
  "explorer.allInstruments": "كل الأدوات",
  "explorer.allStatuses": "كل الحالات",
  "explorer.domainPh": "مثال: ضرائب، استثمار",
  "explorer.entityPh": "مثال: ministry_of_finance",
  "explorer.includeDrafts": "تضمين المسودات",
  "explorer.querying": "جارٍ استعلام الفهرس…",
  "explorer.col.lawId": "معرّف القانون",
  "explorer.col.number": "الرقم",
  "explorer.col.title": "العنوان (ع / إن)",
  "explorer.col.instrument": "الأداة",
  "explorer.col.rank": "الرتبة",
  "explorer.col.status": "الحالة",
  "explorer.col.range": "نطاق السريان",
  "explorer.col.entities": "الجهات",
  "explorer.col.articles": "المواد",
  "explorer.showing": "عرض {start}–{end} من {total} قانوناً (اعتباراً من {date})",
  "explorer.query": "استعلام",
  "explorer.instrument": "الأداة",
  "explorer.statusAsOf": "الحالة (اعتباراً من)",
  "explorer.domain": "المجال",
  "explorer.entity": "الجهة",
  "explorer.asOfDate": "تاريخ الاعتبار",

  "law.loading": "جارٍ تحميل {id} اعتباراً من {date}…",
  "law.back": "العودة إلى المستكشف →",
  "repeal.badge": "الإلغاء غير مؤكد",
  "repeal.explain": "هذا القانون مسجّل على أنه نافذ، لكنه قد يكون ملغى. ولم تؤكد السلطة القانونية المركزية ذلك بعد.",
  "repeal.source": "تذكر الصفحة التي أُخذ منها هذا القانون أنه غير نافذ.",
  "repeal.by": "قد يكون ملغى بموجب:",
  "law.rank": "رتبة {n}",
  "law.issuing": "جهة الإصدار",
  "law.range": "نطاق السريان",
  "law.currentSuperseded": "الحالة الحالية / المستبدل به",
  "law.entities": "الجهات المنفّذة",
  "law.pit": "إعادة بناء عند نقطة زمنية (اعتباراً من {date})",
  "law.loadDate": "تحميل التاريخ",
  "law.timelineJumps": "قفزات زمنية:",
  "law.ribbon": "شريط حالة دورة الحياة",
  "law.articles": "المواد الموحّدة النافذة ({n})",
  "law.evaluated": "مقيَّمة في {date}",
  "law.noArticles": "لا مواد نافذة في {date} (الحالة في ذلك التاريخ: {status}).",
  "law.versionHistory": "سجل الإصدارات",
  "law.loadingVersions": "جارٍ تحميل إصدارات المادة…",
  "law.noVersions": "لا إصدارات تاريخية متاحة لهذه المادة.",
  "law.diffAr": "الفرق مقابل ن{n} (ع)",
  "law.diffEn": "الفرق مقابل ن{n} (إن)",
  "law.article": "المادة {n}",
  "law.by": "بواسطة {id}",
  "law.enactedBy": "أُصدرت بـ {id}",
  "law.hash": "تجزئة: {h}",
  "law.sha": "sha256: {h}",
  "law.chainVerified": "سلسلة WORM موثّقة",
  "law.chainUnverified": "السلسلة غير موثّقة",
  "law.timeline": "الخط الزمني للتدقيق ({n})",
  "law.eff": "سريان {date}",
  "law.acting": "فاعل: {id}",
  "law.actor": "فاعل: {id} · {prev} → {next}",
  "law.incoming": "علاقات واردة ({n})",
  "law.outgoing": "علاقات صادرة ({n})",
  "law.noneRecorded": "لا شيء مسجّل.",
  "law.arts": "مواد: {list}",
  "law.verifyTitle": "التحقق من استشهاد بهذا القانون",
  "law.verifying": "جارٍ التحقق…",
  "law.aligned": "متوافق.",
  "law.articleNum": "رقم المادة",
  "law.pinnedVersion": "الإصدار المقيَّد",
  "law.asOf": "اعتباراً من",
  "law.verifyBtn": "تحقق من الاستشهاد",
  "law.articlePh": "المادة (اختياري)",
  "law.pinnedPh": "إصدار مقيَّد (اختياري)",
  "law.todaySuffix": "{date} (اليوم)",

  "search.title": "مختبر البحث",
  "search.subtitle": "اختبار البحث الهجين الزمني (استشهاد دقيق + بحث ثنائي اللغة + متجهات) ومقارنة التواريخ",
  "search.queryPh": "مثال: إعفاء ضريبي، القانون 18/2021 م.14، tax exemption",
  "search.compareAsOfB": "مقارنة اعتباراً من (ب)",
  "search.domainsPh": "مفصولة بفواصل: استثمار، ضرائب",
  "search.entityPh": "مثال: ministry_of_economy",
  "search.running": "جارٍ تشغيل البحث الهجين الزمني…",
  "search.dateA": "التاريخ أ ({date})",
  "search.dateB": "التاريخ ب ({date})",
  "search.results": "نتائج البحث",
  "search.noHits": "لا مواد مطابقة نافذة في هذا التاريخ.",
  "search.notPresent": "غير موجود / غير نافذ في التاريخ الآخر",
  "search.differs": "يختلف في التاريخ الآخر (ن{v} · {status})",
  "search.queryLabel": "الاستعلام (ع / إن / استشهاد)",
  "search.asOfDate": "تاريخ الاعتبار",
  "search.domains": "المجالات",
  "search.entityId": "معرّف الجهة",
  "search.limit": "الحد",
  "search.instrumentFilter": "تصفية الأداة (اختياري)",
  "search.compareDates": "مقارنة تاريخين جنباً إلى جنب",
  "search.includeInactive": "تضمين غير النافذ / الملغى",
  "search.run": "تشغيل البحث",

  "entities.title": "الجهات وقائمة مراقبة الأثر",
  "entities.subtitle": "مراقبة القوانين والمراسيم الوطنية المؤثرة على كل جهة والتحقق من مرتكزات القرارات الإدارية (الوحدة ب)",
  "entities.loading": "جارٍ تحميل نظرة الجهة…",
  "entities.entityPh": "أدخل معرّف الجهة…",
  "entities.known": "جهات معروفة",
  "entities.orEnter": "أو أدخل معرّف الجهة",
  "entities.load": "تحميل الجهة",
  "entities.noEvents": "لا أحداث مسجّلة لهذه الجهة.",
  "entities.col.lawId": "معرّف القانون",
  "entities.col.number": "الرقم",
  "entities.col.title": "العنوان",
  "entities.col.instrument": "الأداة",
  "entities.col.status": "الحالة",
  "entities.col.articles": "المواد",
  "entities.col.seq": "تسلسل",
  "entities.col.effective": "السريان",
  "entities.col.event": "الحدث",
  "entities.col.law": "القانون",
  "entities.col.article": "المادة",
  "entities.col.reason": "السبب",
  "entities.notChecked": "غير مفحوص",
  "entities.needsReview": "يحتاج مراجعة قانونية",
  "entities.aligned": "متوافق",
  "entities.superiorLaw": "معرّف القانون الأعلى",
  "entities.articleNum": "رقم المادة",
  "entities.pinnedVer": "إصدار مقيَّد",
  "entities.artOptionalPh": "14 (اختياري)",
  "entities.decreeIdPh": "مثال: MOE-DEC-1",
  "entities.decreeTitlePh": "عنوان القرار الوزاري",
  "entities.needAnchor": "أضف مرتكزاً قانونياً واحداً على الأقل (law_id)",
  "entities.saved": "تم حفظ القرار المراقب {id}",
  "entities.impactFailed": "فشل فحص الأثر لـ {id}: {detail}",
  "entities.adminDecreeId": "معرّف القرار الإداري",
  "entities.decreeTitle": "العنوان",
  "entities.addAnchor": "+ إضافة مرتكز",
  "entities.saveDecree": "حفظ القرار الإداري",
  "entities.watchlistTitle": "قائمة مراقبة قرارات الوحدة ب ({entity})",
  "entities.watchlistHint": "مخزّنة في localStorage بالمتصفح · تُعاد فحصها تلقائياً عبر POST /v1/laws/check-impacts عند التغييرات",
  "entities.checkNow": "فحص الأثر الآن",
  "entities.noDecrees": "لا قرارات إدارية مراقبة لـ {entity}.",
  "entities.col.anchor": "المرتكز",
  "entities.col.impact": "الأثر",
  "entities.col.review": "مراجعة؟",
  "entities.col.currentVer": "الإصدار الحالي",
  "entities.col.affecting": "القانون المؤثر",
  "entities.col.changeDate": "تاريخ التغيير",
  "entities.col.detail": "التفصيل",
  "entities.anchors": "مرتكزات: {list}",
  "entities.lawsFor": "القوانين والمراسيم الوطنية لـ {entity} ({n})",
  "entities.recentEvents": "أحداث دورة حياة الجهة الأخيرة ({n})",

  "admin.title": "وحدة السلطة القانونية المركزية",
  "admin.subtitle": "إصدار وتعديل وإلغاء وانتقال الأدوات الوطنية (مسار الكتابة مقصور على central_authority)",
  "admin.authorized": "مصرّح كـ {id} (central_authority). تُلحق التعديلات بسجل WORM بتجزئة SHA-256.",
  "admin.readOnly": "الهوية الحالية ({id}، المستوى={tier}) للقراءة فقط. استخدم مفتاح central_authority في الشريط العلوي للكتابة (الإرسال الآن يعيد HTTP 401/403).",
  "admin.submitting": "جارٍ إرسال {label}…",
  "admin.committed": "تم اعتماد {label} عند تسلسل السجل #{seq}",
  "admin.committedToast": "تم اعتماد {label} ({id})",
  "admin.tab.enact": "1. إصدار قانون / مرسوم",
  "admin.tab.amend": "2. تعديل مادة",
  "admin.tab.repeal": "3. إلغاء مادة",
  "admin.tab.transition": "4. انتقال دورة الحياة",
  "admin.enactLabel": "إصدار قانون",
  "admin.amendLabel": "تعديل مادة",
  "admin.repealLabel": "إلغاء مادة",
  "admin.transitionLabel": "انتقال ({act})",
  "admin.lawId": "معرّف القانون *",
  "admin.lawNumber": "رقم القانون *",
  "admin.titleAr": "العنوان عربي *",
  "admin.titleEn": "العنوان إنجليزي",
  "admin.year": "السنة *",
  "admin.instrument": "نوع الأداة *",
  "admin.issuer": "جهة الإصدار *",
  "admin.effFrom": "ساري من *",
  "admin.initStatus": "الحالة الابتدائية",
  "admin.domains": "المجالات (CSV)",
  "admin.entities": "الجهات المنفّذة (CSV)",
  "admin.clearance": "مستوى التصريح",
  "admin.supersedes": "يحل محل معرّف قانون",
  "admin.aliases": "أسماء بديلة (CSV)",
  "admin.reason": "السبب",
  "admin.summaryAr": "ملخص عربي",
  "admin.summaryEn": "ملخص إنجليزي",
  "admin.initialArticles": "المواد الابتدائية",
  "admin.addArticle": "+ إضافة مادة",
  "admin.articleNum": "رقم المادة",
  "admin.textAr": "النص عربي",
  "admin.textEn": "النص إنجليزي",
  "admin.submitEnact": "اعتماد الإصدار",
  "admin.targetLaw": "معرّف القانون المستهدف *",
  "admin.articleStar": "رقم المادة *",
  "admin.amendingLaw": "معرّف قانون التعديل *",
  "admin.amendingInst": "أداة التعديل *",
  "admin.effDate": "تاريخ السريان *",
  "admin.amendNote": "ملاحظة التعديل",
  "admin.newTextAr": "النص الجديد عربي *",
  "admin.newTextEn": "النص الجديد إنجليزي",
  "admin.submitAmend": "اعتماد التعديل",
  "admin.repealingLaw": "معرّف قانون الإلغاء *",
  "admin.repealingInst": "أداة الإلغاء *",
  "admin.submitRepeal": "اعتماد إلغاء المادة",
  "admin.action": "الإجراء *",
  "admin.actingLaw": "معرّف القانون الفاعل",
  "admin.actingInst": "الأداة الفاعلة",
  "admin.effTo": "ساري إلى (إيقاف)",
  "admin.executeTransition": "تنفيذ الانتقال",
  "admin.reasonDefault": "نشر الجريدة الرسمية",
  "admin.issuerDefault": "مجلس الشعب",
  "admin.clearance10": "10 (عام)",
  "admin.clearance20": "20 (شبه حكومي مقيّد)",
  "admin.clearance30": "30 (داخلي حكومي)",

  "toast.watchlistReview": "⚠ {n} قرارات إدارية مراقبة تحتاج مراجعة قانونية",
  "toast.changeEvent": "{label}: {law}{art} — الجهات: {entities}",
  "toast.entitiesNone": "لا يوجد",
};

const CATALOGS = { en: EN, ar: AR };

let currentLocale = "en";

function detectLocale() {
  const rawPath = window.location.pathname || "";
  const path = rawPath.replace(/\/+$/, "") || "/";
  if (path.endsWith("/dashboard/ar") || path.includes("/dashboard/ar/")) {
    return "ar";
  }
  const params = new URLSearchParams(window.location.search || "");
  const q = (params.get("lang") || "").toLowerCase();
  if (q === "ar" || q === "en") return q;
  // English entry points always force EN (ignore stale localStorage from /ar/).
  if (
    path === "/dashboard" ||
    path.endsWith("/dashboard/index.html") ||
    rawPath === "/dashboard/" ||
    path.endsWith("/dashboard")
  ) {
    return "en";
  }
  try {
    const stored = (localStorage.getItem(STORAGE_KEY) || "").toLowerCase();
    if (stored === "ar" || stored === "en") return stored;
  } catch {
    // ignore
  }
  return "en";
}

export function getLocale() {
  return currentLocale;
}

export function isRtl() {
  return currentLocale === "ar";
}

export function t(key, vars = null) {
  const catalog = CATALOGS[currentLocale] || EN;
  let text = catalog[key] ?? EN[key] ?? key;
  if (vars && typeof vars === "object") {
    for (const [k, v] of Object.entries(vars)) {
      text = text.replaceAll(`{${k}}`, String(v ?? ""));
    }
  }
  return text;
}

export function instrumentLabel(type) {
  const key = String(type || "").toLowerCase();
  const map = currentLocale === "ar" ? INSTRUMENT_AR : INSTRUMENT_EN;
  return map[key] || String(type || "").replaceAll("_", " ");
}

export function statusLabel(status) {
  const key = String(status || "unknown").toLowerCase();
  const map = currentLocale === "ar" ? STATUS_AR : STATUS_EN;
  return map[key] || key;
}

export function impactLabel(status) {
  const key = String(status || "not_found").toLowerCase();
  const map = currentLocale === "ar" ? IMPACT_AR : IMPACT_EN;
  return map[key] || key.replaceAll("_", " ");
}

export function eventLabel(eventType) {
  const key = String(eventType || "").toLowerCase();
  const map = currentLocale === "ar" ? EVENT_AR : EVENT_EN;
  return map[key] || key;
}

export const EVENT_LABELS = new Proxy(
  {},
  {
    get(_target, prop) {
      if (prop === Symbol.toStringTag) return "EVENT_LABELS";
      return eventLabel(prop);
    },
    ownKeys() {
      return Object.keys(EVENT_EN);
    },
    getOwnPropertyDescriptor(_t, prop) {
      if (prop in EVENT_EN) {
        return { configurable: true, enumerable: true, value: eventLabel(prop) };
      }
      return undefined;
    },
  }
);

export function preferTitle(row) {
  if (!row) return "";
  if (currentLocale === "ar") {
    return row.title_ar || row.title_en || "";
  }
  return row.title_en || row.title_ar || "";
}

export function applyDocumentLocale() {
  const html = document.documentElement;
  html.lang = currentLocale === "ar" ? "ar" : "en";
  html.dir = currentLocale === "ar" ? "rtl" : "ltr";
  document.title = t("doc.title");
  document.body?.classList.toggle("locale-ar", currentLocale === "ar");
  document.body?.classList.toggle("locale-en", currentLocale === "en");
}

export function applyShellStrings() {
  for (const node of document.querySelectorAll("[data-i18n]")) {
    const key = node.getAttribute("data-i18n");
    if (key) node.textContent = t(key);
  }
  for (const node of document.querySelectorAll("[data-i18n-placeholder]")) {
    const key = node.getAttribute("data-i18n-placeholder");
    if (key) node.setAttribute("placeholder", t(key));
  }
  for (const node of document.querySelectorAll("[data-i18n-aria]")) {
    const key = node.getAttribute("data-i18n-aria");
    if (key) node.setAttribute("aria-label", t(key));
  }
  for (const node of document.querySelectorAll("[data-i18n-title]")) {
    const key = node.getAttribute("data-i18n-title");
    if (key) node.setAttribute("title", t(key));
  }
}

export function localeEntryPath(locale) {
  const hash = window.location.hash || "#/overview";
  if (locale === "ar") {
    return `/dashboard/ar/${hash}`;
  }
  return `/dashboard/${hash}`;
}

export function wireLanguageSwitcher() {
  const btn = document.getElementById("lang-switch-btn");
  if (!btn) return;
  btn.textContent = currentLocale === "ar" ? t("lang.switchToEn") : t("lang.switchToAr");
  btn.setAttribute("aria-label", t("lang.label"));
  btn.onclick = () => {
    const next = currentLocale === "ar" ? "en" : "ar";
    try {
      localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // ignore
    }
    window.location.assign(localeEntryPath(next));
  };
}

export function initI18n() {
  currentLocale = detectLocale();
  try {
    localStorage.setItem(STORAGE_KEY, currentLocale);
  } catch {
    // ignore
  }
  applyDocumentLocale();
  applyShellStrings();
  wireLanguageSwitcher();
  return currentLocale;
}
