# 真机操作与断点

使用 adb devices -l 确认目标序列号，多个设备时传 --serial。找不到 adb 时用环境变量 ADB 指向可执行文件。通过商城正常搜索界面输入店名；可使用已配对的 scrcpy 输入中文和复制剪贴板。按当前设备可见控件操作，先核对完整店名（含“旗舰店”等后缀）。定位「全部商品 → 新品／上新」，观察高亮或选中状态，首次采集滚到顶部。不同设备的分辨率、布局和按钮位置可变。

capture.py 每次滑动约屏高的 38%，按卡片容器读字段，只接受相邻屏头尾有重叠的序列。部分裁切的卡可能缺销量；保留空值，下一屏可补读。锁屏、切换 App 或连续停滞时停止。若中途验证、断线或用户暂停，保留输出的断点名和最后一张商品。继续时恢复同店同排序，回到含上次末尾的屏幕。店铺重新排序导致断点无法匹配时，另开批次从头复查。

## 快速读取器（可选）

部分设备在动态商品页运行 Android 的 uiautomator dump 会一直等界面空闲。仓库提供持久读取器源码，从同一前台商城的无障碍界面树读取商品卡。它依赖系统的 UiAutomator 实现和 Android 8+；厂商系统升级后需复验。使用 JDK 和 Android SDK Build Tools，在项目目录构建。把 d8 和 adb 加入 PATH；多设备时给 adb push 传 -s 序列号。

```powershell
New-Item -Type Directory -Force build/classes | Out-Null
javac --release 8 -d build/classes android/RadarReader.java
d8 --min-api 26 --output build/douyin-radar.jar build/classes/RadarReader.class
adb push build/douyin-radar.jar /data/local/tmp/douyin-radar.jar
python scripts/capture.py --shop "示例旗舰店" --fast
```

## 分享链接和主图

打开目标卡详情并核对完整标题，通过 App「分享 → 复制链接」得到该商品的短链接。scrcpy 运行时可从同步后的电脑剪贴板取出刚复制的 URL。也可由用户粘贴。随后执行：

```powershell
python scripts/share.py --shop "示例旗舰店" --title "示例商品完整标题" --url "商城刚复制的分享短链"
```

脚本跟随分享链接到商城官方详情，匹配完整标题，从商品字段取 ID 和商城主图。按 ID 保存图片。缺字段或域名结构变化时保留观测，记录待补来源。若任务要求“图集第一张”，在手机上点「图集」核对 1/N；详情默认展示视频时，视频封面可能与第一张照片不同。遇到同名不同款，通过 --position "scan-批次名:从0起的卡片位置" 绑定，在本地报告的 pending 中查位置。
