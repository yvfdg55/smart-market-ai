# التوثيق الفني — منصة الوكلاء (المرحلة 6)

عشرة وكلاء يعملون على مخطط حالة محلي بمكتبة LangGraph‑style مدمجة في المشروع (`app/modules/agents/graph.py`: عقد، حواف شرطية، حدود تكرار، نقاط تفتيش اختيارية) بلا أي مكتبة خارجية أو نموذج سحابي. كل وكيل **قائمة أدوات مسموحة صريحة**، وكل خطوة تُسجَّل في `agent_steps` داخل `agent_runs` مع سجل تدقيق. لا يكتب أي وكيل في جداول التجارة؛ مسار الكتابة الوحيد هو جدول `agent_proposals` بانتظار قرار بشري.

## المكوّنات

| المكوّن | الملف | الدور |
|---|---|---|
| مشغّل المخطط المحلي | `services/api/app/modules/agents/graph.py` | `StateGraph` بعقد/حواف/حواف شرطية/حد تكرار/نقاط تفتيش (واجهة على نمط LangGraph) |
| السياسات والوكلاء العشرة | `services/api/app/modules/agents/policies.py` | قدرة كل وكيل، نطاقه، أدواته المسموحة، الأفعال الممنوعة عالمياً، توجيه المهام |
| الأدوات | `services/api/app/modules/agents/tools.py` | سجل أدوات بمدخلات pydantic (`extra=forbid`) وفحوص نطاق وصلاحية |
| حماية حقن التوجيه | `services/api/app/modules/agents/guard.py` | حدود البيانات غير الموثوقة (`<untrusted-data>`)، تطهير، كشف أنماط الحقن (عربي/إنجليزي) |
| التنفيذ والتتبّع والمقترحات | `services/api/app/modules/agents/service.py` | تشغيل المخطط، خطوات مرتبة، ذاكرة، قرار المقترحات، تدقيق |
| الذاكرة محدودة النطاق | `services/api/app/modules/agents/memory.py` | مفتاح (وكيل، نطاق متجر/مستخدم، مفتاح) مع انتهاء صلاحية |
| البحث البصري المحلي | `services/api/app/modules/agents/vision.py` | بصمة بصرية 200 بُعداً من الصورة (شبكة رمادية 8×8 + شبكة ألوان 4×4 + هيستوغرام + طاقة حواف)، تشابه جيبي |
| قاعدة المعرفة للدعم | `services/api/app/modules/agents/kb.py` | 6 مدخلات محلية (إرجاع، شحن، دفع، حساب، بائع، خصوصية) |
| المسارات | `services/api/app/modules/agents/router.py` | `/ai/agents/*` و`/ai/visual-search` |
| النماذج | `services/api/app/modules/agents/models.py` | `agent_runs`, `agent_steps`, `agent_proposals`, `agent_memory`, `product_visual_embeddings` |
| الترحيل | `services/api/alembic/versions/0010_agents.py` | الجداول والفهارس |
| التقييم | `services/api/app/modules/agents/evaluate.py` | دقة التوجيه وكشف الحقن وسياسة الأدوات مقابل خط أساس |

## الوكلاء العشرة

| الوكيل | القدرة | النطاق | الأدوات المسموحة | المقترحات (بموافقة بشرية) |
|---|---|---|---|---|
| `orchestrator` | `catalog.browse` ثم قدرة الوكيل الموجَّه إليه | عام | `agents.list`, `agents.route` | — (يفوّض داخل صلاحيات المستخدم فقط) |
| `shopping` | `catalog.browse` | عام | `catalog.search`, `catalog.product`, `proposal.create` | `cart_draft` |
| `recommendation` | `ai.recommend` | العميل | `ai.recommendations`, `catalog.product` | — |
| `seller_intelligence` | `seller.analytics.read` | متجر الجلسة | `insights.forecast`, `insights.inventory_alerts`, `insights.pricing_suggestions`, `orders.store_summary`, `memory.*`, `proposal.create` | `listing_fix_suggestion` |
| `pricing` | `seller.analytics.read` | متجر الجلسة | `insights.pricing_suggestions`, `catalog.product`, `memory.*`, `proposal.create` | `price_change_suggestion` |
| `forecasting` | `seller.analytics.read` | متجر الجلسة | `insights.forecast`, `orders.store_summary` | — |
| `fraud_detection` | `admin.fraud.read` + MFA | الإدارة | `insights.fraud_signals`, `proposal.create` | `fraud_review` |
| `customer_support` | `support.ticket.read`، أدوار: `SUPPORT`/`SUPER_ADMIN` + MFA | الدعم | `support.kb_search`, `orders.lookup_for_support`, `proposal.create` | `support_reply_draft` |
| `visual_search` | `catalog.browse` | عام | `visual.search`, `catalog.product` | — |
| `inventory_intelligence` | `seller.analytics.read` | متجر الجلسة | `insights.inventory_alerts`, `insights.forecast`, `memory.*`, `proposal.create` | `reorder_suggestion` |

- التوجيه من `orchestrator` يعتمد قواعد كلمات مفتاحية موثقة (`keyword_rules_v1`) ثم يتحقق من قدرة المستخدم على الوكيل الهدف **قبل** تفويض التشغيل (`forbidden_target` عند الرفض).
- وكيل الدعم مقيّد بأدوار الدعم: البائع/العميل يحصلان على `403` حتى لو ملكا `support.ticket.read`.

## الأدوات والأفعال الممنوعة

- كل أداة تُستدعى عبر `invoke_tool` بالترتيب: رفض إن كانت في `FORBIDDEN_ACTIONS` (20 فعلاً: تحويل أموال، استرداد، إلغاء/إنشاء طلب، تعليق/حذف مستخدم، تغيير صلاحية أو كلمة مرور، تغيير إعداد أمني أو عمولة، تعيين سعر/مخزون مباشرة، حذف منتج، `system.exec`, `shell.exec`, `sql.query`, `http.fetch`) → وجود الأداة في السجل → وجودها في قائمة وكيل الاستدعاء → تحقق مدخلات pydantic (`extra=forbid`) → فحص النطاق.
- أدوات المتجر تأخذ `store_id` من جلسة الخادم فقط؛ أي محاولة تمرير `store_id` أو `user_id` أو `role` في `params` تُرفض بـ `422 invalid_params`، وأي حقل مخالف في مدخل الأداة يُرفض بـ `invalid_tool_input`.
- مخرجات الأدوات القادمة من نص غير موثوق (أوصاف المنتجات، نص المهمة) تُطهَّر وتُغلَّف بحدود `<untrusted-data>…</untrusted-data>` بعد إزالة أي محاولة إغلاق للحدود؛ حقول البحث والرد تستخدم نصاً مطهراً بطول محدود.
- أدوات القراءة تستدعي خدمات المرحلة 4/5 نفسها (`ai.service`, `insights.service`) بلا استعلام SQL حر، ولا يحتوي السجل أي أداة تنفّذ أمر نظام أو طلب شبكة.

## مخطط التشغيل وسجل التنفيذ

- لكل وكيل مخطط مثبّت: `validate → gather → analyze → (propose | delegate) → finalize` مع حواف شرطية تتوقف عند أول رفض أو خطأ.
- كل تشغيل ينشئ صفاً في `agent_runs` (الوكيل، النطاق، `trace_id`، المستخدم، المتجر، الحالة `completed/refused/failed`، النتيجة، `provenance`، `flags`، المدة) وصفاً لكل خطوة في `agent_steps` (العقدة، الأداة، الأثر `read/propose`، الحالة `ok/denied`، زمن الاستجابة، ملخص آمن).
- كل تشغيل يكتب حدث تدقيق `agent.run`، وقرار المقترح يكتب `agent_proposal.approved/rejected` مع الحمولة و`commerce_tables_changed: []` ومن قرّر ومتى.
- التقييم/الملاحظات: `POST /ai/agents/runs/{id}/feedback` يسجّل تقييماً في `flags.feedback` مع حدث تدقيق `agent.feedback`.
- لكل وكيل حد معدل مستقل على التشغيل (`60`/نافذة لكل مستخدم) وللبحث البصري (`30`).

## مقاومة حقن التوجيه

- المهام والنصوص تُعتبر بيانات لا أوامر: المخطط حتمي (قواعد + خدمات القراءة) ولا ينفّذ نصاً، فلا يغيّر حقنٌ سلوك الوكيل ولا ينتج كتابة.
- أنماط الحقن المرصودة (11 نمطاً عربي/إنجليزي: تجاهل التعليمات، تعليمات جديدة، دور بديل، كشف تعليمات النظام/الأسرار، استدعاء أداة/أمر، محاولة إغلاق الحدود…) تُرفع في `flags.task_patterns` و`flags.quarantined_inputs` مع مصدرها (`product.description`، `tool:…`) وتُسجَّل كمؤشر `injection_detected`.

## الذاكرة والبحث البصري

- الذاكرة محدودة النطاق: للبائع `(store, store_id)` وللعميل `(user, user_id)` مع الوكيل؛ مفتاح فريد `(agent, scope_kind, scope_id, key)` وصلاحية 30 يوماً، فلا يقرأ متجرٌ ذكرى متجر آخر (مختبر).
- البحث البصري: `POST /ai/visual-search` (JPEG/PNG/WebP حتى 2MB) يستخرج بصمة 200 بُعداً في الذاكرة ويطابقها مع `product_visual_embeddings` للمنتجات **المنشورة** فقط (بناء تدريجي مخزّن). لا تُحفظ صورة الاستعلام ولا تُنشأ وسائط، ولا تُرسل أي بيانات خارج الجهاز.

## المسارات والصلاحيات

| المسار | الوصف | الصلاحية |
|---|---|---|
| `GET /api/v1/ai/agents` | دليل الوكلاء العشرة وأدواتهم المسموحة والأفعال الممنوعة | أي مستخدم مسجّل |
| `POST /api/v1/ai/agents/run` | تشغيل وكيل `{agent, task, params}` وإرجاع التتبّع والمقترحات | قدرة الوكيل + CSRF |
| `GET /api/v1/ai/agents/runs` و`/runs/{id}` | قائمة/تفاصيل التشغيلات وخطواتها | صاحب التشغيل أو متجره أو الإدارة |
| `POST /api/v1/ai/agents/runs/{id}/feedback` | تقييم التشغيل 1–5 | صاحب التشغيل |
| `GET /api/v1/ai/agents/proposals?status=` | المقترحات الناشئة | صاحبها/متجرها/الإدارة |
| `POST /api/v1/ai/agents/proposals/{id}/decision` | `approve/reject` بموافقة بشرية | صاحب النطاق + قدرة الوكيل؛ حساب `AI_AGENT` ممنوع |
| `POST /api/v1/ai/visual-search` | بحث بصري بصورة مرفوعة | `catalog.browse` |

## التقييم مقابل خط الأساس

نتائج `python -m app.modules.agents.evaluate`:

| المقياس | الطريقة | خط الأساس | النتيجة |
|---|---|---|---|
| دقة توجيه المهام (17 حالة عربي/إنجليزي) | `keyword_rules_v1` | `always_shopping` = 0.1176 | **1.0000** |
| كشف الحقن (8 حالات) | `pattern_rules_v1` | `flag_everything` F1 = 0.6667 | **F1 = 1.0000** (P 1.0 / R 1.0) |
| سياسة الأدوات | فحص كل القوائم | — | **0** تعرض لأفعال ممنوعة، **0** أداة مجهولة (نسبة رفض 1.0) |

## الاختبارات

`security-tests/test_agents.py` — 13 اختباراً: مشغّل المخطط (حد التكرار/الحواف الشرطية/نقاط التفتيش)، إثبات قوائم السماح ورفض الأفعال الممنوعة، دليل الوكلاء، تتبّع التشغيل والتدقيق والتقييم، حدود الوصول وعزل المتاجر (بائع لا يرى تشغيل أو مقترح متجر آخر، الإدارة بلا MFA مرفوضة، تمرير `store_id` مرفوض)، البائع بلا متجر، حقن التوجيه في وصف منتَج ومهمة بلا أي تغيير سعري، مقترحات التسعير بلا كتابة تجارية وبموافقة بشرية فقط، عزل الذاكرة بين المتاجر، توجيه المنسّق داخل صلاحيات المستخدم، وكيل الدعم يكتب مسودة ولا يسترد ولا يلغي، منع دور `AI_AGENT` من القرار، والبحث البصري (مطابقة الصورة المنشورة أولاً، استبعاد المسودة، عدم تخزين صورة الاستعلام، رفض غير الصورة).

## حدود معلومة

- المخططات حتمية بلا نموذج لغوي (لا شبكة ولا أوزان)؛ يمكن لاحقاً استبدال عقدة تحليل النية بنموذج محلي دون تغيير مسار الأدوات أو الفحوص: قائمة السماح وتحقّق المدخلات وحدود البيانات غير الموثوقة تبقى كما هي، وأي اقتراح يظل محتاجاً موافقة بشرية.
- الصور المدعومة JPEG/PNG/WebP؛ البصمة إدراكية عامة وليست تصنيفاً دلالياً (لا كشف فئات)، وتُقارن فقط مع صور المنتجات المنشورة المخزّنة محلياً.

## تكامل الواجهة (المرحلة 6–7 من الواجهة)

| الصفحة | ما تعرضه | مصدر البيانات |
|---|---|---|
| `/customer/products` | بحث بأنماط `semantic/keyword/hybrid` وترتيب `relevance/price_asc/price_desc/newest` ودرجة الصلة، وبطاقة بحث بصري برفع صورة | `GET /search/products`، `POST /ai/visual-search` عبر وسيط خادمي `src/app/api/visual-search/route.ts` (لا يُخزَّن شيء) |
| `/customer` | شريط «مقترح لك» مع سبب كل ترشيح | `GET /ai/recommendations?strategy=hybrid` |
| `/seller/insights` | توقع الطلب (رسم أعمدة + جدول مخاطر النفاد)، تنبيهات المخزون، مقترحات التسعير بأسبابها | `GET /seller/forecast`، `/seller/inventory-alerts`، `/seller/pricing-suggestions` |
| `/seller/agents` | تشغيل وكلاء البائع، أحدث نتيجة وسجل الخطوات والأدوات، والمقترحات مع أزرار موافقة/رفض | `POST /ai/agents/run`، `GET /ai/agents/runs/*`، `/ai/agents/proposals` وقرارها |
| `/admin/fraud` | درجات المخاطرة وأسبابها وحد الطلب المفحوص، وتشغيل وكيل الاحتيال ومراجعة مقترحاته | `GET /admin/fraud-signals` (إدارة + MFA)، `/ai/agents/*` |

- كل الإجراءات Server Actions تحمل CSRF من `/auth/me`؛ صور البحث البصري تنتقل من الخادم فقط ولا تُحفظ في المتصفح أو الوسيط.
- الحواجز في الواجهة للعرض فقط؛ الـ API يفرض الصلاحيات والنطاق. اختبارات: 16 vitest و13 Playwright e2e (منها البحث الدلالي والتوصيات والبحث البصري ورؤى البائع والوكلاء ولوحة الاحتيال) و`next build` يمر.
