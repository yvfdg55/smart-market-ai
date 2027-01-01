# التشغيل بلا إنترنت (Offline-First)

كل ما يعمل وقت التشغيل محلي: PostgreSQL + pgvector، Redis، RabbitMQ، تخزين الملفات، قاعدة المعرفة، البحث والتضمين والبصمة البصرية والوكلاء — كلها كود Python وبيانات في هذا المستودع. لا CDN ولا خطوط خارجية ولا مزوّد بريد أو دفع خارجي أو خدمات AI.

## ما يجب تنزيله مرة واحدة قبل العزل

1. **صور Docker الأساسية** لقائمة `infra/compose/images.txt` (تسع صور):
   - `pgvector/pgvector:pg16`, `redis:7-alpine`, `rabbitmq:3.12-management-alpine`
   - `nginx:1.27-alpine`, `prom/prometheus:v2.54.1`, `grafana/grafana:11.2.0`
   - `python:3.12-slim`, `node:22-alpine` (لبناء خدمتي `api` و`web`)
2. **حزم Python** حسب `services/api/requirements.txt` (مثبّتة داخل صورة الـ API أو في venv محلي).
3. **حزم Node** حسب `apps/web/package-lock.json` (`npm ci` مرة واحدة).
4. **ملفات `.env`** لكل الخدمات ومفتاح النسخ الاحتياطي `backup.key` (32 بايت عشوائي أو 64 رقمًا سداسيًا عشريًا، بصلاحية `0600`).

## التحضير قبل العزل

```bash
# 1) سحب الصور مع الشبكة (تنجح مُجرَّبة: الصور التسع موجودة محلياً)
scripts/prefetch_images.sh pull
# أو حفظها لوسيط لنقلها لجهاز معزول ثم تحميلها:
scripts/prefetch_images.sh save /media/usb/sma-images.tar
docker load -i /media/usb/sma-images.tar

# 2) بناء صور التطبيق مرة واحدة (يحتاج جهازاً يسمح بتشغيل الحاويات)
docker compose -f infra/compose/docker-compose.yml --env-file .env build

# 3) التحقق من عدم وجود أي عنوان خارجي في الكود
python3 scripts/offline_check.py
# النتيجة الحالية: 189 ملفاً مفحوصاً، 0 عنوان خارجي.

# 4) التحقق من صلاحية ملف Compose
docker compose -f infra/compose/docker-compose.yml --env-file .env config --quiet
```

## التشغيل المعزول

```bash
cp .env.example .env   # استبدل الأسرار بمفاتيح محلية
docker compose -f infra/compose/docker-compose.yml --env-file .env up -d --pull never
```

- `--pull never` يمنع أي محاولة تنزيل عند عدم العزل.
- الفحوص الصحية: `GET /health`، `GET /api/v1/health/ready`، وhealthcheck في Compose لـ db/cache/rabbitmq/api/worker.
- الـ worker يستخدم RabbitMQ/Redis محليين (طوابير `indexing` و`maintenance`) بلا مزوّد خارجي.
- البريد يُكتب ملفات `.eml` في `SMA_MAIL_DIR` المحلي؛ الدفع مزوّد محلي محاكٍ (`SMA_PAYMENT_PROVIDER=local_simulator`).
- الواجهة بخطوط النظام وأصول محلية، والصور تُخدم من `/media/:id` عبر إعادة توجيه Next إلى الـ API.
- عند تعطّل Redis أو قاعدة البيانات يعيد `/health/ready` الحالة `degraded` مع 503 بدل الانهيار، ويرجع الـ API أخطاء `network_error`/503 واضحة.

## حالة التحقق في بيئة التطوير الحالية

- الصور التسع مُنزَّلة محلياً في Docker (29.1.3) وترى `docker images` جميعها.
- النظام يمنع إنشاء الحاويات ( `runc create ... operation not permitted`) في هذه البيئة؛ لذلك **لم يُشغَّل `docker compose up` كاملاً هنا**، وبقي التحقق النهائي لـ `up` على جهاز/خادم فيه Docker عادي. كل الخدمات (API، web، worker، Redis، PostgreSQL، Prometheus-config، nginx-config) مُتحقَّق منها مباشرةً خارج الحاويات.
- `scripts/offline_check.py` يفحص `services/api/app` و`apps/web/src` ومجلد `infra` ويعتبر المسموح فقط: `localhost`, `127.0.0.1`, أسماء شبكة Compose (`api`, `web`, `db`, `cache`, `rabbitmq`, `prometheus`, `grafana`) ومساحة `w3.org`.
