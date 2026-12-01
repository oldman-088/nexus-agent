# تقرير قيود NEXUS AGENT OS ومواقعها في الكود

الحالة: فرع `open-parallelism` (بعد `aa68c7e`)، بتاريخ 2026-12-01. وُلّدت أرقام الأسطر من الكود آلياً، وقد تتغير مع التعديل.

عمود «القيمة / السطر» هو سطر الكود نفسه. عمود «الاختبار» يذكر ملف اختبار يغطي المجال، ولا يعني تغطية كل قيمة. الشرطة تعني أني لم أحدد له اختباراً.

## 1. الشبكة والوصول

| القيد | الموقع | القيمة / السطر | الاختبار |
|---|---|---|---|
| الخلفية تستمع على 127.0.0.1 فقط | `apps/backend/app/core/config.py:9` | `BIND_HOST = "127.0.0.1"  # the local backend never listens on another interface` | `test_auth.py` |
| الجسر يستمع على 127.0.0.1 فقط | `integrations/browser-bridge/nexus_bridge/config.py:9` | `BIND_HOST = "127.0.0.1"` | `test_bridge.py` |
| قبول مضيف محلي فقط (Host) | `apps/backend/app/main.py:327` | `app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])` | `e2e resilience.spec.ts` |
| أصول المتصفح المسموحة للخلفية | `apps/backend/app/main.py:330` | `allow_origins=list(settings.app_origins),` | `e2e resilience.spec.ts` |
| أصل WebSocket للأحداث | `apps/backend/app/api/routes_system.py:105` | `if origin is not None and origin not in c.settings.app_origins:` | — |
| رفض صفحة موقع غير مسموح في الجسر | `integrations/browser-bridge/nexus_bridge/ws_userscript.py:75` | `if header_origin is None or header_origin not in hub.adapters.allowed_page_origins():` | `test_bridge.py` |
| معدل الطلبات | `apps/backend/app/core/config.py:36` | `rate_limit_per_minute: int = 3000  # per signed-in session (or address); 0 turns it off` | `test_hardening.py` |
| سياسة أمان المحتوى في سطح المكتب | `apps/desktop/src/main.ts:9` | `const CSP = [` | `e2e desktop.spec.ts` |

## 2. الدخول والصلاحيات

| القيد | الموقع | القيمة / السطر | الاختبار |
|---|---|---|---|
| أقل طول لكلمة المرور | `apps/backend/app/core/security.py:14` | `MIN_PASSWORD_LENGTH = 10` | `test_auth.py` |
| حد محاولات الدخول الفاشلة (العدد، النافذة بالثواني) | `apps/backend/app/api/routes_auth.py:16` | `MAX_FAILURES, WINDOW_S = 5, 300` | `test_auth.py` |
| مدة رمز الوصول | `apps/backend/app/core/config.py:31` | `access_ttl_s: int = 900` | `test_auth.py` |
| مدة رمز التجديد | `apps/backend/app/core/config.py:32` | `refresh_ttl_s: int = 30 * 24 * 3600` | `test_auth.py` |
| صلاحيات كل دور | `apps/backend/app/core/rbac.py:31` | `ROLE_PERMISSIONS: dict[str, frozenset[str]] = {` | `test_isolation_rbac.py` |
| فحص الصلاحية | `apps/backend/app/core/rbac.py:60` | `def require(ctx: AuthContext, permission: str) -> None:` | `test_isolation_rbac.py` |
| حجب الأسرار من الأحداث والسجلات | `apps/backend/app/core/redact.py:14` | `def redact_text(text: str) -> str:` | `test_events.py` |

## 3. اتصال المتصفح وشروط المزوّد

| القيد | الموقع | القيمة / السطر | الاختبار |
|---|---|---|---|
| اشتراط تأكيد الشروط للمواقع الحقيقية (الجسر) | `integrations/browser-bridge/nexus_bridge/adapters.py:131` | `def terms_ok(self, adapter: Adapter, origin: str) -> bool:` | `test_bridge.py` |
| اشتراط تأكيد الشروط (الخلفية) | `apps/backend/app/services/connections.py:116` | `"terms_required", "Confirm that the provider's terms allow this use before connecting.", 4` | `test_connections.py` |
| التوقف عند التحقق البشري | `integrations/userscript/src/core/pageState.ts:51` | `const human = ruleHit(adapter.stop_rules, text);` | `e2e takeover.spec.ts` |
| الأوامر المسموحة أثناء انتظار الإنسان | `integrations/browser-bridge/nexus_bridge/protocol.py:92` | `READ_ONLY_COMMANDS = frozenset({"read_last_reply", "selector_test"})` | `test_bridge.py` |
| أقصى طول للطلب | `integrations/browser-bridge/nexus_bridge/protocol.py:17` | `MAX_PROMPT_CHARS = 120_000` | — |
| أقصى طول للرد | `integrations/browser-bridge/nexus_bridge/protocol.py:18` | `MAX_RESPONSE_CHARS = 200_000` | — |
| الأحداث المحفوظة لكل تبويب | `integrations/browser-bridge/nexus_bridge/protocol.py:19` | `MAX_EVENTS_PER_TAB = 50` | — |
| صلاحية رمز الإقران (ثوانٍ) | `integrations/browser-bridge/nexus_bridge/config.py:42` | `pairing_ttl_s: int = 300` | `test_bridge.py` |
| محاولات رمز الإقران | `integrations/browser-bridge/nexus_bridge/config.py:43` | `pairing_max_attempts: int = 5` | `test_bridge.py` |
| مهلة جلسة التبويب | `integrations/browser-bridge/nexus_bridge/config.py:44` | `session_ttl_s: int = 120` | — |
| مهلة الطلب الافتراضية | `integrations/browser-bridge/nexus_bridge/config.py:47` | `default_request_timeout_ms: int = 120_000` | — |
| أقل إصدار للسكربت | `integrations/browser-bridge/nexus_bridge/config.py:40` | `min_script_version: str = "0.1.0"` | `test_bridge.py` |

## 4. الوكلاء والأدوات والموافقات

| القيد | الموقع | القيمة / السطر | الاختبار |
|---|---|---|---|
| حدود الوكيل: الخطوات | `apps/backend/app/services/agents.py:25` | `max_steps: int = Field(default=8, ge=1, le=50)` | `test_runtime.py` |
| حدود الوكيل: الزمن | `apps/backend/app/services/agents.py:26` | `timeout_s: int = Field(default=300, ge=10, le=3600)` | `test_runtime.py` |
| حدود الوكيل: استدعاءات الأدوات | `apps/backend/app/services/agents.py:27` | `max_tool_calls: int = Field(default=8, ge=0, le=50)` | `test_runtime.py` |
| إيقاف التكرار | `apps/backend/app/runtimes/native.py:520` | `await self._fail(ctx, "LOOP_DETECTED", "The agent repeated the same action several times a` | `test_runtime.py` |
| محاولات إصلاح صيغة الأدوات | `apps/backend/app/runtimes/textproto.py:18` | `MAX_REPAIRS = 2` | `test_runtime.py` |
| مهلة خطوة النموذج | `apps/backend/app/core/config.py:34` | `step_timeout_s: float = 180.0` | — |
| الأداة خارج قائمة الوكيل مرفوضة | `apps/backend/app/tools/gateway.py:53` | `raise ToolError("not_allowed", f"This agent is not allowed to use {name!r}.")` | `test_tools.py` |
| طلب الموافقة قبل التنفيذ | `apps/backend/app/runtimes/tooling.py:58` | `if prepared.requires_approval:` | `test_runtime.py` |
| HTTP يتطلب موافقة دائماً | `apps/backend/app/tools/registry.py:207` | `requires_approval=True,` | `test_tools.py` |
| أدوات MCP تتطلب موافقة دائماً | `apps/backend/app/mcp/service.py:77` | `requires_approval=True,` | `test_platform.py` |
| قائمة المضيفين المسموحين لـ HTTP | `apps/backend/app/tools/registry.py:107` | `allowed = [str(h).lower() for h in ctx.config.get("allowed_hosts", [])]` | `test_tools.py` |
| حجم رد HTTP | `apps/backend/app/tools/registry.py:103` | `_MAX_BODY = 20_000` | `test_tools.py` |
| الإيقاف الطارئ يمنع المحادثات | `apps/backend/app/services/chat.py:124` | `raise AppError("emergency_stop_engaged", "The emergency stop is engaged. Clear it first.",` | `test_missions.py` |
| الإيقاف الطارئ يمنع المهمات | `apps/backend/app/services/missions.py:132` | `raise AppError("emergency_stop_engaged", "The emergency stop is engaged. Clear it first.",` | `test_missions.py` |
| الإيقاف الطارئ يمنع مسارات العمل | `apps/backend/app/services/workflows.py:322` | `raise AppError("emergency_stop_engaged", "The emergency stop is engaged. Clear it first.",` | `test_workflows.py` |
| واجهات API مطفأة حتى تُفعّل | `apps/backend/app/connections/factory.py:39` | `raise ConnectionFailure("api_disabled", "API connections are turned off in Settings.")` | `test_connections.py` |
| حواجز العبارات المحظورة | `apps/backend/app/runtimes/native.py:413` | `async def _guardrail(self, ctx: RunCtx, text: str, where: str) -> None:` | `test_platform.py` |

## 5. فريق البرمجة

| القيد | الموقع | القيمة / السطر | الاختبار |
|---|---|---|---|
| القيم الافتراضية | `apps/backend/app/workforce/context.py:25` | `DEFAULT_LIMITS: dict[str, Any] = {` | `test_team_api.py` |
| الحدود العليا | `apps/backend/app/workforce/context.py:33` | `HARD_CAPS: dict[str, int] = {` | `test_team_api.py` |
| أقصى عدد مهام | `apps/backend/app/workforce/plan.py:10` | `MAX_TASKS = 20` | `test_plan_git.py` |
| الدمج يتطلب موافقة | `apps/backend/app/workforce/task_runner.py:533` | `# ------------------------------------------------------------------ merge (protected bran` | `test_missions.py` |
| ملفات التغيير الواحد | `apps/backend/app/software_team/gitrepo.py:20` | `MAX_FILES = 20` | `test_plan_git.py` |
| حجم الملف | `apps/backend/app/software_team/gitrepo.py:21` | `MAX_FILE_BYTES = 100_000` | `test_plan_git.py` |
| الحجم الإجمالي | `apps/backend/app/software_team/gitrepo.py:22` | `MAX_TOTAL_BYTES = 400_000` | `test_plan_git.py` |
| منع المسارات الخطرة | `apps/backend/app/software_team/gitrepo.py:49` | `def safe_path(path: str) -> str:` | `test_plan_git.py` |

## 6. البيئة المعزولة

| القيد | الموقع | القيمة / السطر | الاختبار |
|---|---|---|---|
| الذاكرة | `apps/backend/app/sandbox/docker.py:18` | `memory: str = "512m"` | `test_sandbox.py` |
| المعالج | `apps/backend/app/sandbox/docker.py:19` | `cpus: str = "1"` | `test_sandbox.py` |
| عدد العمليات | `apps/backend/app/sandbox/docker.py:20` | `pids: int = 128` | `test_sandbox.py` |
| القرص | `apps/backend/app/sandbox/docker.py:21` | `workspace_mb: int = 128` | `test_sandbox.py` |
| زمن الأمر | `apps/backend/app/sandbox/docker.py:23` | `exec_timeout_s: int = 60` | `test_sandbox.py` |
| حجم المخرجات | `apps/backend/app/sandbox/docker.py:24` | `output_chars: int = 100_000` | `test_sandbox.py` |
| بلا شبكة | `apps/backend/app/sandbox/docker.py:102` | `"--network", "none",` | `test_sandbox.py` |
| نظام ملفات للقراءة فقط | `apps/backend/app/sandbox/docker.py:103` | `"--read-only",` | `test_sandbox.py` |
| إسقاط كل الصلاحيات | `apps/backend/app/sandbox/docker.py:111` | `"--cap-drop", "ALL",` | `test_sandbox.py` |
| الحاويات المتزامنة | `apps/backend/app/core/capacity.py:19` | `MAX_SANDBOXES = _ceiling("NEXUS_MAX_SANDBOXES", 16)  # containers at once; each may use up` | — |
| المحادثات المتزامنة | `apps/backend/app/core/capacity.py:18` | `CHAT_WORKERS = _ceiling("NEXUS_CHAT_WORKERS", 64)  # agent runs (chats) executing at the s` | — |
| سقف عمّال المهمة المتوازين | `apps/backend/app/core/capacity.py:17` | `MAX_PARALLEL = _ceiling("NEXUS_MAX_PARALLEL", 64)  # workers / parallel tasks of one missi` | `test_missions.py` |
| حجم الملف الناتج | `apps/backend/app/sandbox/manager.py:37` | `MAX_ARTIFACT = 20 * 1024 * 1024` | — |
| عدد ملفات مساحة العمل | `apps/backend/app/sandbox/mirror.py:16` | `MAX_FILES = 5000` | — |
| حجم مساحة العمل | `apps/backend/app/sandbox/mirror.py:17` | `MAX_BYTES = 160 * 1024 * 1024` | — |
| منع الخروج من المجلد | `apps/backend/app/sandbox/mirror.py:24` | `def safe_relative(path: str) -> PurePosixPath:` | `test_sandbox.py` |

## 7. مسارات العمل والمنصة

| القيد | الموقع | القيمة / السطر | الاختبار |
|---|---|---|---|
| عدد العقد | `apps/backend/app/workflows/definition.py:25` | `MAX_NODES = 100` | — |
| عمق المسارات الفرعية | `apps/backend/app/workflows/definition.py:26` | `MAX_DEPTH = 3` | — |
| حجم النص المولّد | `apps/backend/app/workflows/definition.py:27` | `MAX_RENDERED = 100_000` | — |
| حجم تعريف المسار | `apps/backend/app/services/workflows.py:39` | `MAX_BYTES = 400_000` | — |
| حجم المستند | `apps/backend/app/knowledge/service.py:17` | `MAX_DOCUMENT_CHARS = 500_000` | — |
| حجم المقطع | `apps/backend/app/knowledge/service.py:15` | `CHUNK_CHARS = 900` | `test_platform.py` |
| مقاطع البحث | `apps/backend/app/knowledge/service.py:18` | `SEARCH_LIMIT = 20_000` | — |
| ذاكرة البحث | `apps/backend/app/memory/service.py:18` | `SEARCH_LIMIT = 5000` | — |
| مهلة MCP | `apps/backend/app/mcp/client.py:19` | `TIMEOUT_S = 40.0` | — |
| حجم رد MCP | `apps/backend/app/mcp/client.py:20` | `MAX_TEXT = 20_000` | — |
| أقل فاصل للجداول | `apps/backend/app/schedules/timing.py:10` | `MIN_INTERVAL_S = 60` | `test_platform.py` |
| أحداث المقاييس | `apps/backend/app/analytics/service.py:15` | `EVENT_LIMIT = 50_000` | — |
| رسائل ناقل الوكلاء | `apps/backend/app/services/bus.py:24` | `MAX_CONTENT = 8000` | — |
| رسائل فريق AutoGen | `apps/backend/app/runtimes/adapters/autogen.py:18` | `MAX_MESSAGES = 8` | — |

## ملحق: حدود حقول الإدخال

كل سطر في واجهة API وخدماتها يحدد طولاً أو مدى مقبولاً.

### `apps/backend/app/api/routes_agents.py`

| السطر | الكود |
|---|---|
| 43 | `note: str = Field(default="", max_length=300)` |

### `apps/backend/app/api/routes_auth.py`

| السطر | الكود |
|---|---|
| 20 | `email: str = Field(max_length=254)` |
| 21 | `password: str = Field(max_length=200)` |
| 22 | `display_name: str = Field(default="", max_length=120)` |
| 23 | `organization_name: str = Field(default="", max_length=120)` |
| 27 | `email: str = Field(max_length=254)` |
| 28 | `password: str = Field(max_length=200)` |
| 32 | `refresh_token: str = Field(max_length=200)` |

### `apps/backend/app/api/routes_chat.py`

| السطر | الكود |
|---|---|
| 62 | `title: str = Field(default="", max_length=200)` |
| 66 | `text: str = Field(max_length=60_000)` |
| 70 | `reason: str = Field(default="", max_length=500)` |

### `apps/backend/app/api/routes_connections.py`

| السطر | الكود |
|---|---|
| 26 | `name: str = Field(min_length=1, max_length=120)` |

### `apps/backend/app/api/routes_platform.py`

| السطر | الكود |
|---|---|
| 60 | `content: str = Field(min_length=1, max_length=4000)` |
| 64 | `content: str = Field(min_length=1, max_length=4000)` |
| 68 | `query: str = Field(min_length=1, max_length=500)` |
| 78 | `embedding_model: str = Field(default="", max_length=120)` |
| 228 | `name: str = Field(min_length=1, max_length=120)` |
| 229 | `description: str = Field(default="", max_length=1000)` |
| 233 | `name: str = Field(min_length=1, max_length=200)` |
| 234 | `text: str = Field(min_length=1, max_length=knowledge.MAX_DOCUMENT_CHARS)` |
| 238 | `query: str = Field(min_length=1, max_length=500)` |
| 343 | `name: str = Field(min_length=1, max_length=120)` |
| 346 | `url: str = Field(default="", max_length=500)` |
| 347 | `code: str = Field(default="", max_length=50_000)` |
| 351 | `name: str = Field(max_length=200)` |
| 356 | `uri: str = Field(max_length=1000)` |
| 481 | `name: str = Field(min_length=1, max_length=120)` |
| 483 | `cron: str = Field(default="", max_length=120)` |
| 484 | `interval_s: int = Field(default=0, ge=0, le=366 * 86400)` |
| 485 | `timezone: str = Field(default="UTC", max_length=60)` |
| 488 | `max_runs: int \| None = Field(default=None, ge=1, le=100_000)` |
| 489 | `retry_max: int = Field(default=0, ge=0, le=10)` |
| 490 | `retry_delay_s: int = Field(default=60, ge=1, le=86400)` |
| 494 | `input: str = Field(default="", max_length=20_000)` |

### `apps/backend/app/api/routes_team.py`

| السطر | الكود |
|---|---|
| 21 | `reason: str = Field(default="", max_length=1000)` |
| 25 | `answer: str = Field(max_length=2000)` |
| 34 | `reason: str = Field(default="", max_length=300)` |
| 39 | `content: str = Field(max_length=8000)` |
| 43 | `correlation_id: str \| None = Field(default=None, max_length=60)` |

### `apps/backend/app/api/routes_workflows.py`

| السطر | الكود |
|---|---|
| 22 | `note: str = Field(default="", max_length=300)` |

### `apps/backend/app/services/agents.py`

| السطر | الكود |
|---|---|
| 25 | `max_steps: int = Field(default=8, ge=1, le=50)` |
| 26 | `timeout_s: int = Field(default=300, ge=10, le=3600)` |
| 27 | `max_tool_calls: int = Field(default=8, ge=0, le=50)` |
| 31 | `model: str \| None = Field(default=None, max_length=120)` |
| 32 | `max_tokens: int \| None = Field(default=None, ge=1, le=200_000)` |
| 36 | `blocked_terms: list[str] = Field(default_factory=list, max_length=50)` |
| 37 | `summarize_after_chars: int \| None = Field(default=None, ge=500, le=200_000)` |
| 41 | `name: str = Field(min_length=1, max_length=120)` |
| 42 | `description: str = Field(default="", max_length=2000)` |
| 43 | `role: str = Field(default="", max_length=500)` |
| 44 | `goal: str = Field(default="", max_length=1000)` |
| 45 | `instructions: str = Field(default="", max_length=20_000)` |

### `apps/backend/app/services/connections.py`

| السطر | الكود |
|---|---|
| 36 | `name: str = Field(min_length=1, max_length=120)` |
| 38 | `api_key: str \| None = Field(default=None, max_length=500)` |
| 43 | `name: str \| None = Field(default=None, min_length=1, max_length=120)` |
| 46 | `api_key: str \| None = Field(default=None, max_length=500)` |

### `apps/backend/app/services/missions.py`

| السطر | الكود |
|---|---|
| 42 | `title: str = Field(min_length=1, max_length=200)` |
| 43 | `objective: str = Field(min_length=1, max_length=8000)` |

### `apps/backend/app/services/teams.py`

| السطر | الكود |
|---|---|
| 25 | `role: str = Field(min_length=1, max_length=30)` |
| 26 | `capabilities: list[str] = Field(default_factory=list, max_length=20)` |
| 46 | `name: str = Field(min_length=1, max_length=120)` |
| 47 | `description: str = Field(default="", max_length=2000)` |
| 50 | `members: list[MemberBody] = Field(default_factory=list, max_length=30)` |

### `apps/backend/app/services/workflows.py`

| السطر | الكود |
|---|---|
| 43 | `name: str = Field(min_length=1, max_length=120)` |
| 44 | `description: str = Field(default="", max_length=2000)` |
| 53 | `input: str = Field(default="", max_length=20_000)` |

## ملاحظات

- ملفات المحوّلات `integrations/userscript/adapters/*.yaml` تحدد مهلات اكتمال الرد وقواعد التوقف لكل موقع.
- مخططات `packages/contracts/*.json` تفرض حدوداً إضافية على المحوّلات ورسائل الجسر وتعريفات مسارات العمل، وكذلك مخططات إدخال الأدوات في `apps/backend/app/tools/`.
- لا يسرد هذا التقرير كل اقتطاع داخلي للنصوص (مثل قص رسائل الخطأ).
- قيود الشبكة والصلاحيات والموافقات والعزل وشروط المزوّد حمايات مقصودة تفرضها `docs/SPEC.md` (القسم 3).
