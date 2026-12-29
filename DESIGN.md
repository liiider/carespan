# 随桥 CareSpan · Design System (Apple Clinical Precision)

> 版本：v2.0（替代原复刻版深色青绿演示风格）\
> 适用范围：医生桌面端工作台、患者移动端网页（微信内打开）、AI 助手与抽屉、弹窗与表单组件。\
> 模式：`Operate`（高效、克制、清晰、零干扰的专业医疗随访工作台与患者轻入口）。

---

## 1. 设计原则（Apple HIG × 临床克制）

1. **去复刻、去装饰、留材质与层级**：彻底移除原复刻版的深蓝黑侧栏（`#0f172a`）、重渐变横幅与高频青绿色（`#007e75` / `#00c6ac`）。采用 macOS Sequoia / iOS 18 的浅色瓷白与冷雾灰层级体系，让患者资料、随访任务和医学证据成为唯一视觉主角。
2. **标准五层物理深度（Elevation & Materials）**：
   - **L0 画布底面（Canvas）**：桌面端 `#F5F5F7`，患者移动端 `#F2F2F7`（iOS Grouped Background）。
   - **L1 半透明结构层（Translucent Chrome）**：桌面侧栏、吸顶栏、移动端顶栏与底栏使用毛玻璃材质（`rgba(248, 248, 250, 0.82)` / `rgba(255, 255, 255, 0.80)` + `backdrop-filter: saturate(180%) blur(20px)`）配合 `1px solid rgba(15, 23, 42, 0.08)` 发丝分割线。
   - **L2 抬升内容面（Elevated Card / Sheet）**：纯白 `#FFFFFF`，**单一层级表达**（细腻发丝边框 `1px solid rgba(15, 23, 42, 0.07)` + 极轻环境投影 `0 1px 2px rgba(15, 23, 42, 0.03), 0 6px 20px rgba(15, 23, 42, 0.03)`），严禁嵌套阴影或左侧彩色装饰竖条。
   - **L3 内嵌分组层（Inset Fill）**：`#F5F5F7` 或 `rgba(118, 118, 128, 0.08)`（搜索框、分段控件、工具参数卡片、只读元数据块）。
   - **L4 浮层弹窗与抽屉（Modal & Drawer）**：`rgba(255, 255, 255, 0.94)` 磨砂白 + 深柔和投影 `0 24px 64px rgba(15, 23, 42, 0.14), 0 4px 16px rgba(15, 23, 42, 0.05)`，配合轻暗化遮罩 `rgba(15, 23, 42, 0.28)`（`backdrop-filter: blur(4px)`）。
3. **克制色板与高对比度（WCAG AA ≥ 4.5:1）**：
   - 主交互强调色（Apple Precision Blue）：`#0071E3`（Hover `#0077ED`、Active `#0062C4`、Tint `rgba(0, 113, 227, 0.10)`），仅用于主要行动按钮、当前选中态、焦点环与链接，绝不滥作装饰底色。
   - 语义状态色（低饱和柔底 + 高对比深字）：
     - 在管 / 已完成（Good）：字 `#146C43` · 底 `#EAF7F0` · 边 `rgba(20, 108, 67, 0.14)`
     - 待完成 / 提醒（Warn）：字 `#9A5508` · 底 `#FFF6E5` · 边 `rgba(154, 85, 8, 0.16)`
     - 逾期 / 危急 / 危险操作（Bad / Danger）：字 `#C81E2B` · 底 `#FFF0F1` · 边 `rgba(200, 30, 43, 0.16)`
     - 已结束 / 已终止 / 中性（Muted / Pale）：字 `#4A4A4F` · 底 `#EFEFF4` · 边 `rgba(15, 23, 42, 0.08)`
   - 文字层级：主文字 `#1D1D1F`，次级正文 `#48484D`，说明/辅文 `#63636A`（保证正文/占位符对比度 ≥ 4.5:1）。
4. **光学排版与等宽数字（Typography）**：
   - 字体栈：`-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'SF Pro Display', 'PingFang SC', 'Hiragino Sans GB', 'Helvetica Neue', system-ui, sans-serif`；编号/MRN/版本/耗时/JSON 用 `'SF Mono', ui-monospace, Menlo, monospace`。
   - 标题微收字距（`h1: -0.025em`，`h2: -0.015em`，`h3: -0.01em`），正文 `0`，微字 `12px` 略放宽 `+0.01em`。
   - 全部统计数值、日期、版本号、计数徽标、表格列统一 `font-variant-numeric: tabular-nums`。
   - 标题上方留白大于下方，正文行长控制在可读区间（`65–75ch`）。
5. **苹果式触感与克制动效（Fluid Motion）**：
   - 瞬时按下反馈：交互控件（`.btn`, `.pill`, `.channel-btn`, `.dm-program-card`, `.task-tile`, `.case-item`）在 `:active` 时 `transform: scale(0.98)`（`90ms ease-out`）。
   - 临界阻尼过渡曲线：`--ease-apple: cubic-bezier(0.22, 1, 0.36, 1)`，常规状态切换 `180ms–220ms`，抽屉/弹窗浮现 `240ms`，绝无过度回弹或花哨入场。
   - 完整无障碍降级：支持 `@media (prefers-reduced-motion: reduce)`、`@media (prefers-reduced-transparency: reduce)`、`@media (prefers-contrast: more)`；自定义选中高亮 `::selection` 与焦点环 `:focus-visible`。

---

## 2. CSS Design Tokens（`web/base.css` 统一源头）

```css
:root {
  /* Typography */
  --font-sans: -apple-system, BlinkMacSystemFont, 'SF Pro Text', 'SF Pro Display',
    'PingFang SC', 'Hiragino Sans GB', 'Helvetica Neue', system-ui, sans-serif;
  --font-mono: 'SF Mono', ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;

  /* Surfaces & Materials */
  --page: #f5f5f7;
  --page-mobile: #f2f2f7;
  --paper: #ffffff;
  --surface-subtle: #f5f5f7;
  --surface-fill: rgba(118, 118, 128, 0.08);
  --surface-fill-hover: rgba(118, 118, 128, 0.14);
  --chrome-sidebar: rgba(242, 243, 247, 0.86);
  --chrome-bar: rgba(255, 255, 255, 0.82);
  --chrome-dialog: rgba(255, 255, 255, 0.96);

  /* Borders & Hairlines */
  --line: rgba(15, 23, 42, 0.08);
  --line-strong: rgba(15, 23, 42, 0.14);
  --line-field: rgba(15, 23, 42, 0.16);

  /* Text Hierarchy */
  --ink: #1d1d1f;
  --text: #48484d;
  --muted: #63636a;

  /* Brand & Semantic Accents */
  --brand: #0071e3;
  --dark: #0062c4;
  --brand-hover: #0077ed;
  --brand-tint: rgba(0, 113, 227, 0.10);
  --brand-ring: rgba(0, 113, 227, 0.28);
  --mint: #eaf4ff;
  --wash: #efeff4;

  --good-ink: #146c43;
  --good-bg: #eaf7f0;
  --warn-ink: #9a5508;
  --warn-bg: #fff6e5;
  --danger: #c81e2b;
  --danger-bg: #fff0f1;

  /* Radii */
  --radius-xs: 8px;
  --radius-sm: 10px;
  --radius-md: 14px;
  --radius-lg: 18px;
  --radius-xl: 22px;
  --radius-pill: 999px;

  /* Shadows */
  --shadow-card: 0 1px 2px rgba(15, 23, 42, 0.03), 0 6px 20px rgba(15, 23, 42, 0.03);
  --shadow-card-hover: 0 2px 6px rgba(15, 23, 42, 0.05), 0 12px 28px rgba(15, 23, 42, 0.06);
  --shadow-float: 0 24px 64px rgba(15, 23, 42, 0.14), 0 4px 16px rgba(15, 23, 42, 0.05);

  /* Motion */
  --ease-apple: cubic-bezier(0.22, 1, 0.36, 1);
  --t-fast: 140ms;
  --t-base: 200ms;
  --t-sheet: 260ms;
}
```

---

## 3. 关键页面视觉规范

### 3.1 品牌标识（`web/mark.svg`）
- 放弃原荧光绿黑十字心电图图标；采用深空曜石蓝渐变圆角方形（Apple Squircle 质感，`#111827 → #0055B8`），内部以极简双拱桥与连续光点构成「随桥 CareSpan」几何标志，呼应医患持续连接。

### 3.2 医生端桌面工作台（`web/desktop.css`）
- **登录页**：极简双栏玻璃白卡片，左侧为克制的浅雾科技质感品牌区（微光弧线几何底纹，取代沉重暗绿建筑剪影），右侧表单清晰对齐、焦点态克制。
- **主侧栏（macOS Source List 风格）**：浅冷灰毛玻璃侧栏（`--chrome-sidebar`），频道选中态用苹果蓝柔底（`--brand-tint`）+ 蓝色加粗字与图标，取代旧版暗黑侧栏 + 实心深青块；历史会话分组采用标准分段控制器（Segmented Control）样式。
- **工作区与卡片**：顶部标题区遵循苹果留白比例；方案卡片、知识库卡片、患者列表、个案详情统一 `16px` 圆角纯白表面 + 微妙悬停抬升；表格采用轻盈发丝横线、无重竖线、等宽数字对齐。
- **医生 AI 抽屉与工具卡**：右侧磨砂浮层抽屉，消息气泡区分医生（苹果蓝柔质感）与助手（纯白发丝卡片），工具卡用折叠式 `SF Mono` 技术面板呈现（克制、清晰、不喧宾夺主）。

### 3.3 患者端移动网页（`web/mobile.css` + `web/chat.css`）
- **画布与分组卡片**：严格遵循 iOS 18 分组列表风格（`#F2F2F7` 底 + 纯白 `18px–22px` 圆角分组卡片），取消原深绿渐变统计大块与大色块横幅，改用清透纯白卡片 + 精致数值层级。
- **顶栏与底栏**：磨砂透明粘性顶栏与底部 Tab Bar（`backdrop-filter: saturate(180%) blur(20px)` + 顶部发丝线），支持 `safe-area-inset-bottom`，所有触控目标 ≥ `44px`。
- **任务页与只读状态**：顶部日期与任务摘要采用轻盈浅色科技卡片（取代深绿渐变条）；已结束/只读入组以醒目而克制的顶栏状态条（中性雾灰底 + 清晰说明）标示，防止误认为在管项目。
- **AI 咨询**：清透气泡与底部悬浮胶囊/圆角输入框，快捷问题采用轻盈圆角芯片。

---

## 4. 工程与兼容性红线

- **零 DOM 破坏**：保持所有现有 ID、类名、`data-act` 与语义结构完全兼容，保证 `tests/browser.cjs`、`tests/management.cjs`、`tests/views.cjs` 全量视口检查（`320px` 到 `1440px`）零横向溢出、零纵向遮挡、零控制台报错。
- **禁止外部字体/CDN 请求**：应用遵循严格 CSP（`default-src 'self'`）与本地/内网可运行原则，不引入任何外链字体或外部样式资源。
