# 网页习题搜答案（法宣在线 / 通用）

自动读取网页上的单选、多选、判断题，**实时联网搜索**答案，在页面右下角给出结果，可以一键填入。

- 识题：从页面文字里自动找题干和 A/B/C/D 选项，不需要手打题目
- 搜答案：百度、搜狗（移动版）、360、必应多源并发搜索，自动抽取「答案：B」这类结论
- 填入：找到页面的单选框/复选框自动点击；也可以只提示、不自动填
- 记忆：答过的题存本地缓存；答案不对可以点「纠错」，之后同一题直接用你确认的答案
- 兜底：联网没搜到答案时自动调用 DeepSeek（复用 DSH 登录、免 Key；也可填自己的 API Key）

![演示截图](docs/screenshot-demo.png)

> 只作为学习辅助工具，请遵守考试平台的使用规则。

**English**: A Tampermonkey userscript + local Python service that recognizes quiz questions on web pages, searches multiple engines for answers, optionally falls back to DeepSeek, and can auto-fill / auto-advance. Windows-first; for study and self-checking only.

> 仓库不包含任何 API Key、账号凭据、题库或运行缓存；`config.json` 与 `data/` 已被 `.gitignore` 排除。

**平台**：Windows 10/11，Python 3.9+（`start.ps1` 会自动查找 DSH 自带或系统 Python）。

---

## 一、三步用起来

### 1. 启动本地服务

双击 **`start.bat`**。

会弹出一个命令行窗口，并自动打开浏览器控制台 `http://127.0.0.1:8765/`。
**这个窗口要一直开着**，关掉就相当于关掉了服务。

第一次运行 Windows 可能提示防火墙，选择“允许”即可（服务只监听本机 127.0.0.1）。

### 2. 安装浏览器脚本

1. 给浏览器安装 **Tampermonkey（篡改猴）** 扩展：
   - Edge：[Edge 加载项](https://microsoftedge.microsoft.com/addons/detail/tampermonkey/iikmkjmpaadaobahmlepeloendndfphd)
   - Chrome：[Chrome 应用商店](https://chromewebstore.google.com/detail/tampermonkey/dhdgffkkebhmkfjojejmpbldmpobfkfo)
2. **新版 Edge / Chrome（138+）必须多开一个开关**：打开 `edge://extensions`，把页面上的 **开发者模式** 打开；或者点 Tampermonkey 的「详细信息」，打开 **允许用户脚本 / Allow User Scripts**。
   不打开这一步，Tampermonkey 面板会显示“此脚本还未被执行”，脚本不会运行。
3. 打开本地控制台 `http://127.0.0.1:8765/`，点页面上的 **「点此安装 / 重装」**；
4. Tampermonkey 会弹出安装页，点「安装」；
5. 打开 `http://127.0.0.1:8765/check` 做**脚本自检**：显示 ✅ 就说明装好了；
6. 回到考试网页，刷新一次。

> 也可以手动安装：Tampermonkey 管理面板 →「添加新脚本」→ 删掉模板 → 把 `quiz_helper.user.js` 全部内容粘进去 → `Ctrl+S` 保存。

**如果演示页/考试页一直没有按钮**：先打开 `http://127.0.0.1:8765/check`，按页面上的排查步骤检查 Tampermonkey 是否安装、是否启用、站点访问权限是否为「在所有网站上」。

**Tampermonkey 实在装不上？** 用「备用注入」：
1. 启动服务后打开 `http://127.0.0.1:8765/bookmarklet`；
2. 把蓝色的「🔍 搜答案」按钮拖到浏览器书签栏（`Ctrl+Shift+B` 显示书签栏）；
3. 打开考试页，点一下这个书签，右下角就会出现按钮。
刷新或换页后需要再点一次；考试页是 http 时可用。

### 3. 开始答题

打开考试页面，右下角会出现蓝色按钮 **「🔍 搜答案」**：

- 点它，脚本会自动识别页面上的题目并联网搜索；
- 或者按 **Alt+Q** 打开/关闭面板；
- 面板里每道题都有「填入」按钮；
- 想让它自动填，把面板上的 **自动填** 勾上（低置信度会先问大模型，仍不行也会按候选填入）；
- 想自动翻页，把面板底部的 **自动下一题** 勾上（只在“一页一题”的考试页生效）。

---

## 二、面板说明

| 元素 | 作用 |
| --- | --- |
| 自动搜 | 打开面板时自动搜索前 3 道题；页面换题后自动搜新题 |
| 自动填 | 搜索到答案就自动点选；低于 70% 会先交给大模型，仍不行就按最可能的候选填入 |
| 自动下一题 | 答案填入后自动点击页面上的「下一题」；只在“一页一题”的页面上生效，多题页面会跳过 |
| ↻ | 重新识别页面题目 |
| 搜全部 | 依次搜索当前所有未答题目（最多 20 道） |
| 全部填入 | 把当前所有已搜到答案的题目填入页面 |
| 纠错 | 手动勾选正确选项并保存，之后同一题优先用你的答案 |
| 证据 / 来源 | 展开可看搜索命中的原文片段和来源链接 |

置信度：`高`（≥0.72）/ `中`（≥0.45）/ `低`。
**低置信度也会自动填**（否则自动流程会断），建议事后核对证据；完全没有答案时会按最高分候选填入，并标记为低置信度。

快捷键：

- `Alt+Q`：打开/关闭面板
- `Alt+S`：搜索当前题；如果先用鼠标选中了题干和选项，则搜索选中的内容

---

## 三、文件说明

```
法宣在线答题/
├─ start.bat              一键启动（双击这个）
├─ start.ps1              启动脚本（查找 Python、打开服务窗口）
├─ server.py              本地搜题服务（联网搜索 + 抽取 + 缓存 + 控制台）
├─ quiz_helper.user.js    Tampermonkey 网页脚本（识题 + 面板 + 填入）
├─ demo.html              演示考试页（http://127.0.0.1:8765/demo）
├─ demo_next.html         单题模式演示（自动填入 + 自动下一题，/demo_next?dev=1）
├─ check.html             脚本自检页（http://127.0.0.1:8765/check）
├─ bookmarklet.html       备用注入页（免 Tampermonkey，http://127.0.0.1:8765/bookmarklet）
├─ config.example.json    可选配置示例（端口、搜索源、大模型）
├─ .gitignore             排除 config.json / data / 缓存
├─ LICENSE                MIT 许可证
├─ docs/
│  └─ screenshot-demo.png 演示截图
├─ data/                  运行时自动生成（不提交）
└─ tests/
   ├─ live_probe.py       联网抽查脚本
   └─ mock_llm.py         本地假大模型接口（测试兜底逻辑用）
```

---

## 四、为什么需要一个“本地服务”？

浏览器的安全策略（跨域 / CORS）不允许网页脚本直接读取百度、360 的搜索结果页，直接抓会被拦住或弹验证码。

所以由本机的 `server.py` 代劳：

```
考试网页  ──题目──▶  127.0.0.1:8765  ──搜索──▶  百度 / 搜狗 / 360 / 必应
   ▲                    │
   └────────答案─────────┘
```

数据只在你这台电脑上流转；除了把题干和选项发给搜索引擎，不会上传到别处。

---

## 五、DeepSeek 兜底（默认复用 DSH 登录，免 API Key）

**默认只在“联网没搜到答案”时调用**（置信度低于 70% 也会调用），搜到答案就不浪费 token。
**兜底默认已开启**：检测到 DSH 登录就会生效；既没登录也没 Key 时会自动跳过。

### 为什么 platform 显示“API Key 由 harness 管理”

你用 DSH 登录的 DeepSeek 账号，凭据由 DSH 保存在本机，所以 platform 不让你单独查看/复制 Key。这个工具可以直接复用这份 DSH 登录凭据，**不需要你去 platform 创建 Key**。

启动服务后打开控制台，大模型卡片会显示 **“检测到 DSH 登录（可免 Key）”**。

### 开启方法

1. 启动服务，打开 `http://127.0.0.1:8765/`；
2. 找到页面下方 **「大模型兜底（DeepSeek）」** 卡片；
3. 勾选 **启用兜底**；
4. **使用方式**选 `自动（优先 DSH 账号）`；
5. 点 **保存设置**，再点 **测试连接**；
6. 显示“连接成功（DSH 账号）”即可，模型是 `deepseek-flash`。

### 用自己的 API Key（可选）

如果你以后有独立的 DeepSeek Key，或想用其他 OpenAI 兼容服务：

1. 使用方式改成 `自定义 API Key`；
2. 填 Key、模型（`deepseek-chat`）、接口地址（`https://api.deepseek.com/v1`）；
3. 保存并测试。

```json
{
  "llm": {
    "enabled": true,
    "provider": "auto",
    "base_url": "https://api.deepseek.com/v1",
    "model": "deepseek-chat",
    "account_model": "deepseek-flash",
    "api_key": "",
    "mode": "fallback",
    "min_confidence": 0.7
  }
}
```

- `provider`：`auto`（默认，优先 DSH 账号）/ `account`（只用 DSH 账号）/ `openai`（只用自定义 Key）
- `account_model`：DSH 账号使用的模型，默认 `deepseek-flash`
- `mode`：`fallback`（默认，搜不到才用）/ `always`（每次都问大模型）
- `min_confidence`：联网答案低于这个置信度（默认 0.7）就交给大模型；仍拿不到可靠答案时，会按得分最高的候选填入，保证自动流程不断
- 环境变量 `QUIZ_LLM_API_KEY` 也可以提供自定义 Key
- 大模型和网页搜索结论一致时置信度最高；不一致时采用大模型，并在面板里标出 **DeepSeek**
- 自定义 Key 以明文保存在本机 `config.json`

### 安全说明

- 工具只在**本机**读取 DSH 的登录凭据（`%USERPROFILE%\.dsh\.credentials.yaml`），不会显示、写入日志或上传；
- 凭据只会发往 `api.deepseek.com`，用于答题；
- 不想用时，把「启用兜底」取消即可；
- 未登录 DSH 且没有自定义 Key 时，搜不到答案就没有兜底，其他功能不受影响。

---

## 六、常见问题

**面板一直提示“本地服务未连接”**
先确认 `start.bat` 的窗口还开着，再点面板里的“重试”。如果端口被占用，改 `config.json` 里的 `port`，同时把脚本里的服务地址改成同一个端口（见下）。

**改服务端口 / 地址**
脚本默认连 `http://127.0.0.1:8765`。如果要换端口，改 `config.json` 的 `port` 后重启服务，然后在面板底部点一下「本地服务已连接」这行小字，填入新的地址（例如 `http://127.0.0.1:9000`）即可。

**页面一直没有「🔍 搜答案」按钮**
先打开 `http://127.0.0.1:8765/check` 自检：
- 显示 ❌：Tampermonkey 没装、没启用，或站点访问权限不是「在所有网站上」，按页面步骤处理；
- 显示 ✅ 但考试页仍没有：在考试页按 `F12` → Console，看有没有 `[网页习题搜答案] 已注入` 这行日志，把红色报错发我。

临时应急（不依赖 Tampermonkey）：在考试页 `F12` → Console 粘贴下面这行回车，按钮会立即出现（刷新后失效）：

```js
var s=document.createElement('script');s.src='http://127.0.0.1:8765/quiz_helper.user.js?'+Date.now();document.documentElement.appendChild(s);
```

**搜索源被暂停 / 提示验证**
百度、360、搜狗对频繁请求会弹验证码。服务会自动把该搜索源冷却 3 分钟，并继续用其他源。题目多时建议：
- 不要连着点“搜全部”；
- 答过的题会走缓存，不会重复请求；
- 隔几分钟再搜，或配置大模型兜底。

**识别不到题目**
- 点面板右上角 **↻** 重新识别；
- 如果题目在 iframe 或特殊组件里，先点一下题目区域再重试；
- 仍不行：用鼠标选中“题干 + 选项”，按 **Alt+S** 手动兜底搜索；
- 可以把页面截图/网址发给我，补充针对该网站的识别规则。

**自动下一题没反应**
- 只对“一页一题”的考试页生效；页面里一次显示多道题时会自动跳过；
- 按钮文字需要是「下一题 / 下一頁 / 下一页」；如果是图片按钮，脚本会读 `title`、`aria-label`，仍然不行的把页面截图发我；
- 能拿到答案（包括低置信度、大模型兜底或候选猜测）就会填入并翻页；完全没拿到答案且开着「自动下一题」时会跳过本题，避免流程中断；选项控件找不到时不会翻页。

**答案不对**
- 自动填会连低置信度的答案一起填（否则流程会断）；面板会标出置信度，建议事后核对；
- 点「纠错」保存正确答案，以后同一题会用你的答案；
- 不同题库的选项顺序可能不同，脚本会按选项文字对齐，但仍建议核对。

---

## 七、开发 / 自测

```bat
:: 离线解析自检
python server.py --selftest

:: 联网抽查 5 道真实法宣题
python tests\live_probe.py --engines baidu,sogou,360

:: 指定搜索源启动（调试用）
python server.py --engines baidu,360 --no-browser

:: 本地假大模型接口（测试兜底逻辑，不花钱）
python tests\mock_llm.py 8899
```

控制台页面：`http://127.0.0.1:8765/`（可手动粘贴题目测试）
演示考试页：`http://127.0.0.1:8765/demo`（带 `?dev=1` 会自动加载脚本，用于无头测试）
自动下一题演示：`http://127.0.0.1:8765/demo_next?dev=1`（一页一题，自动填入后点“下一题”）

---

## 八、License

[MIT License](LICENSE)。

本项目仅用于个人学习、自测和查漏补缺，请勿用于违反考试平台规则的场景。
