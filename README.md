# Smart Market AI

Multi-vendor marketplace with a fully local AI and ML stack. Self-hosted, offline after setup, no external services at run time.

**الحالة: المراحل 0 و1 و2 مكتملة، والمرحلة 3 جارية (أساس الواجهة + واجهة المشتري + لوحة البائع + لوحة الإدارة).** راجع `docs/SECURITY.md`.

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

بعد ذلك يعمل كل شيء بلا إنترنت: الصور محلية، لا CDN ولا API خارجي.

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
| `SMA_ALLOWED_HOSTS` | قائمة JSON لمصادر المضيف المسموحة |

## Phase 0 acceptance

- [x] هيكل المستودع + تكوين Compose (db, cache, migrate, api, gateway, prometheus, grafana)
- [x] FastAPI Modular Monolith: config / db / أخطاء موحّدة / رؤوس أمان / request id / metrics
- [x] Alembic: `0001_baseline` (pgvector + `audit_events`)، تحقق على PostgreSQL 16 محلياً
- [x] دور تشغيل بلا صلاحيات إنشاء ولا superuser (متحقق عملياً)
- [x] `security-tests/` + `docs/SECURITY.md`
- [x] اختبار «صفر اتصال خارجي» (فحص ثابت + حجب sockets أثناء الطلب)
- [x] `docker-compose config` صالح + `nginx -t` ناجح + `pip-audit`: لا ثغرات معروفة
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
npm test                     # اختبارات الوحدة (i18n والتنسيق)
npm run typecheck
```

- `src/app/(customer)/customer/*` — واجهة المشتري: الرئيسية، المنتجات مع بحث وتصنيف، تفاصيل المنتج (صور، متغيرات، إضافة للسلة والمفضلة، تقييمات وكتابة تقييم)، السلة، إتمام الشراء، الطلبات وتفاصيلها (دفع، تأكيد استلام، إرجاع)، الإشعارات، المفضلة، العناوين، الدعم.
- `src/app/(seller)/seller/*` — لوحة البائع: النظرة العامة وإنشاء المتجر، المنتجات (إضافة ونشر/مسودة)، الطلبات (شحن وقرارات الإرجاع)، المعاملات.
- `src/app/(support)/support/*` — لوحة الدعم: كل التذاكر وتفاصيلها، رد عام، ملاحظة داخلية، تصعيد وإغلاق وتعيين.
- `src/app/(customer)/customer/support/*` — دعم العميل: فتح تذكرة ومتابعتها والرد عليها.
- `src/app/(admin)/admin/*` — لوحة الإدارة: النظرة العامة، المستخدمون، المتاجر، التصنيفات (إضافة)، الطلبات، سجل التدقيق؛ مع تنبيه واضح إن لم يكن التحقق الثنائي مفعّلاً.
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
- [ ] الصفحات المتبقية: الملف الشخصي، أسئلة العملاء، تحليلات البائع، إدارة النماذج/الأمان في الإدارة
- [ ] واجهات الذكاء الاصطناعي (المرحلة 6 من الخطة، تحتاج وكلاء الـ API)
- [ ] اختبارات المكوّنات والوصول والاتجاهين وe2e

## Next phases

المرحلة 3 تكتمل بباقي الواجهات أعلاه، ثم المرحلة 4 (البحث الدلالي والتوصيات) وهكذا حسب خطة البناء.
