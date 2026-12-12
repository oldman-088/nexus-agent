# مراجعة الاختبارات المعدلة خلال P0–P6 (الفرق `1d37900..1b2701c`)

أُضيفت ملفات جديدة (`test_check_integrity.py`, `test_db_close.py`, `test_security_review.py`,
`test_worker_session_resume.py`, `test_http_transport.py`, `worker-activity.spec.ts`)، وليست ضمن هذه المراجعة.
الجدول يغطي كل اختبار **كان موجودًا** وتغير.

## تعديلات كشفت مشكلة، وصُححت في P7

| الاختبار | ما كان يفحصه | لماذا عُدّل | مبرر؟ | التصحيح |
|---|---|---|---|---|
| `hardening.spec.ts` · the first-run tour is offered… | المستخدم الجديد تُعرض عليه الجولة على الصفحة الأولى | صارت المحادثة هي الصفحة الأولى فغُيّر المسار إلى `/dashboard` | **لا**: أخفى تراجعًا (المستخدم الجديد لم يعد يرى الدعوة) | الدعوة صارت على صفحة المحادثة أيضًا، وأُعيد المسار `/` |
| `mission.spec.ts` · team mission through the UI | إنشاء فريق من وكلاء أُنشئوا للتو | أضيف `app.reload()` لأن زر الفريق بقي معطلًا | **لا**: أخفى بيانات قديمة في الواجهة | `useAgents` يجلب عند فتح الصفحة، وحُذف `reload` |
| `mission.spec.ts` · الموافقات | عند كل موافقة دمج تظهر محطة «يحتاجك» | خُفف إلى «مرة واحدة على الأقل» بسبب سباق مع زر يزول | **جزئيًا** | استُعيد التأكيد لكل موافقة **معلقة في الخلفية**، مع بقاء علاج السباق |
| `mvp.spec.ts`, `desktop.spec.ts` | بعد التسجيل تظهر الصفحة الرئيسية | أضيف انتقال إلى `/dashboard` | نعم، لكن لم يعد يُفحص أين يهبط المستخدم | أضيف تأكيد أن الهبوط على المحادثة |
| `resilience.spec.ts` · reloading the provider page mid-request… | إعادة التحميل تعطي `UNCERTAIN_SUBMISSION` دون إعادة إرسال | يُمسح `nexus.resume` لأن الاستئناف أضيف لاحقًا | نعم لهذه الحالة (صفحة فقدت حالتها)، لكن الاستئناف نفسه لم يكن مختبرًا | أضيف `a page reload mid-answer carries on reading it…` (رد كامل، إرسال واحد) |
| `test_d_worker_session.py` · hostile file text… | لا يمكن للنموذج حذف ملف ولا الخروج من المستودع | صار `delete` أداة حقيقية فاستُبدل بـ`shred` | جزئيًا: سقطت محاولة الحذف الضارة | أضيف `delete` لمسار خارج المستودع |

## تعديلات مبررة دون تغيير لاحق

| الاختبار | التغيير | السبب |
|---|---|---|
| `test_d_worker_session.py` · inspects/writes/runs/fixes | 3 استدعاءات فحص بدل 2 | البوابة تعيد الفحص على الملفات المحفوظة (أقوى من قبل) |
| `test_d_worker_session.py` · knowledge (اختباران) | الأداة `knowledge_search`، ورسالة الرفض من بوابة الصلاحيات | توحيدها مع أدوات المحادثة |
| `test_m3_verification.py` | الملفات `bytes`، و`FakeManager.reset` | الفحص يرسل كل الملفات كما هي، ويفرّغ الحاوية |
| `test_missions.py` · conflicting changes | تأخير النموذج 250ms | التعارض يحتاج تداخل العاملين؛ التأكيدات نفسها |
| `test_autonomy.py`, `test_team_leaders.py`, `test_bridge.py`, `test_idempotency.py` | تنسيق و lint فقط | لا تغيير في التأكيدات |
| `conftest.py` | تفريغ التعليق إلى ملف | أداة تشخيص |
| `workActivity.test.tsx` | إضافات فقط | |
| `tests/e2e/backend.ts` | يسمح بتشغيل خلفية بنص مبرمج | لاختبار نشاط العامل |
| 7 ملفات `*-a11y/platform/workspace.spec.ts` | مجلد اللقطات قابل للتغيير | حتى لا يغيّر التشغيلُ ملفات المستودع |

## خلاصة

ثلاثة تعديلات أضعفت التأكيد أو أخفت مشكلة (الجولة، الوكلاء القدامى، الموافقات)، وثلاثة تركت فجوة تغطية. صُححت كلها.

## تغييرات P8 (سلوك تغيّر عمدًا بنص التكليف: `NOT RUN` و`INCOMPLETE` تحجبان)

| الاختبار | كان يؤكد | صار يؤكد |
|---|---|---|
| `test_m3_verification.py` · when the sandbox cannot run… | المهمة تكتمل والمراجع يُخبر بـ`NOT RUN` | لا PR ولا مراجعة، ورمز `CHECKS_NOT_RUN` |
| `test_m3_verification.py` · without a sandbox… | تكتمل مع «were not run» | تُحجب بـ`CHECKS_NOT_RUN` (أُعيدت تسمية الاختبار) |
| `test_d_worker_session.py` · a tool the worker may not use… | تكتمل لأن باقي العمل مسموح | الفحص المطلوب لم يعمل، فتفشل بـ`PERMISSION_DENIED` |
| `test_d_worker_session.py` · step limit | تكتمل بما كُتب | `test_a_session_cut_by_the_step_limit_is_not_accepted` |
| `test_check_integrity.py` · project too big (اختباران) | تكتمل والمراجع يُخبر بـ`INCOMPLETE` | تُحجب بـ`CHECKS_INCOMPLETE`، ويبقى تسجيل `incomplete` مؤكدًا |
| `scripted_backend.py` (اختبار المتصفح) | الفحص `NOT RUN` دائمًا | `NOT RUN` أول مرة ثم ينجح، لأن البوابة تشترط النجاح |

## تغيير P10

| الاختبار | كان | صار | السبب |
|---|---|---|---|
| `test_d_worker_session.py` · prompt stays inside the window | يملأ السجل بقراءة الملف نفسه 5 مرات | 5 قراءات مختلفة | التكرار المتطابق صار يوقف الجلسة (`LOOP_DETECTED`). التأكيدات نفسها |

## تغيير P12

| الاختبار | كان | صار | السبب |
|---|---|---|---|
| `test_missions.py` · unparsable reviewer answer | يختار المراجعات بوجود العلامة في أي مكان من الموجّه | يختارها بعنوان الـ PR. التأكيدات نفسها | المراجع صار يرى هدف المالك، وفيه العلامة |

## تغيير P17 (توقيت)
| الاختبار | كان | صار | السبب |
|---|---|---|---|
| `test_approval_policies.py` · merge to main waits for a human | ينتظر 0.5 ثانية ثابتة ثم يتحقق من وجود طلب الموافقة | ينتظر ظهور الطلب (حتى 40 ثانية)، ثم 0.5 ثانية، ثم التأكيدات نفسها | فشل مرة في المجموعة الكاملة. أُعيد إنتاج الفشل بتأخير فحص git ثانيتين |

## تغييرات جولة المالك (2026-12-12)
| الاختبار | كان | صار | السبب |
|---|---|---|---|
| `test_approval_policies.py` · merge to main waits for a human | — | أضيف `noqa: ASYNC110` | تنبيه lint في حلقة الانتظار المضافة في التعديل السابق، وكان قد سُجل دونه |
| `test_browser_tool.py` · الحاوية | حاوية واحدة (`container_args`) | حاويتان وشبكة داخلية (`browser_args`، `proxy_args`) | تغير التصميم. التأكيدات القديمة (لا مجلدات ولا امتيازات، الإزالة عند الإلغاء) باقية وتشمل الحاويتين |
| `test_browser_tool.py` · البديل المحلي | السكربت يشغّل وسيطه داخله | وسيط وبرنامج متصفح كعمليتين | يطابق التصميم الجديد. تأكيدات المواقع نفسها |
