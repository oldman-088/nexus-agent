# الأهداف الأربعة عشر في `AUTONOMY_MANDATE.md` (2026-12-13)

**منفذ** = موجود ومختبر بنموذج تجريبي (Mock). **لا يعني أنه مجرَّب على نموذج حقيقي.**
المسار الكامل من رسالة واحدة: `test_one_message_to_the_manager_ends_in_checked_reviewed_files`،
وبفحوص داخل حاويات حقيقية: `test_the_same_path_with_the_checks_really_run_in_containers`.

| # | الهدف | الحالة | أسماء الاختبارات | الناقص |
|---|---|---|---|---|
| 1 | استقبال هدف واحد بلغة طبيعية | منفذ | `test_a_simple_job_becomes_a_mission_of_the_managers_own_team`، `test_one_message_to_the_manager_ends_in_checked_reviewed_files` | التفويض من المحادثة معطل افتراضيًا ويُشغَّل لكل محادثة |
| 2 | فهمه وتصنيفه | منفذ | `test_a_plain_conversation_gets_an_answer_and_no_mission`، `test_an_unreadable_or_failed_decision_never_starts_work`، `test_ambiguous_objective_triggers_a_clarification_question` | جودة التصنيف رهن النموذج الحقيقي |
| 3 | تقسيمه إلى مهام ومهام فرعية واعتماديات | **جزئي** | `test_valid_plan_with_parallel_tasks`، `test_invalid_plans_are_rejected_with_a_reason`، `test_dependent_task_waits_for_the_parallel_ones` | لا توجد مهام فرعية متداخلة: قائمة مسطحة باعتماديات، بحد 12 مهمة |
| 4 | اختيار العمال بالمهارة والاتصال والتوفر والصلاحية | منفذ | `test_matching_uses_only_registered_data`، `test_unavailable_agents_are_never_picked_and_the_least_busy_wins`، `test_no_suitable_worker_fails_clearly_instead_of_guessing` | — |
| 5 | تشكيل الفرق وتعيين القادة | منفذ | `test_a_complex_job_makes_the_manager_form_a_multidisciplinary_team`، `test_the_manager_forms_squads_around_the_leaders_of_the_teams_it_draws_from` | القائد يؤخذ من فريق دائم له قائد؛ لا يُختار قائد جديد من العدم |
| 6 | التنفيذ المتوازي | منفذ | `test_four_independent_tasks_really_overlap_and_the_dependent_one_waits`، `test_max_concurrency_is_respected` | لم يُقس تحت حمل |
| 7 | مشاركة السياق والملفات والنتائج | منفذ | `test_a_worker_sees_the_contents_of_what_its_dependencies_delivered`، `test_the_second_worker_builds_on_the_first_workers_actual_file` | تنتقل الأعمال **المدمجة** فقط؛ المتوازيان لا يريان عمل بعضهما قبل الدمج |
| 8 | الأدوات والذاكرة والمعرفة وMCP وsandbox | **جزئي** | `test_a_worker_inspects_writes_runs_sees_the_failure_fixes_and_finishes`، `test_platform_tools_obey_the_agents_tool_list_and_permissions`، `test_a_worker_remembers_and_finds_it_again_in_a_later_mission`، `test_stdio_mcp_server_runs_inside_the_sandbox` | أدوات العامل معطلة افتراضيًا (`worker_steps=0`)؛ في الـ sandbox فحوص Python فقط لا طرفية حرة؛ MCP داخل المهمة اختُبر بأداة بديلة لا بخادم حقيقي |
| 9 | استعمال المتصفح عند الحاجة | **جزئي** | `test_a_listed_page_is_read_and_nothing_else_is_reached` (Docker)، `test_page_reading_is_off_unless_the_agent_is_granted_it` | **قراءة فقط** (`browser_read`)، معطلة افتراضيًا. لا نقر ولا كتابة. وBrowser Bridge وسيلة اتصال بالنماذج، لا أداة يتصفح بها العامل |
| 10 | المراقبة واكتشاف الفشل وإعادة التخطيط وإعادة التوزيع | منفذ | `test_retries_run_out_then_the_planner_replans_around_the_failed_task`، `test_failed_worker_is_replaced_by_a_recruited_one_and_the_mission_completes`، `test_checks_waiting_their_turn_are_not_taken_for_a_stalled_worker` | خدمات خارجية حقيقية لم تُجرَّب |
| 11 | الاسترداد دون تكرار العمليات الخارجية | منفذ | `test_after_a_crash_the_session_continues_from_its_last_step`، `test_a_platform_action_cut_off_by_a_crash_is_never_run_twice`، `test_a_replan_does_not_repeat_a_completed_external_operation` | فشل متقطع واحد غير مفسَّر في `test_a_provider_that_cannot_be_asked_is_never_sent_the_request_again` |
| 12 | المراجعة والتصحيح بدورات محدودة | منفذ | `test_requested_changes_send_the_task_back_with_the_feedback`، `test_review_rounds_are_bounded`، `test_the_delivered_files_are_the_accepted_versions` | — |
| 13 | ملفات قابلة للتنزيل وتقرير إنجاز | منفذ | `test_the_zip_holds_exactly_the_merged_files`، `test_the_execution_report_lists_tasks_reviews_retries_and_failures`، `test_the_final_report_lands_in_the_conversation_once` | — |
| 14 | سجل كامل للقرارات والأحداث والتاريخ والكلفة | **جزئي** | `test_every_call_is_recorded_on_the_mission_with_its_agent_and_task`، `test_every_entry_is_reachable_a_page_at_a_time_even_with_equal_times`، `test_the_report_names_each_provider_model_and_token_cost` | الكلفة **عدد tokens** حين يُبلغ عنه المزود فقط؛ لا حساب مالي |

**الخلاصة:** منفذ 10، جزئي 4 (3 و8 و9 و14)، غير منفذ 0.
