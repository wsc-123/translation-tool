# 一键翻译助手 | Quick Translation Tool

Windows 桌面快捷翻译工具，支持剪贴板、划词和截图 OCR 翻译，可接入百度、DeepL、OpenAI 兼容接口、Ollama、Google、Azure 和腾讯云。

A Windows desktop translator with global hotkeys for clipboard text, selections and screenshots. Supports Baidu, DeepL, OpenAI-compatible APIs, Ollama, Google, Azure and Tencent Cloud.

---

## ✨ 功能特点 | Features

- 📋 **剪贴板翻译**：复制文本后按快捷键自动翻译
- 🖱️ **选中即译**：选中文本后按鼠标侧键或键盘快捷键，自动复制并翻译
- 📷 **截图 OCR 翻译**：`Ctrl+Alt+O` 框选屏幕区域，Windows 内置 OCR 识别后直接翻译
- 🎯 **智能方向**：含中文译成英文，其他文本自动识别源语言并译成中文
- 🔎 **英文自动翻译**：复制英文文本后自动弹出中文译文小窗口
- 🌐 **多翻译服务**：百度 / DeepL / OpenAI / 本地 Ollama / Google / Azure / 腾讯云，可配置多个备用服务自动降级
- 🧠 **多候选译法**：OpenAI / Ollama 弹窗可让 AI 给出最多 3 条不同译法
- 🔊 **译文朗读**：Windows SAPI 一键朗读，可调语速与音量
- 🔄 **检查更新**：托盘一键检查 GitHub 最新版本，也可开启启动时检查
- 🪟 **完整译文弹窗**：跟随光标弹出，支持拖拽、复制、朗读、Esc 关闭
- 🔐 **隐私保护**：常见密码管理器/网银默认跳过，密钥用 Windows DPAPI 加密
- ⏸️ **翻译总开关**：启动后默认暂停，`Ctrl+Alt+D` 或托盘菜单随时开启/关闭全部翻译
- ⏸️ **自动翻译暂停**：`Ctrl+Alt+P` 单独暂停/恢复剪贴板自动翻译
- ⌨️ **全局快捷键**：剪贴板/选中/截图/暂停/退出均可自定义
- 🕘 **翻译历史**：搜索、置顶、删除、右键菜单、导出 CSV/Markdown，可选本地持久化
- 📄 **长文本支持**：自动分块翻译，保留已完成部分，托盘显示进度
- ⚡ **事件驱动**：使用 Win32 剪贴板事件，失败时自动回退轮询
- 🧰 **托盘常驻**：托盘菜单提供设置 / 历史 / 截图翻译 / 翻译总开关 / 自动翻译 / 检查更新 / 退出
- 📦 **便携 exe**：单个 `TranslationTool.exe`，另提供安装包与便携 ZIP

> 详细架构、配置字段、测试与构建说明见 [docs/项目文档.md](docs/项目文档.md)。

### v1.7.0 更新

![翻译总开关与备用服务](docs/service-fallback.png)

- **翻译总开关**：程序启动后默认先暂停，按 `Ctrl+Alt+D`、托盘菜单「翻译功能」或设置页按钮开启。暂停时快捷键、鼠标侧键、截图与自动翻译都不响应，托盘标题显示「已暂停」。想恢复启动即可翻译，把设置页的「启动时先暂停翻译」关掉。
- **备用服务可配置**：备用服务逐行列出，每项带状态（未配置 / 缺少密钥 / 已配置）和「配置」按钮，点击直接跳到该服务的密钥表单。
- **窗口不再闪现**：设置窗口和历史窗口改为布局完成后再显示，不再先在屏幕左上角闪一下。
- 设置页保存前会检查整组快捷键是否重复，冲突时提示并切到快捷键页。

### v1.6.0 界面更新

![基础设置](docs/basic.png)

- 「基础设置」可切换智能方向、剪贴板行为和英文自动翻译。按 `Ctrl+S` 保存，`Esc` 取消。
- 「翻译服务」中的「翻译引擎」决定主服务。「正在编辑」可以单独配置、测试备用服务，勾选后才会启用备用服务。
- [翻译历史](docs/history.png) 支持 `Ctrl+F` 搜索，左侧选择记录，右侧查看并复制完整原文或译文。
- [译文弹窗](docs/popup.png) 支持切换候选，复制与朗读使用当前标签的全文。

图标来自 [Lucide](https://lucide.dev/)，随程序提供[许可说明](assets/lucide-LICENSE.txt)。

### v1.5.1

- 连续复制时，自动翻译等待 150 毫秒后只处理最新文本。手动翻译独立执行，同一服务仍按配置限流。
- 短句使用紧凑弹窗，长文可滚动查看完整原文和译文。首次启动直接进入翻译服务设置。
- 截图目录不可用时停止截图和清理。配置及备份中的密钥均使用 DPAPI 加密，加密失败会提示并保留原配置。
- 打包后可运行 `TranslationTool.exe --self-test` 离线检查 Tk、图标、配置模板及 OCR 脚本，退出码 0 表示通过。

---

## 📦 项目结构 | Project Structure

```text
translation-tool/
│
├── config.example.json      # 配置文件示例
├── translator.py            # 翻译服务抽象（百度/DeepL/OpenAI/Ollama/Google/Azure/腾讯）
├── hotkey_listener.py       # 快捷键监听主程序
├── auto_translation.py      # 剪贴板任务合并和取消
├── translation_popup.py     # 译文弹窗及候选译法
├── ocr.py                   # Windows OCR 封装（截图识别）
├── screenshot.py            # 全屏框选截图
├── speech.py                # 译文朗读（SAPI / PowerShell 回退）
├── text_filters.py          # 剪贴板文本过滤与方向判断
├── app_paths.py             # 路径/日志/临时文件（兼容源码与打包）
├── config_utils.py          # 配置默认值、迁移与原子写入
├── secret_store.py          # Windows DPAPI 密钥加密
├── privacy.py               # 前台/剪贴板所属程序隐私过滤
├── clipboard_events.py      # Win32 事件驱动剪贴板监听
├── history_store.py         # 翻译历史（搜索/置顶/删除/导出）
├── update_checker.py        # GitHub Release 版本检查
├── ui_kit.py                # 共用控件与 Lucide 图标
├── ui_windows.py            # 设置窗口（侧边栏导航）、历史窗口、关于页
├── hotkey_utils.py          # 快捷键格式与冲突校验
├── scripts/                 # 本地界面预览与检查脚本
├── assets/                  # 程序图标
├── installer/               # Inno Setup 安装包脚本
├── tools/make_icon.py       # 重新生成图标
├── tools/ocr_windows.ps1    # Windows.Media.Ocr 识别脚本
├── tools/package_portable.ps1 # 生成便携 ZIP
├── tools/build_installer.ps1  # 生成 Inno Setup 安装包
├── build.spec               # PyInstaller 单文件打包配置
├── build_onedir.spec        # PyInstaller 目录模式（启动更快）
├── build.bat                # 一键打包脚本
├── version_info.txt         # exe 版本信息
├── pyproject.toml           # pytest / ruff / mypy 配置
├── requirements.txt         # Python 依赖包列表
├── requirements-dev.txt     # 测试与检查依赖
├── requirements-build.txt   # 打包依赖
├── tests/                   # pytest 单元测试
├── docs/项目文档.md          # 项目设计/配置/测试/构建文档
├── .github/workflows/       # CI 测试矩阵、构建与发布
├── 启动翻译助手.bat          # 源码启动脚本
├── README.md                # 项目说明文档
├── LICENSE                  # 开源许可证
└── .gitignore               # Git 忽略规则
```

> 程序首次启动时自动创建 `config.json`。配置、备份和翻译历史可能包含敏感内容，请勿公开上传。

---

## ⬇️ 下载即用（Windows 便携版）

到 [Releases](https://github.com/wsc-123/translation-tool/releases) 下载 `TranslationTool.exe`，放到任意目录双击运行即可，不需要安装 Python。

1. 首次运行会在 EXE 旁边生成 `config.json`，并自动打开「翻译服务」页
2. 选择主服务并填写所需信息，点击「测试翻译」，成功后点「保存并生效」。本地 Ollama 默认无需密钥
3. 托盘出现“译”图标。程序默认暂停，按 `Ctrl+Alt+D` 开启后再按 `F9` 翻译剪贴板，或选中文本后按 `Ctrl+Alt+T` / 鼠标侧键，按 `Ctrl+Alt+O` 截图翻译

**升级已有便携版**　先从托盘退出旧版，再把新版放在原配置所在目录运行。程序只允许一个实例，两个版本共用同一份配置。详见[本地升级与回退](docs/项目文档.md#131-本地升级与回退)。

---

## 🛠️ 安装步骤 | Installation

### 1. 下载项目

**方法 1：使用 Git 克隆**

```bash
git clone https://github.com/wsc-123/translation-tool.git
cd translation-tool
```

**方法 2：下载 ZIP**

1. 打开项目 GitHub 页面
2. 点击绿色的 `Code`
3. 选择 `Download ZIP`
4. 解压后进入项目文件夹

### 2. 安装 Python

- 下载并安装 [Python 3.11+](https://www.python.org/downloads/)
- Windows 用户建议勾选 “Add Python to PATH”

### 3. 安装依赖

```bash
py -3 -m pip install -r requirements.txt
```

如果你的系统没有 `py` 命令，可以使用：

```bash
python -m pip install -r requirements.txt
```

### 4. 配置翻译服务

直接启动程序，在「翻译服务」页完成配置。源码版读写源码目录的 `config.json`，与放在其他目录的便携版分开。需要手动配置时可参考[配置模板](config.example.json)，已有配置请勿用模板覆盖。

```json
{
  "schema_version": 2,
  "translation": {
    "provider": "baidu",
    "fallback": [],
    "from_lang": "zh",
    "to_lang": "en",
    "auto_direction": true,
    "show_popup": true
  },
  "providers": {
    "baidu": {
      "app_id": "你的百度翻译APP_ID",
      "secret_key": "你的百度翻译密钥"
    },
    "deepl": {
      "api_key": "",
      "endpoint": "https://api-free.deepl.com/v2/translate"
    },
    "openai": {
      "api_key": "",
      "base_url": "https://api.openai.com/v1",
      "model": "gpt-4o-mini"
    },
    "ollama": {
      "base_url": "http://127.0.0.1:11434/v1",
      "model": "qwen2.5:7b"
    },
    "google": {
      "api_key": "",
      "endpoint": "https://translation.googleapis.com/language/translate/v2"
    },
    "azure": {
      "api_key": "",
      "region": "",
      "endpoint": "https://api.cognitive.microsofttranslator.com"
    },
    "tencent": {
      "secret_id": "",
      "secret_key": "",
      "region": "ap-guangzhou"
    }
  }
}
```

**怎么选翻译服务：**

| 服务 | 需要填写 | 说明 |
|------|----------|------|
| `baidu` | `app_id`、`secret_key` | [百度翻译开放平台](https://fanyi-api.baidu.com/) 免费版有 QPS 限制 |
| `deepl` | `api_key` | 免费版地址 `api-free.deepl.com`，Pro 换成 `api.deepl.com` |
| `openai` | `api_key`、`base_url`、`model` | 任何 OpenAI Chat Completions 兼容服务，支持多候选译法 |
| `ollama` | `base_url`、`model` | 本地模型，无需联网/密钥，支持多候选译法 |
| `google` | `api_key` | [Google Cloud Translation v2](https://cloud.google.com/translate/docs/reference/rest)，按量计费 |
| `azure` | `api_key`、`region` | [Azure Translator](https://learn.microsoft.com/azure/ai-services/translator/)，需要区域（如 `eastasia`） |
| `tencent` | `secret_id`、`secret_key`、`region` | [腾讯云机器翻译 TMT](https://cloud.tencent.com/product/tmt)，默认 `ap-guangzhou` |

`translation.fallback` 支持多个备用服务，例如 `["deepl", "google"]`。主服务失败且没有部分译文时会按顺序尝试下一家服务。取消任务后停止切换。
旧的顶层 `baidu` 配置仍然兼容，启动时会自动迁移到 `providers.baidu`。

---

## 🚀 使用方法 | Usage

### 启动程序

**方法 1：双击启动脚本**

```text
双击运行 "启动翻译助手.bat"
```

**方法 2：命令行启动**

```bash
py -3 hotkey_listener.py
```

如果你的系统没有 `py` 命令，可以使用：

```bash
python hotkey_listener.py
```

**注意**：如果全局快捷键无响应，请尝试以管理员身份运行。

### 翻译流程

1. **启动程序**：运行启动脚本或命令。程序默认处于暂停状态
2. **开启翻译**：按 `Ctrl+Alt+D`，或点托盘菜单的「翻译功能」，或设置页的「开启翻译」按钮
3. **复制文本**：选中文本，按 `Ctrl+C` 复制
4. **触发翻译**：按 `F9`
5. **查看结果**：
   - 弹出完整译文窗口（可拖拽、复制、Esc 关闭）
   - 翻译结果同时写入剪贴板
6. **粘贴使用**：按 `Ctrl+V` 直接粘贴译文

> 暂停状态下按 `F9` 不会翻译，只会提示如何开启。想跳过这一步，在设置里关掉「启动时先暂停翻译」。

### 一步翻译流程

1. **选中文本**：在任意软件里选中要翻译的文本
2. **按鼠标侧键或 `Ctrl+Alt+T`**：程序会自动执行 `Ctrl+C`，然后翻译选中文本
3. **粘贴使用**：翻译结果会自动复制到剪贴板（可在设置里改成恢复原剪贴板）

### 英文自动弹窗翻译

1. **复制英文文本**：选中英文内容，按 `Ctrl+C`
2. **自动识别**：程序判断内容明显是英文后自动翻译成中文
3. **查看译文**：弹出小窗口显示中文译文
4. **按需复制**：点击“复制译文”才会把中文译文复制到剪贴板

### 截图 OCR 翻译

1. **按 `Ctrl+Alt+O`** 或托盘右键 → “截图翻译”
2. **框选区域**：屏幕变暗后拖动鼠标选择要翻译的内容，`Esc` / 右键取消
3. **自动识别与翻译**：程序用 Windows 内置 OCR 识别文字，再按智能方向翻译并弹窗
4. **复制使用**：译文同样会自动写入剪贴板

> OCR 使用 Windows 自带的 `Windows.Media.Ocr`，首次使用前请确认系统已安装对应语言的 OCR 语言包（中文系统通常已自带）。

### 多候选译法与朗读

- 使用 **OpenAI / Ollama** 时，译文弹窗会显示「更多译法」按钮，点击后由模型返回最多 3 条不同译法，点击候选标签查看全文，再点「复制译文」复制当前译文；不会在主翻译时额外消耗请求。
- 弹窗里的「朗读」按钮会用 Windows SAPI 朗读译文，再点一次停止；语速和音量可在设置 → 扩展功能里调整。

### 托盘与设置

- 左键/双击托盘图标：打开设置
- 右键托盘图标：设置 / 翻译历史 / 截图翻译 / 翻译功能 / 英文自动翻译 / 检查更新 / 打开配置文件 / 退出
- 托盘菜单的「翻译功能」是总开关，勾掉后所有翻译入口暂停；「英文自动翻译」只控制剪贴板自动弹窗
- 设置窗口采用侧边栏导航：基础设置 / 翻译服务 / 快捷键 / 自动弹窗 / 扩展功能 / 历史记录 / 关于
- 支持多翻译服务与多个备用服务、翻译方向、快捷键录制、自动弹窗阈值、隐私排除列表、OCR 语言、朗读参数、启动时检查更新
- 保存后立即生效，不需要重启；点“测试翻译”可以当场验证密钥是否可用
- 保存前会先校验并试注册新热键，失败不会把坏配置写进 `config.json`

### 翻译历史

- 托盘右键 → “翻译历史”，查看最近的译文
- 支持搜索、置顶、删除单条、导出 CSV/Markdown
- 双击或回车复制译文，右键菜单可复制原文/译文、置顶、删除
- 默认只在内存中保留最近 50 条；在设置里打开“保存到本地”后才会写入磁盘

### 快捷键

| 快捷键 | 功能 |
|--------|------|
| `F9` | 翻译剪贴板内容 |
| `Ctrl+Alt+T` | 自动复制选中文本并翻译 |
| 鼠标侧键 `x2` | 自动复制选中文本并翻译 |
| `Ctrl+Alt+D` | 开启或暂停翻译（总开关） |
| `Ctrl+Alt+O` | 框选截图，OCR 识别后翻译 |
| `Ctrl+Alt+P` | 暂停/恢复英文自动翻译 |
| 复制英文文本 | 自动弹窗显示中文译文 |
| 托盘图标左键/双击 | 打开设置 |
| 托盘图标右键 | 设置 / 翻译历史 / 截图翻译 / 翻译功能 / 自动翻译 / 检查更新 / 打开配置文件 / 退出 |
| `Ctrl+Shift+Q` | 退出程序 |

---

## ⚙️ 自定义配置 | Customization

> 推荐直接使用托盘 → 设置面板修改；下面是通过 `config.json` 手动调整的高级方式。

### 修改快捷键

编辑 `config.json` 的 `hotkeys`：

```json
{
  "hotkeys": {
    "clipboard_translate": "f9",
    "selection_translate": "ctrl+alt+t",
    "selection_translate_mouse_button": "x2",
    "toggle_translation": "ctrl+alt+d",
    "toggle_auto_translate": "ctrl+alt+p",
    "screenshot_translate": "ctrl+alt+o",
    "exit": "ctrl+shift+q"
  }
}
```

`selection_translate_mouse_button` 默认值 `x2` 通常对应上方/前进侧键；如果你的鼠标相反，把它改成 `x` 即可。`selection_translate`、`screenshot_translate`、`toggle_translation` 和 `toggle_auto_translate` 可以设为空字符串来禁用对应快捷键。

### 修改英文自动弹窗翻译

编辑 `config.json` 的 `auto_translate`：

```json
{
  "auto_translate": {
    "enabled": true,
    "from_lang": "en",
    "to_lang": "zh",
    "min_length": 10,
    "min_words": 2,
    "min_letter_ratio": 0.45,
    "poll_interval": 0.3,
    "popup_seconds": 0
  }
}
```

如需关闭复制英文后的自动弹窗，把 `enabled` 改成 `false`，或随时按 `Ctrl+Alt+P` 暂停/恢复。

### 隐私保护

编辑 `config.json` 的 `privacy`：

```json
{
  "privacy": {
    "excluded_processes": ["keepass.exe", "*bank*.exe"]
  }
}
```

- 自动翻译触发时，会同时检查前台窗口和剪贴板所属进程
- 命中列表就跳过，支持 `*` 通配符
- 默认已包含常见密码管理器、1Password、Bitwarden、LastPass 等
- 密钥在 Windows 下用当前用户的 DPAPI 加密后写入 `config.json`；换用户/换电脑后需要重新填写

### 剪贴板与启动行为

```json
{
  "behavior": {
    "restore_clipboard_after_selection": false,
    "start_paused": true
  }
}
```

- `restore_clipboard_after_selection`：设为 `true` 时，选中翻译完成后会把原剪贴板内容恢复，译文只能从弹窗复制。
- `start_paused`：默认 `true`，程序启动后先暂停翻译。改成 `false` 则启动即可直接使用，不再需要先按 `Ctrl+Alt+D`。

### 翻译历史设置

编辑 `config.json` 的 `history`：

```json
{
  "history": {
    "enabled": true,
    "persist": false,
    "max_items": 50
  }
}
```

- `enabled`：是否记录翻译历史
- `persist`：是否写入本地文件（默认关闭，只保留在内存中）
- `max_items`：最多保留多少条

### 更新检查

```json
{
  "updates": {
    "check_on_startup": false
  }
}
```

- 托盘右键 → “检查更新”随时手动检查 GitHub Release
- `check_on_startup` 为 `true` 时，每次启动后台检查一次；只读取公开版本号，不会发送任何翻译内容
- 检查失败（无网络/限流）只写日志或弹通知，不影响翻译功能

### 截图 OCR 与朗读

```json
{
  "ocr": {
    "language": ""
  },
  "speech": {
    "rate": 0,
    "volume": 100
  }
}
```

- `ocr.language`：留空跟随系统；可填 `zh` / `en` / `jp` / `kor`，对应 Windows OCR 语言包
- `speech.rate`：语速 -10~10；`speech.volume`：音量 0~100
- 截图临时文件写在数据目录的 `tmp/` 下，启动和退出时会自动清理

### 修改翻译语言

编辑 `config.json`：

```json
{
  "translation": {
    "provider": "baidu",
    "fallback": [],
    "from_lang": "zh",
    "to_lang": "en",
    "auto_direction": true,
    "show_popup": true,
    "max_chunk_chars": 1400,
    "min_interval": 1.1,
    "timeout": 10,
    "max_retries": 2,
    "retry_backoff": 1.5
  }
}
```

可选的请求参数：

- `provider` 可选 `baidu`、`deepl`、`openai`、`ollama`、`google`、`azure` 或 `tencent`
- `fallback`：备用服务列表，主服务失败且没有部分结果时自动尝试
- `auto_direction`：智能方向，含中文译成英文，否则译成中文
- `show_popup` 控制 F9 剪贴板翻译的结果弹窗，选中翻译和截图翻译仍会弹窗
- `max_chunk_chars`：单个请求的最大字符数，默认 `1400`（百度单次上限为 6000 字节，中文按 3 字节算，1400 字符留有余量）
- `min_interval`：两次请求之间的最小间隔秒数，默认 `1.1`，用于适配百度标准版 QPS=1
- `timeout`：单次请求超时秒数，默认 `10`
- `max_retries`：超时、限流等可恢复错误的重试次数，默认 `2`；签名错误、余额不足等错误不会重试
- `retry_backoff`：指数退避基数，默认 `1.5` 秒，并带随机抖动

**常用语言代码：**

- `zh` - 中文
- `en` - 英文
- `jp` - 日语
- `kor` - 韩语
- `fra` - 法语
- `de` - 德语
- `spa` - 西班牙语
- `ru` - 俄语
- `auto` - 自动识别（作为源语言时）

更多语言代码请参考 [百度翻译语言列表](https://fanyi-api.baidu.com/product/113)。

---

## 📋 依赖包 | Dependencies

```text
requests       # HTTP 请求库
keyboard       # 全局快捷键监听
mouse          # 鼠标侧键监听
pyperclip      # 剪贴板操作
winotify       # Windows 通知
pystray        # 托盘图标
Pillow         # 托盘图标渲染
```

---

## 🧪 运行测试 | Tests

```bash
py -3 -m pip install -r requirements-dev.txt
py -3 -m pytest
py -3 -m ruff check .
py -3 -m mypy
```

测试使用模拟翻译请求，无需网络和真实 API 密钥。窗口测试需要可用的 Tk，密钥加解密测试依赖当前 Windows 用户的 DPAPI。1.7.0 本地运行 121 项测试，全部通过。详见[测试记录与环境说明](docs/项目文档.md#11-测试)。

---

## 📦 自己打包 exe | Build

安装打包依赖后执行：

```bash
py -3 -m pip install -r requirements-build.txt
py -3 -m PyInstaller --noconfirm --clean build.spec
```

或者直接双击 `build.bat`。产物是 `dist\TranslationTool.exe`（单文件、无控制台窗口）。

如果需要更快的启动速度，使用目录模式：

```bash
py -3 -m PyInstaller --noconfirm --clean build_onedir.spec
```

产物在 `dist\TranslationTool\`，把整个目录一起分发即可。

- `build.spec` / `build_onedir.spec` 已排除 numpy/pandas/PyQt 等无关模块，控制体积
- `config.example.json`、`assets/icon.ico` 和 `tools/ocr_windows.ps1` 会一起打进产物
- 普通 push / PR 会运行 Python 3.11–3.13 测试矩阵、ruff 和 mypy 检查
- 推送 `v*` 标签时，GitHub Actions 会自动跑测试、打包并创建 Release

### 便携 ZIP 与安装包

```powershell
powershell -ExecutionPolicy Bypass -File tools/package_portable.ps1
powershell -ExecutionPolicy Bypass -File tools/build_installer.ps1
```

- 便携包：`dist/package/TranslationTool-<版本>-portable.zip`
- 安装包：`dist/installer/TranslationTool-Setup-<版本>.exe`，需要本机安装 [Inno Setup 6](https://jrsoftware.org/isinfo.php)
- 安装包默认安装到当前用户目录（`%LOCALAPPDATA%\Programs\QuickTranslationTool`），无需管理员权限
- 项目未包含代码签名证书；正式分发前建议对 exe / 安装包签名，减少 SmartScreen 提示

---

## 💡 开机自启动（可选）| Auto-start

1. 给 `TranslationTool.exe`（或源码版 `启动翻译助手.bat`）创建快捷方式
2. 按 `Win+R`，输入 `shell:startup` 打开启动文件夹
3. 将快捷方式放入该文件夹

---

## ⚠️ 注意事项 | Notes

- 需要至少一个可用的翻译服务。本地 Ollama 需事先启动服务并下载模型
- 打包版首次运行会自动生成 `config.json` 并打开设置窗口；配置为空或损坏时程序也会保持运行并打开设置，不会直接退出
- 打包版的配置放在 exe 旁边，日志写到 `%LOCALAPPDATA%\QuickTranslationTool\app.log`（1MB 轮转，保留 3 份）
- 检查更新只访问 GitHub 公开 API，可在设置里关闭启动时检查
- Google 翻译需要启用 Cloud Translation API 的 API Key，并按 Google Cloud 的用量计费
- Azure 翻译需要订阅 Key 和区域；腾讯云需要 SecretId / SecretKey，二者都会产生费用
- 截图 OCR 使用 Windows 内置 OCR，需要系统安装对应语言包；截图临时文件会自动清理
- 译文朗读使用 Windows SAPI，离线可用；系统没有中文语音时可在 Windows 设置里安装
- 安装包脚本需要 Inno Setup 6；项目未做代码签名，SmartScreen 可能提示未知发布者
- 密钥在 Windows 下用当前用户 DPAPI 加密后保存；换用户/换电脑后需要重新填写
- `.gitignore` 已忽略 `config.json`，请勿把密钥提交到公开仓库
- 原文可能发送到主服务和备用服务。需要纯本地翻译时，请将 Ollama 地址设为本机地址，并清空备用服务列表
- 自动翻译会跳过常见密码管理器/网银进程（可在设置里追加排除列表）
- 全局键鼠钩子对以管理员权限运行的窗口可能无效；如果需要在管理员程序里使用，请以管理员身份运行本工具
- 全局钩子可能被杀软误报；正式分发前建议对 exe 做代码签名
- 支持多行文本翻译；长文本会自动分段请求，耗时会比短文本更久
- 中文长文本会优先按句号等标点切分，尽量避免切断词语
- 网络超时、限流等可恢复错误会指数退避重试；长文本中途失败时会保留已翻好的部分
- 同一时间只允许运行一个实例，重复启动会提示后退出
- 英文自动弹窗会排除网址、路径、代码片段和过短文本，减少误触发

---

## 🔧 故障排除 | Troubleshooting

### 提示未找到 config.json

- 打包版：首次运行会在 exe 旁边自动生成；如果没有生成，检查 exe 所在目录是否可写
- 源码版会在 `hotkey_listener.py` 同目录查找配置。请确认该目录可写，且包含 `config.example.json`

### 程序启动但提示未配置翻译服务

- 在「设置 → 翻译服务」中补全主服务和已勾选备用服务的配置，再保存
- 配置为空或损坏时程序不会退出，仍可从托盘打开设置修复

### 快捷键无响应

- 以管理员身份运行程序
- 检查快捷键是否与其他程序冲突

### 翻译失败

- 检查网络连接
- 在设置里点「测试翻译」确认当前服务的密钥可用
- 百度：检查 APP ID/密钥和额度；DeepL/OpenAI：检查 Key、Base URL 和模型名
- Ollama：确认本地服务已启动（默认 `http://127.0.0.1:11434`）且模型已下载
- 检查源语言和目标语言代码是否被当前服务支持
- 如果主服务不可用，可以在设置里配置一个备用服务

### 按快捷键没有任何反应

- 程序启动后默认暂停，先按 `Ctrl+Alt+D` 或点托盘菜单的「翻译功能」开启
- 托盘标题显示「已暂停」即表示总开关还关着
- 想省掉这一步，在设置 → 基础设置里关掉「启动时先暂停翻译」

### 自动翻译没有反应

- 先确认翻译总开关已开启（`Ctrl+Alt+D`）
- 按 `Ctrl+Alt+P` 确认自动翻译没有被单独暂停（托盘的「英文自动翻译」勾选状态）
- 检查前台程序是否在隐私排除列表里
- 文本需要满足最少字符数/英文词数，且不能是网址、路径或代码片段

### 截图 OCR 没有反应或提示缺少语言包

- 确认系统是 Windows 10/11，并且 `tools/ocr_windows.ps1` 与程序在一起（打包版已内置）
- 在 Windows「设置 → 时间和语言 → 语言」中安装对应语言的 OCR 语言包
- 框选区域需要包含清晰文字，太小或纯图形区域会提示未识别到文字

### 朗读没有声音

- 检查系统音量和默认播放设备
- 在 Windows「设置 → 时间和语言 → 语音」中确认已安装中文语音
- 在设置 → 扩展功能里点「测试朗读」快速验证

### 安装包提示未知发布者

- 项目未做代码签名，属于预期行为；可以先用便携版，或自行签名后再分发

### 提示 Windows 无法加密密钥

程序会中止保存，保留原配置和备份。请确认以自己的 Windows 账户登录，用户配置文件已正常加载，再重新打开程序保存。不要手动将密钥写入明文配置来绕过提示。

### 提示密钥解密失败

- DPAPI 密文只能由同一 Windows 用户解密；换用户或换电脑后请在设置里重新填写密钥

### 通知不显示

- 检查 Windows 通知设置是否开启
- 确认 `winotify` 已正确安装

---

## 📄 许可证 | License

MIT License

---

## 🙏 致谢 | Acknowledgments

- [百度翻译开放平台](https://fanyi-api.baidu.com/)
- [keyboard](https://github.com/boppreh/keyboard)
- [pyperclip](https://github.com/asweigart/pyperclip)
- [winotify](https://github.com/verillious/winotify)
- [Linux Do](https://linux.do/)

---

## 📧 联系方式 | Contact

如有问题或建议，欢迎提交 Issue 或 Pull Request。

---

**使用愉快！Enjoy translating!**
