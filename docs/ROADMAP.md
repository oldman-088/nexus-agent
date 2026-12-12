# خارطة الطريق المتبقية — NEXUS Autonomous Multi-Agent Workforce

تكمل ما أُنجز في P0–P6 (انظر `IMPLEMENTATION_STATUS.md`). التكليف: `AUTONOMY_MANDATE.md`.
أسماء الاختبارات المكتوبة بخط `code` هي الاختبارات التي يُقبل بها كل معيار. علامة ✅ = موجود وناجح، ⬜ = سيُكتب.

## فجوات مثبتة بالقراءة (2026-12-12، عند `1b2701c`)

1. بوابة الفحص (`task_runner._check`) لا ترفض إلا فحصًا **فشل**. `NOT RUN` و`INCOMPLETE` والأمر المرفوض تمر إلى
   المراجعة والدمج (تلقائيًا إن كانت سياسة `merge_main = auto`). يخالف قاعدة إلزامية.
2. جلسة بلغت حد الخطوات دون `FINAL` تُفتح لها PR وتُدمج مع ملاحظة نصية فقط.
3. الدمج يأخذ رأس الفرع وقت الدمج، ولا يسجل أي commit راجعه المراجع.
4. إعادة التخطيط تنشئ مهامًا بهويات جديدة، فقد تُكرر عملية خارجية نفذتها المهمة القديمة (مفتاح العملية مبني على المهمة).
5. لا استرجاع تلقائي للذاكرة أو المعرفة حسب المهمة (أدوات يطلبها العامل فقط).
6. حاوية الفحص واحدة لكل تشغيل مهمة، تُفرَّغ بين الفحوص ولا تُفصل لكل عامل.
7. لا أداة متصفح للعمال.

## المراحل وترتيبها

```
P7 تثبيت الأساس
 └─ P8 البوابات الإلزامية   (قُدّمت على الأولويات لأن قاعدة إلزامية مخروقة الآن)
     ├─ P9  معمارية التنفيذ المشتركة ── P10 حلقة الأدوات ── P11 الذاكرة والمعرفة
     ├─ P12 التخطيط وإعادة التخطيط ── P13 استئناف الجلسات
     ├─ P14 دورات المراجعة
     └─ P15 المتابعة والتقارير والمخرجات
P16 الأمن والعزل (بعد P10) ── P17 أداة المتصفح
```

## P7 — تثبيت الأساس

يُعاد استخدام: مجموعة الاختبارات، `NEXUS_TEST_HANG_DUMP`، حارس `app/db/base.py`.

| معيار القبول | الاختبار |
|---|---|
| مراجعة الاختبارات المعدلة وتوثيقها | `docs/TEST_CHANGES_REVIEW.md` |
| استئناف إعادة التحميل يُختبر مباشرة | ✅ e2e `a page reload mid-answer carries on reading it and never sends the prompt again` |
| دعوة الجولة تظهر على الصفحة الرئيسية | ✅ e2e `the first-run tour is offered, walks through, stays dismissed and can be reopened (ar/en)` |
| مجموعة الخلفية كاملة في عملية واحدة | تشغيل `pytest apps/backend/backend_tests` |
| إصدار aiosqlite مثبت ومحروس | ✅ `test_the_guard_is_for_the_installed_aiosqlite`, `test_closing_a_connection_that_was_already_told_to_stop_returns` |

## P8 — البوابات الإلزامية

يُعاد استخدام: `verify.verdict/overflow`, `AttemptFailed`, `_pr_waiting_for_review`, `parse_verdict`.
لم يلزم ترحيل قاعدة بيانات: البوابة قبل فتح الـ PR، وcommit المُراجَع يُمرَّر إلى الدمج.

| معيار القبول | الاختبار |
|---|---|
| `NOT RUN` لا يفتح PR ولا يدمج، حتى مع `auto` | ✅ `test_a_required_check_that_did_not_run_blocks_the_merge` |
| `INCOMPLETE` كذلك | ✅ `test_an_incomplete_check_blocks_the_merge` |
| الأمر المرفوض يعيد المهمة للعامل | ✅ `test_a_refused_check_sends_the_work_back` |
| جلسة بلغت الحد دون FINAL لا تُقبل | ✅ `test_a_session_cut_by_the_step_limit_is_not_accepted` |
| موافقة المراجع بالنص لا تتجاوز البوابة | ✅ `test_an_approving_review_cannot_override_a_blocked_check` |
| المراجع لا يراجع عمله | ✅ `test_an_author_can_never_review_their_own_change` |
| لا يُدمج إلا commit الذي رُوجع | ✅ `test_a_branch_changed_after_review_is_not_merged` |
| السلوك دون فحوص مطلوبة كما هو | ✅ `test_conflicting_changes_are_detected_and_redone_on_top_of_main` وباقي `test_missions.py` |

المخاطر: على جهاز دون Docker ستتوقف كل مهمة يطلب عاملها فحصًا. هذا مقصود، ويجب أن يظهر سببه بوضوح.

## P9 — معمارية التنفيذ (Workforce ↔ NativeReActRuntime)

وثيقة `docs/ARCHITECTURE_EXECUTION.md` أولًا، ثم التنفيذ خلف مفتاح إعداد مطفأ.

| معيار القبول | الاختبار |
|---|---|
| المفتاح مطفأ افتراضيًا | ✅ `test_the_shared_execution_flag_is_off_by_default` |
| المحادثة لا تتغير بالمفتاحين | ✅ `test_chat_runs_behave_the_same_with_the_flag_off_and_on`, ✅ `test_runtime.py` |
| العامل يستخدم وحدة السياسة نفسها (بلا مفتاح: الجلسة كلها معطلة ما دام `worker_steps = 0`) | ✅ `test_a_worker_repeating_the_same_call_is_stopped`, `test_running_a_check_again_after_a_change_is_not_a_loop` |
| التراجع بإطفاء المفتاح يكمل الجلسات المحفوظة | ✅ `test_turning_the_flag_off_resumes_a_saved_session` |

## P10 — حلقة الأدوات

يُعاد استخدام: `workforce/session.py`, `runtimes/tooling.run_tool_call`.

| معيار القبول | الاختبار |
|---|---|
| حد خطوات ومحاولات | ✅ `test_the_step_limit_cannot_be_set_outside_its_range_by_a_team_or_a_mission` |
| مهلة للجلسة | ✅ `test_a_session_that_runs_out_of_time_is_not_accepted` |
| ميزانية رموز | ✅ `test_a_session_stops_at_its_token_budget` |
| صلاحية عند كل استدعاء | ✅ `test_a_tool_the_worker_may_not_use_is_refused_when_it_is_asked_for` ✅ `test_a_permission_revoked_mid_session_stops_the_next_call` |
| إلغاء | ✅ `test_cancelling_the_mission_stops_a_session_between_its_steps` |
| `worker_steps = 0` افتراضيًا | ✅ `test_worker_steps_are_zero_by_default` |

## P11 — الذاكرة والمعرفة

يُعاد استخدام: خدمتا `memory` و`knowledge`، حد السياق في `briefing`.

| معيار القبول | الاختبار |
|---|---|
| استرجاع خاص بالمهمة ومحدود الحجم | ✅ `test_only_memory_relevant_to_the_task_is_injected_within_its_budget` |
| حسب الصلاحية | ✅ `test_an_agent_never_receives_memory_it_was_not_granted` |
| المحتوى المسترجع بيانات لا تعليمات | ✅ `test_retrieved_knowledge_cannot_pose_as_instructions` |
| لا تخزين للأسرار | ✅ `test_a_secret_is_not_saved_to_memory` |
| تدقيق | ✅ `test_retrieval_is_audited` |

الحدود: البحث لفظي بالمضمّن المدمج (أو Ollama المحلي إن فعّلته)، فجودة الصلة بنموذج حقيقي لم تُقَس. تغيير سلوك: لا يمكن لوكيل حفظ ما يشبه السر في الذاكرة، حتى من المحادثة.

## P12 — التخطيط والاعتماديات والتوازي

يُعاد استخدام: `plan.py`, `formation.py`, `engine.py`.

| معيار القبول | الاختبار |
|---|---|
| المستقلة تعمل معًا، والمعتمدة تنتظر | ✅ `test_m2_mission.py` ✅ `test_independent_tasks_overlap_and_dependents_wait` |
| اكتشاف المهمة المحجوبة | ✅ `test_a_task_behind_a_failed_dependency_is_reported_blocked` |
| إعادة التخطيط لا تكرر عملية خارجية مكتملة | ✅ `test_a_replan_does_not_repeat_a_completed_external_operation` |
| الهدف الأصلي محفوظ | ✅ `test_the_original_objective_survives_every_replan` |

## P13 — استئناف جلسة العامل

يُعاد استخدام: `checkpoints.py`, `recovery.py`، سجل العمليات الخارجية.

| معيار القبول | الاختبار |
|---|---|
| استعادة الخطوات والنتائج | ✅ `test_after_a_crash_the_session_continues_from_its_last_step` |
| عملية نصف مكتملة لا تُعاد | ✅ `test_a_platform_action_cut_off_by_a_crash_is_never_run_twice` |
| قرار الاستعادة في سجل التدقيق | ✅ `test_a_recovery_decision_is_audited` |
| احترام الإلغاء وحد المحاولات | ✅ `test_a_cancelled_mission_is_not_resumed_after_restart` |

## P14 — المراجعة والتصحيح المحدود

| معيار القبول | الاختبار |
|---|---|
| فحوص مطلوبة على مستوى المهمة لا يقررها كاتب التغيير | ✅ `test_a_mission_can_require_a_check_the_worker_did_not_ask_for` |
| المراجع يستلم الملفات المتغيرة فعلًا | ✅ `test_the_reviewer_receives_the_changed_files` |
| طلب التعديل دون عيب محدد لا يُقبل | ✅ `test_a_change_request_must_name_a_problem` |
| حد الدورات | ✅ `test_review_rounds_are_bounded` |
| المخرج النهائي يطابق النسخة المقبولة | ✅ `test_the_delivered_files_are_the_accepted_versions` |

## P15 — المتابعة والتقارير والمخرجات

يُعاد استخدام: `DeliverablesTab`, `files.zip`, صفحة المهمة، أحداث الويب.

| معيار القبول | الاختبار |
|---|---|
| تقرير تنفيذ كامل قابل للتنزيل | ✅ `test_the_execution_report_lists_tasks_reviews_retries_and_failures` |
| تمييز Mock من الحقيقي | ✅ `test_a_mission_on_the_demo_model_is_labelled_mock` |
| المزود والنموذج والتكلفة (الرموز) ظاهرة | ✅ `test_the_report_names_each_provider_model_and_token_cost` |
| لا اقتطاع صامت للأحداث | ✅ vitest `loads every page of a long history` |
| RTL | ✅ e2e `what a worker did and how its work was reviewed (ar/fa)` |

الحدود: التكلفة رموز يبلغها المزود فقط (لا أسعار). سجل التدقيق في الواجهة يعرض آخر 100 مدخل، وهذا لم يُعالج.

## P16 — الأمن والعزل

| معيار القبول | الاختبار |
|---|---|
| لا توسيع صلاحيات بالنص | ✅ `test_model_text_cannot_grant_a_permission` |
| حاوية لكل عامل | ✅ `test_two_workers_never_share_a_sandbox_container` (بمدير وهمي؛ Docker مؤجل) |
| لا أسرار في الموجهات والسجلات والمخرجات | ✅ `test_security_review.py` ✅ `test_a_secret_in_a_file_reaches_no_prompt_log_or_deliverable` |

الحدود: كشف الأسرار بأنماط معروفة (مفاتيح `sk-`/`key-`/`tok-` برقم، GitHub، AWS، Slack، PEM، Bearer). سر بصيغة أخرى لا يُكتشف. تغيير سلوك: لا يُدمج تغيير يضيف ما يطابقها، ولو كان بيانات اختبار وهمية.

## P17 — أداة المتصفح للعمال (`BROWSER_TOOL.md`)

| معيار القبول | الاختبار |
|---|---|
| معطلة افتراضيًا وتحتاج تفعيلًا ومنحًا | ✅ `test_the_browser_tool_is_off_by_default` |
| النطاقات المسموحة فقط | ✅ `test_only_listed_domains_reach_a_browser`, `test_a_redirect_cannot_leave_the_allowed_domains_in_a_real_browser`, `test_a_page_is_read_and_cannot_reach_an_unlisted_site_in_a_real_browser` |
| لا شبكة داخلية | ✅ `test_a_name_that_points_at_this_machine_is_refused_in_a_real_browser` |
| لا كوكيز ولا كلمات مرور | ✅ `test_the_browser_tool_offers_no_cookie_or_password_operation`, `test_the_browser_runs_in_a_disposable_container_with_nothing_of_the_owner` |
| تعليمات الصفحة لا توسّع الصلاحيات، والاستدعاء مسجل | ✅ `test_malicious_page_instructions_do_not_widen_permissions` |
| إلغاء ومهلة | ✅ `test_a_cancelled_or_slow_browser_is_removed`, `test_a_missing_image_or_docker_is_said_plainly` |
| تشغيلها داخل حاوية حقيقية | مؤجل إلى التحقق النهائي |

## قائمة أعمال مرحلة Docker
| العمل | لماذا |
|---|---|
| إضافة `pytest` إلى صورة الفحص، **أو** السماح بتحديد صورة فحص لكل مشروع | الصورة فيها Python فقط، ولا شبكة داخلها لتثبيته، فلا تصلح `python -m pytest` فحصًا إلزاميًا |
| بناء صورة المتصفح وتشغيلها، والتحقق من أن المتصفح لا يصل إلا إلى الوسيط (لا إنترنت ولا مضيف) | العزل لم يُختبر إلا ببديل (`BROWSER_TOOL.md`) |
| التحقق من الفحوص الإلزامية وفحص ناتج الدمج داخل الحاوية الحقيقية | اختُبرت بمدقق بديل |

## مؤجل إلى التحقق النهائي (بإذنك)

Docker الحقيقي، عزل الحاويات، مزودو نماذج حقيقيون، Browser Bridge على مواقع حقيقية، اختبارات الحمل، الانحدار في
بيئة حقيقية، المراجعة الأمنية والمعمارية النهائية، تقييم الإصدار.
