import {
  createContext,
  createElement,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

export type Language = "en" | "vn";

const LANGUAGE_STORAGE_KEY = "lattice-language";

export const en = {
  // Sidebar + dashboard quick links + the matching page h1s (same strings)
  "menu.dashboard": "Dashboard",
  "menu.analytics": "Analytics",
  "menu.reports": "Reports",
  "menu.settings": "Settings",
  "menu.account": "Account settings",

  // Sidebar sections and badges
  "menu.workspace": "Workspace",
  "menu.modules": "Modules",
  "menu.soon": "Soon",

  // Page h1s that differ from the sidebar labels
  "page.dashboard": "Welcome back, {username}!",
  "page.analytics": "Purchasing Behavior Analyst",

  // Dashboard header + workspace snapshot
  "dashboard.overview": "Overview · {date}",
  "dashboard.description":
    "Your workspace is ready. Here is what the starter template gives you — and where to go next.",
  "dashboard.snapshot.title": "Workspace snapshot",
  "dashboard.snapshot.subtitle":
    "Live facts about this template — not business metrics.",
  "dashboard.accessLevel.label": "Access level",
  "dashboard.accessLevel.note":
    "Both template roles share the same workspace permissions.",
  "dashboard.sessionSecurity.label": "Session security",
  "dashboard.sessionSecurity.value": "Memory-only",
  "dashboard.sessionSecurity.note":
    "Access tokens stay in memory; refresh tokens live in HttpOnly cookies.",
  "dashboard.workspaceRoutes.label": "Workspace routes",
  "dashboard.workspaceRoutes.value": "4 pages",
  "dashboard.workspaceRoutes.note":
    "Dashboard, live analytics, saved reports, and one placeholder settings page.",
  "dashboard.layout.label": "Layout",
  "dashboard.layout.value": "Responsive",
  "dashboard.layout.note":
    "Header, collapsible sidebar, and mobile drawer are ready for more pages.",

  // Dashboard getting started + workspace modules
  "dashboard.gettingStarted.eyebrow": "Getting started",
  "dashboard.gettingStarted.title": "Make this workspace yours",
  "dashboard.gettingStarted.steps": "3 steps",
  "dashboard.gettingStarted.step1.title": "Check your account",
  "dashboard.gettingStarted.step1.description":
    "Review the profile returned by the API, then rotate your password from Account settings.",
  "dashboard.gettingStarted.step1.link": "Open {account}",
  "dashboard.gettingStarted.step2.title": "Try the shell",
  "dashboard.gettingStarted.step2.description":
    "Collapse the sidebar, switch the theme, open the avatar menu, or resize down to the mobile drawer.",
  "dashboard.gettingStarted.step3.title": "Build your first module",
  "dashboard.gettingStarted.step3.description":
    "Add a protected route, an API endpoint, and a card backed by real data. The placeholder pages show where to start.",
  "dashboard.modules.eyebrow": "Workspace modules",
  "dashboard.modules.title": "Analytics tools",
  "dashboard.modules.analytics.description":
    "Run the six-goal AI analysis and inspect evidence-backed findings.",
  "dashboard.modules.reports.description":
    "Review saved analysis reports and export Markdown.",
  "dashboard.modules.settings.description":
    "Workspace preferences, ready for real configuration.",
  "dashboard.modules.placeholder": "Placeholder",
  "dashboard.modules.footnote":
    "Analytics and Reports are backed by the retail_vn benchmark. Settings remains a placeholder until needed.",

  // Analytics page
  "analytics.page.eyebrow": "AI analyst · six purchasing goals",
  "analytics.page.description":
    "Ask a question or run the full six-goal benchmark analysis. Every number is traced to evidence from retail_vn.",

  // Analytics dataset banner
  "analytics.dataset.loading": "Loading dataset scope…",
  "analytics.dataset.unavailable": "Analytics unavailable",
  "analytics.dataset.loadError": "Could not load dataset information.",
  "analytics.dataset.loaded": "Loaded benchmark",
  "analytics.dataset.period": "Period",
  "analytics.dataset.cleanSales": "Clean sales",
  "analytics.dataset.lines": "{count} lines",
  "analytics.dataset.invoices": "Invoices",
  "analytics.dataset.revenue": "Revenue",
  "analytics.dataset.model": "Model",
  "analytics.dataset.architecture": "Multi-agent analysis",
  "analytics.dataset.caveat":
    "Synthetic benchmark derived from Online Retail II — not real Vietnamese consumer data. Holiday, Tet, province and seasonality patterns are benchmark artifacts.",

  // Analytics goal runs + goal details
  "analytics.goal.product_preferences.label": "Product Preferences",
  "analytics.goal.product_preferences.definition":
    "Which products and categories drive revenue, units, and invoice presence? Do results depend on a single invoice or one metric?",
  "analytics.goal.seasonal_behavior.label": "Seasonal Behavior",
  "analytics.goal.seasonal_behavior.definition":
    "Which months, quarters, weekdays, and hours have the highest activity? How do flagged Vietnamese holiday and Tet windows compare with non-window days?",
  "analytics.goal.customer_segmentation.label": "Customer Segmentation",
  "analytics.goal.customer_segmentation.definition":
    "How can identified customers be grouped into high-value, regular, occasional, and inactive segments? How many customers and how much revenue does each group represent?",
  "analytics.goal.purchase_trends.label": "Purchase Trends",
  "analytics.goal.purchase_trends.definition":
    "Are revenue and order activity increasing or decreasing over time? How do 2021 and 2022 compare on a like-for-like basis?",
  "analytics.goal.anomaly_detection.label": "Anomaly Detection",
  "analytics.goal.anomaly_detection.definition":
    "Which unusually large orders, unusual quantities or prices, or abnormal purchasing-frequency patterns should an analyst review? Which operational flags exist outside clean sales?",
  "analytics.goal.market_basket.label": "Market Basket Analysis",
  "analytics.goal.market_basket.definition":
    "Which product combinations appear together in invoices more often than expected? What are support, confidence, and lift?",
  "analytics.goalModal.close": "Close goal details",
  "analytics.goalModal.eyebrow": "Single-goal analysis",
  "analytics.goalModal.definitionHeading": "Goal definition",
  "analytics.goalModal.cancel": "Cancel",
  "analytics.goalModal.run": "Run goal",

  // Analytics run console
  "analytics.console.eyebrow": "Six-goal analysis",
  "analytics.console.title":
    "Product preferences, seasonality, segments, trends, anomalies, basket",
  "analytics.console.description":
    "Runs all six curated analyses and returns a structured, evidence-linked report. Typically 1–3 minutes.",
  "analytics.console.runFull": "Run full 6-goal analysis",
  "analytics.console.singleGoalLabel": "Or run a single goal",
  "analytics.console.questionLabel": "Or ask a focused question",
  "analytics.console.questionPlaceholder":
    "Example: Compare Jan–Nov 2022 with 2021, or which products are bought together?",
  "analytics.console.sqlNote":
    "Free-form questions may use guarded read-only SQL.",
  "analytics.console.ask": "Ask question",

  // Analytics run status + errors
  "analytics.error.requestFailed": "Analysis request failed",
  "analytics.error.loadRun": "Could not load the analytics run.",
  "analytics.error.start": "Could not start the analysis.",
  "analytics.error.cancel": "Could not cancel the run.",
  "analytics.error.export": "Could not export the report.",
  "analytics.status.queued": "Queued",
  "analytics.status.running": "Running",
  "analytics.status.completed": "Completed",
  "analytics.status.failed": "Failed",
  "analytics.status.cancelled": "Cancelled",
  "analytics.goalStatus.ok": "OK",
  "analytics.goalStatus.partial": "Partial",
  "analytics.goalStatus.insufficient_data": "Insufficient data",
  "analytics.goalStatus.not_supported": "Not supported",
  "analytics.goalStatus.not_requested": "Not requested",

  // Analytics run panel
  "analytics.run.fullTitle": "Full six-goal run",
  "analytics.run.goalTitle": "Goal run · {goal}",
  "analytics.run.questionTitle": "Question run",
  "analytics.run.runningTime": "Running time",
  "analytics.run.tokensUsed": "Tokens used",
  "analytics.run.estimatedCost": "Estimated cost",
  "analytics.run.tokensCount": "{count} tokens",
  "analytics.run.meta.variant": "variant {variant}",
  "analytics.run.meta.evidenceItems": "evidence items {count}",
  "analytics.run.meta.steps": "steps {count}",
  "analytics.run.meta.toolCalls": "tool calls {count}",
  "analytics.run.meta.cost": "estimated cost ${cost}",
  "analytics.run.queued": "Waiting for an analysis slot…",
  "analytics.run.runningStep": "Running step {step}",
  "analytics.run.runningDescription":
    "The agent is inspecting the dataset, running tools and validating its report. You can leave and reopen this run from Reports.",
  "analytics.run.cancel": "Cancel run",
  "analytics.run.failedTitle": "Analysis failed",
  "analytics.run.failedMessage": "The analysis run failed.",
  "analytics.run.cancelledTitle": "Run cancelled",
  "analytics.run.cancelledMessage":
    "This run was cancelled before a final report was produced.",
  "analytics.run.exportMarkdown": "Export Markdown",
  "analytics.run.stage.aria": "Analysis stages",
  "analytics.run.stage.current": "Current stage: {stage}",
  "analytics.run.stage.counts": "Evidence {evidence} · Events {events}",
  "analytics.run.stage.queued": "Queued",
  "analytics.run.stage.running": "Running",
  "analytics.run.stage.input_guard": "Request check",
  "analytics.run.stage.data_analyst": "Data Analyst",
  "analytics.run.stage.evidence_gate": "Evidence gate",
  "analytics.run.stage.insight_generator": "Insights",
  "analytics.run.stage.insight_guard": "Insight guard",
  "analytics.run.stage.report_generator": "Report",
  "analytics.run.stage.quality_checker": "Quality check",
  "analytics.run.stage.deterministic_validator": "Validation",
  "analytics.run.stage.renderer": "Rendering",
  "analytics.run.stage.finalize": "Completed",
  "analytics.run.stage.policy_refusal": "Policy refusal",
  "analytics.run.quality.aria": "Quality status",
  "analytics.run.quality.checked": "Quality checked",
  "analytics.run.quality.validated": "Validated",
  "analytics.run.quality.score": "Quality score {score}/100",
  "analytics.run.events.title": "Run events",
  "analytics.run.events.unavailable": "Run events unavailable.",
  "analytics.run.events.empty": "No events yet.",
  "analytics.run.events.current": "Current",
  "analytics.run.events.done": "Done",
  "analytics.run.events.pending": "Pending",

  // Analytics evidence drawer
  "analytics.evidence.loadError": "Could not load evidence.",
  "analytics.evidence.close": "Close evidence details",
  "analytics.evidence.eyebrow": "Evidence",
  "analytics.evidence.loading": "Loading evidence…",
  "analytics.evidence.unavailable": "Could not load evidence",
  "analytics.evidence.id": "Evidence id",
  "analytics.evidence.agent": "Agent",
  "analytics.evidence.node": "Node",
  "analytics.evidence.status": "Status",
  "analytics.evidence.elapsed": "Elapsed",
  "analytics.evidence.rows": "Rows",
  "analytics.evidence.truncated": "(truncated)",
  "analytics.evidence.sqlHash": "SQL hash",
  "analytics.evidence.arguments": "Arguments",
  "analytics.evidence.resultPayload": "Result payload",

  // Analytics report
  "analytics.report.executiveSummary": "Executive summary",
  "analytics.report.citationsAria": "Evidence citations",
  "analytics.report.notRequested": "Not requested for this question.",
  "analytics.report.limitations": "Limitations",
  "analytics.report.methodologyAria": "Methodology and limitations",
  "analytics.report.methodologyNotes": "Methodology notes",
  "analytics.report.showingFirstRows": "Showing first 50 rows.",
  "analytics.report.horizontalBarAria": "{title} horizontal bar chart",
  "analytics.report.lineChartAria": "{title} line chart",
  "analytics.report.viewChartData": "View chart data table",
  "analytics.report.chartColumnLabel": "Label",

  // Account page
  "account.page.eyebrow": "Your profile",
  "account.page.description":
    "Review the identity behind your session and keep your password fresh.",
  "account.profile.eyebrow": "Account information",
  "account.profile.title": "Profile",
  "account.profile.loadingAria": "Loading account information",
  "account.profile.loadErrorTitle": "Could not load your profile",
  "account.profile.retry": "Retry",
  "account.profile.username": "Username",
  "account.profile.email": "Email",
  "account.profile.role": "Role",
  "account.profile.memberSince": "Member since",
  "account.profile.source": "Loaded from",
  "account.security.eyebrow": "Security",
  "account.security.changePassword": "Change password",
  "account.security.note":
    "Changing your password signs out every session, including this one. You will sign in again with your new password.",
  "account.security.updating": "Updating password…",
  "account.security.signingOut": "Signing out other sessions…",
  "account.security.fieldsHint": "Check the highlighted fields and try again.",
  "account.form.currentPassword.label": "Current password",
  "account.form.currentPassword.placeholder": "Enter your current password",
  "account.form.currentPassword.incorrect": "Current password is incorrect.",
  "account.form.newPassword.label": "New password",
  "account.form.newPassword.placeholder": "At least 12 characters",
  "account.form.newPassword.reuse":
    "New password must be different from your current password.",
  "account.form.confirmPassword.label": "Confirm new password",
  "account.form.confirmPassword.placeholder": "Repeat your new password",
  "account.form.confirmPassword.required": "Please confirm your new password.",
  "account.form.confirmPassword.mismatch": "New passwords do not match.",
  "account.error.network":
    "Unable to reach the server. Check your connection and try again.",

  // Shared form validation + password checklist
  "validation.required": "{label} is required.",
  "validation.password.required": "Password is required.",
  "validation.password.minLength": "Use at least {min} characters.",
  "validation.password.maxLength": "Use 128 characters or fewer.",
  "validation.password.uppercase": "Add at least one uppercase letter.",
  "validation.password.lowercase": "Add at least one lowercase letter.",
  "validation.password.number": "Add at least one number.",
  "validation.password.symbol": "Add at least one symbol.",
  "passwordChecklist.aria": "Password requirements",
  "passwordChecklist.minLength": "12+ characters",
  "passwordChecklist.uppercase": "Uppercase letter",
  "passwordChecklist.lowercase": "Lowercase letter",
  "passwordChecklist.number": "Number",
  "passwordChecklist.symbol": "Symbol",
  "passwordChecklist.met": " — met",
  "passwordChecklist.notMet": " — not met yet",
  "form.showField": "Show {label}",
  "form.hideField": "Hide {label}",
  "role.admin": "Admin",
  "role.manager": "Manager",

  // Breadcrumb
  "breadcrumb.workspace": "Workspace",
  "breadcrumb.report": "Report",

  // Account menu
  "menu.label": "Account menu",
  "menu.forUser": "Account menu for {username}",
  "menu.languages": "Languages",
  "menu.language.en": "EN",
  "menu.language.vn": "VN",
  "menu.logout": "Logout",
  "menu.loggingOut": "Logging out…",
};

export const vn: Record<keyof typeof en, string> = {
  "menu.dashboard": "Bảng điều khiển",
  "menu.analytics": "Phân tích hành vi mua sắm",
  "menu.reports": "Báo cáo",
  "menu.settings": "Cài đặt",
  "menu.account": "Cài đặt tài khoản",
  "menu.workspace": "Không gian làm việc",
  "menu.modules": "Danh sách",
  "menu.soon": "Sắp có",
  "page.dashboard": "Chào mừng bạn quay lại, {username}!",
  "page.analytics": "Phân tích hành vi mua sắm",
  "dashboard.overview": "Tổng quan · {date}",
  "dashboard.description":
    "Không gian làm việc của bạn đã sẵn sàng. Đây là những gì mà mẫu khởi tạo mang lại — và nơi bạn nên đi tiếp.",
  "dashboard.snapshot.title": "Ảnh chụp không gian làm việc",
  "dashboard.snapshot.subtitle":
    "Các sự thật thời gian thực về mẫu này — không phải là các chỉ số kinh doanh.",
  "dashboard.accessLevel.label": "Mức độ truy cập",
  "dashboard.accessLevel.note":
    "Cả hai vai trò mẫu đều chia sẻ cùng một quyền hạn không gian làm việc.",
  "dashboard.sessionSecurity.label": "An toàn phiên",
  "dashboard.sessionSecurity.value": "Chỉ trong bộ nhớ",
  "dashboard.sessionSecurity.note":
    "Token truy cập ở trong bộ nhớ; token làm mới sống trong cookie HttpOnly.",
  "dashboard.workspaceRoutes.label": "Đường dẫn không gian làm việc",
  "dashboard.workspaceRoutes.value": "4 trang",
  "dashboard.workspaceRoutes.note":
    "Bảng điều khiển, phân tích thời gian thực, báo cáo đã lưu, và một trang cài đặt placeholder.",
  "dashboard.layout.label": "Bố cục",
  "dashboard.layout.value": "Responsive",
  "dashboard.layout.note":
    "Header, sidebar có thể thu gọn, và ngăn kéo di động đã sẵn sàng cho thêm trang.",
  "dashboard.gettingStarted.eyebrow": "Bắt đầu",
  "dashboard.gettingStarted.title": "Tạo không gian làm việc của bạn",
  "dashboard.gettingStarted.steps": "3 bước",
  "dashboard.gettingStarted.step1.title": "Thông tin tài khoản",
  "dashboard.gettingStarted.step1.description":
    "Hiển thị thông tin cơ bản về tài khoản của bạn.",
  "dashboard.gettingStarted.step1.link": "{account}",
  "dashboard.gettingStarted.step2.title": "Cài đặt không gian làm việc",
  "dashboard.gettingStarted.step2.description":
    "Tùy chỉnh không gian làm việc theo nhu cầu của bạn.",
  "dashboard.gettingStarted.step3.title": "Chia sẻ không gian làm việc",
  "dashboard.gettingStarted.step3.description":
    "Mời người khác tham gia và chia sẻ không gian làm việc của bạn.",
  "dashboard.modules.eyebrow": "Chức năng",
  "dashboard.modules.title": "Công cụ phân tích",
  "dashboard.modules.analytics.description":
    "Thực hiện phân tích AI dựa trên sáu mục tiêu và xem xét các kết quả được minh chứng bằng bằng chứng.",
  "dashboard.modules.reports.description":
    "Xem lại các báo cáo phân tích đã lưu và xuất sang định dạng Pdf, Markdown.",
  "dashboard.modules.settings.description":
    "Quản lý cài đặt cho không gian làm việc của bạn.",
  "dashboard.modules.placeholder": "Placeholder",
  "dashboard.modules.footnote":
    "Các phân tích và báo cáo được hỗ trợ bởi tiêu chuẩn tham chiếu retail_vn. Phần cài đặt hiện chỉ là thành phần giữ chỗ cho đến khi cần sử dụng.",
  "analytics.page.eyebrow": "",
  "analytics.page.description": "",
  "analytics.dataset.loading": "",
  "analytics.dataset.unavailable": "",
  "analytics.dataset.loadError": "",
  "analytics.dataset.loaded": "",
  "analytics.dataset.period": "",
  "analytics.dataset.cleanSales": "",
  "analytics.dataset.lines": "",
  "analytics.dataset.invoices": "",
  "analytics.dataset.revenue": "",
  "analytics.dataset.model": "",
  "analytics.dataset.architecture": "",
  "analytics.dataset.caveat": "",
  "analytics.goal.product_preferences.label": "",
  "analytics.goal.product_preferences.definition": "",
  "analytics.goal.seasonal_behavior.label": "",
  "analytics.goal.seasonal_behavior.definition": "",
  "analytics.goal.customer_segmentation.label": "",
  "analytics.goal.customer_segmentation.definition": "",
  "analytics.goal.purchase_trends.label": "",
  "analytics.goal.purchase_trends.definition": "",
  "analytics.goal.anomaly_detection.label": "",
  "analytics.goal.anomaly_detection.definition": "",
  "analytics.goal.market_basket.label": "",
  "analytics.goal.market_basket.definition": "",
  "analytics.goalModal.close": "",
  "analytics.goalModal.eyebrow": "",
  "analytics.goalModal.definitionHeading": "",
  "analytics.goalModal.cancel": "Huỷ",
  "analytics.goalModal.run": "Tạo báo cáo",
  "analytics.console.eyebrow": "",
  "analytics.console.title": "",
  "analytics.console.description": "",
  "analytics.console.runFull": "",
  "analytics.console.singleGoalLabel": "",
  "analytics.console.questionLabel": "",
  "analytics.console.questionPlaceholder": "",
  "analytics.console.sqlNote":
    "Các câu hỏi tự do có thể sử dụng câu lệnh SQL chỉ đọc (read-only) đã được kiểm soát chặt chẽ.",
  "analytics.console.ask": "",
  "analytics.error.requestFailed": "",
  "analytics.error.loadRun": "",
  "analytics.error.start": "",
  "analytics.error.cancel": "",
  "analytics.error.export": "",
  "analytics.status.queued": "",
  "analytics.status.running": "",
  "analytics.status.completed": "",
  "analytics.status.failed": "",
  "analytics.status.cancelled": "",
  "analytics.goalStatus.ok": "",
  "analytics.goalStatus.partial": "",
  "analytics.goalStatus.insufficient_data": "",
  "analytics.goalStatus.not_supported": "",
  "analytics.goalStatus.not_requested": "",
  "analytics.run.fullTitle": "",
  "analytics.run.goalTitle": "",
  "analytics.run.questionTitle": "",
  "analytics.run.runningTime": "",
  "analytics.run.tokensUsed": "",
  "analytics.run.estimatedCost": "",
  "analytics.run.tokensCount": "",
  "analytics.run.meta.variant": "",
  "analytics.run.meta.evidenceItems": "",
  "analytics.run.meta.steps": "",
  "analytics.run.meta.toolCalls": "",
  "analytics.run.meta.cost": "",
  "analytics.run.queued": "",
  "analytics.run.runningStep": "",
  "analytics.run.runningDescription": "",
  "analytics.run.cancel": "",
  "analytics.run.failedTitle": "",
  "analytics.run.failedMessage": "",
  "analytics.run.cancelledTitle": "",
  "analytics.run.cancelledMessage": "",
  "analytics.run.exportMarkdown": "",
  "analytics.run.stage.aria": "",
  "analytics.run.stage.current": "",
  "analytics.run.stage.counts": "",
  "analytics.run.stage.queued": "",
  "analytics.run.stage.running": "",
  "analytics.run.stage.input_guard": "",
  "analytics.run.stage.data_analyst": "",
  "analytics.run.stage.evidence_gate": "",
  "analytics.run.stage.insight_generator": "",
  "analytics.run.stage.insight_guard": "",
  "analytics.run.stage.report_generator": "",
  "analytics.run.stage.quality_checker": "",
  "analytics.run.stage.deterministic_validator": "",
  "analytics.run.stage.renderer": "",
  "analytics.run.stage.finalize": "",
  "analytics.run.stage.policy_refusal": "",
  "analytics.run.quality.aria": "",
  "analytics.run.quality.checked": "",
  "analytics.run.quality.validated": "",
  "analytics.run.quality.score": "",
  "analytics.run.events.title": "",
  "analytics.run.events.unavailable": "",
  "analytics.run.events.empty": "",
  "analytics.run.events.current": "",
  "analytics.run.events.done": "",
  "analytics.run.events.pending": "",
  "analytics.evidence.loadError": "",
  "analytics.evidence.close": "",
  "analytics.evidence.eyebrow": "",
  "analytics.evidence.loading": "",
  "analytics.evidence.unavailable": "",
  "analytics.evidence.id": "",
  "analytics.evidence.agent": "",
  "analytics.evidence.node": "",
  "analytics.evidence.status": "",
  "analytics.evidence.elapsed": "",
  "analytics.evidence.rows": "",
  "analytics.evidence.truncated": "",
  "analytics.evidence.sqlHash": "",
  "analytics.evidence.arguments": "",
  "analytics.evidence.resultPayload": "",
  "analytics.report.executiveSummary": "",
  "analytics.report.citationsAria": "",
  "analytics.report.notRequested": "",
  "analytics.report.limitations": "",
  "analytics.report.methodologyAria": "",
  "analytics.report.methodologyNotes": "",
  "analytics.report.showingFirstRows": "",
  "analytics.report.horizontalBarAria": "",
  "analytics.report.lineChartAria": "",
  "analytics.report.viewChartData": "",
  "analytics.report.chartColumnLabel": "",
  "account.page.eyebrow": "",
  "account.page.description": "",
  "account.profile.eyebrow": "Thông tin tài khoản",
  "account.profile.title": "Tài khoản",
  "account.profile.loadingAria": "Đang tải thông tin tài khoản…",
  "account.profile.loadErrorTitle": "Không thể tải thông tin tài khoản.",
  "account.profile.retry": "Thử lại",
  "account.profile.username": "Tên người dùng",
  "account.profile.email": "Email",
  "account.profile.role": "Vai trò",
  "account.profile.memberSince": "Thành viên từ",
  "account.profile.source": "Nguồn",
  "account.security.eyebrow": "Bảo mật tài khoản",
  "account.security.changePassword": "Đổi mật khẩu",
  "account.security.note":
    "Lưu ý: Mật khẩu phải có ít nhất 8 ký tự và chứa ít nhất một chữ cái viết hoa, một chữ cái viết thường, một chữ số và một ký tự đặc biệt.",
  "account.security.updating": "Đang cập nhật...",
  "account.security.signingOut": "Đang đăng xuất...",
  "account.security.fieldsHint":
    "Kiểm tra các trường được đánh dấu và thử lại.",
  "account.form.currentPassword.label": "Mật khẩu hiện tại",
  "account.form.currentPassword.placeholder": "Nhập mật khẩu hiện tại",
  "account.form.currentPassword.incorrect": "Sai mật khẩu.",
  "account.form.newPassword.label": "Mật khẩu mới",
  "account.form.newPassword.placeholder": "Nhập mật khẩu mới",
  "account.form.newPassword.reuse":
    "Mật khẩu mới không được trùng với mật khẩu hiện tại.",
  "account.form.confirmPassword.label": "Xác nhận mật khẩu",
  "account.form.confirmPassword.placeholder": "Xác nhận mật khẩu",
  "account.form.confirmPassword.required": "Vui lòng xác nhận mật khẩu.",
  "account.form.confirmPassword.mismatch": "Mật khẩu xác nhận không khớp.",
  "account.error.network": "Lỗi mạng.",
  "validation.required": "Trường này là bắt buộc.",
  "validation.password.required": "Vui lòng nhập mật khẩu.",
  "validation.password.minLength": "Mật khẩu phải có ít nhất 8 ký tự.",
  "validation.password.maxLength": "Mật khẩu không được vượt quá 100 ký tự.",
  "validation.password.uppercase":
    "Mật khẩu phải chứa ít nhất một ký tự viết hoa.",
  "validation.password.lowercase":
    "Mật khẩu phải chứa ít nhất một ký tự viết thường.",
  "validation.password.number": "Mật khẩu phải chứa ít nhất một chữ số.",
  "validation.password.symbol":
    "Mật khẩu phải chứa ít nhất một ký tự đặc biệt.",
  "passwordChecklist.aria": "Kiểm tra mật khẩu",
  "passwordChecklist.minLength": "Độ dài ít nhất 8 ký tự",
  "passwordChecklist.uppercase": "Chứa ký tự viết hoa",
  "passwordChecklist.lowercase": "Chứa ký tự viết thường",
  "passwordChecklist.number": "Chứa chữ số",
  "passwordChecklist.symbol": "Chứa ký tự đặc biệt",
  "passwordChecklist.met": "Đã đáp ứng",
  "passwordChecklist.notMet": "Chưa đáp ứng",
  "form.showField": "Hiện mật khẩu",
  "form.hideField": "Ẩn mật khẩu",
  "role.admin": "Quản trị viên",
  "role.manager": "Quản lý",
  "breadcrumb.workspace": "Không gian làm việc",
  "breadcrumb.report": "Báo cáo",
  "menu.label": "Menu tài khoản",
  "menu.forUser": "Menu tài khoản cho {username}",
  "menu.languages": "Ngôn ngữ",
  "menu.language.en": "EN",
  "menu.language.vn": "VN",
  "menu.logout": "Đăng xuất",
  "menu.loggingOut": "Đang đăng xuất…",
};

export type TranslationKey = keyof typeof en;

const dictionaries: Record<Language, Record<TranslationKey, string>> = {
  en,
  vn,
};

type TranslationParams = Record<string, string | number>;

export function translate(
  language: Language,
  key: TranslationKey,
  params?: TranslationParams,
): string {
  const value = dictionaries[language][key].trim()
    ? dictionaries[language][key]
    : en[key];
  if (!params) return value;
  return value.replace(/\{(\w+)\}/g, (match, name: string) =>
    Object.prototype.hasOwnProperty.call(params, name)
      ? String(params[name])
      : match,
  );
}

function readInitialLanguage(): Language {
  try {
    const stored = window.localStorage.getItem(LANGUAGE_STORAGE_KEY);
    if (stored === "en" || stored === "vn") return stored;
  } catch {
    // Storage can be unavailable in private mode; fall back to English.
  }
  return "en";
}

interface I18nContextValue {
  language: Language;
  setLanguage: (language: Language) => void;
  t: (key: TranslationKey, params?: TranslationParams) => string;
}

const I18nContext = createContext<I18nContextValue | null>(null);

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [language, setLanguageState] = useState<Language>(readInitialLanguage);

  useEffect(() => {
    document.documentElement.lang = language === "vn" ? "vi" : "en";
    try {
      window.localStorage.setItem(LANGUAGE_STORAGE_KEY, language);
    } catch {
      // Persisting the language is optional; ignore storage failures.
    }
  }, [language]);

  const setLanguage = useCallback(
    (next: Language) => setLanguageState(next),
    [],
  );
  const t = useCallback(
    (key: TranslationKey, params?: TranslationParams) =>
      translate(language, key, params),
    [language],
  );
  const value = useMemo(
    () => ({ language, setLanguage, t }),
    [language, setLanguage, t],
  );

  return createElement(I18nContext.Provider, { value }, children);
}

export function useI18n(): I18nContextValue {
  const context = useContext(I18nContext);
  if (!context) {
    throw new Error("useI18n must be used inside LanguageProvider.");
  }
  return context;
}
