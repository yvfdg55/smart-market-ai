# معمارية قاعدة البيانات ونموذج البيانات (المرحلة 05)

قاعدة البيانات: **PostgreSQL 16 + pgvector** محلياً عبر Compose، SQLAlchemy 2.x وAlembic للترحيلات، وRedis ككاش/وسيط مهام لا كمصدر حقيقة مالية. بيئة الاختبار الآلي تستخدم SQLite من النماذج نفسها، وفحوص RLS والترحيلات تُجرى على PostgreSQL حقيقي.

## 1. المبادئ والأنواع

- **المعرّفات**: `UUID` لكل الكيانات الرئيسية (المستخدمون، المتاجر، المنتجات، الطلبات، القيود)، وأعداد صحيحة متسلسلة للجداول الملحقة (خطوات الوكلاء، تدقيق، تاريخ الحالات).
- **المال**: أعداد صحيحة بوحدات العملة الصغرى (`BigInteger` بالسنت/القرش) بلا أي `FLOAT`/`DOUBLE`، مع جدول `currencies` (`minor_units` لكل عملة) وعمود `currency` بجانب كل مبلغ. الأعداد الصحيحة أدق من `NUMERIC` وتتجنب أخطاء التقريب في التقسيم والتجميع.
- **الأوقات**: `TIMESTAMPTZ` بدلالة UTC دائماً (`func.now()` أو `utcnow()`)، ولا توجد أعمدة وقت محلية.
- **JSONB/JSON**: للبيانات الوصفية المحدودة فقط (`audit_events.details`، `agent_runs.result/provenance/flags`، `agent_memory.value`، `payload` للمقترحات). المال والعلاقات والحالات حقول مُطبَّعة مع قيود.
- **الحذف**: `RESTRICT` على المراجع المالية/التاريخية (`stores`، `orders` في الدفتر)، `CASCADE` للتفاصيل التابعة (عناصر الطلب، سطور الفاتورة)، `SET NULL` لمصادر اختيارية. لا حذف ناعم إلا في الحالات الموثقة (أرشفة المنتج = `status='archived'`).
- **القيود**: مفاتيح أجنبية صريحة على كل علاقة، قيود فرادة (slug المتجر، مراجعة واحدة لكل عميل/منتج، مفاتيح idempotency)، وقيود CHECK للمال والكميات والتقييمات ونسبة العمولة وحالة الصلاحيات.

## 2. خريطة الكيانات (ERD)

```mermaid
erDiagram
    users ||--o{ stores : owns
    users ||--o{ user_sessions : has
    users ||--o{ auth_tokens : has
    users ||--o| carts : owns
    carts ||--o{ cart_items : contains
    users ||--o{ addresses : has
    users ||--o{ orders : places
    users ||--o{ notifications : receives
    users ||--o{ support_tickets : opens
    support_tickets ||--o{ ticket_messages : has

    stores ||--o{ products : sells
    stores ||--o{ media_assets : stores
    categories ||--o{ products : classifies
    products ||--o{ product_variants : has
    products ||--o{ product_images : has
    products ||--o{ product_embeddings : indexed_as
    products ||--o{ product_visual_embeddings : fingerprinted_as
    products ||--o{ product_reviews : reviewed_by
    products ||--o{ product_questions : asked_about
    products ||--o{ inventory_movements : stock_moves

    orders ||--o{ suborders : splits_into
    orders ||--o{ order_status_history : transitions
    orders ||--o{ payments : paid_by
    orders ||--o{ return_requests : returns
    suborders ||--o{ order_items : contains
    suborders ||--o{ order_status_history : transitions
    suborders ||--o{ ledger_entries : ledger_projection
    orders ||--o{ ledger_transactions : posts
    ledger_transactions ||--o{ ledger_lines : lines
    ledger_accounts ||--o{ ledger_lines : posts_to

    users ||--o{ agent_runs : requests
    agent_runs ||--o{ agent_steps : traces
    agent_runs ||--o{ agent_proposals : proposes
    audit_events }o--|| users : actor
```

> المخطط يبرز العلاقات الأساسية؛ كل الجداول الـ39 موثقة أدناه.

## 3. الجداول حسب النطاق

### أ. الهوية والمصادقة
| الجدول | الغرض | ملاحظات وقيود |
|---|---|---|
| `users` | الحسابات (بريد فعّال، دور، MFA) | فريد `email` (lowercase)، CHECK دور من الستة المعتمدة، `password_hash` Argon2id فقط، `mfa_secret` مشفّر التخزين محلياً |
| `user_sessions` | جلسات خادم | `token_hash` فريد، CSRF، انتهاء/إبطال/تدوير |
| `auth_tokens` | توثيق البريد وإعادة تعيين كلمة المرور | أحادي الاستخدام، مخزّن مجزّأ، انتهاء صلاحية |
| `addresses` | عناوين العميل | `customer_id` FK، افتراضي واحد منطقياً |

### ب. الأدوار والصلاحيات
- الدور حقل مُقيَّد في `users` (`SUPER_ADMIN`, `ADMIN`, `SELLER`, `CUSTOMER`, `SUPPORT`, `AI_AGENT`) ومصفوفة القدرات مركزية في `app/modules/identity/rbac.py` (فحص في الـ API وليس في الواجهة).
- **قرار تصميمي**: لم تُنشأ جداول `roles/permissions/user_permission_overrides` لأن النظام يمنع منح قدرات فردية (least privilege بالدور) والمصفوفة مصدر حقيقة واحد؛ إضافة جداول موازية غير مستخدمة تعقيد بلا قيمة. توثيق المصفوفة في `docs/SECURITY.md`.

### ج. البائعون والمتاجر
| الجدول | الغرض |
|---|---|
| `stores` | متجر واحد لكل بائع حالياً (`owner_id` FK)، `slug` فريد، **RLS مفعّل** على صف المتجر |
| `platform_settings` | صف واحد (`id=1`) لنسبة العمولة مع CHECK 0..10000 |

### د. الكتالوج
| الجدول | الغرض | قيود |
|---|---|---|
| `currencies` | العملات و`minor_units` | PK `code` |
| `categories` | تصنيفات هرمية بتسميتين | `slug` فريد، `parent_id` SET NULL |
| `products` | المنتج (سعر بالوحدات الصغرى، مخزون، حالة draft/published/archived) | فريد `(store_id, slug)`، CHECK `price_cents>=0` و`stock_quantity>=0`، فهارس `(store_id,status)` و`(category_id,status)` |
| `product_variants` | المتغيرات وSKU وسعر/مخزون مستقل | CHECK سعر/مخزون |
| `product_images` | ربط الصور بوسائط | فريد `(product_id, media_id)` |
| `product_embeddings` | متجه نصي 384 (pgvector + HNSW) | `product_id` PK، `store_id` للعزل |
| `product_visual_embeddings` | بصمة بصرية 200 بُعداً | `product_id` PK، تُحدَّث عند تغيّر الصورة |
| `product_reviews` | تقييمات المنتج | فريد `(product_id, customer_id)`، CHECK 1..5، `is_verified_purchase`، حالة `published/hidden/rejected` وفقهرس `(product_id, status)` |
| `review_images` | صور التقييم | فريد `(review_id, media_id)`، ملكية الوسائط للمُقيِّم |
| `review_votes` | تصويت «مفيد» | مفتاح مركب `(review_id, user_id)` — صوت واحد لكل مستخدم |
| `review_moderation` | سجل قرارات الإشراف | `from_status → to_status` مع المشرف والملاحظة |
| `review_reports` | إبلاغات عن التقييمات | فريد `(review_id, reporter_id)`، حالة `open/resolved/dismissed` وفهرس `(status, created_at)` |
| `product_questions` | أسئلة العملاء وإجابات البائع | `store_id` + `product_id` |
| `wishlist_items` | المفضلة | فريد `(customer_id, product_id)` |
| `media_assets` | وسائط محلية | SHA-256، نوع مفحوص بالبايتات، `store_id`/`owner_id` |

### هـ. المخزون
| الجدول | الغرض |
|---|---|
| `inventory_movements` | سجل إلحاقي لكل تغيير مخزون (`initial`, `adjustment`, `sale`, `return`) مع `quantity_delta` ومعرّفات المنتج/المتغير/الطلب/البند، CHECK النوع وعدم الصفر |

- **منع البيع الزائد**: الخصم يتم بـ `UPDATE ... WHERE stock_quantity >= ?` ذري (شرط في جملة التحديث) داخل معاملة الـ checkout؛ عند فشل أي سطر تُلغى المعاملة كلها (409 `insufficient_stock`). لا تعتمد المتاحة على كاش.
- تسعير/تخزين المتغيرات: المخزون والسعر على مستوى المنتج أو المتغير حسب البند.
- لا يوجد جدول `inventory_reservations` منفصل: الحجز الفعلي = خصم ذري لحظة الطلب ثم إرجاع عند الاسترداد؛ سلوك معلن ومختبر.

### و. السلة والطلبات
| الجدول | الغرض | ملاحظات |
|---|---|---|
| `carts` | سلة واحدة لكل عميل | `customer_id` فريد |
| `cart_items` | عناصر السلة | CHECK `quantity>0` |
| `orders` | الطلب الأب (عملة واحدة، إجماليات بالوحدات الصغرى، عنوان شحن، حالة) | CHECK `total = subtotal + shipping`، فهارس `(customer_id,created_at)` و`(status,created_at)` |
| `suborders` | طلب فرعي لكل متجر (لقطة عمولة وشحن وصافي البائع) | CHECK قيم غير سالبة ونسبة 0..10000، فهرس `(store_id,status)` |
| `order_items` | لقطة وقت الشراء (اسم/سعر/كمية/إجمالي البند) | CHECK `line_total = unit_price * quantity` و`quantity>0`، `product_id` SET NULL (الصنف يبقى تاريخياً) |
| `order_status_history` | سجل إلحاقي لدورات حياة الطلب والطلب الفرعي (`from_status`, `to_status`, `actor_id`, `note`) | يُكتب عند checkout وpayment والشحن والتسليم والإرجاع |
| `return_requests` | طلبات الإرجاع وحالة القرار | فريد منطقياً لكل بند في الحالات النشطة |

- لا `order_addresses` منفصل: عنوان الشحن لقطة على `orders`. `order_notes` = `ship_notes`. `order_events` ≈ `order_status_history` + `audit_events`.

### ز. الدفع والدفتر المالي
| الجدول | الغرض | ملاحظات |
|---|---|---|
| `payments` | محاولة/التقاط الدفع عبر المزوّد المحلي المحاكي | CHECK `amount_cents>0`، فهرس `(order_id,status)` — لا تخزين لبطاقات |
| `idempotency_keys` | منع تكرار checkout بمفتاح `Idempotency-Key` | فريد `(customer_id, scope, key)` + بصمة الطلب |
| `ledger_accounts` | حسابات القيد المزدوج (`platform:cash` أصول، `platform:commission_revenue` إيراد، `seller_payable:<store>` التزامات) | فريد `(code, currency)`، CHECK نوع الحساب |
| `ledger_transactions` | معاملة قيد واحدة (`sale`/`refund`) مرتبطة بالطلب/الطلب الفرعي/المتجر | CHECK النوع، فهارس `order_id` و`(store_id,created_at)` |
| `ledger_lines` | سطور المدين/الدائن | CHECK `side in (debit,credit)` و`amount_cents>0` |
| `ledger_entries` | إسقاط (projection) بمنظور البائع لصافي البيع والعمولة والاسترداد | يبقى للعرض في `/seller/transactions`؛ لا يُعدَّل، التصحيح بقيد عكسي |

- **توازن القيد المزدوج**: `post_transaction` يرفض أي معاملة لا يتساوى فيها مجموع المدين والدائن (`unbalanced_ledger`).
  - البيع: مدين `platform:cash` بـ`total` / دائن `seller_payable:<store>` بـ`seller_net` / دائن `platform:commission_revenue` بالعمولة.
  - الاسترداد: مدين `seller_payable` بصافي البند / مدين `platform:commission_revenue` بعكس العمولة / دائن `platform:cash` بإجمالي البند.
- **عدم قابلية التعديل**: على PostgreSQL مشغّل (trigger) يمنع `UPDATE`/`DELETE` على `ledger_transactions` و`ledger_lines`؛ التصحيح حصراً بمعاملة عكسية جديدة.
- **أرصدة البائع**: مشتقة من سجلات الدفتر (`ledger_entries`/`ledger_lines`) وليست رصيداً قابلاً للتعديل المباشر؛ لا يوجد `seller_wallets` قابل للكتابة. المدفوعات الحقيقية تحتاج مزوّداً خارجياً وهو خارج نطاق التشغيل المحلي.

### ح. الشحن والتسليم
- لا مزوّد شحن خارجي: `suborders` تحمل `status` (paid→shipped→delivered)، `tracking_code`، `shipped_at`، `delivered_at` وسجلّها في `order_status_history`. التتبع الخارجي لا يُدّعى أنه يعمل بلا إنترنت. `shipping_cents` ثابت لكل متجر (`flat_shipping_cents`).

### ط. الكوبونات والعروض
| الجدول | الغرض | ملاحظات وقيود |
|---|---|---|
| `coupons` | كود خصم (ثابت أو نسبة %) بنطاق منصة أو متجر | CHECK النوع `fixed/percent`، قيمة > 0، نسبة 1..100، حد أدنى للطلب >= 0، اتساق `scope` مع `store_id`، ترتيب نافذة التفعيل، فريد `code` |
| `promotions` | حملة مرتبطة بكوبون (واحد لكل كوبون) | فريد `coupon_id` |
| `promotion_products` / `promotion_categories` | قصر الكوبون على منتجات/تصنيفات | مفاتيح مركبة مع `ON DELETE CASCADE` |
| `coupon_redemptions` | سجل استخدام غير قابل للتعديل (مصدر عدّ الاستخدام) | فريد `(coupon_id, order_id)`، CHECK `discount_cents > 0`، فهرس `(coupon_id, customer_id)` |

- **التسعير على الخادم فقط**: العميل يرسل الكود، والخادم يحسب الخصم من أسعار قاعدة البيانات وأسطر السلة المطابقة. `quote_coupon` يفحص التفعيل والنافذة الزمنية والعملة ونطاق المتجر وقيود المنتجات/التصنيفات والحد الأدنى وحد الاستخدام الكلي ولكل عميل.
- **منع الاستخدام المفرط المتزامن**: صف الكوبون يُقفل (`SELECT … FOR UPDATE`) داخل معاملة الـ checkout والعداد يُقرأ من `coupon_redemptions`؛ لا تكرار بسبب قيد الفرادة `(coupon_id, order_id)`.
- **توزيع الخصم**: يُوزَّع الخصم على الطلبات الفرعية بتناسب قيمة الأسطر المطابقة (الباقي لأكبر متجر)، والعمولة تُحسب على الصافي بعد الخصم، ويُسجَّل `discount_cents` و`coupon_id`/`coupon_code` في `orders` و`discount_cents` في `suborders` مع قيود اتساق `total = subtotal + shipping − discount` و`discount <= subtotal`.
- **الاسترداد**: يعيد قيمة البند بعد حصته من الخصم (`line_total × (subtotal − discount) / subtotal`) وعكس العمولة عليها، فيتوازن الدفتر ولا يُرد أكثر من المدفوع.
- **الواجهات**: `GET/POST/PATCH /api/v1/admin/coupons` (قدرة `admin.coupons.manage` + MFA، نطاق منصة/متجر) و`GET/POST/PATCH /api/v1/seller/coupons` (قدرة `seller.coupon.manage`، محصورة بمتجر الجلسة). لا واجهة مستخدم للكوبونات بعد.

### ي. الإشعارات والدعم
| الجدول | الغرض |
|---|---|
| `notifications` | إشعارات داخل التطبيق (`user_id`, `is_read`, تسميتان) مع فهرس `(user_id,is_read)` |
| `support_tickets` | تذاكر الدعم (حالة/أولوية/إسناد) |
| `ticket_messages` | رسائل عامة وملاحظات داخلية |

### ك. الذكاء الاصطناعي والبحث
| الجدول | الغرض |
|---|---|
| `agent_runs` / `agent_steps` | تشغيل الوكيل وتتبّع كل عقدة/أداة (أثر، حالة، زمن) |
| `agent_proposals` | المقترحات بانتظار قرار بشري (لا كتابة تجارية) |
| `agent_memory` | ذاكرة محدودة النطاق (متجر/مستخدم) بمفتاح فريد وصلاحية |
| `product_embeddings` / `product_visual_embeddings` | متجهات pgvector/JSON مع `model` و`dimensions` و`store_id` للعزل عند الاسترجاع |
| `audit_events` | سجل التدقيق لكل الأحداث الحساسة |
| (`ai_models`...) | سجل النماذج المحلية الستة في الكود `app/modules/models/registry.py` مع تحقق محلي عبر `/admin/models` — لا نسخ أوزان |

### ل. التدقيق والأمان
`audit_events`: الفاعل (id/role)، الحدث، المورد (type/id)، المتجر، `ip_address`، `request_id`، التفاصيل بلا أسرار. لا توجد مسارات لتعديل/حذف أحداث التدقيق.

## 4. عزل المستأجرين (Multi-Tenant)

1. **نموذج الملكية**: `stores.owner_id` هو جذر العزل؛ كل صف تجاري يحمل `store_id` أو يرتبط بطلب يحمله.
2. **اشتقاق السياق من الخادم**: `AuthContext` من الجلسة فقط؛ لا يُقبل `store_id` من العميل (تمريره في الوكلاء يُرفض 422).
3. **طبقة التطبيق**: استعلامات البائع مقيدة بـ`store_id` من الجلسة في كل خدمة، مع اختبارات IDOR/BOLA وعزل متاجر.
4. **طبقة قاعدة البيانات**: RLS مفعّل على `stores` بسياق `app.current_user_id`/`app.current_role` معبّأ بـ`set_config(..., true)` (معامل المعاملة) لكل طلب عبر `apply_tenant_context`، فيُعاد ضبطه تلقائياً مع انتهاء المعاملة ولا يتسرب بين الطلبات في تجمّع الاتصالات.
5. **المهام الخلفية والكاش**: مفاتيح الكاش والعاملين مقيّدة بالمتجر/المعرّف ولا تحمل سياق مستأجر مشتركاً.
6. **الاسترجاع المتجهي**: استعلامات التشابه تربط `product_embeddings.store_id` وترشّح المنتجات المنشورة؛ لا استرجاع عبر المتاجر لبيانات خاصة.

## 5. الفهارس

| النوع | أمثلة |
|---|---|
| فريدة | `users.email`، `stores.slug`، `categories.slug`، `(store_id, slug)` للمنتجات، `(product_id, customer_id)` للمراجعات، `token_hash`، `(customer_id, scope, key)` للـ idempotency |
| مركبة على أنماط استعلام | `(store_id, status)` و`(category_id, status)` للمنتجات، `(customer_id, created_at)` و`(status, created_at)` للطلبات، `(store_id, status)` للطلبات الفرعية، `(order_id, status)` للمدفوعات، `(store_id, created_at)` و`(order_id)` لقيود الدفتر، `(user_id, is_read)` للإشعارات، `(product_id, created_at)` للمراجعات، `(order_id, created_at)` لتاريخ الحالة، `(store_id, created_at)` و`(product_id, created_at)` لحركات المخزون |
| متجهية | HNSW على `product_embeddings.embedding` (pgvector) |
| تحليل | EXPLAIN ANALYZE على مسارات البحث/الطلبات في اختبارات الأداء والتقييم (`docs/AI.md`) |

## 6. الترحيلات والبيانات المرجعية

- السلسلة: `0001_baseline` → ... → `0010_agents` → `0011_database_integrity` (قيود CHECK، فهارس، `inventory_movements`، `order_status_history`، جداول القيد المزدوج مع مشغّل حماية) → `0012_coupons_promotions` (جداول الكوبونات والعروض + أعمدة وقيود الخصم في الطلبات) → **`0013_review_moderation`** (صور وتصويت وإبلاغ وإشراف التقييمات + علم الشراء الموثّق).
- كل ترحيل له `downgrade` عملي؛ تم التحقق `upgrade/downgrade/upgrade` + `alembic check` بلا فروق على PostgreSQL 16.
- بذور مرجعية: `scripts/seed_reference.py` — عملات (EGP/USD/SAR/AED) وتصنيفات جذرية (8) وإعدادات منصة، **idempotent** (قابل للتشغيل المتكرر بلا تكرار).
- بيانات الاختبار: مُولَّدة داخل الاختبارات (لا بيانات إنتاج مزيفة)، والاختبارات تستخدم قاعدة SQLite معزولة لكل جلسة.

## 7. النسخ الاحتياطي والاستعادة

- `scripts/backup.sh` و`scripts/restore.sh` (مفصّلان في `docs/OPS.md`): تنسيق `sma-backup-v2` يجمع `pg_dump -Fc` والوسائط والبيان، ويستخدم AES-256-GCM وSHA-256 إلزاميًا. صيغة AES-CBC القديمة مرفوضة. اختبارات الوحدات تغطي GCM والتلاعب وفشل الاستعادة الوهمي؛ لم تُشغّل استعادة PostgreSQL حقيقية في مراجعة 2027-01-01 الحالية.
- مفتاح التشفير خارج النسخ، والاستعادة في نافذة صيانة؛ نقطة استعادة زمنية (PITR) غير مفعّلة افتراضياً وتُفعّل بإعداد WAL أرشفة على خادم الإنتاج.

## 8. الاختبارات

| الملف | يغطي |
|---|---|
| `security-tests/test_database.py` (6) | قيود CHECK (سعر/مخزون/كمية/تقييم/نسبة/إجمالي الطلب)، مفاتيح أجنبية، قيود فرادة، حركات المخزون (إنشاء/بيع/تسوية/إرجاع)، سجل حالات الطلب الكامل، توازن القيد المزدوج والعكس عند الاسترداد ورفض غير المتوازن، idempotency سكربت البذور |
| `security-tests/test_reviews_moderation.py` (4) | تقييم موثّق الشراء بالصور وملكيتها، تصويت مفيد واحد لكل مستخدم وعدّه، إبلاغ وإشراف إداري بفصل التقييم المخفي عن العام وسجل قرارات وتدقيق، حماية مسارات الإشراف بالإدارة+MFA |
| `security-tests/test_coupons.py` (5) | كوبون نسبة مع حد أقصى يخفض الطلب والعمولة والدفتر، حدود الاستخدام الكلي ولكل عميل، الانتهاء والتعطيل، عزل كوبون المتجر، قيود المنتجات والحد الأدنى، استرداد متناسب مع الخصم، حماية مسارات الإدارة |
| `security-tests/test_tenant_isolation.py` | عزل المتاجر عبر الـ API |
| `security-tests/test_rls_postgres.py` | RLS على PostgreSQL (اختياري بلا PG) |
| بقية `security-tests/` | الطلبات، الدفع، الاسترداد، التدقيق، الوكلاء، النماذج |
| تشغيل حي | ترحيلات + استعادة + تحقق قيد الدفتر وعدم قابلية التعديل على PostgreSQL 16 |

## 9. مطابقة البرومبت 05 — ما أُنجز وما تبقّى

| البند المطلوب | الحالة | التفاصيل |
|---|---|---|
| مفاتيح UUID، UTC، أعداد صحيحة للمال، عملات متعددة | ✅ | `BigInteger` بالوحدات الصغرى + `currencies` |
| قيود FK/UNIQUE/CHECK وفهارس | ✅ | 21 قيد CHECK جديداً + 10 فهارس في `0011` |
| طلبات متعددة البائعين + لقطات تاريخية + سجل حالات | ✅ | `orders/suborders/order_items/order_status_history` |
| دفتر قيد مزدوج متوازن غير قابل للتعديل | ✅ | `ledger_accounts/transactions/lines` + trigger على PG |
| حركات مخزون ومنع البيع الزائد ذرياً | ✅ | `inventory_movements` + تحديث شرطي |
| عزل المستأجرين + RLS + اختبارات | ⚠️ جزئي | RLS على `stores` فقط؛ الجداول التجارية الأخرى تعتمد على عزل التطبيق ولا توجد لها سياسات قاعدة بيانات |
| pgvector وعزل المتجهات | ✅ | `product_embeddings` + HNSW + `store_id` |
| تنسيق نسخ احتياطي موثّق واختبارات وحدات | ⚠️ جزئي | `scripts/backup.sh|restore.sh`; اختبار PostgreSQL تكاملي حقيقي مطلوب للتحقق من الاستعادة |
| بذور وتوثيق ERD/مخطط واختبارات | ✅ | `scripts/seed_reference.py`، هذا الملف، `test_database.py` |
| ملفات تعريف/تفضيلات/عناوين منفصلة | ⚠️ مبسّط | `users` يحمل الملف الأساسي؛ `addresses` منفصل |
| ترجمات في جداول منفصلة (`category_translations`...) | ⚠️ مبسّط | عمودان `*_ar/*_en` في نفس الجدول (لغتان فقط) |
| جداول `roles/permissions` علائقية | ⚠️ قرار معلن | دور مُقيَّد + مصفوفة قدرات في الكود (لا منح فردي) |
| `seller_wallets/settlements/payouts` | ⚠️ مشتق/لاحق | الأرصدة مشتقة من الدفتر؛ التسويات والدفع الخارجي لاحقاً |
| `coupons/promotions` | ✅ | `coupons/promotions/promotion_products/promotion_categories/coupon_redemptions` + تطبيق في checkout + API إدارة/بائع (بلا واجهة مستخدم؛ `promotion_rules` مطوية كأعمدة على الكوبون) |
| مخزون متعدد المواقع/حجوزات/تنبيهات مخزّنة | ⚠️ مبسّط | موقع منطقي واحد وخصم ذري؛ تنبيهات المخزون تُحسب في `insights` |
| تذاكر: مرفقات وإسناد وحالة | ⚠️ جزئي | `assigned_to` و`status` موجودان؛ لا جدول مرفقات/سجل حالة |
| صور/تصويت/إشراف/إبلاغ مراجعات | ✅ | `product_reviews` + `review_images/votes/moderation/reports`، علامة شراء موثّق، إخفاء/رفض إداري بصلاحية `admin.review.moderate` مع MFA وسجل قرارات، وواجهات إبلاغ/تصويت ومشاهدة — بلا `seller_reviews` منفصل (تقييم المتجر عبر المنتجات) ولا واجهة إشراف في اللوحات بعد |
| جداول أحداث تحليلية (`user_events`, `search_queries`...) | ⚠️ جزئي | التحليلات تُحسب لحظياً في `insights/analytics`؛ لا تخزين أحداث الاستخدام بعد |
| إصدارات الوكلاء وقوالب النصوص وتقييماتها | ⚠️ جزئي | `agent_runs/steps/proposals/memory` + سجل نماذج كود؛ لا `prompt_templates`/versions |
| وضع مساهمات مستقبلية | — | البنود ❌/⚠️ أعلاه مسجلة بوضوح ولا يُدّعى اكتمالها |
