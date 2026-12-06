# 一键翻译助手 | Quick Translation Tool

一个基于百度翻译 API 的 Windows 桌面快捷翻译工具，支持全局快捷键一键翻译剪贴板内容。

A Windows desktop translation tool based on Baidu Translate API, supporting global hotkey for instant clipboard translation.

---

## ✨ 功能特点 | Features

- 📋 **剪贴板翻译**：复制文本后按快捷键自动翻译
- 🖱️ **选中即译**：选中文本后按鼠标上侧键，自动复制并翻译
- 🔎 **英文自动翻译**：复制英文文本后自动弹出中文译文小窗口
- 📄 **长文本支持**：长文本会自动分段翻译并合并结果
- 🔔 **通知提醒**：Windows 桌面通知显示翻译结果
- ⌨️ **全局快捷键**：`F9` 触发翻译（可自定义）
- 🚀 **快速便捷**：翻译结果自动复制到剪贴板，直接粘贴使用
- 🧰 **托盘常驻**：托盘菜单提供设置 / 历史 / 退出，无控制台窗口
- 🎛️ **设置面板**：改密钥、语言、快捷键、阈值，保存即生效，无需重启
- 🕘 **翻译历史**：最近 50 条原文/译文，双击复制；可选保存到本地
- 📦 **便携 exe**：单个 `TranslationTool.exe`，无需安装 Python
- 🔒 **配置安全**：本地配置文件不会上传到 GitHub

---

## 📦 项目结构 | Project Structure

```text
translation-tool/
│
├── config.example.json      # API 配置文件示例
├── translator.py            # 百度翻译核心逻辑
├── hotkey_listener.py       # 快捷键监听主程序
├── text_filters.py          # 剪贴板文本过滤规则
├── app_paths.py             # 路径/日志（兼容源码与打包）
├── assets/                  # 程序图标
├── tools/make_icon.py       # 重新生成图标
├── build.spec               # PyInstaller 打包配置
├── build.bat                # 一键打包脚本
├── version_info.txt         # exe 版本信息
├── requirements.txt         # Python 依赖包列表
├── requirements-dev.txt     # 测试依赖
├── requirements-build.txt   # 打包依赖
├── tests/                   # pytest 单元测试
├── .github/workflows/       # 自动构建/发布
├── 启动翻译助手.bat          # 源码启动脚本
├── README.md                # 项目说明文档
├── LICENSE                  # 开源许可证
└── .gitignore               # Git 忽略规则
```

> `config.json` 需要用户本地自行创建，里面包含 API 密钥，不应上传到 GitHub。

---

## ⬇️ 下载即用（Windows 便携版）

到 [Releases](https://github.com/wsc-123/translation-tool/releases) 下载 `TranslationTool.exe`，放到任意目录双击运行即可，不需要安装 Python。

1. 首次运行会在 exe 旁边生成 `config.json`，并自动打开设置窗口
2. 填入百度翻译 APP ID 和密钥，点“测试翻译”确认可用后保存
3. 托盘出现“译”图标，按 `F9` 或鼠标侧键开始翻译

> 单文件 exe 首次启动会解压到临时目录，可能需要 1–2 秒；如果公司电脑拦截，请把整个目录加入白名单或改用源码运行。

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

### 4. 配置 API

复制配置模板：

```bash
copy config.example.json config.json
```

编辑 `config.json`，填入你的百度翻译 API 密钥：

```json
{
  "baidu": {
    "app_id": "你的百度翻译APP_ID",
    "secret_key": "你的百度翻译密钥"
  },
  "translation": {
    "from_lang": "zh",
    "to_lang": "en",
    "max_chunk_chars": 1400,
    "min_interval": 1.1,
    "timeout": 10,
    "max_retries": 2
  },
  "hotkeys": {
    "clipboard_translate": "f9",
    "selection_translate_mouse_button": "x2",
    "exit": "ctrl+shift+q"
  },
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

**获取百度翻译 API：**

1. 访问 [百度翻译开放平台](https://fanyi-api.baidu.com/)
2. 注册并创建应用
3. 获取 APP ID 和密钥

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

1. **启动程序**：运行启动脚本或命令
2. **复制文本**：选中文本，按 `Ctrl+C` 复制
3. **触发翻译**：按 `F9`
4. **查看结果**：
   - 桌面右下角弹出通知显示翻译结果
   - 翻译结果已自动复制到剪贴板
5. **粘贴使用**：按 `Ctrl+V` 直接粘贴译文

### 一步翻译流程

1. **选中文本**：在任意软件里选中要翻译的文本
2. **按鼠标上侧键**：程序会自动执行 `Ctrl+C`，然后翻译选中文本
3. **粘贴使用**：翻译结果会自动复制到剪贴板

### 英文自动弹窗翻译

1. **复制英文文本**：选中英文内容，按 `Ctrl+C`
2. **自动识别**：程序判断内容明显是英文后自动翻译成中文
3. **查看译文**：弹出小窗口显示中文译文
4. **按需复制**：点击“复制译文”才会把中文译文复制到剪贴板

### 托盘与设置

- 左键/双击托盘图标：打开设置
- 右键托盘图标：设置 / 翻译历史 / 打开配置文件 / 退出
- 设置窗口支持：APP ID 和密钥、翻译方向、快捷键录制、自动弹窗阈值、历史记录开关
- 保存后立即生效，不需要重启；点“测试翻译”可以当场验证密钥是否可用

### 翻译历史

- 托盘右键 → “翻译历史”，查看最近的译文
- 双击某条记录复制译文，也可以复制原文或清空
- 默认只在内存中保留最近 50 条；在设置里打开“保存到本地”后才会写入磁盘

### 快捷键

| 快捷键 | 功能 |
|--------|------|
| `F9` | 翻译剪贴板内容 |
| 鼠标上侧键 | 自动复制选中文本并翻译 |
| 复制英文文本 | 自动弹窗显示中文译文 |
| 托盘图标左键/双击 | 打开设置 |
| 托盘图标右键 | 设置 / 翻译历史 / 打开配置文件 / 退出 |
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
    "selection_translate_mouse_button": "x2",
    "exit": "ctrl+shift+q"
  }
}
```

`selection_translate_mouse_button` 默认值 `x2` 通常对应上方/前进侧键；如果你的鼠标相反，把它改成 `x` 即可。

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

如需关闭复制英文后的自动弹窗，把 `enabled` 改成 `false`。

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

### 修改翻译语言

编辑 `config.json`：

```json
{
  "translation": {
    "from_lang": "zh",
    "to_lang": "en",
    "max_chunk_chars": 1400,
    "min_interval": 1.1,
    "timeout": 10,
    "max_retries": 2
  }
}
```

可选的请求参数：

- `max_chunk_chars`：单个请求的最大字符数，默认 `1400`（百度单次上限为 6000 字节，中文按 3 字节算，1400 字符留有余量）
- `min_interval`：两次请求之间的最小间隔秒数，默认 `1.1`，用于适配标准版 QPS=1
- `timeout`：单次请求超时秒数，默认 `10`
- `max_retries`：超时、限流等可恢复错误的重试次数，默认 `2`；签名错误、余额不足等错误不会重试

**常用语言代码：**

- `zh` - 中文
- `en` - 英文
- `jp` - 日语
- `kor` - 韩语
- `fra` - 法语
- `spa` - 西班牙语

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
```

测试覆盖长文本切分、错误码映射和剪贴板文本过滤规则，不需要网络和百度 API 密钥。

---

## 📦 自己打包 exe | Build

安装打包依赖后执行：

```bash
py -3 -m pip install -r requirements-build.txt
py -3 -m PyInstaller --noconfirm --clean build.spec
```

或者直接双击 `build.bat`。产物是 `dist\TranslationTool.exe`（单文件、无控制台窗口）。

- `build.spec` 已排除 numpy/pandas/PyQt 等无关模块，控制体积
- `config.example.json` 和 `assets/icon.ico` 会一起打进 exe
- 推送 `v*` 标签时，GitHub Actions 会自动跑测试、打包并创建 Release

---

## 💡 开机自启动（可选）| Auto-start

1. 给 `TranslationTool.exe`（或源码版 `启动翻译助手.bat`）创建快捷方式
2. 按 `Win+R`，输入 `shell:startup` 打开启动文件夹
3. 将快捷方式放入该文件夹

---

## ⚠️ 注意事项 | Notes

- 需要先创建本地 `config.json` 并填写百度翻译 API 密钥
- 打包版首次运行会自动生成 `config.json` 并打开设置窗口；源码版需要手动复制模板
- 打包版的配置放在 exe 旁边，日志写到 `%LOCALAPPDATA%\QuickTranslationTool\app.log`
- `config.json` 已被 `.gitignore` 忽略，请不要上传到 GitHub
- 确保网络连接正常（需访问百度翻译 API）
- 被翻译的文本会发送到百度翻译 API
- 支持多行文本翻译
- 长文本会自动分段请求翻译，耗时会比短文本更久
- 中文长文本会优先按句号等标点切分，尽量避免切断词语
- 百度翻译 API 有调用频率限制（标准版 QPS=1），程序会自动排队并控制请求间隔
- 网络超时、限流等可恢复错误会自动重试；长文本中途失败时会保留已翻好的部分
- 同一时间只允许运行一个实例，重复启动会提示后退出
- 英文自动弹窗会排除网址、路径、代码片段和过短文本，减少误触发

---

## 🔧 故障排除 | Troubleshooting

### 提示未找到 config.json

- 打包版：首次运行会在 exe 旁边自动生成；如果没有生成，检查 exe 所在目录是否可写
- 源码版：复制 `config.example.json` 为 `config.json`，确保和 `hotkey_listener.py` 在同一目录

### 快捷键无响应

- 以管理员身份运行程序
- 检查快捷键是否与其他程序冲突

### 翻译失败

- 检查网络连接
- 确认 API 密钥配置正确
- 查看百度翻译 API 额度是否用尽
- 检查源语言和目标语言代码是否正确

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
