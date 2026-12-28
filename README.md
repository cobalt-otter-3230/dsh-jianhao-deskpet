# 建豪桌面宠物 · dsh-jianhao-deskpet

把「闷骚系」Q 版桌面宠物**建豪**接入 DeepSeek Harness。桌面上的他表面云淡风轻、嘴硬又慢半拍；在对话里，Agent 可以用工具让他挥手、顺毛、蹦跳或回到右下角，还能连续逗他，看他什么时候破防。

![建豪桌宠预览](docs/preview.png)

- **插件包名**：`dsh-jianhao-deskpet`
- **当前版本**：`0.1.0`
- **适用宿主**：DSH `0.3.0-rc.3`，声明范围 `>=0.3.0-rc.3 <0.4.0`
- **适用平台**：Windows 10 / 11（Win32 逐像素透明窗口）
- **许可**：MIT

## 它做了什么

这是一个 **Host-only DSH bundle**。启用后：

1. 默认按配置自动启动随包携带的建豪桌宠（右下角出现，约 0.65 秒后用克制的小幅挥手和口是心非的台词打招呼）。
2. 向 Agent 注册 4 个工具：`deskpet_status`、`deskpet_start`、`deskpet_stop`、`deskpet_react`。
3. 在 `cordis.patch.yml` 中插入插件行 `jianhao-deskpet`，并导出中英文标题、简介与原创 SVG 图标，供插件管理器显示。
4. 插件卸载或重载时，只回收本插件自己启动的子进程；不会误杀用户手动启动的桌宠。

全部桌宠代码、132 张动画帧和 Python 绘制/窗口引擎都随插件包分发，**不需要先克隆另一个仓库**，也没有 npm 运行时依赖。

## 环境要求

- Windows 10 / 11
- DeepSeek Harness `0.3.0-rc.3`
- Python 3.10 或更高版本，已安装 Pillow（`python -m pip install -r requirements.txt`）
- 本机 PATH 中能运行 `python`（或设置环境变量 `DESKPET_PYTHON`，或在插件配置里改 `python`）

## 在 DSH 中使用

### 从插件索引安装（发布收录后）

1. 打开 **插件 → 发现**。
2. 添加索引源 `https://moxuan2025.github.io/dsh-plugin-index/index.json`。
3. 找到 **建豪桌面宠物**，点击安装并确认来源为 Git 仓库。
4. 启用后桌宠会自动出现；也可以直接对新会话说「用桌面宠物工具让建豪顺顺毛」。

### 从本地目录开发安装

在 DSH 的 **插件 → 添加插件** 选择本目录；或者由 Agent 调用插件管理器的 `install_bundle`，目标为本目录绝对路径。不要手工修改 profile 的 `package.json` 或 `cordis.patch.yml`。

### 从 Git 安装（索引条目使用的方式）

```text
git+https://github.com/cobalt-otter-3230/dsh-jianhao-deskpet.git#<完整40位commit>
```

## Agent 工具

| 工具 | 参数 | 作用 |
|---|---|---|
| `deskpet_status` | 无 | 返回桌宠是否正在运行、窗口是否可见、是否由本插件管理、PID、插件版本、Python 路径。只读。 |
| `deskpet_start` | `greeting?: boolean`，默认 `true` | 若桌宠未运行则用本地 Python 启动；若已在运行（包括用户手动启动）则直接返回状态，不会开第二只。返回启动结果与 PID。 |
| `deskpet_stop` | 无 | 通过 Win32 窗口消息请求桌宠正常退出；若本插件启动的子进程在时限内未退出，只终止这一个受管子进程。 |
| `deskpet_react` | `action: "wave"\|"pat"\|"hop"\|"return"` | 不移动鼠标即可让建豪做一次反应。每次调用都像一次真实的用户互动，会累积／消耗他的情绪状态。 |

### 闷骚情绪怎么被工具触发

- `wave`（戳一下）：前两次只给**半垂眼、余光飘开、小幅挥手**；4 秒内连续第三次会**破防**成大笑挥手并软约 16 秒，软化期间继续戳也是诚实的大笑。
- `pat`（顺顺毛）：第一次是**闭眼抿嘴、脸颊更红、只飘一两颗小爱心**；7 秒内再顺一次，或已经处于软化状态时，会变成**月牙笑 + 成串爱心**并续满软化时间。
- `hop`：起跳时还端着死鱼眼，腾空最高点附近忍不住笑，落地前又假装没事。
- `return`：乖乖回到右下角，嘴上还要说“我只是回原位”。

工具只是向真实桌宠窗口发送 `WM_COMMAND`，界面动画、台词和情绪仍全部由随包 Python 程序处理。

### 手动互动

桌宠本身仍支持鼠标：单击是“戳一下”，双击是“顺顺毛”，按住拖动会手舞足蹈并在松手后落回桌面底部，右键菜单可让他跳一下、回右下角或退出。详细性格与动画说明见随包素材、预览图和 `deskpet/controller.py`。

## 配置

`cordis.patch.yml` 默认插入：

```yaml
- insert:
    - id: jianhao-deskpet
      name: dsh-jianhao-deskpet
      config:
        autoStart: true
        greeting: true
        python: python
```

- `autoStart`：插件激活时是否自动启动桌宠，默认 `true`。设为 `false` 后仍可用工具手动启动。
- `greeting`：启动后是否自动给出克制的小幅挥手问候，默认 `true`。
- `python`：启动桌宠使用的解释器命令，默认 `python`。若 Python 不在 DSH 的 PATH，可写绝对路径。

## 隐私、权限与边界

- 完全本地运行：不发起网络请求、不需要账号或 API Key、不采集遥测。
- 仅启动随包提供的 `main.py`，只读写自身包内日志（异常时的 `deskpet_error.log`）并创建本机透明窗口。
- 不修改系统设置或 DSH 源码，不读取对话、凭据或无关文件。
- Win32 分层窗口、拖动和透明效果目前只支持 Windows；以主显示器工作区为准。
- 桌面宠物是本地图形程序，不是 DSH 官方推荐或安全认证；请只安装你信任的版本。

## 本地开发与测试

```powershell
python -m pip install -r requirements.txt
python main.py                 # 直接运行桌宠本体
node --test test/*.test.mjs    # Host 插件单元与 Windows 集成测试
```

插件入口 `index.js` 只用 Node 内置模块；`deskpet/dsh_bridge.py` 只用 Python 标准库 `ctypes`。桌宠本体只依赖 Pillow。

## 目录结构

```text
dsh-jianhao-deskpet/
├─ package.json              # DSH bundle、显示资源、engines.dsh、打包文件清单
├─ cordis.patch.yml          # 插入 jianhao-deskpet 行及默认配置
├─ index.js                  # Host 插件：进程管理 + 4 个工具
├─ locale/{en,zh}.json       # 插件管理器标题与简介
├─ icon.svg                  # 原创 36×36 透明图标
├─ docs/preview.png          # 特性预览图，也用于 README 回退页
├─ main.py / deskpet/        # 桌宠本体与 dsh_bridge.py
├─ assets/                   # manifest.json + 132 张透明逐帧素材
├─ test/plugin.test.mjs      # 清单、元数据、工具注册与真实启停/互动测试
├─ LICENSE                   # MIT
└─ README.md
```
