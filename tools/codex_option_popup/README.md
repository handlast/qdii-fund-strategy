# Codex 选项确认弹窗

当 Codex 需要你在 **1 / 2 / 3** 等编号选项中做人工确认时，弹出始终置顶窗口，用鼠标点击选择，把结果返回给调用方（stdout）。

## 快速使用

```powershell
python tools\codex_option_popup\popup.py --prompt "是否继续提交？" --option "1|继续提交|保持当前 diff" --option "!2|先再检查一遍|推荐" --option "3|取消"
python tools\codex_option_popup\popup.py -o "1|同意" -o "2|拒绝" --format json
.\tools\codex_option_popup\ask.cmd -o "1|继续" -o "2|取消" -p "确认？"
```

## 给 Codex Agent 的约定

当需要用户在多个互斥选项中确认时：

1. 不要只在聊天里写 1/2/3 并干等（除非 UI 已有原生 request_user_input）。
2. 调用本工具打开弹窗，阻塞等待用户点击。
3. 读取 stdout：默认是选项 id；退出码 0=已选，1=取消，2=参数错误。
4. 按返回的 id 继续执行对应分支。

推荐命令模板：

```powershell
python "D:\CLAUDE工作区\金融\tools\codex_option_popup\popup.py" --title "Codex 需要你确认" --prompt "<一句话问题>" --option "1|<选项A>|<说明>" --option "!2|<选项B>|<推荐说明>" --option "3|<选项C>" --format id
```

`!` 前缀表示推荐项（高亮，Enter 默认选中）。

## 自动化 / 测试

```powershell
python tools\codex_option_popup\popup.py --headless-check -o "1|A" -o "2|B"
python tools\codex_option_popup\popup.py --auto-select 2 -o "1|A" -o "2|B"
```

## 键鼠

- 鼠标点击选项按钮
- 数字键 1-9 快速选择
- Enter：推荐项
- Esc / 关闭窗口 / 取消按钮：取消（exit 1）

## 捕捉正在运行的 Codex 窗口

自动寻找 Windows Terminal / Codex 相关窗口，截图后弹出选项，鼠标点选后把按键发回该窗口。

```powershell
# 列出候选窗口
python tools\codex_option_popup\capture_live.py --list

# 立即捕捉当前最可能的 Codex 窗口并弹窗
python tools\codex_option_popup\capture_live.py

# 只盯 Action Required 标题（审批等待）
python tools\codex_option_popup\capture_live.py --watch

# 快捷命令
.\tools\codex_option_popup\capture.cmd
.\tools\codex_option_popup\watch.cmd
```

流程：

1. 识别 Codex/Windows Terminal 窗口（优先 Action Required、前台窗、标题匹配）
2. PrintWindow 截图到 last_capture.png 并显示在弹窗里
3. 若本机装了 tesseract，会 OCR 解析 1/2/3 选项；否则给默认 1-6 或审批默认项
4. 鼠标点选后，把选项 id（如 1/y）注入回该窗口

说明：Windows Terminal 终端缓冲区不能直接读文字，所以用“截图捕捉 + 回传按键”的方式对接正在运行的 Codex。

### 启动器

- capture.cmd / capture_once.cmd：立即捕捉当前 Codex 窗口并弹窗
- watch.cmd / start_watch.cmd：后台监视 Action Required，出现就弹窗
- 点选后默认把选项字符（如 1/y）用 SendInput 打回该窗口
