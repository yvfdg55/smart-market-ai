# التشغيل والمراقبة والنسخ الاحتياطي (المرحلة 7)

## السجلات المنظّمة (JSON)

- كل سطر سجل JSON واحد على stdout: `ts`, `level`, `logger`, `message`, و`request_id` داخل الطلبات، إضافة إلى حقول منظمة مثل `event`, `method`, `route`, `status`, `duration_ms`.
- التهيئة في `services/api/app/core/logging.py` وتُستدعى من `create_app`؛ الإعدادات: `SMA_LOG_LEVEL` (افتراضي `INFO`) و`SMA_LOG_FORMAT=json|text`.
- `request_id` يُمرَّر من `X-Request-ID` أو يُولَّد ويُعاد في ترويسة الاستجابة، ويُربط بالسجل وبأحداث التدقيق.
- الحقول الحسّاسة (`password`, `secret`, `token`, `cookie`, `authorization`, `csrf`, `api_key`, …) تُستبدل بـ `[redacted]` قبل الكتابة، ولا تُسجَّل الاستثناءات إلا بنوعها.

## المقاييس والمراقبة

- `GET /metrics` يعرض مقاييس Prometheus: `http_requests_total{method,route,status}` و`http_request_duration_seconds{method,route}`؛ لا يُمرَّر عبر البوابة (nginx) ويُسحب داخلياً فقط.
- `infra/prometheus/prometheus.yml` يسحب `api:8000/metrics` كل 15 ثانية على شبكة `monitoring`، و`infra/grafana/provisioning` يربط Grafana المحلي بمصدر Prometheus مع تعطيل التسجيل والدعم الخارجي في Grafana.
- الفحوص: `GET /health` (الحياة)، `GET /api/v1/health/ready` (قاعدة البيانات والكاش؛ 503 عند التدهور دون انهيار)، وفحص compose لـ worker (Celery) و db/cache/rabbitmq.
- التدقيق: `audit_events` يسجّل الدخول والفشل، تغييرات الحساب والصلاحيات، أحداث الإدارة، تشغيل الوكلاء وقرار المقترحات، وفحص النماذج المحلية.

## النسخ الاحتياطي المشفّر والاستعادة

سكربتان محليان بلا أي خدمة خارجية:

```bash
# مفتاح من 32 بايت على الأقل بصلاحية 600 (يُحفظ خارج النسخ)
python3 -c "import secrets; open('/etc/smart-market/backup.key','w').write(secrets.token_hex(32))"
chmod 600 /etc/smart-market/backup.key

# نسخة: pg_dump (custom format) + الوسائط + manifest، تُضغط وتُشفَّر بـ AES-256-CBC/PBKDF2-SHA256 (200k تكرار)
SMA_BACKUP_DATABASE_URL="postgresql+asyncpg://smart_market_migrator:...@127.0.0.1:5432/smart_market" \
SMA_BACKUP_KEY_FILE=/etc/smart-market/backup.key \
SMA_MEDIA_ROOT=/var/lib/smart-market/media \
scripts/backup.sh /var/backups/smart-market

# استعادة (نافذة صيانة؛ قاعدة الهدف مهيّأة بـ init 01_roles.sh وفعل pgvector موجود)
SMA_BACKUP_DATABASE_URL="postgresql+asyncpg://smart_market_migrator:...@127.0.0.1:5432/smart_market" \
SMA_BACKUP_KEY_FILE=/etc/smart-market/backup.key \
SMA_MEDIA_ROOT=/var/lib/smart-market/media \
scripts/restore.sh /var/backups/smart-market/sma-backup-<ts>.tar.gz.enc
```

- ملف النسخة: `sma-backup-<UTC>.tar.gz.enc` وحده ملف `.sha256` للتحقق قبل الفك.
- النسخة تحتوي: `database.dump` (pg_dump -Fc بلا مالكين/صلاحيات)، `media.tar.gz` إن وُجد مجلد الوسائط، و`manifest.json` (التاريخ، إصدار الترحيل، هل تشمل الوسائط).
- الاستعادة: تتحقق من SHA-256، تفك التشفير (مفتاح خاطئ يفشل بوضوح)، تستبعد إدخالات `EXTENSION` من قائمة pg_restore (لأن pgvector يملكه المشرف العام ولا ينشئه دور الترحيل)، ثم `pg_restore --clean --if-exists --single-transaction`، ثم تستخرج الوسائط.
- تجربة استعادة مُتحقَّق منها على PostgreSQL 16: النسخ من قاعدة كاملة ثم الاستعادة إلى قاعدة جديدة أعطت أعداداً مطابقة (`users 104`, `products 32`, `agent_runs 6`, `audit_events 363`) واسترجاع ملف الوسائط، ومفتاح خاطئ أعاد رمز خروج 1.
- تجربة مُعاد التحقق منها في جولة مراجعة الإنتاج (2027-01-01): نسخ مشفّر من قاعدة الاختبار (39,424 بايت + وسائط بملف probe) ثم استعادة إلى قاعدة جديدة بإصدار ترحيل `0017_inventory_movement_types` أعطت أعداداً مطابقة (`stores 14`, `products 14`, `orders 14`) واسترجعت ملف الوسائط، ومفتاح خاطئ رُفض برمز خروج 1 قبل أي كتابة في قاعدة الهدف.
- جدولة مقترحة (cron الغازي المحلي): نسخة يومية 02:00 بتوقيت الخادم مع الاحتفاظ بآخر 14 نسخة، ونسخة أسبوعية مُنقولة لوسيط خارجي مشفّر. لا تُضبط الجدولة تلقائياً.
- **قيد أمني قبل الإنتاج:** التشفير الحالي `AES-256-CBC` لا يوفّر مصادقة تشفيرية للملف. ملف `.sha256` ليس MAC، والاستعادة تتجاوز التحقق إذا غاب الملف الجانبي. خزّن النسخ على وجهة موثوقة ومقيّدة، ولا تعتمد هذا التنسيق لمواجهة مهاجم يستطيع تعديل النسخة والـsidecar؛ يلزم الانتقال إلى AES-GCM أو HMAC موثّق قبل الإنتاج.
- عنوان قاعدة البيانات يمرر حاليًا إلى `pg_dump` و`psql` وسيطًا سطريًا، وقد يظهر في قوائم العمليات لمستخدمين لديهم صلاحية قراءة العمليات. استخدم ملف `PGPASSFILE` بصلاحية `0600` واتصالًا لا يتضمن كلمة المرور في argv عند تشغيل النسخ والاستعادة، ثم عدّل السكربتات لاستخدامه.
- الاستعادة تُجرى في نافذة صيانة بعد إيقاف `api` و`worker`؛ ثم `GET /api/v1/health/ready`، ثم تشغيل `python -m alembic upgrade head` إن كان إصدار الترحيل في النسخة أقدم.

## البريد والإشعارات

- `services/api/app/core/mail.py` يكتب رسائل التحقق وإعادة تعيين كلمة المرور كملفات `.eml` في مجلد محلي. هذا مصرف تطوير/تشغيل يدوي، وليس تكامل SMTP أو Email API.
- فشل الكتابة يسجّل تحذيرًا ويعيد `None`؛ لا توجد outbox أو إعادة محاولة آلية أو مفتاح dedup. قد لا تصل رسالة المستخدم عند تعطل المجلد أو امتلاء القرص.
- قبل الإنتاج، اختر مزودًا (SMTP أو Email API)، واحفظ بيانات اعتماده خارج المستودع، واضبط DNS للبريد (SPF وDKIM وDMARC)، ثم أضف outbox دائمًا وإعادة محاولات محدودة ومفتاح dedup ومراقبة فشل التسليم.

### أهداف الاسترداد (RPO / RTO)

- **RPO (أقصى فقدان بيانات مقبول): 24 ساعة** مع الجدولة اليومية المقترحة أعلاه؛ أي معاملة بعد آخر نسخة ناجحة قد تُفقد عند تلف القاعدة. تقليص الـ RPO يتطلب نسخًا متكررًا (كل 6 ساعات مثلًا) أو أرشفة WAL — غير منفذ حاليًا ويُذكر كخيار تشغيلي لا كواقع مُشغَّل.
- **RTO (أقصى زمن استعادة مقبول): ساعة واحدة** لاستعادة كاملة موثقة: إيقاف `api`/`worker`، التحقق من SHA-256، فك التشفير، `pg_restore --single-transaction`، استخراج الوسائط، ثم `GET /api/v1/health/ready` والتحقق من `alembic current`. الزمن الفعلي في تجربة 2027-01-01 لقاعدة اختبار صغيرة كان ثوانٍ؛ القاعدة الأكبر إنتاجيًا قد تحتاج أغلب الساعة في `pg_restore` — راقب زمن الاستعادة الفعلي عند أول تجربة إنتاجية وسجّله هنا.
- **اختبار الاستعادة دوريًا:** نفّذ نسخًا واستعادة تجريبية في قاعدة منفصلة مرة كل ربع سنة على الأقل، وتأكد من بقاء مفتاح النسخ (`SMA_BACKUP_KEY_FILE`) خارج مجلد النسخ الاحتياطية وخارج المستودع؛ فقدان المفتاح يعني فقدان كل النسخ مهما كانت سلامتها.

### تشغيل النسخ الاحتياطي مع Compose

- خدمة `db` في `infra/compose/docker-compose.yml` **لا تنشر أي منفذ على المضيف** (شبكة `data` الداخلية فقط)، والسكريبتات تأخذ عنوان الاتصال من `SMA_BACKUP_DATABASE_URL` كما هو — لا يوجد افتراضي `127.0.0.1:5432` مكتوب في السكربتات.
- لذلك شغّل النسخ/الاستعادة من داخل شبكة compose (مثلًا عبر حاوية أدوات مؤقتة على شبكة `data`) بعنوان `postgresql://smart_market_migrator:…@db:5432/smart_market`، أو من المضيف عبر نفق SSH/وكيل مقصود إلى `db:5432`. لا تنشر منفذ قاعدة البيانات على المضيف لمجرد النسخ الاحتياطي.
- رسالة التحقق في نهاية `restore.sh` (`curl http://127.0.0.1:8000/health/ready`) تفترض وصولًا محليًا لخدمة `api`؛ في نشر compose يكون المنفذ العام الوحيد عبر البوابة على `127.0.0.1:8080` — تحقق من `GET /api/v1/health/ready` عبر البوابة أو من داخل الشبكة.

## ملكية مجلدات البيانات في Compose

- صورة API تنشئ `/var/lib/smart-market/mail` و`/var/lib/smart-market/media` بملكية UID/GID `10001` كي تتمكن الخدمة غير الجذر من الكتابة في named volumes الجديدة.
- عند ترقية نشر قائم، لا تغيّر ملكية volume موجودة تلقائيًا. تحقق من صلاحيات volumes الحالية قبل الترقية؛ افحص سجلات API ومحاولة رفع ملف/توليد رسالة تحقق على نسخة اختبارية، وخذ نسخة احتياطية قبل أي إصلاح ملكية يدوي.

## إدارة النماذج المحلية

- `GET /api/v1/admin/models` (صلاحية `admin.ai.manage` + MFA): سجل النماذج الستة المحلية (تضمين، رؤية، تنبؤ، تسعير، احتيال، وكلاء) مع النوع والإصدار وزمن التشغيل والملفات، وكلها `offline: true` و`external_dependencies: []`.
- `POST /api/v1/admin/models/{id}/verify`: فحص ذاتي محلي وتقييم قصير (بُعد المتجه، حتمية، تمييز، مقاييس التقييم) ويسجّل `admin.model.verify` في التدقيق.
- صفحة `/admin/models`: عرض السجل وزر تحقق لكل نموذج مع إشعار النتيجة.
- لا تُنزَّل أوزان ولا تُستدعى خدمات خارجية؛ استبدال أي مكوّن بنموذج محلي آخر يكون بإضافة مُتحقِّق جديد ووصف في السجل دون تغيير بقية الأنظمة.

## الدفع والحجوزات والاسترداد

- البوابة: `SMA_PAYMENT_PROVIDER=http_gateway` مع `SMA_PAYMENT_GATEWAY_BASE_URL=https://…` و`SMA_PAYMENT_GATEWAY_API_KEY` (العقد في `docs/ENTERPRISE-MERGE.md`). الإنتاج يرفض المحاكي والبوابة غير HTTPS.
- إعادة المحاولة: حتى `SMA_PAYMENT_MAX_ATTEMPTS` مرات بنفس `Idempotency-Key` على أخطاء الشبكة و408/425/429/5xx فقط؛ الرفض الدائم (402) لا يُعاد.
- انتهاء الحجوزات: مهمة `smart_market.maintenance.expire_reservations` كل 5 دقائق عبر Celery beat في خدمة `worker`؛ المهلة `SMA_PAYMENT_RESERVATION_TTL_MINUTES` (افتراضي 30). حالة Beat الدائمة تحفظ في volume `celery_beat_state` تحت `/var/lib/smart-market/celery` رغم `read_only: true`. تعطّل الـ beat يعني بقاء المخزون محجوزًا — راقب تأخر آخر تشغيل ناجح.
- استرداد فاشل: الإرجاع في حالة `refund_failed` بلا أثر مالي؛ يعيد البائع المحاولة من صفحة `/seller/orders` (زر حالة الاسترداد). تكرار المحاولة آمن بمفتاح فريد لكل إرجاع.
- واجهة الدفع موائم HTTP عام، وليس تكاملًا مع PSP تجاري؛ لا يوجد webhook أو تحقق توقيع أو dedup لأحداث المزود أو مصالحة غير متزامنة. لا تعتبر نجاح المسار المتزامن دليلًا على استيفاء دورة حياة الدفع الإنتاجية.
- الوكلاء الموثوقون: اضبط `SMA_TRUSTED_PROXY_HOSTS` بعناوين الوكيل العكسي فقط حتى تُحترم ترويسات التوجيه في تحديد المعدل والتدقيق.

## استكشاف الأخطاء

| العَرَض | الفحص | المعالجة |
|---|---|---|
| الاستعداد 503 | `GET /api/v1/health/ready` → `components` | تحقق من اتصال PostgreSQL وRedis في Compose |
| `store_required` | حساب بائع بلا متجر | أنشئ المتجر من `/seller` |
| `mfa_required` | دور إدارة/دعم بلا MFA | فعّل رمز التحقق ثم أعد المحاولة |
| فشل استعادة بمفتاح | رسالة `decryption failed` | استخدم نفس `SMA_BACKUP_KEY_FILE` مع `.sha256` |
| `permission denied to create extension` | قاعدة هدف جديدة | شغّل تهيئة `01_roles.sh` أو أنشئ `vector` كمشرف عام |
| `operation not permitted` عند بناء صورة Docker | بيئة بلا صلاحيات إنشاء حاويات | نفّذ البناء على جهاز/خادم Docker عادي |
