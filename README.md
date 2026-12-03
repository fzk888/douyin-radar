# Douyin Radar · 抖音商城雷达

用安卓真机追踪抖音商城店铺新品，找出上新 7 天内已售破百的商品，生成潜力榜并同步到飞书。适用于 Codex 本地会话，也可以单独运行 Python 脚本。

> 用 $douyin-radar 更新这家店今天的新品和销量，把刚破百的商品和链接写到飞书。

| 商品（示例） | 上新依据 | 页面销量 | 如何看 |
| --- | --- | --- | --- |
| 海盐蓝手机壳 | 今日上新 | 0 | 留在明细，等下次复查 |
| 棕色支架壳 | 3 天前观察到「今日上新」 | 99 → 100+（↑至少1） | 7 天内已达百件 |
| 透明防摔壳 | 上新时间待核实 | 98 → 100+（↑至少2） | 刚破百，单列核实日期 |

### 安装到 Codex

在 Windows PowerShell 执行。已有本地项目时也可以把项目目录链接到个人 skills 目录。

```powershell
$skills = if ($env:CODEX_HOME) { Join-Path $env:CODEX_HOME 'skills' } else { Join-Path $HOME '.codex/skills' }
New-Item -ItemType Directory -Force $skills | Out-Null
git clone https://github.com/fzk888/douyin-radar.git (Join-Path $skills 'douyin-radar')
```

打开新会话，输入 `$douyin-radar`。准备 Python 3.10+、已允许 USB 调试的安卓手机、独立版「抖音商城」和 Android Platform Tools。飞书同步需要已授权的官方 `@larksuite/cli`。Excel 导出另需 `python -m pip install -r requirements-excel.txt`。[Android Platform Tools](https://developer.android.com/tools/releases/platform-tools) · [Lark CLI](https://github.com/larksuite/cli)

### 第一次跟踪店铺

1. 在手机上打开完整店名匹配的店铺，进入「全部商品 → 新品／上新」，回到列表顶部。Codex 可通过 ADB 操作界面；锁屏、登录和安全验证需在手机上完成。
2. 在项目目录采集。每屏落盘，销量为 0 的商品也会进入明细。
3. 设置目标飞书工作表。首次会创建指定的空表或接入已有兼容表。先预览差异，再执行写入和回读。

```powershell
python scripts/capture.py --shop "示例旗舰店"
python scripts/report.py --shop "示例旗舰店" --xlsx
python scripts/setup_sheets.py --shop "示例旗舰店" --book "工作簿token" --detail "示例店新品" --watch "示例店潜力商品"
python scripts/feishu.py --config "上一步输出的配置文件路径"
python scripts/feishu.py --config "上一步输出的配置文件路径" --apply
```

**次日复查**重新从顶部采集。**中断续采**回到上次末尾商品附近，运行 `capture.py --shop "示例旗舰店" --resume "上次输出的scan-文件名.jsonl"`。只同步本地记录时可直接运行飞书命令。快速读取器的构建、分享链接和主图处理见[真机操作说明](references/device.md)。

### 数据与适用范围

- 逐屏记录、本地报告、商品图片和配置存放在个人目录 `~/.douyin-radar/`。换电脑时复制这个目录，并在新电脑授权 ADB 和飞书。可用环境变量 `DOUYIN_RADAR_HOME` 改位置。
- 飞书明细保留首次记录；潜力榜展示同格销量箭头、可点击的商品链接和按商品 ID 对应的图片。销量简写照录，商品 ID 以文本保存。详见[判定和同步规则](references/tracking.md)。
- 采集依据是买家可见的商品卡。页面结构变化、验证或断线会留下断点。真机兼容范围需要逐机验证；已用 vivo X100s 来源的历史页面验证解析。日常复查按需运行。定时任务和群消息需另外配置。
- 仅使用目标店铺页面和商城官方商品分享链接。此项目由社区维护，与抖音、飞书无隶属关系。

### 开发验证

```sh
python -m unittest discover -s tests -v
```

测试使用虚构店名和商品。提交问题时请注明手机型号、Android 版本、商城版本、操作步骤和预期结果，并移除账号信息、私有工作表链接和商品观测数据。
