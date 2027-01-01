# Smart Market AI

Multi-vendor marketplace with a local deterministic AI/ML stack. The core app can be self-hosted; production payments require a separately configured gateway, and the included mail sink is local-only.

**الحالة: المراحل 0–4 مغلقة، والمرحلة 5 منجزة في الـ API (تنبؤ، تنبيهات مخزون، تسعير مقترح، إشارات احتيال — قراءة فقط).** راجع `docs/SECURITY.md` و`docs/AI.md` و`docs/INSIGHTS.md`.

## Repository layout

```
smart-market-ai/
├── services/api/       FastAPI — Marketplace Backend (Modular Monolith)
│   ├── app/core/       config, db, errors, middleware
│   ├── app/modules/    health, audit (المزيد من الوحدات في المراحل التالية)
│   ├── alembic/        migrations
│   └── tests/          unit + integration tests
├── security-tests/     اختبارات الأدوار والعزل والأمان المستقلة
├── infra/
│   ├── compose/        docker-compose.yml + postgres init (roles)
│   ├── nginx/          gateway (ports 8080, local only)
│   ├── prometheus/     scrape config
│   └── grafana/        datasource provisioning
├── docs/               SECURITY.md
├── conftest.py         pytest bootstrap مشترك
└── pytest.ini          pythonpath + testpaths
```

## Setup (مرة واحدة، مع إنترنت)

```bash
cp .env.example .env          # غيّر كل القيم
docker compose -f infra/compose/docker-compose.yml up -d --build
```

ما يُنشأ: `db` (pgvector) مع أدوار `smart_market_migrator` (يملك المخطط) و`smart_market_app` (قراءة/كتابة صفوف فقط)، `migrate` (يشغّل `alembic upgrade head` ثم ينتهي)، `api`، `gateway` على `127.0.0.1:8080`، و`prometheus` و`grafana` على `127.0.0.1:3000`.

بعد الإعداد يمكن تشغيل الوظائف المحلية بلا CDN أو API للذكاء الاصطناعي؛ الدفع الإنتاجي يتطلب خدمة بوابة توافق عقد المشروع، والبريد المرفق محلي فقط.

### تحقق سريع

```bash
curl -s http://127.0.0.1:8080/health
curl -s http://127.0.0.1:8080/api/v1/health/ready
```

## Local development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r services/api/requirements-dev.txt

# اختبارات كاملة (وحدة + أمان) من جذر المستودع
pytest

# التشغيل محلياً بلا Docker (يحتاج Postgres وRedis على الجهاز)
export SMA_DATABASE_URL="postgresql+asyncpg://smart_market_app:PASSWORD@127.0.0.1:5432/smart_market"
export SMA_MIGRATION_DATABASE_URL="postgresql+asyncpg://smart_market_migrator:PASSWORD@127.0.0.1:5432/smart_market"
export SMA_REDIS_URL="redis://127.0.0.1:6379/0"
cd services/api && alembic upgrade head
uvicorn app.main:app --reload
```

## Configuration

كل الإعدادات من البيئة بالبادئة `SMA_` (أو `.env` محلي غير متعقَّب):

| المتغير | الوصف |
|---|---|
| `SMA_ENVIRONMENT` | `development` / `test` / `production` — في production تُعطَّل `/docs` و`/openapi.json` |
| `SMA_DATABASE_URL` | اتصال دور التشغيل (غير superuser) |
| `SMA_MIGRATION_DATABASE_URL` | اتصال دور الترحيل — يُستخدم في Alembic فقط عند وجوده |
| `SMA_REDIS_URL` | اتصال الكاش؛ فراغه يعطّل التحقق من الكاش |
| `SMA_ALLOWED_HOSTS` | قائمة JSON للمضيفين؛ في Compose يجب أن تتضمن `api` للاتصال الداخلي |
| `SMA_SECRET_KEY` | سر خاص عشوائي لا يقل عن 32 محرفًا؛ مطلوب في الإنتاج ولا يُرفع إلى GitHub |
| `SMA_FIELD_ENCRYPTION_KEY` | مفتاح hex خاص من 32 بايت لتشفير أسرار MFA؛ مطلوب في الإنتاج ويجب حفظ نسخة احتياطية آمنة منه |
| `SMA_MEDIA_ROOT` | مسار الوسائط المرفوعة؛ Compose يربطه بمجلد دائم |
| `SMA_MAIL_DIR` | مجلد صندوق البريد المحلي (رسائل التحقق وإعادة التعيين كملفات `.eml`؛ لا مزوّد بريد خارجي) |
| `SMA_WORKER_BROKER_URL` | وسيط Celery (RabbitMQ في Compose، أو Redis محلياً؛ افتراضياً `redis://127.0.0.1:6379/1`) |
| `SMA_WORKER_RESULT_BACKEND` | مخزن نتائج المهام (Redis في Compose) |

ولإنشاء مفتاح تشفير جديد محليًا: `python -c 'import secrets; print(secrets.token_hex(32))'`. لا تغيّر المفتاح بعد تشفير البيانات؛ فقدانه يمنع فك أسرار MFA، ويجب حفظه خارج المستودع مع نسخة احتياطية محمية. ترحيل `0014_encrypt_mfa_secrets` يحوّل الأسرار الموجودة إلى AES-256-GCM، والرجوع إلى الترحيل السابق يعيدها إلى النص الصريح حتى تبقى النسخة البرمجية القديمة متوافقة.

## Phase 0 acceptance

- [x] هيكل المستودع + تكوين Compose (db, cache, rabbitmq, migrate, api, worker, gateway, prometheus, grafana)
- [x] FastAPI Modular Monolith: config / db / أخطاء موحّدة / رؤوس أمان / request id / metrics
- [x] Alembic: `0001_baseline` (pgvector + `audit_events`)، تحقق على PostgreSQL 16 محلياً
- [x] دور تشغيل بلا صلاحيات إنشاء ولا superuser (متحقق عملياً)
- [x] `security-tests/` + `docs/SECURITY.md`
- [x] اختبار «صفر اتصال خارجي» (فحص ثابت + حجب sockets أثناء الطلب)
- [x] `docker-compose config` صالح + `nginx -t` ناجح (نتائج تاريخية)؛ فحص Python الحالي يرصد CVE-2026-137940 في Pillow 13.0.0 دون إصدار إصلاح معروف وقت التدقيق — راجع `docs/SECURITY-REPORT.md`
- [ ] تشغيل `docker compose up` على جهاز فيه Docker (لم يتوفر daemon في بيئة التنفيذ)

## Phase 1 acceptance

- [x] تسجيل ودخول وخروج وجلسات بالخادم (كوكي HttpOnly + رمز CSRF لكل جلسة)
- [x] Argon2id وكلمات مرور قوية، وحدّ محاولات الدخول (429)
- [x] TOTP وMFA إلزامي لأدوار الإدارة والدعم (`mfa_required`)
- [x] RBAC/ABAC بالأدوار الستة ومصفوفة قدرات واحدة للرفض الافتراضي
- [x] سياق مستأجر من الجلسة + RLS على `stores` (متحقق على PostgreSQL)
- [x] سجل تدقيق لأحداث الدخول والتغيير، ورفع ملفات آمن بفحص المحتوى
- [x] 45 اختباراً ناجحاً، منها عزل الأدوار والجلسات ورفع الملفات

## Phase 2 acceptance

- [x] تصنيفات (احتياط للغة العربية والإنجليزية) وإدارة الإدارة لها
- [x] منتجات ومتغيرات وصور مرتبطة بوسائط يملكها البائع، مع نشر/مسودة/أرشفة
- [x] كتالوج عام للقراءة (المنشور فقط) وسلة مشتري مع تحقق من المخزون
- [x] طلب واحد يتفرع إلى suborders لكل متجر، بعمولة 5% قابلة للضبط وحدّ شحن لكل متجر
- [x] دفع بمزوّد محلي محاكٍ عبر بروتوكول `PaymentProvider` (قابل للاستبدال بمزوّد حقيقي)
- [x] دفتر قيود (sale / commission / refund / commission_reversal) للمعاملات والعمولات
- [x] شحن من البائع وتسليم يؤكده المشتري، وإرجاع واسترداد يعيد المخزون ويعكس العمولة
- [x] إشعارات محلية لكل مستخدم، وجدول عملات مضاف فيه الجنيه المصري كعملة افتراضية

## Frontend (`apps/web`)

تطبيق Next.js 16 (App Router) بواجهة عربية RTL (افتراضية) وإنجليزية LTR، بلا أي أصل خارجي: خطوط النظام، أيقونات نصية، وكل الطلبات إلى الـ API المحلي من جهة الخادم.

```bash
cd apps/web
npm ci
cp .env.example .env.local   # API_BASE_URL=http://127.0.0.1:8000 محلياً
npm run dev                  # http://127.0.0.1:3000
npm run build && npm start   # نسخة إنتاجية محلية
npm test                     # اختبارات الوحدة والمكونات (i18n والتنسيق والمكونات المشتركة)
npm run typecheck
npm run test:e2e             # رحلات المتصفح (Playwright) + فحوص axe للوصول
```

اختبارات المتصفح تحتاج API والواجهة يعملان، وتقرأ `E2E_BASE_URL` (افتراضياً `http://127.0.0.1:3000`) و`E2E_API_URL` (افتراضياً `http://127.0.0.1:8001`). اختبارا الإدارة والدعم يحتاجان حسابين بدوريهما بلا تحقق ثنائي بعد (`E2E_ADMIN_EMAIL` و`E2E_SUPPORT_EMAIL`)، ويُفعّلان التحقق عبر الـ API ثم يدخلان من المتصفح؛ أو يُمرَّر السر عبر `E2E_ADMIN_TOTP_SECRET`/`E2E_SUPPORT_TOTP_SECRET`. لتجنب حدّ المحاولات المحلي شغّل الـ API محلياً بـ `SMA_LOGIN_RATE_LIMIT_ATTEMPTS=200` عند تكرار الرحلة.

- `src/app/(customer)/customer/*` — واجهة المشتري: الرئيسية مع شريط «مقترح لك» من `/ai/recommendations`، المنتجات مع بحث دلالي/كلمات/هجين وترتيب (relevance/price_asc/price_desc/newest) وبطاقة البحث البصري برفع صورة، تفاصيل المنتج (صور، متغيرات، إضافة للسلة والمفضلة، تقييمات وكتابة تقييم، أسئلة العملاء وإجابات البائع)، السلة، إتمام الشراء، الطلبات وتفاصيلها (دفع، تأكيد استلام، إرجاع)، الإشعارات، المفضلة، العناوين، التصنيفات، تقييماتي، الملف الشخصي (الاسم والهاتف)، إعدادات الحساب (كلمة المرور والجلسات)، الدعم.
- `src/app/(seller)/seller/*` — لوحة البائع: النظرة العامة وإنشاء المتجر، ملف المتجر (تعديل الاسم والوصف)، المنتجات (إضافة ونشر/مسودة)، الطلبات وتفاصيل الطلب (شحن)، المعاملات، تحليلات المبيعات (إجمالي/عمولة/صافي، سلسلة يومية، أفضل المنتجات)، الرؤى الذكية (`/seller/insights`: توقع الطلب، تنبيهات المخزون، مقترحات التسعير مع أسبابها)، الوكلاء الأذكياء (`/seller/agents`: تشغيل وكيل، تتبّع الخطوات، مقترحات بانتظار موافقة بشرية)، أسئلة العملاء والرد عليها، المخزون، تقييمات المتجر، الإشعارات.
- `src/app/(support)/support/*` — لوحة الدعم: كل التذاكر وتفاصيلها، رد عام، ملاحظة داخلية، تصعيد وإغلاق وتعيين.
- `src/app/(customer)/customer/support/*` — دعم العميل: فتح تذكرة ومتابعتها والرد عليها.
- `src/app/(admin)/admin/*` — لوحة الإدارة: النظرة العامة، المستخدمون، المتاجر، التصنيفات (إضافة)، الطلبات، الاستردادات، العمولات، التقارير والتحليلات، المراقبة الأمنية، إشارات الاحتيال (`/admin/fraud`: درجات المخاطرة بأسبابها، تشغيل وكيل الاحتيال ومراجعة مقترحاته، بلا حظر تلقائي)، مراجعة المنتجات، إعدادات النظام (نسبة العمولة للمشرف العام)، سجل التدقيق؛ مع تنبيه واضح إن لم يكن التحقق الثنائي مفعّلاً.
- `src/app/(auth)/login|register` — الدخول والتسجيل (بما فيه خطوة رمز التحقق الثنائي).
- الجلسة: كوكي HttpOnly يُنسخ على الخادم فقط؛ لا رمز ولا سرّ في المتصفح؛ الإجراءات كلها Server Actions تحمل رمز CSRF من `/auth/me`.

### Phase 3 — المنجز والمتبقي

- [x] الأساس: Next.js + TypeScript + Tailwind v4 برموز تصميم، لغتان واتجاهان، تنسيق عملة وتواريخ محلي
- [x] مكوّنات مشتركة (بطاقة، زر، شارة، جدول، حقل، حالة فارغة، خطأ) ودعم RTL/LTR
- [x] عميل API من جهة الخادم مع توحيد الأخطاء، وحمايات مسارات حسب القدرة (والحد الحقيقي في الـ API)
- [x] واجهة المشتري ولوحة البائع ولوحة الإدارة كما فوق
- [x] بناء إنتاجي ناجح (`next build`) و7 اختبارات وحدة، وفحص `npm audit`: صفر ثغرات
- [x] لوحة الدعم: وحدة تذاكر في الـ API (تذكرة، رسائل، ملاحظات داخلية، تصعيد/إغلاق/تعيين) ولوحة الدعم وصفحة دعم العميل
- [x] المفضلة والعناوين والتقييمات (وحدات API + صفحات)
- [x] الملف الشخصي وإعدادات الحساب (تعديل الاسم والهاتف عبر `PATCH /auth/me`، تغيير كلمة المرور، الجلسات وإبطالها)
- [x] أسئلة العملاء: وحدة `questions` (ترحيل `0006_profile_questions`، صلاحيتا `question.ask`/`question.answer`) — سؤال العميل عام القراءة بعد الإجابة، والبائع يرد على أسئلة متجره فقط
- [x] تحليلات البائع: `GET /seller/analytics` (إجماليات، سلسلة يومية، أفضل المنتجات) محصورة بمتجره
- [x] الاستردادات للإدارة: `GET /admin/refunds` وصفحة `/admin/refunds`
- [x] تقارير الإدارة (`GET /admin/reports` وصلاحية `admin.analytics.read`)، المراقبة الأمنية (`GET /admin/security`)، صفحة العمولات (`/admin/commissions`)
- [x] تفاصيل الطلب للبائع (`GET /seller/suborders/{id}` وصفحة `/seller/orders/[id]`)، صفحتا التصنيفات وتقييماتي للعميل (`GET /reviews/mine`)
- [x] مراجعة المنتجات للإدارة (`GET/PATCH /admin/products` بصلاحية `admin.product.moderate`)، إعدادات النظام (`GET/PATCH /admin/settings` وتعديل نسبة العمولة للمشرف العام فقط، ترحيل `0007_platform_settings`)، وصفحات البائع: المخزون وتقييمات المتجر (`GET /seller/reviews`) والإشعارات
- [x] اختبارات المكوّنات (16 vitest: i18n، تنسيق، المكونات المشتركة، مساعدات الذكاء) ومتصفح Playwright (13 اختباراً): رحلة المشتري كاملة من التسجيل للدفع والتقييم والسؤال والملف مع البحث الدلالي والتوصيات والبحث البصري، رحلة البائع من إنشاء المتجر للنشر والتحليلات والرؤى الذكية والوكلاء، دخول الإدارة والدعم بـ MFA ولوحة الاحتيال، منع كل دور من مسارات غيره، فحوص axe للوصول (صفر مخالفات خطيرة)، وفحص اتجاه RTL/LTR حسب اللغة
- [x] واجهات الذكاء الاصطناعي (المرحلة 6 من خطة الواجهة): بحث دلالي/هجين مع الترتيب ودرجة الصلة، شريط توصيات «مقترح لك»، بحث بصري برفع صورة عبر وسيط خادمي، صفحة رؤى البائع (تنبؤ/مخزون/تسعير)، صفحة وكلاء البائع مع تتبّع التنفيذ وقرار الموافقة/الرفض على المقترحات، ولوحة إشارات الاحتيال + وكيل الاحتيال للإدارة
- [x] إدارة النماذج المحلية: `GET /admin/models` و`POST /admin/models/{id}/verify` وصفحة `/admin/models` بزر تحقق لكل نموذج (6 نماذج محلية موصوفة)

## Phase 4 — الذكاء الأول (جارٍ)

- [x] تضمين نصي محلي حتمي 384 بُعداً (`hash-ngram-384-v1`) بلا أوزان ولا شبكة، وواجهة قابلة للاستبدال بنموذج محلي
- [x] تخزين المتجهات في pgvector (`product_embeddings` + فهرس HNSW، الترحيل `0008_product_embeddings`) مع مسار SQLite للاختبارات
- [x] فهرسة تلقائية عند إنشاء/تعديل/نشر/أرشفة المنتج ومن مراجعة الإدارة، وحذف المتجه لكل منتج غير منشور
- [x] `GET /search/products` بأوضاع semantic / keyword / hybrid، و`GET /catalog/products/{id}/similar`
- [x] `GET /ai/recommendations` (إشارات العميل ثم أكثر المنتجات مبيعاً) و`POST /ai/index/rebuild` للإدارة (`admin.ai.manage`)
- [x] تقييم مقابل خط الأساس (`app.modules.ai.evaluate`): precision@3 من 0.500 إلى 1.000 وMRR من 0.487 إلى 0.958، وتفاصيل في `docs/AI.md`
- [x] 4 اختبارات عزل في `security-tests/test_semantic_search.py` (لا مسودات ولا منتجات مؤرشفة في النتائج، لا متجه لها، التوصيات محصورة بإشارات العميل وصلاحياته)
- [x] الترشيح التعاوني item-item من سلات الطلبات المدفوعة ومزجه (`strategy=hybrid` بوزن 0.2 محتوى / 0.8 تعاوني)، و`strategy` قابل للاختيار على `/ai/recommendations`
- [x] ترتيب نتائج البحث (`sort=relevance|price_asc|price_desc|newest`) وتقييم التوصيات مقابل خط الأساس في `docs/AI.md` (hit@3: 0.472 للأكثر مبيعاً مقابل 0.722 للمزج)
- [x] اختباران إضافيان للتعاون بين العملاء والترتيب (إجمالي 6 في `test_semantic_search.py`)
- [x] تقوية الهوية من البرومبت 04: توثيق البريد (`POST /auth/email/verify` و`/email/verify/request` مع صندوق بريد محلي)، إعادة تعيين كلمة المرور (`POST /auth/password/reset/request` و`/reset/confirm`، رموز مجزّأة تستخدم مرة واحدة وإبطال كل الجلسات)، تعليق الحساب (`PATCH /admin/users/{id}/status` مع إبطال الجلسات ومنع المشرف من تعليق حساب مميز)، ومنع تكرار الطلب بمفتاح `Idempotency-Key` على `POST /orders/checkout` (ترحيل `0009_auth_recovery_idempotency`)
- [x] عامل خلفي Celery مع RabbitMQ في Compose وRedis محلياً: مهام فهرسة منتج/إعادة الفهرسة وتنظيف الرموز ومفاتيح التكرار (`app/workers/`)، إعادة محاولات بتباعد متزايد وحدود وقت و`acks_late` وطوابير `indexing`/`maintenance` وجدولة beat، مع `background=true` على `POST /ai/index/rebuild` و503 واضحة إن غاب العامل (ترحيل لا يحتاجه، 5 اختبارات في `test_worker_tasks.py`)
- [x] قياس أداء محلي (`app.modules.ai.benchmark`): 2000 منتج، تضمين 10,821 نصاً/ثانية، ترتيب الاستعلام p50 = 29.06ms وp95 = 31.23ms (مسار بايثون/SQLite؛ على PostgreSQL يستخدم pgvector HNSW)
- [x] فحص حي لعامل Celery فعلي مع وسيط Redis: تنفيذ `reindex` و`cleanup` واستدعاء `background=true` من الـ API

## Phase 5 — الذكاء التشغيلي

- [x] تنبؤ المبيعات: `GET /seller/forecast` (دمج يوم الأسبوع مع متوسط 7 أيام؛ خط أساس ثابت للمقارنة) مع خطورة نفاد المخزون لكل منتج
- [x] تنبيهات المخزون: `GET /seller/inventory-alerts` (نفاد، خطر نفاد، مخزون ميت، تكدّس) مع كميات إعادة طلب مقترحة
- [x] التسعير المقترح: `GET /seller/pricing-suggestions` بوسيط سوق الفئة والزخم والتغطية وحد ±15% — بلا تعديل تلقائي
- [x] إشارات الاحتيال: `GET /admin/fraud-signals` (`admin.fraud.read` + MFA) بأوزان وأسباب ودرجة، بلا حظر أو إلغاء تلقائي
- [x] كل الاستجابات قراءة فقط، مقيّدة بمتجر الجلسة/الإدارة، ومختبرة عزلًا في `security-tests/test_insights.py` (4 اختبارات)
- [x] تقييم كل ميزة مقابل خط أساس في `docs/INSIGHTS.md` (تنبؤ MAPE من 14.28% إلى 8.37%، احتيال F1 من 0.218 إلى 0.651)
- [x] واجهات المستخدم للرؤى والمقترحات: `/seller/insights`، `/seller/agents`، `/admin/fraud` (انظر قسم تكامل الذكاء في الواجهة)

## Phase 6 — الوكلاء (مكتمل في الـ API)

- [x] مشغّل مخطط حالة محلي على نمط LangGraph (`app/modules/agents/graph.py`: عقد، حواف شرطية، حد تكرار، نقاط تفتيش) بلا أي تبعية خارجية
- [x] الوكلاء العشرة بسياسة تصريحية (`policies.py`): كل وكيل بقدرة محددة ونطاق (عام/عميل/متجر/إدارة/دعم) وقائمة أدوات مسموحة ومقترحات مسموحة
- [x] سجل أدوات مُتحقق منه (`tools.py`): مدخلات pydantic بـ `extra=forbid`، `store_id` من جلسة الخادم فقط، 20 فعلاً ممنوعاً عالمياً (تحويل أموال، استرداد، إلغاء، تعليق مستخدم، تغيير صلاحية/إعداد أمني، كتابة سعر/مخزون مباشرة، تنفيذ أمر أو استعلام حر)
- [x] سجل تنفيذ: `agent_runs` و`agent_steps` (عقدة/أداة/أثر/حالة/زمن) + تدقيق `agent.run`، وكل مقترح في `agent_proposals` ينتظر قراراً بشرياً مسجلاً (ودور `AI_AGENT` ممنوع من القرار)
- [x] مقاومة حقن التوجيه (`guard.py`): حدود `<untrusted-data>`، تطهير النصوص، 11 نمط كشف عربي/إنجليزي، علم `injection_detected` مع مصادر الحجر — والمخطط حتمي فلا ينتج الحقن كتابة
- [x] ذاكرة محدودة النطاق (متجر للبائع/مستخدم للعميل) وبحث بصري محلي (`POST /ai/visual-search`، بصمة 200 بُعداً، المنتجات المنشورة فقط، بلا حفظ لصورة الاستعلام)
- [x] مسارات `/ai/agents/*` مع صلاحيات وأدوار (`customer_support` لأدوار الدعم فقط، `fraud_detection` بإدارة+MFA) وحد معدل مستقل
- [x] تقييم (`app.modules.agents.evaluate`): دقة التوجيه 1.0 مقابل 0.1176 لخط الأساس، F1 لكشف الحقن 1.0 مقابل 0.6667، صفر تعرض لأفعال ممنوعة — تفاصيل في `docs/AGENTS.md`
- [x] ترحيل `0010_agents` و13 اختبار عزل/أمان جديداً في `security-tests/test_agents.py`

## Phase 7 — الإغلاق التشغيلي

- [x] سجلات JSON منظّمة لكل طلب مع `request_id` وحقول `event/method/route/status/duration_ms` وتنقيح الحقول الحسّاسة (`app/core/logging.py`، `SMA_LOG_LEVEL` و`SMA_LOG_FORMAT`)
- [x] مراقبة: `/metrics` لمقاييس Prometheus + تهيئة Grafana المحلية، وفحوص `/health` و`/api/v1/health/ready`، وتدقيق شامل للأحداث الحساسة
- [x] نسخ احتياطي مشفّر AES-256-CBC/PBKDF2-SHA256 مع SHA-256 وmanifest: `scripts/backup.sh`، واستعادة `scripts/restore.sh` مُختبرة حيّاً على PostgreSQL 16 (أعداد مطابقة + وسائط + رفض مفتاح خاطئ)
- [x] تشغيل بلا إنترنت: `docs/OFFLINE.md`، قائمة الصور `infra/compose/images.txt` (9 صور مُنزَّلة محلياً)، `scripts/prefetch_images.sh` (pull/save)، و`scripts/offline_check.py` → 0 عنوان خارجي في 189 ملفاً
- [x] إدارة النماذج المحلية: وحدة `app/modules/models` بستة نماذج موصوفة، `GET /admin/models` و`POST /admin/models/{id}/verify` (فحص ذاتي + تقييم محلي + تدقيق `admin.model.verify`)، وصفحة `/admin/models` بقائمة التحقق
- [x] تقرير الأمان النهائي `docs/SECURITY-REPORT.md` (خريطة ASVS 5.0 L2، الأدلة، القيود المتبقية، قائمة تحقق النشر) و`docs/OPS.md` (تشغيل/مراقبة/نسخ/استكشاف أخطاء)
- [x] اختبارات جديدة في `security-tests/test_ops.py` (تسجيل منظّم وتنقيح، سجل النماذج وصلاحياته وتحقق النماذج الستة) — الإجمالي 102 pytest ناجح + 2 متخطيان و16 vitest و13 Playwright

## مرحلة قاعدة البيانات — البرومبت 05

- [x] مراجعة الفجوات مقابل 39 جدولاً قائماً وتوثيق كامل في `docs/DATABASE.md` (ERD بـ Mermaid، تعريف كل جدول وأعمدته وفهارسه وقيوده، استراتيجية عزل المستأجرين، تصميم الدفتر المالي، مطابقة بنود البرومبت 05)
- [x] ترحيل `0011_database_integrity`: 21 قيد CHECK (المال والكميات والتقييم ونسبة العمولة وتوافق إجمالي الطلب والبند وصحة دور المستخدم)، 10 فهارس مركبة على مسارات الاستعلام، والتحقق upgrade/downgrade/check على PostgreSQL 16
- [x] جدول `inventory_movements` وسجل حركات المخزون (إنشاء/بيع/تسوية/إرجاع) مربوط بالكتالوج والطلب والاسترداد، مع استمرار المنع الذري للبيع الزائد
- [x] جدول `order_status_history` وسجل إلحاقي لكل انتقال حالة للطلب والطلب الفرعي (checkout، دفع، شحن، تسليم، إرجاع)
- [x] دفتر قيد مزدوج كامل (`ledger_accounts`, `ledger_transactions`, `ledger_lines`): توازن إجباري للمدين والدائن، ترحيل مزدوج عند البيع وعكس عند الاسترداد، ومشغّل PostgreSQL يمنع تعديل/حذف السجلات المرحّلة (بقي `ledger_entries` كإسقاط بمنظور البائع)
- [x] `scripts/seed_reference.py` بذور مرجعية idempotent (4 عملات، 8 تصنيفات، إعدادات المنصة) مُتحقَّقة على SQLite وPostgreSQL
- [x] 6 اختبارات قاعدة بيانات جديدة في `security-tests/test_database.py` (قيود CHECK/FK/UNIQUE، حركات المخزون، سجل الحالات، توازن القيد المزدوج والعكس، رفض المعاملة غير المتوازنة، idempotency البذور) — الإجمالي 108 pytest ناجح + 2 متخطيان، وفحص حي على PostgreSQL 16 تحقق من توازن الدفتر ورفض تعديل السجلات والقيود
- [x] الكوبونات والعروض (ترحيل `0012_coupons_promotions`): 5 جداول + خصم محسوب على الخادم في checkout مع توزيع على الطلبات الفرعية والعمولة، حدود استخدام كلية/لكل عميل مقفلة بصف الكوبون، نطاق متجر/منصة وقيود منتجات/تصنيفات، استرداد متناسب مع الخصم، ومسارات `/admin/coupons` و`/seller/coupons` — 5 اختبارات في `security-tests/test_coupons.py` (الإجمالي 113 pytest ناجح + 2 متخطيان)
- [x] التقييمات الموسّعة (ترحيل `0013_review_moderation`): `review_images` و`review_votes` و`review_moderation` و`review_reports` + `is_verified_purchase` وحالة `published/hidden/rejected`، تصويت مفيد واحد لكل مستخدم، إبلاغ بمنع التكرار، إشراف إداري بصلاحية `admin.review.moderate` مع سجل قرارات وتدقيق، و4 اختبارات في `security-tests/test_reviews_moderation.py` (الإجمالي 117 pytest ناجح + 2 متخطيان)
- [ ] فجوات معلنة في قسم المطابقة بـ`docs/DATABASE.md`: أحداث تحليلية مخزّنة، مخزون متعدد المواقع وحجوزات، جداول RBAC علائقية، مرفقات تذاكر، `seller_reviews` منفصل — لم تُدّعَ كمكتملة

## الدمج المؤسسي وسلامة الأموال (integration/enterprise-merge)

- [x] مزود دفع HTTP حقيقي (`HttpPaymentProvider` عبر HTTPS) مع إعادة محاولة آمنة بمفتاح Idempotency مستقر، ومنع الدفع المتزامن/المكرر بقفل صف الطلب ومفتاح `payments.idempotency_key` الفريد؛ المحاكي المحلي للتطوير فقط ومرفوض في الإنتاج
- [x] حجز مخزون ذري عند الشراء (تحديث شرطي يمنع البيع الزائد) مع تحرير مرة واحدة عند الإلغاء/الفشل/الانتهاء، ومهمة انتهاء كل 5 دقائق (مهلة 30 دقيقة افتراضيًا)
- [x] استرداد حقيقي عبر المزود قبل أي قيد دفتري، مع سقف ضد المقبوض ودعم الاسترداد الجزئي والإرجاع الجزئي بالكمية، وحالة `refund_failed` قابلة لإعادة المحاولة بلا أثر مالي عند فشل المزود
- [x] ترحيل `0016_enterprise_money_safety` (جداول الحجوزات والاستردادات وحقول الدفع والإرجاع) مُتحقَّق على PostgreSQL 16 حقيقي، واختبارات RLS تعمل فعليًا بضبط `SMA_TEST_POSTGRES_URL`
- [x] أمان: عناوين IP موثوقة فقط من وكلاء معتمدين (`SMA_TRUSTED_PROXY_HOSTS`)، تدوير مفاتيح تشفير الحقول (`SMA_FIELD_ENCRYPTION_PREVIOUS_KEYS`)، وتحقق Pillow من الصور المرفوعة
- [x] 18 اختبار سلامة مالية جديدة (`security-tests/test_money_safety.py`) + 5 اختبارات واجهة لإجراءات الطلبات؛ CI في `.github/workflows/ci.yml` (pytest + ruff + PostgreSQL/RLS + فحص وبناء الواجهة)
- التفاصيل والعقد المتوقع لبوابة الدفع ومتطلبات الإنتاج: `docs/ENTERPRISE-MERGE.md`

## Next phases

لا مراحل تطوير متبقية في البرومبتات المُسلَّمة؛ المتبقي عملي تشغيلي: تشغيل `docker compose up -d --build` والتحقق النهائي على جهاز/خادم فيه Docker يسمح بالحاويات (الصور مُنزَّلة والملفات مُتحقَّق منها)، ثم استبدال النماذج الحتمية بأوزان محلية إن رُغب عبر سجل النماذج. الفجوات المعلنة أعلاه (الكوبونات وبعض جداول البرومبت 05 المبسّطة) تبقى مفتوحة إن أُريد توسيعها.

## حالة التحقق من Docker

ثُبّت Docker 29.1.3، وخادم `dockerd` يعمل بـ `--bridge=none --iptables=false`، و**نُزِّلت الصور التسع المطلوبة** (`pgvector/pgvector:pg16`, `redis:7-alpine`, `rabbitmq:3.12-management-alpine`, `nginx:1.27-alpine`, `prom/prometheus:v2.54.1`, `grafana/grafana:11.2.0`, `python:3.12-slim`, `node:22-alpine`). إنشاء الحاويات مرفوض من بيئة الساندبوكس (`runc create ... operation not permitted`)، لذلك `docker compose up -d --build` لم يُنفَّذ هنا، ويُتحقق منه على جهاز فيه Docker عامل؛ راجع `docs/OFFLINE.md`.
