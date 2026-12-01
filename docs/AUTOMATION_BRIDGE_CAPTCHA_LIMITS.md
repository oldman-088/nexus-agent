# قيود الأتمتة والجسر والكابتشا: الوصف وأماكن الكود

الحالة: فرع `open-parallelism` بعد `aa68c7e`، 2026-12-01. أرقام الأسطر تقريبية وقد تتغير مع التعديل.

اختصارات المسارات (من جذر المشروع):
- `bridge/` = `integrations/browser-bridge/nexus_bridge/`
- `us/` = `integrations/userscript/`
- `app/` = `apps/backend/app/`

## 1) المبدأ العام

البرنامج لا يحلّ الكابتشا ولا يتجاوزها، ولا يتجاوز حدّ الطلبات أو تسجيل الدخول أو أي حماية عند المزوّد. عند ظهور شيء من هذا يتوقف التبويب وينتظر إنساناً. القاعدة مكتوبة في `docs/SPEC.md:92`.

التسلسل عند ظهور كابتشا:

1. السكربت داخل الصفحة يكتشف الحالة (القسم 2).
2. السكربت يبلغ الجسر، فيتحول التبويب إلى `WAITING_FOR_USER` (القسم 3).
3. الـ backend يوقف الوكيل مؤقتاً ولا يفشله، ولا يحسب وقت الانتظار من مهلته (القسم 4).
4. الإنسان يحلّ الكابتشا في المتصفح ويضغط **Resume** (القسم 5).

## 2) اكتشاف الكابتشا (داخل الصفحة)

| ماذا | المكان |
|---|---|
| دالة الاكتشاف `detectCondition`. ترتيب الأولوية: تحقق بشري، ثم انتهاء الجلسة، ثم حد الطلبات، ثم خطأ المزوّد. التحقق البشري يغلب كل شيء | `us/src/core/pageState.ts:49-60` |
| مطابقة القاعدة: عنصر ظاهر يطابق selector، أو عبارة موجودة في نص الصفحة | `us/src/core/pageState.ts:33-43` |
| نص الصفحة المفحوص هو النص الظاهر خارج المحادثة، فلا يتفعّل الاكتشاف إذا اقتبس المستخدم عبارة | `us/src/core/pageState.ts:10-31` |
| تحويل الحالة إلى `needs_human` للوكيل | `us/src/core/pageState.ts:77` |
| تعليق في السكربت: لا يقرأ الكوكيز ولا كلمات المرور ولا يحلّ فحوص البشر | `us/src/main.ts:2` |

### قواعد التوقف (`stop_rules`) في المحوّلات

| الملف | محتواه |
|---|---|
| `us/adapters/generic.yaml:18-35` | selectors: `iframe[src*='captcha']`، Cloudflare، Turnstile، hCaptcha، reCAPTCHA، `[class*='captcha']`، `#challenge-form`. عبارات: "verify you are human"، "are you a robot"، "unusual traffic"، "complete the captcha"، "prove you are human"، "accept the terms"، "sign in to continue"، "log in to continue" |
| `us/adapters/mock.yaml:28-40` | نسخة أقصر للاختبار، وفيها `#human-check` |
| `us/adapters/generic.yaml:37-42` و`mock.yaml:42-51` | `error_rules`: انتهاء الجلسة، حد الطلبات، خطأ المزوّد |
| `packages/contracts/adapter.schema.json:50-58` | تعريف `stop_rules` و`error_rules` في المخطط، والوصف يقول "Never solved or bypassed" |

لتغطية مزوّد جديد أو عبارة جديدة عدّل ملف YAML للمحوّل ولا تغيّر الكود.

## 3) ماذا يحدث عند اكتشافها

### في السكربت
| السلوك | المكان |
|---|---|
| `conditionError` يحوّل `waiting_for_user` إلى `"blocked"`، وانتهاء الجلسة إلى `SESSION_EXPIRED`، وحد الطلبات إلى `RATE_LIMITED` | `us/src/core/requestManager.ts:23-30` |
| قبل الإرسال ينتظر السكربت حتى يزول الحاجز كل 250 ملي ثانية، ويبلغ الجسر. وإذا ظهر خطأ آخر يفشل فوراً | `us/src/core/requestManager.ts:33-42` |
| إذا ظهر الحاجز بعد الإرسال مباشرة لا يعيد السكربت الإرسال وينتظر الرد لاحقاً | `us/src/core/requestManager.ts:86-91` |
| أثناء انتظار الرد يتوقف عدّاد المهلة ولا يُحسب وقت الإنسان، ثم تُعاد نافذة الاستقرار | `us/src/core/completion.ts:40-43` |
| لا يعيد السكربت إرسال رسالة لم يتأكد قبولها. يبلغ `SEND_FAILED` | `us/src/core/requestManager.ts:48-50`، `:94` |

### في الجسر
| السلوك | المكان |
|---|---|
| استقبال الحالة وتحويلها إلى `WAITING_FOR_USER` أو `SESSION_EXPIRED` أو `RATE_LIMITED` | `bridge/ws_userscript.py:40-45` و`:255-285` |
| الحالات المحجوبة (تتوقف فيها الطابور حتى Resume): `WAITING_FOR_USER` و`RATE_LIMITED` و`SESSION_EXPIRED` | `bridge/protocol.py:50-51` |
| حالة "ok" من الصفحة لا تفك الحجب. الإنسان وحده يفكه | `bridge/ws_userscript.py:269-274` |
| الأوامر المسموحة أثناء الحجب: `read_last_reply` و`selector_test` و`stop` فقط | `bridge/protocol.py:92-94`، تنفيذها في `bridge/hub.py:358-366` |
| `Resume` يعيد التبويب إلى READY ويرسل `resumed` للصفحة، والصفحة تفحص من جديد وتعيد الحجب إن بقي الحاجز | `bridge/hub.py:270-278` |
| الانقطاع أثناء الحجب لا يمسح الحجب | `bridge/hub.py:264-266` |
| إن انقطع التبويب وطلب قيد التنفيذ: حالة `uncertain` ولا يُعاد الإرسال تلقائياً | `bridge/hub.py:248-258` |
| عند إعادة تحميل الصفحة وفيها طلب جارٍ يُسجَّل إرسال غير مؤكد | `bridge/ws_userscript.py:180-184` |

## 4) في الـ backend (الوكيل)

| السلوك | المكان |
|---|---|
| مراقبة التبويب كل فترة؛ إذا كانت حالته محجوبة يُرسل تلميح `waiting_for_user`، وعند زوالها `resumed` | `app/connections/browser.py:155-170` |
| عند `waiting_for_user` يُنشر حدثا `agent.waiting` و`browser.waiting_for_user`. وعند `resumed` يُخصم وقت الانتظار من مهلة التشغيل | `app/runtimes/native.py:215-240` |
| الأخطاء القابلة للاستئناف تُوقف الوكيل مؤقتاً ولا تفشله: `SESSION_EXPIRED` و`RATE_LIMITED` و`USER_ACTION_REQUIRED` و`bridge_unavailable` و`SELECTOR_NOT_FOUND` | `app/runtimes/native.py:38`، المعالجة في `:496-506` |
| إرسال غير مؤكد يوقف التشغيل ولا يعيد الإرسال | `app/runtimes/native.py:497-499` |
| إظهار الحالة في الواجهة: الروبوت يتحول إلى "يحتاج إنساناً" | `apps/web/src/features/bridge-room/stations.ts:44-51`، `Robot.tsx:37` |

## 5) متى يستأنف الوكيل

الوكيل يستأنف بعد أن يضغط الإنسان Resume في واجهة المتصفح الحي (Live Browser) أو عبر واجهة الجسر. NEXUS لا يتفاعل مع التحقق نفسه. والمواصفة في `docs/SPEC.md:520`.

## 6) قيود الجسر

| القيد | القيمة | المكان |
|---|---|---|
| عنوان الاستماع | `127.0.0.1` فقط، غير قابل للتغيير عمداً | `bridge/config.py:9` |
| منفذ الجسر | 4317 (`NEXUS_BRIDGE_PORT`) | `bridge/config.py:35` |
| حجم الطلب | 120,000 حرف | `bridge/protocol.py:17`، `us/src/core/limits.ts:1` |
| حجم الرد | 200,000 حرف | `bridge/protocol.py:18`، `us/src/core/limits.ts:2` |
| الأحداث المحفوظة لكل تبويب | آخر 50 | `bridge/protocol.py:19`، `bridge/hub.py:135` |
| الطلبات المنتهية المحفوظة | 500 | `bridge/hub.py:50` |
| صلاحية رمز الإقران | 300 ث، و5 محاولات | `bridge/config.py:42-43` |
| صلاحية الجلسة | 120 ث | `bridge/config.py:44` |
| نبض الاتصال | كل 15 ث | `bridge/config.py:45` |
| مهلة الرسالة الأولى hello | 10 ث | `bridge/config.py:46` |
| مهلة الطلب الافتراضية | 120 ث | `bridge/config.py:47` |
| مهلة الأمر الافتراضية | 60 ث | `bridge/config.py:48` |
| منع تكرار الطلب | مفتاح `idempotency_key` يتجاهل التكرار | `bridge/hub.py:310`، `:340` |
| طابور لكل تبويب | طلب واحد في كل مرة، والبقية تنتظر | `bridge/hub.py:132`، `:367` |
| حد المشتركين | يُسقَط المشترك البطيء إن تجاوز 1000 رسالة | `bridge/hub.py:187-190` |
| قبول الصفحات | فقط الأصول المدرجة في محوّل مفعّل وشروطه مؤكدة، وإلا يُغلق الاتصال بالرمز 4403 | `bridge/ws_userscript.py:75-79`، `bridge/adapters.py:131-145` |
| السكربت يتصل بجسر محلي فقط | `127.0.0.1` أو `localhost` | `us/src/security/origin.ts:4-11` |
| السكربت يعمل فقط على أصول المحوّل | | `us/src/security/origin.ts:14-16` |
| رموز الإغلاق | 4400، 4401، 4403، 4404، 4408، 4409، 4410، 4426 | `bridge/protocol.py:22-32` |
| رمز الجسر | مطلوب لكل استدعاء، وبدونه ترجع 401 | `scripts/check.sh` (فحص startup) |
| اتصال الـ backend بالجسر | مهلة 10 ث للطلبات، و3 ث لفحص الصحة | `app/connections/bridge_client.py:25`، `:41`، `:55` |
| مهلة اكتمال الرد (عامة) | 600 ث، وبدء الرد 15 ث، وخمول 5 ث، واستقرار 1.5 ث | `us/adapters/generic.yaml:42-46` |
| مهلة الاكتمال (التجريبي mock) | 30 ث، وبدء 5 ث، وخمول 1.5 ث، واستقرار 0.8 ث | `us/adapters/mock.yaml:52-56` |
| مهلة الاكتمال الفعلية | الأصغر بين مهلة الطلب ومهلة المحوّل | `us/src/core/completion.ts:27` |
| مهلة نموذج الـ backend | 180 ث | `app/core/config.py:34`، `app/connections/base.py:49` |

## 7) قيود الأتمتة (الوكيل والفريق والأوامر)

### أوامر وكيل الصفحة
| القيد | المكان |
|---|---|
| الأوامر المسموحة فقط: `new_session` و`submit` و`keep_working` و`stop` و`read_last_reply` و`selector_test` و`select_repo` و`create_pr` و`close_feedback` | `bridge/protocol.py:81-106`، تنفيذها في `us/src/core/agentCommands.ts` |
| السكربت ينقر فقط العناصر الظاهرة المعرّفة في المحوّل (selectors)، وإلا `SELECTOR_NOT_FOUND` | `us/src/core/requestManager.ts:66-69` |
| حد استدعاءات الأدوات عند المزوّد `TOOL_CALL_LIMIT` | `us/src/core/requestManager.ts:56-58`، `us/src/core/pageState.ts:86-87` |
| حالات صفحة الوكيل: ready، generating، idle، keep_working_visible، tool_call_limit، pr_ready، needs_human، offline | `bridge/protocol.py:54-62`، `us/src/core/pageState.ts:76-94` |

### حدود الوكيل في الـ backend
| القيد | الافتراضي (الأقصى) | المكان |
|---|---|---|
| عدد الخطوات `max_steps` | 30 (200) | `app/services/agents.py:24-27` |
| زمن التشغيل `timeout_s` | 1800 ث (14400) | `app/services/agents.py:24-27` |
| استدعاءات الأدوات `max_tool_calls` | 30 (200) | `app/services/agents.py:24-27` |
| توقف عند تكرار الإجراء نفسه 3 مرات `LOOP_DETECTED` | | `app/runtimes/native.py:515-521` |
| تجاوز عدد الاستدعاءات `TOOL_LIMIT` | | `app/runtimes/native.py:508-513` |
| الكلمات المحظورة (حاجز حماية) `GUARDRAIL_BLOCKED` | حتى 50 كلمة | `app/runtimes/native.py:414-418`، `app/services/agents.py:36-38` |
| محاولتا إصلاح لصيغة الأدوات النصية | 2 | `app/runtimes/textproto.py` (`MAX_REPAIRS`) |
| معدل الطلبات | 3000 في الدقيقة (0 يعطّله) | `app/core/config.py:36` |

### الموافقات والأمان
| القيد | المكان |
|---|---|
| الأفعال الحساسة تحتاج موافقة بشرية | `app/runtimes/tooling.py:58`، `app/tools/registry.py:207` |
| الدمج في `main` يحتاج موافقة | `app/workforce/task_runner.py:533`، الانتظار في `:86` |
| قائمة الأدوات المسموحة لكل وكيل | `app/tools/gateway.py:53` |
| البيئة المعزولة: بلا شبكة وبلا صلاحيات | `app/sandbox/docker.py:102-111` |

### حدود الفريق والتوازي
| القيد | المكان |
|---|---|
| الحد الأقصى للتوازي 64 (`NEXUS_MAX_PARALLEL`) | `app/core/capacity.py`، `app/workforce/engine.py` |
| إعادة المحاولة وإعادة التخطيط وجولات المراجعة وزمن المهمة | `app/workforce/context.py:24`، `:32` |
| 20 مهمة كحد أقصى في الخطة | `app/workforce/plan.py:10` |

للقائمة الأوسع للقيود غير المتعلقة بالجسر انظر `docs/LIMITS.md`.

## 8) ما لا يوجد في الكود

- لا يوجد أي كود يحلّ الكابتشا أو يتجاوزها أو يستعمل خدمة خارجية لحلها.
- لم أجد في الكود مهلة مخصصة لانتظار الإنسان. وقت الانتظار لا يُحسب من مهلة الوكيل (`app/runtimes/native.py:215-240`) ولا من مهلة اكتمال الرد (`us/src/core/completion.ts:40-43`). لم أختبر هذا عملياً مع كابتشا حقيقية.
- لا توجد إعادة محاولة تلقائية بعد `uncertain_submission` حتى لا يتكرر الإرسال.
