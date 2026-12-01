# تقرير قيود الوكلاء والأتمتة والكابتشا و Browser Bridge

فرع `open-parallelism`، 2026-12-01. وُلّدت المواقع آلياً بالبحث في ملفات الكود والمحوّلات والمخططات.

- كل رقم هو سطر **يطابق مصطلحات القيد**، ويشمل التعريف والاستخدام. قد تظهر مطابقات عرضية، وقد يفوت سطر لا يحوي المصطلح.
- لا يشمل `docs/` وملفات الترجمة والملفات المولّدة.
- هذه حمايات مقصودة، وأغلبها تشترطه `docs/SPEC.md` (القسم 3). التقرير للمراجعة والاختبار.

## أولاً: قيود الوكلاء

### حدود الخطوات
يوقف الوكيل عند بلوغ عدد الخطوات.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/runtimes/native.py` | 208, 261, 262, 333, 334 |
| `apps/backend/app/services/agents.py` | 25 |
| `apps/web/src/features/agents/components/AgentForm.tsx` | 28, 130 |
| `apps/web/src/features/backend/api/schemas.ts` | 15 |

**الاختبارات:** `apps/backend/backend_tests/test_agents.py`، `apps/backend/backend_tests/test_hardening.py`، `apps/backend/backend_tests/test_runtime.py`، `apps/backend/backend_tests/test_sandbox.py`، `tests/e2e/workspace.spec.ts`

### حدود الزمن
يوقف التشغيل عند انتهاء وقته.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/core/config.py` | 34, 58 |
| `apps/backend/app/main.py` | 133, 174 |
| `apps/backend/app/runtimes/context.py` | 31 |
| `apps/backend/app/runtimes/native.py` | 264, 336, 399, 442 |
| `apps/backend/app/workflows/nodes.py` | 53, 176, 230, 237 |

**الاختبارات:** لا يوجد اختبار يذكر هذه الأسماء نصاً (قد يكون السلوك مختبراً بأسماء أخرى)

### حدود استدعاء الأدوات
يمنع الإفراط في استخدام الأدوات.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/runtimes/native.py` | 208, 513, 515 |
| `apps/backend/app/services/agents.py` | 27 |
| `apps/web/src/features/agents/components/AgentForm.tsx` | 28, 131 |
| `apps/web/src/features/backend/api/schemas.ts` | 15 |

**الاختبارات:** `apps/backend/backend_tests/test_agents.py`، `apps/backend/backend_tests/test_runtime.py`، `apps/backend/backend_tests/test_sandbox.py`، `tests/e2e/workspace.spec.ts`

### كشف التكرار
يوقف وكيلاً يكرر الإجراء نفسه.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/runtimes/native.py` | 520 |

**الاختبارات:** `apps/backend/backend_tests/test_runtime.py`

### قائمة الأدوات المسموحة
الوكيل لا يستخدم إلا أدواته.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/runtimes/tooling.py` | 36 |
| `apps/backend/app/tools/gateway.py` | 53 |
| `apps/backend/app/tools/platform.py` | 50 |
| `apps/backend/app/tools/registry.py` | 109, 117 |

**الاختبارات:** `apps/backend/backend_tests/test_runtime.py`، `apps/backend/backend_tests/test_tools.py`، `apps/backend/backend_tests/test_workflows.py`

### الموافقات
الفعل الحساس ينتظر قرار الإنسان.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/api/routes_system.py` | 72 |
| `apps/backend/app/db/models.py` | 295 |
| `apps/backend/app/main.py` | 101, 106, 109 |
| `apps/backend/app/mcp/service.py` | 77 |
| `apps/backend/app/runtimes/tooling.py` | 38, 58 |
| `apps/backend/app/services/agents.py` | 51, 57, 89, 90 |
| `apps/backend/app/tools/gateway.py` | 23, 42, 62 |
| `apps/backend/app/tools/registry.py` | 42, 207 |
| `apps/backend/app/workflows/nodes.py` | 144, 150 |
| `apps/backend/migrations/versions/0001_initial_schema.py` | 44 |
| `apps/web/src/features/agents/components/AgentForm.tsx` | 27 |
| `apps/web/src/features/agents/components/RuntimeField.tsx` | 20 |
| `apps/web/src/features/agents/components/ToolsField.tsx` | 21, 24, 38, 42, 44 |
| `apps/web/src/features/backend/api/schemas.ts` | 28, 186 |

**الاختبارات:** `apps/backend/backend_tests/test_agents.py`، `apps/backend/backend_tests/test_platform.py`، `apps/backend/backend_tests/test_restart.py`، `apps/backend/backend_tests/test_tools.py`

### المضيفون المسموحون
طلبات HTTP محصورة بمضيفين محددين.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/main.py` | 327 |
| `apps/backend/app/tools/registry.py` | 107 |
| `apps/backend/app/workflows/nodes.py` | 143, 335, 338 |
| `apps/web/src/features/agents/components/ToolsField.tsx` | 11, 60 |
| `integrations/browser-bridge/nexus_bridge/app.py` | 26 |
| `packages/contracts/workflow.schema.json` | 230, 232, 267, 269, 282 |

**الاختبارات:** `apps/backend/backend_tests/test_runtime.py`، `apps/backend/backend_tests/test_tools.py`، `apps/backend/backend_tests/test_workflows.py`، `tests/e2e/pages-a11y.spec.ts`

### الحواجز
عبارات محظورة توقف التشغيل.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/runtimes/native.py` | 415, 418, 458 |
| `apps/backend/app/services/agents.py` | 36 |
| `apps/web/src/features/agents/components/AgentForm.tsx` | 31, 47 |
| `apps/web/src/features/agents/components/PlatformField.tsx` | 30 |
| `apps/web/src/features/backend/api/schemas.ts` | 33 |

**الاختبارات:** `apps/backend/backend_tests/test_platform.py`

## ثانياً: قيود الأتمتة

### الإيقاف الطارئ
يوقف كل التشغيلات ويمنع الجديدة.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/api/routes_chat.py` | 214 |
| `apps/backend/app/api/routes_team.py` | 195 |
| `apps/backend/app/core/rbac.py` | 23, 30 |
| `apps/backend/app/main.py` | 85, 194, 195, 258 |
| `apps/backend/app/services/chat.py` | 123, 124 |
| `apps/backend/app/services/missions.py` | 50, 132, 332, 416, 419, 423, 430 |
| `apps/backend/app/services/workflows.py` | 321, 322 |
| `apps/backend/app/workflows/engine.py` | 103 |
| `apps/backend/app/workforce/context.py` | 164 |
| `apps/backend/app/workforce/engine.py` | 92, 167, 472, 473, 539 |
| `apps/web/src/features/events/applyEvent.ts` | 59 |
| `apps/web/src/features/safety/EmergencyStop.tsx` | 11, 16 |

**الاختبارات:** `apps/backend/backend_tests/test_missions.py`، `apps/backend/backend_tests/test_platform.py`، `apps/backend/backend_tests/test_team_api.py`، `apps/backend/backend_tests/test_workflows.py`

### حدود الفريق
العمّال والتوازي والمحاولات والزمن.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/services/missions.py` | 29, 164 |
| `apps/backend/app/services/teams.py` | 15, 56, 59, 62, 75 |
| `apps/backend/app/workforce/context.py` | 25, 33 |
| `apps/web/src/features/teams/TeamDialog.tsx` | 15, 40 |

**الاختبارات:** لا يوجد اختبار يذكر هذه الأسماء نصاً (قد يكون السلوك مختبراً بأسماء أخرى)

### سقوف التوازي
سقوف حماية الجهاز.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/core/capacity.py` | 17, 18, 19 |
| `apps/backend/app/main.py` | 33, 143 |
| `apps/backend/app/sandbox/manager.py` | 22, 157, 159 |
| `apps/backend/app/workforce/context.py` | 16, 26, 27, 34, 35 |
| `apps/backend/app/workforce/engine.py` | 20, 448, 449, 451 |

**الاختبارات:** لا يوجد اختبار يذكر هذه الأسماء نصاً (قد يكون السلوك مختبراً بأسماء أخرى)

### الدمج بموافقة
لا يُدمج شيء في main دون موافقة.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/workforce/task_runner.py` | 553, 565, 575 |
| `apps/web/src/features/bridge-room/CommanderConsole.tsx` | 18 |
| `apps/web/src/features/bridge-room/stations.ts` | 29 |

**الاختبارات:** `apps/backend/backend_tests/test_missions.py`، `apps/backend/backend_tests/test_restart.py`، `apps/web/src/features/bridge-room/stations.test.ts`

### الموافقة على الخطة
الخطة تنتظر المالك ما لم تُفعّل التلقائية.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/db/models.py` | 363 |
| `apps/backend/app/main.py` | 154 |
| `apps/backend/app/services/missions.py` | 44, 67, 187 |
| `apps/backend/app/workflows/nodes.py` | 34, 265 |
| `apps/backend/app/workforce/engine.py` | 402 |
| `apps/backend/migrations/versions/0002_teams_missions_tasks_prs_messages.py` | 75 |
| `apps/web/src/features/backend/api/teamQueries.ts` | 87 |
| `apps/web/src/features/backend/api/teamSchemas.ts` | 37 |
| `apps/web/src/features/missions/MissionsPage.tsx` | 37 |
| `packages/contracts/workflow.schema.json` | 198, 200 |

**الاختبارات:** `apps/backend/backend_tests/test_missions.py`، `apps/backend/backend_tests/test_restart.py`، `apps/backend/backend_tests/test_team_api.py`، `apps/web/src/features/bridge-room/stations.test.ts`، `tests/e2e/team.ts`

### حدود مسارات العمل
عدد العقد والعمق.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/workflows/definition.py` | 25, 26, 27, 185, 234, 235, 252 |

**الاختبارات:** لا يوجد اختبار يذكر هذه الأسماء نصاً (قد يكون السلوك مختبراً بأسماء أخرى)

### الجداول
الفاصل الأدنى والإعادة وحد المرات.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/api/routes_platform.py` | 488, 489, 555, 583 |
| `apps/backend/app/db/models.py` | 646, 647 |
| `apps/backend/app/schedules/runner.py` | 76, 145 |
| `apps/backend/app/schedules/timing.py` | 10, 28, 29 |
| `apps/backend/migrations/versions/0005_platform.py` | 120, 121 |
| `apps/web/src/features/backend/api/platformQueries.ts` | 20 |
| `apps/web/src/features/schedules/ScheduleForm.tsx` | 24 |

**الاختبارات:** `apps/backend/backend_tests/test_platform.py`

### معدل الطلبات
يحد طلبات الواجهة البرمجية.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/core/config.py` | 36, 59 |
| `apps/backend/app/core/ratelimit.py` | 13 |
| `apps/backend/app/main.py` | 36, 312 |

**الاختبارات:** `apps/backend/backend_tests/test_hardening.py`

### عزل التنفيذ
الكود يعمل في حاوية مقيدة بلا شبكة.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/sandbox/docker.py` | 102, 103, 109, 111, 112 |

**الاختبارات:** `apps/backend/backend_tests/test_sandbox.py`

## ثالثاً: الكابتشا والتحقق البشري وشروط المزوّد

### قواعد التوقف
ما يعدّه المحوّل تحققاً يحتاج إنساناً (كابتشا، تحقق، دخول، شروط).

| ملف الكود | الأسطر |
|---|---|
| `integrations/userscript/adapters/generic.yaml` | 18 |
| `integrations/userscript/adapters/mock.yaml` | 28 |
| `integrations/userscript/src/core/pageState.ts` | 51 |
| `integrations/userscript/src/types.ts` | 33 |
| `packages/contracts/adapter.schema.json` | 8, 49 |

**الاختبارات:** لا يوجد اختبار يذكر هذه الأسماء نصاً (قد يكون السلوك مختبراً بأسماء أخرى)

### اكتشاف التحقق في الصفحة
السكربت يفحص الصفحة ويتوقف ولا يحل التحقق.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/core/security.py` | 10, 24 |
| `integrations/userscript/adapters/generic.yaml` | 20, 21, 22, 24, 25, 26, 27, 29, 32 |
| `integrations/userscript/adapters/mock.yaml` | 31, 32, 34, 35, 37, 39 |
| `integrations/userscript/src/core/pageState.ts` | 33, 51, 53, 55, 57 |
| `packages/contracts/adapter.schema.json` | 50 |

**الاختبارات:** `apps/backend/backend_tests/test_connections.py`، `apps/web/src/features/bridge/bridge.test.ts`، `integrations/userscript/test/core.test.ts`، `integrations/userscript/test/requests.test.ts`، `tests/e2e/takeover.spec.ts`

### حالة انتظار الإنسان
التبويب يتوقف حتى يحل المالك التحقق ويستأنف.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/analytics/service.py` | 20, 97, 131 |
| `apps/backend/app/connections/base.py` | 68, 96, 111 |
| `apps/backend/app/connections/browser.py` | 29, 82, 162 |
| `apps/backend/app/runtimes/native.py` | 38, 221, 228, 229 |
| `apps/web/src/features/backend/api/platformQueries.ts` | 33 |
| `apps/web/src/features/backend/api/schemas.ts` | 79 |
| `apps/web/src/features/bridge-room/Hud.tsx` | 10 |
| `apps/web/src/features/bridge-room/Robot.tsx` | 37 |
| `apps/web/src/features/bridge-room/stations.ts` | 4, 51 |
| `apps/web/src/features/bridge/api/schemas.ts` | 13, 29, 176 |
| `apps/web/src/features/bridge/hooks/useBridgeEvents.ts` | 26, 54 |
| `apps/web/src/features/chat/components/RunBlock.tsx` | 78 |
| `apps/web/src/features/command-palette/CommandPalette.tsx` | 77 |
| `apps/web/src/features/connections/components/TabStateBadge.tsx` | 13 |
| `apps/web/src/features/connections/components/TabsCard.tsx` | 74 |
| `apps/web/src/features/connections/states.ts` | 4 |
| `apps/web/src/features/live-browser/components/LiveBrowserPanel.tsx` | 27 |
| `apps/web/src/features/observability/ObservabilityPage.tsx` | 43 |
| `apps/web/src/features/platform/ConnectionRow.tsx` | 13 |
| `integrations/browser-bridge/nexus_bridge/protocol.py` | 43, 51, 61, 71, 141 |
| `integrations/browser-bridge/nexus_bridge/ws_userscript.py` | 41, 276, 278 |
| `integrations/userscript/src/core/agentCommands.ts` | 67 |
| `integrations/userscript/src/core/connector.ts` | 239 |
| `integrations/userscript/src/core/errors.ts` | 7 |
| `integrations/userscript/src/core/pageState.ts` | 52, 77 |
| `integrations/userscript/src/core/requestManager.ts` | 25 |
| `integrations/userscript/src/types.ts` | 63, 66 |

**الاختبارات:** `apps/backend/backend_tests/test_connections.py`، `apps/backend/backend_tests/test_events.py`، `apps/web/src/features/bridge-room/stations.test.ts`، `apps/web/src/features/bridge/bridge.test.ts`، `integrations/browser-bridge/tests/test_bridge.py`، `integrations/userscript/test/core.test.ts`، `integrations/userscript/test/requests.test.ts`، `tests/e2e/mission.spec.ts`، `tests/e2e/takeover.spec.ts`

### أوامر الانتظار
أثناء الانتظار: القراءة والإيقاف فقط.

| ملف الكود | الأسطر |
|---|---|
| `integrations/browser-bridge/nexus_bridge/hub.py` | 34, 35, 358, 684 |
| `integrations/browser-bridge/nexus_bridge/protocol.py` | 92, 94 |

**الاختبارات:** لا يوجد اختبار يذكر هذه الأسماء نصاً (قد يكون السلوك مختبراً بأسماء أخرى)

### حدود المزوّد وانتهاء الجلسة
يتوقف ولا يعيد المحاولة آلياً.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/connections/browser.py` | 29 |
| `apps/backend/app/connections/openai_compat.py` | 121 |
| `apps/backend/app/main.py` | 323 |
| `apps/backend/app/runtimes/native.py` | 38 |
| `apps/web/src/features/bridge/api/schemas.ts` | 14, 15 |
| `apps/web/src/features/connections/components/TabStateBadge.tsx` | 14, 15 |
| `apps/web/src/features/connections/states.ts` | 4 |
| `integrations/browser-bridge/nexus_bridge/protocol.py` | 44, 45, 51, 69, 70, 141 |
| `integrations/browser-bridge/nexus_bridge/ws_userscript.py` | 42, 43, 279 |
| `integrations/userscript/adapters/generic.yaml` | 38, 40 |
| `integrations/userscript/adapters/mock.yaml` | 43, 46 |
| `integrations/userscript/src/core/errors.ts` | 5, 6 |
| `integrations/userscript/src/core/pageState.ts` | 53, 54, 55, 56, 78 |
| `integrations/userscript/src/core/requestManager.ts` | 26, 27 |
| `integrations/userscript/src/types.ts` | 34, 66 |
| `packages/contracts/adapter.schema.json` | 57, 58 |

**الاختبارات:** `apps/backend/backend_tests/test_connections.py`، `apps/backend/backend_tests/test_runtime.py`، `integrations/userscript/test/core.test.ts`، `integrations/userscript/test/requests.test.ts`، `tests/e2e/layout-errors.spec.ts`

### عدم إعادة الإرسال
الإرسال غير المؤكد لا يتكرر دون المالك.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/connections/base.py` | 50 |
| `apps/backend/app/connections/bridge_client.py` | 69, 71 |
| `apps/backend/app/connections/browser.py` | 97, 147 |
| `apps/backend/app/runtimes/native.py` | 400, 443, 503 |
| `apps/backend/app/workflows/engine.py` | 228 |
| `apps/backend/app/workflows/nodes.py` | 234 |
| `apps/backend/app/workforce/context.py` | 245 |
| `apps/web/src/features/bridge/api/queries.ts` | 121 |
| `apps/web/src/features/bridge/api/schemas.ts` | 60, 77 |
| `apps/web/src/features/chat/components/RunBlock.tsx` | 45 |
| `apps/web/src/features/connections/components/TestPrompt.tsx` | 45 |
| `integrations/browser-bridge/nexus_bridge/api.py` | 33, 40, 192, 223 |
| `integrations/browser-bridge/nexus_bridge/hub.py` | 69, 99, 255, 293, 299, 308, 310, 311, 322, 338, 340, 341, 348, 477, 582, 599 |
| `integrations/browser-bridge/nexus_bridge/protocol.py` | 73, 225 |
| `integrations/browser-bridge/nexus_bridge/ws_userscript.py` | 182 |
| `integrations/userscript/src/core/connector.ts` | 62 |
| `integrations/userscript/src/core/errors.ts` | 9 |
| `integrations/userscript/src/types.ts` | 85 |
| `packages/contracts/bridge-to-userscript.schema.json` | 57, 61 |

**الاختبارات:** `apps/backend/backend_tests/test_connections.py`، `apps/backend/backend_tests/test_runtime.py`، `apps/backend/backend_tests/test_workflows.py`، `integrations/browser-bridge/tests/test_bridge.py`، `integrations/browser-bridge/tests/test_contracts.py`، `integrations/userscript/test/connector.test.ts`، `integrations/userscript/test/requests.test.ts`، `tests/e2e/layout-errors.spec.ts`، `tests/e2e/resilience.spec.ts`، `tests/e2e/takeover.spec.ts`، `tests/e2e/wizard-stream.spec.ts`

### تأكيد شروط المزوّد
موقع حقيقي لا يعمل قبل تأكيد أن شروطه تسمح.

| ملف الكود                                                       | الأسطر                                     |
| --------------------------------------------------------------- | ------------------------------------------ |
| `apps/backend/app/db/models.py`                                 | 123, 175, 176                              |
| `apps/backend/app/services/connections.py`                      | 39, 112, 113, 114, 116, 155, 156, 212, 345 |
| `apps/backend/migrations/versions/0001_initial_schema.py`       | 65, 66, 361                                |
| `apps/web/src/features/backend/api/queries.ts`                  | 118                                        |
| `apps/web/src/features/backend/api/schemas.ts`                  | 72                                         |
| `apps/web/src/features/bridge/api/schemas.ts`                   | 113, 117, 119                              |
| `apps/web/src/features/connections/components/AdaptersCard.tsx` | 35, 42, 43, 46                             |
| `apps/web/src/features/connections/wizard/steps.tsx`            | 116, 257                                   |
| `apps/web/src/features/platform/AddConnectionDialog.tsx`        | 25, 45                                     |
| `apps/web/src/features/platform/ConnectionRow.tsx`              | 35                                         |
| `integrations/browser-bridge/nexus_bridge/adapters.py`          | 49, 50, 131, 132, 140, 145                 |
| `integrations/browser-bridge/nexus_bridge/api.py`               | 293, 297, 299, 302                         |
| `integrations/userscript/adapters/generic.yaml`                 | 9                                          |
| `integrations/userscript/adapters/mock.yaml`                    | 7                                          |
| `integrations/userscript/src/types.ts`                          | 13                                         |
| `packages/contracts/adapter.schema.json`                        | 8, 15                                      |

**الاختبارات:** `apps/backend/backend_tests/test_connections.py`، `integrations/browser-bridge/tests/test_bridge.py`

## رابعاً: Browser Bridge والسكربت

### الاستماع المحلي
الجسر على 127.0.0.1 فقط.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/__main__.py` | 12, 35, 37 |
| `apps/backend/app/core/config.py` | 9 |
| `integrations/browser-bridge/nexus_bridge/__main__.py` | 13, 34, 38 |
| `integrations/browser-bridge/nexus_bridge/config.py` | 9 |

**الاختبارات:** لا يوجد اختبار يذكر هذه الأسماء نصاً (قد يكون السلوك مختبراً بأسماء أخرى)

### المواقع المسموحة
ترفض صفحة ليست ضمن محوّل مفعّل.

| ملف الكود | الأسطر |
|---|---|
| `apps/web/src/features/bridge/api/schemas.ts` | 141 |
| `apps/web/src/features/settings/SettingsPage.tsx` | 127 |
| `integrations/browser-bridge/nexus_bridge/adapters.py` | 137, 144 |
| `integrations/browser-bridge/nexus_bridge/api.py` | 96, 411 |
| `integrations/browser-bridge/nexus_bridge/protocol.py` | 27 |
| `integrations/browser-bridge/nexus_bridge/userscript.py` | 46 |
| `integrations/browser-bridge/nexus_bridge/ws_userscript.py` | 75, 77, 109, 149, 151 |
| `integrations/userscript/src/core/bridgeClient.ts` | 14 |
| `integrations/userscript/src/core/connector.ts` | 2, 76, 141 |
| `integrations/userscript/src/security/origin.ts` | 14 |

**الاختبارات:** `integrations/browser-bridge/tests/test_bridge.py`، `integrations/userscript/test/adapters.test.ts`

### حلقة الاتصال
السكربت يتصل بجسر محلي فقط.

| ملف الكود | الأسطر |
|---|---|
| `integrations/browser-bridge/nexus_bridge/userscript.py` | 28 |
| `integrations/userscript/scripts/build.mjs` | 41 |
| `integrations/userscript/src/core/bridgeClient.ts` | 2, 47, 55 |
| `integrations/userscript/src/security/origin.ts` | 4 |

**الاختبارات:** `integrations/browser-bridge/tests/test_bridge.py`، `integrations/userscript/test/adapters.test.ts`

### الإقران
رمز مؤقت لمرة واحدة بمحاولات محدودة.

| ملف الكود | الأسطر |
|---|---|
| `integrations/browser-bridge/nexus_bridge/api.py` | 109 |
| `integrations/browser-bridge/nexus_bridge/config.py` | 42, 43 |
| `integrations/browser-bridge/nexus_bridge/hub.py` | 27, 174 |
| `integrations/browser-bridge/nexus_bridge/pairing.py` | 40 |

**الاختبارات:** لا يوجد اختبار يذكر هذه الأسماء نصاً (قد يكون السلوك مختبراً بأسماء أخرى)

### الاعتماد والإلغاء
اعتماد مجزّأ قابل للإلغاء.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/db/models.py` | 84, 136 |
| `apps/backend/app/services/auth.py` | 134, 136, 138, 145, 152 |
| `apps/backend/migrations/versions/0001_initial_schema.py` | 134, 281 |
| `apps/web/src/features/bridge/api/queries.ts` | 95 |
| `apps/web/src/features/bridge/api/schemas.ts` | 172 |
| `apps/web/src/features/bridge/hooks/useBridgeEvents.ts` | 46 |
| `apps/web/src/features/chat/ChatPage.tsx` | 26 |
| `apps/web/src/features/connections/components/DevicesCard.tsx` | 14, 51, 52, 57 |
| `apps/web/src/features/workflows/Toolbar.tsx` | 16 |
| `apps/web/src/features/workspace/ArtifactsTab.tsx` | 22, 29 |
| `integrations/browser-bridge/nexus_bridge/api.py` | 130, 131, 132, 134 |
| `integrations/browser-bridge/nexus_bridge/hub.py` | 622, 636, 639, 646, 647 |
| `integrations/browser-bridge/nexus_bridge/pairing.py` | 80, 90 |
| `integrations/browser-bridge/nexus_bridge/store.py` | 25 |
| `integrations/browser-bridge/nexus_bridge/ws_userscript.py` | 145 |
| `integrations/userscript/src/core/connector.ts` | 71 |

**الاختبارات:** `apps/backend/backend_tests/test_auth.py`، `integrations/browser-bridge/tests/test_bridge.py`، `tests/e2e/resilience.spec.ts`، `tests/e2e/visual-a11y.spec.ts`

### الجلسة والإصدار
مهلة الجلسة وأقل إصدار للسكربت.

| ملف الكود | الأسطر |
|---|---|
| `apps/web/src/features/bridge/api/schemas.ts` | 137 |
| `apps/web/src/features/settings/SettingsPage.tsx` | 125 |
| `integrations/browser-bridge/nexus_bridge/api.py` | 91 |
| `integrations/browser-bridge/nexus_bridge/config.py` | 40, 44, 64, 66 |
| `integrations/browser-bridge/nexus_bridge/hub.py` | 175 |
| `integrations/browser-bridge/nexus_bridge/protocol.py` | 32 |
| `integrations/browser-bridge/nexus_bridge/ws_userscript.py` | 105, 190, 216, 234 |
| `integrations/userscript/src/core/bridgeClient.ts` | 16 |

**الاختبارات:** `integrations/browser-bridge/tests/conftest.py`

### طلب واحد لكل تبويب
طابور لكل تبويب.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/connections/browser.py` | 66 |
| `apps/backend/app/connections/ollama.py` | 62 |
| `apps/web/src/features/connections/components/TabsCard.tsx` | 64 |
| `integrations/browser-bridge/nexus_bridge/hub.py` | 235, 249, 329, 367, 400, 401, 407, 425, 428, 492, 510, 511, 557, 564, 565, 573, 637, 641 |

**الاختبارات:** `apps/backend/backend_tests/fakes.py`

### الأحجام
أقصى طول للطلب والرد.

| ملف الكود | الأسطر |
|---|---|
| `integrations/browser-bridge/nexus_bridge/api.py` | 20, 32 |
| `integrations/browser-bridge/nexus_bridge/hub.py` | 31, 32, 33, 135, 318, 319, 382, 446, 497 |
| `integrations/browser-bridge/nexus_bridge/protocol.py` | 17, 18, 19, 152, 164 |
| `integrations/userscript/src/core/limits.ts` | 1, 2 |
| `integrations/userscript/src/core/normalizer.ts` | 1, 13 |
| `integrations/userscript/src/core/requestManager.ts` | 5, 54 |

**الاختبارات:** لا يوجد اختبار يذكر هذه الأسماء نصاً (قد يكون السلوك مختبراً بأسماء أخرى)

### التحقق من الرسائل
كل رسالة تُفحص بمخطط.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/runtimes/adapters/autogen.py` | 25, 40, 86, 88, 97 |
| `apps/backend/app/runtimes/native.py` | 360 |
| `integrations/browser-bridge/nexus_bridge/adapters.py` | 23, 69, 71, 77, 86, 95, 111, 114 |
| `integrations/browser-bridge/nexus_bridge/api.py` | 17, 318, 326 |
| `integrations/userscript/scripts/gen-validators.mjs` | 17, 34 |
| `integrations/userscript/src/security/messages.ts` | 2, 13 |

**الاختبارات:** لا يوجد اختبار يذكر هذه الأسماء نصاً (قد يكون السلوك مختبراً بأسماء أخرى)

### رمز واجهة الجسر
واجهة الجسر تتطلب رمزاً.

| ملف الكود | الأسطر |
|---|---|
| `apps/backend/app/connections/bridge_client.py` | 28, 29, 31 |
| `apps/backend/app/core/config.py` | 23, 55 |
| `apps/desktop/src/paths.ts` | 21 |
| `apps/web/src/features/connections/components/BridgeTokenGate.tsx` | 27 |
| `integrations/browser-bridge/nexus_bridge/api.py` | 70 |
| `integrations/browser-bridge/nexus_bridge/hub.py` | 176 |
| `integrations/browser-bridge/nexus_bridge/store.py` | 84, 86 |
| `scripts/bridge-token.mjs` | 10 |

**الاختبارات:** `apps/backend/backend_tests/test_connections.py`، `integrations/browser-bridge/tests/conftest.py`، `integrations/browser-bridge/tests/test_bridge.py`، `tests/e2e/bridge.ts`

## ملحق: كل ملفات اتصال المتصفح في المشروع

| الملف                                                                | الأسطر |
| -------------------------------------------------------------------- | ------ |
| `apps/backend/app/connections/bridge_client.py`                      | 117    |
| `apps/backend/app/connections/browser.py`                            | 201    |
| `apps/web/src/features/bridge/api/client.ts`                         | 55     |
| `apps/web/src/features/bridge/api/queries.ts`                        | 189    |
| `apps/web/src/features/bridge/api/schemas.ts`                        | 180    |
| `apps/web/src/features/bridge/bridge.test.ts`                        | 106    |
| `apps/web/src/features/bridge/hooks/useBridgeEvents.ts`              | 117    |
| `apps/web/src/features/bridge/store/bridgeAuth.ts`                   | 60     |
| `apps/web/src/features/bridge/store/connection.ts`                   | 8      |
| `apps/web/src/features/bridge/store/streams.ts`                      | 69     |
| `apps/web/src/features/connections/ConnectionsPage.tsx`              | 73     |
| `apps/web/src/features/connections/adapters/AdapterEditor.tsx`       | 103    |
| `apps/web/src/features/connections/adapters/monacoSetup.ts`          | 16     |
| `apps/web/src/features/connections/components/AdaptersCard.tsx`      | 66     |
| `apps/web/src/features/connections/components/BridgeTokenGate.tsx`   | 45     |
| `apps/web/src/features/connections/components/DevicesCard.tsx`       | 66     |
| `apps/web/src/features/connections/components/SelectorTest.tsx`      | 76     |
| `apps/web/src/features/connections/components/StreamingResult.tsx`   | 46     |
| `apps/web/src/features/connections/components/TabQueue.tsx`          | 74     |
| `apps/web/src/features/connections/components/TabStateBadge.tsx`     | 28     |
| `apps/web/src/features/connections/components/TabsCard.tsx`          | 103    |
| `apps/web/src/features/connections/components/TermsNotice.tsx`       | 29     |
| `apps/web/src/features/connections/components/TestPrompt.tsx`        | 69     |
| `apps/web/src/features/connections/components/UncertainCard.tsx`     | 76     |
| `apps/web/src/features/connections/states.ts`                        | 4      |
| `apps/web/src/features/connections/store/wizard.ts`                  | 30     |
| `apps/web/src/features/connections/wizard/Wizard.tsx`                | 94     |
| `apps/web/src/features/connections/wizard/steps.tsx`                 | 277    |
| `apps/web/src/features/live-browser/components/LiveBrowserPanel.tsx` | 138    |
| `apps/web/src/features/live-browser/components/LiveScreen.tsx`       | 81     |
| `apps/web/src/features/live-browser/hooks/useLiveView.ts`            | 131    |
| `apps/web/src/features/live-browser/store/liveStore.ts`              | 24     |
| `integrations/browser-bridge/nexus_bridge/__init__.py`               | 1      |
| `integrations/browser-bridge/nexus_bridge/__main__.py`               | 47     |
| `integrations/browser-bridge/nexus_bridge/adapters.py`               | 145    |
| `integrations/browser-bridge/nexus_bridge/api.py`                    | 588    |
| `integrations/browser-bridge/nexus_bridge/app.py`                    | 38     |
| `integrations/browser-bridge/nexus_bridge/config.py`                 | 71     |
| `integrations/browser-bridge/nexus_bridge/hub.py`                    | 684    |
| `integrations/browser-bridge/nexus_bridge/liveview.py`               | 322    |
| `integrations/browser-bridge/nexus_bridge/pairing.py`                | 120    |
| `integrations/browser-bridge/nexus_bridge/protocol.py`               | 276    |
| `integrations/browser-bridge/nexus_bridge/store.py`                  | 106    |
| `integrations/browser-bridge/nexus_bridge/userscript.py`             | 46     |
| `integrations/browser-bridge/nexus_bridge/ws_userscript.py`          | 281    |
| `integrations/browser-bridge/tests/__init__.py`                      | 0      |
| `integrations/browser-bridge/tests/conftest.py`                      | 93     |
| `integrations/browser-bridge/tests/test_bridge.py`                   | 380    |
| `integrations/browser-bridge/tests/test_contracts.py`                | 74     |
| `integrations/userscript/adapters/generic.yaml`                      | 55     |
| `integrations/userscript/adapters/mock.yaml`                         | 65     |
| `integrations/userscript/scripts/build.mjs`                          | 47     |
| `integrations/userscript/scripts/gen-validators.mjs`                 | 37     |
| `integrations/userscript/src/core/agentCommands.ts`                  | 117    |
| `integrations/userscript/src/core/bridgeClient.ts`                   | 150    |
| `integrations/userscript/src/core/completion.ts`                     | 58     |
| `integrations/userscript/src/core/connector.ts`                      | 245    |
| `integrations/userscript/src/core/dom.ts`                            | 86     |
| `integrations/userscript/src/core/errors.ts`                         | 28     |
| `integrations/userscript/src/core/highlight.ts`                      | 25     |
| `integrations/userscript/src/core/limits.ts`                         | 2      |
| `integrations/userscript/src/core/logger.ts`                         | 19     |
| `integrations/userscript/src/core/normalizer.ts`                     | 14     |
| `integrations/userscript/src/core/pageState.ts`                      | 94     |
| `integrations/userscript/src/core/panel.ts`                          | 124    |
| `integrations/userscript/src/core/requestManager.ts`                 | 141    |
| `integrations/userscript/src/core/storage.ts`                        | 63     |
| `integrations/userscript/src/core/streamReader.ts`                   | 64     |
| `integrations/userscript/src/main.ts`                                | 22     |
| `integrations/userscript/src/security/messages.ts`                   | 23     |
| `integrations/userscript/src/security/origin.ts`                     | 21     |
| `integrations/userscript/src/types.ts`                               | 135    |
| `integrations/userscript/test/adapters.test.ts`                      | 56     |
| `integrations/userscript/test/connector.test.ts`                     | 130    |
| `integrations/userscript/test/core.test.ts`                          | 146    |
| `integrations/userscript/test/helpers.ts`                            | 73     |
| `integrations/userscript/test/requests.test.ts`                      | 195    |
| `integrations/userscript/tsconfig.json`                              | 16     |
| `integrations/userscript/vitest.config.ts`                           | 6      |
| `packages/contracts/adapter.schema.json`                             | 102    |
| `packages/contracts/bridge-to-userscript.schema.json`                | 94     |
|                                                                      |        |
