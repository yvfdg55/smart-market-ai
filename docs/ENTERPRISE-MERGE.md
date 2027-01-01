# الدمج المؤسسي وسلامة الأموال (Money Safety)

هذه الوثيقة تصف ما نُفّذ على فرع `integration/enterprise-merge` لدمج أفضل
وظائف مشروع `ai-ecommerce-store` (Django + React منفصل) في الأساس المعتمد
`smart-market-ai` (FastAPI + Next.js)، وإصلاح الدفع والاسترداد والإرجاع
والمخزون والأمان. لم يُدمج كود Django؛ نُقلت الأنماط السلوكية فقط (حجز
المخزون، الاسترداد عبر المزود، مفاتيح عدم التكرار) وأُعيد تنفيذها داخل
بنية الأساس الحالية دون حذف أي وظيفة قائمة.

## 1. الدفع (Payments)

- **موائم HTTP عام، وليس تكاملًا مع مزوّد تجاري معيّن** (`services/api/app/modules/orders/payments.py`):
  `HttpPaymentProvider` يتصل بخدمة توافق عقد المشروع عبر HTTPS (`POST /charges`
  و`POST /refunds`) بمفتاح Bearer. مفتاح الدفع المستقر `order:{order_id}:capture`
  يُرسل في JSON ويُشتق خادميًا لكل الطلبات وإعادات المحاولة؛ مفاتيح العميل
  لا تغيّر مفتاح المزود، ومفتاح الاسترداد ثابت لكل عملية. لا توجد Webhooks أو
  معالجة SCA/3DS أو مصالحة غير متزامنة أو اعتماد/اختبار Sandbox لمزوّد تجاري.
  يعيد المحاولة
  حتى 3 مرات بتراجع أسي على أخطاء الشبكة و408/425/429/5xx فقط؛ الرفض الدائم
  (402) لا يُعاد أبدًا. المحاكي المحلي `LocalSimulatorProvider` مخصص للتطوير
  والاختبار فقط وترفضه إعدادات الإنتاج.
- **منع التزامن والتكرار**: `pay_order` يقفل صف الطلب (`SELECT ... FOR
  UPDATE`)، ويستخدم مفتاح المزود المستقر نفسه عند إعادة المحاولة، ويعالج
  تصادم مفتاح `payments.idempotency_key` الفريد عبر savepoint ثم يعيد تشغيل
  الدفعة القائمة (replay) بدل إنشاء دفعة ثانية. النتيجة: التقاط ناجح واحد
  فريد حتى مع طلبات متزامنة.
- **فشل الالتقاط آمن**: عند رفض المزود يبقى الطلب `pending_payment` وقابلًا
  لإعادة الدفع، ويبقى المخزون محجوزًا حتى انتهاء المهلة.
- **حراس إنتاج** (`app/core/config.py`): الإنتاج يرفض `local_simulator`،
  ويرفض بوابة غير `https://`، ويرفض غياب `SMA_PAYMENT_GATEWAY_API_KEY`.

عقد البوابة المتوقع:

| العملية | المسار | الترويسات | الجسم | الاستجابة المتوقعة |
|---|---|---|---|---|
| الالتقاط | `POST /charges` | `Authorization: Bearer …` | `{order_id, amount_cents, currency, idempotency_key}` | `{status: captured\|failed\|requires_action, charge_id, decline_code?}`؛ `charge_id` مطلوب عند `captured` |
| الاسترداد | `POST /refunds` | `Authorization: Bearer …` | `{charge_id, amount_cents, currency, idempotency_key}` | `{status: refunded\|failed, refund_id?, decline_code?}` |

## 2. حجز المخزون (Reservations)

- عند إتمام الشراء (`checkout`) تُحجز كل سطر ذريًا: تحديث شرطي
  `stock_quantity >= quantity` يمنع البيع الزائد (Overselling)، مع صف
  `stock_reservations` وحركة مخزون `reserve`.
- الدفع الناجح يستهلك الحجز (`sale`)؛ الإلغاء أو فشل الدفع أو الانتهاء
  يحرره **مرة واحدة فقط** (قفل صف + `released_at`/`consumed_at`) مع حركة
  `release`/`expire`.
- الطلبات غير المدفوعة تنتهي بعد `SMA_PAYMENT_RESERVATION_TTL_MINUTES`
  (افتراضي 30 دقيقة): مهمة Celery مجدولة كل 5 دقائق
  (`smart_market.maintenance.expire_reservations`) تحرر الحجوزات المستحقة
  وتُلغي الطلبات المعلقة. الدفع بعد الانتهاء مرفوض (`payment_expired`).

## 3. الاسترداد والإرجاع (Refunds & Returns)

- `orders/refunds.py`: كل استرداد له مفتاح فريد (`return:{id}` للإرجاع،
  و`manual:{payment}:{amount}:{seq}` للاسترداد اليدوي) وصف في جدول
  `refunds`. السقف يُحسب ضد المبلغ المقبوض مؤكدًا + المعلق، فلا يمكن
  استرداد أكثر مما قُبض. إعادة التشغيل بالمفتاح نفسه آمنة (idempotent).
- **قرار الإرجاع**: اعتماد الإرجاع ينفذ الاسترداد عبر المزود **قبل** أي قيد
  دفتري أو إعادة مخزون. فشل المزود يضع الإرجاع في حالة `refund_failed` بلا
  أي أثر مالي، وقابل لإعادة المحاولة من واجهة البائع. نجاح المزود فقط
  يُنشئ قيود الدفتر ويعيد المخزون ويحدّث `payment.refunded_cents`.
- **إرجاع جزئي**: `ReturnRequest.quantity` يحدد الوحدات المرجعة؛ المبلغ
  المسترد = قيمة الوحدات فقط (دون الشحن)، لذلك قد تبقى حالة الدفع
  `partially_refunded` حتى عند اكتمال إرجاع سطر كامل. هذا سلوك مقصود.
- منع التكرار: قفل صف + فحص الكمية المرتجعة سابقًا يمنع الإرجاع المكرر أو
  المتجاوز لكمية السطر (409).
- **استرداد مالي يدوي**: `POST /admin/orders/{order_id}/refund` بصلاحية
  `admin.refund.execute` (للأدوار ADMIN وSUPER_ADMIN فقط، مع اشتراط MFA
  للأدوار الإدارية)، مع تدقيق `refund.executed`.

## 4. الأمان

- **عناوين IP الموثوقة** (`app/core/client_ip.py`): ترويسات
  `X-Real-IP`/`X-Forwarded-For` تُحترم فقط إذا كان الـ peer ضمن
  `SMA_TRUSTED_PROXY_HOSTS`؛ تُستخدم في تحديد المعدل والتدقيق وتسجيل الدخول.
  بدون ضبطها تُستخدم عنوان الـ peer المباشر (منع انتحال IP).
- **تدوير مفاتيح التشفير**: `SMA_FIELD_ENCRYPTION_PREVIOUS_KEYS` (مفاتيح
  hex مفصولة بفواصل) تُجرَّب عند فك التشفير بعد المفتاح النشط؛ التشفير
  الجديد يتم دائمًا بالمفتاح النشط، و`needs_reencryption()` يكشف القيم
  القديمة لإعادة تشفيرها تدريجيًا.
- **رفع الملفات**: بعد فحص النوع من البايتات، تُتحقق الصور عبر Pillow
  `verify()` لرفض الصور الفاسدة وملفات Polyglot.
- بقية الضوابط القائمة كما هي موثقة في `docs/SECURITY.md`: MFA/TOTP
  للجلسات الإدارية، كوكيز HttpOnly + CSRF، حدود المعدل، صلاحيات RBAC،
  سجلات تدقيق، وRLS على PostgreSQL بأدوار منفصلة.

## 5. الترحيل والاختبارات

- الترحيل `0016_enterprise_money_safety` (down_revision `0015`): جداول
  `stock_reservations` و`refunds`، وحقول `payments.idempotency_key`
  (فريد) و`attempts` و`decline_code` و`refunded_cents`، و
  `orders.payment_expires_at`، و`return_requests.quantity` و
  `refund_amount_cents` مع قيود CHECK للحالات والكميات.
- الاختبارات الجديدة `security-tests/test_money_safety.py` (18 اختبارًا):
  دفع مكرر بمفتاح واحد، دفع متزامن بأربعة خيوط (التقاط فريد واحد)، فشل
  الالتقاط وإعادة الدفع، إلغاء يحرر المخزون مرة واحدة، منع البيع الزائد،
  استرداد إرجاع مرة واحدة مع إعادة تشغيل آمنة، إرجاع جزئي، فشل مزود
  الاسترداد بلا أثر مالي ثم نجاح إعادة المحاولة، رفض الإرجاع المكرر،
  استرداد يدوي جزئي مع السقف، انتهاء الحجز، رفض الدفع بعد الانتهاء،
  انتحال X-Real-IP، تدوير المفاتيح، رفض الصور الفاسدة، إعادة محاولة
  البوابة بالمفتاح نفسه، وعدم إعادة الرفض الدائم.
- اختبارات الواجهة: `apps/web/tests/order-actions.test.ts` تتحقق من استخدام
  مسار الدفع بمفتاح المزود الثابت المولّد خادميًا، و`quantity` للإرجاع ونداء الإلغاء.
- CI (`.github/workflows/ci.yml`): pytest + ruff على SQLite، وترحيل +
  اختبارات RLS على PostgreSQL حقيقي (pgvector)، وفحص أنواع واختبارات
  وبناء الواجهة.

## 6. متطلبات التشغيل الإنتاجي

1. بوابة دفع حقيقية متوافقة مع العقد أعلاه، مع `SMA_PAYMENT_PROVIDER=http_gateway`
   و`SMA_PAYMENT_GATEWAY_BASE_URL=https://…` و`SMA_PAYMENT_GATEWAY_API_KEY`.
2. `SMA_SECRET_KEY` (≥32 حرفًا) و`SMA_FIELD_ENCRYPTION_KEY` (64 hex)؛ وعند
   التدوير: المفتاح القديم في `SMA_FIELD_ENCRYPTION_PREVIOUS_KEYS`.
3. `SMA_TRUSTED_PROXY_HOSTS` بقيم الوكيل العكسي فقط إن وُجد.
4. PostgreSQL (pgvector) بأدوار `smart_market_migrator`/`smart_market_app`
   كما في `infra/compose/postgres/init/01_roles.sh`، وتشغيل
   `alembic upgrade head` بحساب المهاجر قبل إقلاع الـ API.
5. Redis/RabbitMQ للعمال؛ مهمة انتهاء الحجوزات تعمل عبر Celery beat في
   خدمة `worker`.
