# قيود NEXUS AGENT OS وأماكنها

الحالة في فرع `open-parallelism` (بعد `aa68c7e`)، 2026-12-01. أرقام الأسطر قد تتغير مع تعديل الكود.

المسارات من جذر المشروع. اختصارات:
- `app/` = `apps/backend/app/`
- `bridge/` = `integrations/browser-bridge/nexus_bridge/`

## 1) حدود تغيّرها من الواجهة أو الإعدادات

| القيد | الافتراضي (الأقصى) | المكان |
|---|---|---|
| خطوات الوكيل | 8 (50) | `app/services/agents.py:24` |
| استدعاءات الأدوات للوكيل | 8 (50) | `app/services/agents.py:24` |
| زمن تشغيل الوكيل | 300 ث (3600) | `app/services/agents.py:24` |
| عمّال الفريق / التوازي | يقرره المدير، بسقف 64 (`NEXUS_MAX_PARALLEL`) | `app/core/capacity.py`، `app/workforce/engine.py` |
| المحادثات المتزامنة | 64 (`NEXUS_CHAT_WORKERS`) | `app/core/capacity.py` |
| إعادة المحاولة / إعادة التخطيط | 2 (5) / 1 (3) | `app/workforce/context.py:24` و`:32` |
| جولات المراجعة / زمن المهمة | 2 (5) / 30 دقيقة (4 ساعات) | `app/workforce/context.py:24` و`:32` |
| مهلة خطوة النموذج | 180 ث، `NEXUS_STEP_TIMEOUT_S` | `app/core/config.py:34` |
| معدل الطلبات | 3000 في الدقيقة، `NEXUS_RATE_LIMIT` (القيمة 0 تعطّله) | `app/core/config.py:36` |
| واجهات API الخارجية | مطفأة حتى تفعّلها من الإعدادات | `app/connections/factory.py:39` |

## 2) حدود ثابتة في الكود

| المجال | القيد | المكان |
|---|---|---|
| المتصفح | طلب 120,000 حرف، رد 200,000 حرف، آخر 50 حدثاً لكل تبويب | `bridge/protocol.py:17-19` (وفي السكربت: `integrations/userscript/src/core/limits.ts`) |
| المتصفح | مهلة الجلسة 120 ث، مهلة الطلب الافتراضية 120 ث | `bridge/config.py:44` و`:47` |
| المتصفح | رمز الإقران صالح 5 دقائق و5 محاولات | `bridge/config.py:42-43` |
| المتصفح | مهلة اكتمال الرد بحسب المحوّل | `integrations/userscript/adapters/*.yaml` |
| الوكيل | محاولتا إصلاح لصيغة الأدوات النصية | `app/runtimes/textproto.py:18` |
| الوكيل | إيقاف التشغيل عند تكرار الإجراء نفسه | `app/runtimes/native.py` (`LOOP_DETECTED`) |
| الفريق | 20 مهمة في الخطة | `app/workforce/plan.py:10` |
| Git الفريق | 20 ملفاً، 100,000 بايت للملف، 400,000 إجمالاً | `app/software_team/gitrepo.py:20-23` |
| البيئة المعزولة | ذاكرة 512MB، معالج 1، 128 عملية، قرص 128MB، 60 ث للأمر | `app/sandbox/docker.py:17-24` |
| البيئة المعزولة | 16 حاوية (`NEXUS_MAX_SANDBOXES`)، ملف ناتج حتى 20MB | `app/core/capacity.py`، `app/sandbox/manager.py` |
| مساحة العمل | 5000 ملف، 160MB | `app/sandbox/mirror.py:16-17` |
| مسارات العمل | 100 عقدة، 3 مستويات فرعية | `app/workflows/definition.py:25-27` |
| الأدوات | رد HTTP حتى 20,000 حرف | `app/tools/registry.py:103` |
| المعرفة | مستند حتى 500,000 حرف، البحث في 20,000 مقطع | `app/knowledge/service.py:15-19` |
| الذاكرة | البحث في 5000 ذاكرة | `app/memory/service.py:18` |
| MCP | مهلة 40 ث، رد حتى 20,000 حرف | `app/mcp/client.py:19-20` |
| الجداول | أقل فاصل 60 ث | `app/schedules/timing.py:10` |
| الدخول | كلمة مرور من 10 أحرف على الأقل | `app/core/security.py:14` |
| الدخول | 5 محاولات فاشلة كل 5 دقائق | `app/api/routes_auth.py:16` |

## 3) قيود الأمان والشروط

هذه حمايات مقصودة تفرضها المواصفة (`docs/SPEC.md`، القسم 3).

| القيد | المكان |
|---|---|
| الخلفية والجسر يستمعان على `127.0.0.1` فقط | `app/core/config.py:9`، `bridge/config.py:9` |
| رفض صفحات المواقع غير المسموحة | `bridge/ws_userscript.py:75` |
| تأكيد أن شروط المزوّد تسمح قبل استخدام موقع حقيقي | `bridge/adapters.py:131`، `app/services/connections.py:116` |
| التوقف عند CAPTCHA أو التحقق وانتظار الإنسان | `integrations/userscript/src/core/pageState.ts:51`، وقسم `stop_rules` في المحوّلات |
| أثناء الانتظار تعمل أوامر القراءة والإيقاف فقط | `bridge/protocol.py:92-94` |
| قائمة الأدوات المسموحة لكل وكيل | `app/tools/gateway.py:53` |
| الموافقة على الأفعال الحساسة | `app/runtimes/tooling.py:58`، `app/tools/registry.py:207` |
| الدمج في `main` يحتاج موافقة | `app/workforce/task_runner.py:533` |
| البيئة المعزولة بلا شبكة وبلا صلاحيات | `app/sandbox/docker.py:102-111` |
| منع الخروج من مجلد العمل | `app/sandbox/mirror.py:24`، `app/software_team/gitrepo.py:49` |
| صلاحيات الأدوار | `app/core/rbac.py:31` |
| حجب الأسرار من السجلات والأحداث | `app/core/redact.py:14` |
| حماية المضيف وسياسة أمان المحتوى | `app/main.py:326`، `apps/desktop/src/main.ts:9` |

## ملاحظة

القائمة تضم أهم القيود. تبقى حدود صغيرة لأطوال حقول الإدخال داخل ملفات `app/api/` و`app/services/`.
