# TickFlow

**让时间，看得见。** TickFlow 是一款 Windows 透明桌面时钟。四个数字显示时分，数字里的水位或彩纸告诉你这一分钟过了多久。

![TickFlow 动效预览，左侧为圆体数字里的潮汐，右侧为方体数字里的彩纸被阵风卷起](docs/preview.webp)

## 两种读秒方式

| 主题 | 一分钟内会发生什么 | 可以调整 |
| --- | --- | --- |
| 潮汐注水 | 水面从数字底部升起，浪峰在笔画间起伏。整分时，水位归零。 | 七种水色、波浪强度、流动速度 |
| 缤纷彩纸 | 纸片从上方飘落，堆成高低不一的纸堆。第 56 秒起风，纸片随旋流飞散，整分时清空。 | 五组配色、纸片大小、飘摆幅度、是否飞出轮廓 |

想直接看最后四秒的阵风？打开 **设置 → 读秒动效 → 缤纷彩纸 → 预览阵风**。也可以拖动预览时间轴，停在任意一秒。桌面时钟会继续正常走时。

## 从源码运行

需要 Windows、Microsoft Edge WebView2 运行时、Rust 的 MSVC 工具链，以及带有 C++ 桌面开发组件的 Visual Studio Build Tools。界面使用原生 HTML、CSS 和 Canvas，无需安装 Node.js。

```powershell
git clone https://github.com/Caiij404/TickFlow.git
cd TickFlow
cargo build --release --locked --bin TickFlow
.\target\release\TickFlow.exe
```

再次构建前，请先从托盘退出运行中的 TickFlow。编译完成后，双击 `target\release\TickFlow.exe` 即可启动。

## 放到桌面上

- **移动**　按住数字或冒号拖动。右键时钟或单击托盘图标打开设置。
- **缩放**　在「通用设置」里拖动「数字大小」，范围为 50% 到 200%。数字、描边和动画同步缩放，松手后自动保存。「恢复原大小」回到 100%。
- **外观**　在「钟面外观」中切换方正切角或柔和圆体，单独调整笔画粗细和轮廓色。
- **锁定**　鼠标点击将穿透时钟，方便操作下方的窗口。使用托盘菜单或快捷键解锁。

关闭设置窗口后，时钟仍会运行。可在「通用设置」中重新录制或清除以下快捷键。

| 操作 | 默认快捷键 |
| --- | --- |
| 打开设置 | `Ctrl + Alt + S` |
| 切换置顶 | `Ctrl + Alt + T` |
| 锁定或解锁 | `Ctrl + Alt + L` |
| 退出应用 | `Ctrl + Alt + Q` |

位置、外观和快捷键保存在 `%APPDATA%\TickFlow\config.json`。首次启动时，如果存在旧版「桌面数字时钟」的配置，TickFlow 会导入原有偏好，保留旧文件。

## 开发与验证

- `src/lib.rs` 管理窗口、托盘、全局快捷键和本地配置。
- `ui/clock.js` 提供桌面与设置预览共用的字形和动效。新增主题时，在 `effects` 声明控件，在 `painters` 注册绘制函数，并同步前后端配置默认值。
- `ui/index.html` 处理桌面交互和缩放预览，`ui/settings.html` 提供设置界面。
- 在浏览器中打开 [字形检查](scripts/check_square.html) 和 [彩纸检查](scripts/check_confetti.html)，查看检查结果。两页均可直接从本地文件运行。

`scripts/` 下的 Python 脚本用于 Windows 实机测试和预览。部分脚本会重启应用、修改配置或模拟键鼠操作，建议在独立测试环境中运行。测试输出保存在 `verify-output/`，不随源码提交。

## 后续计划

- [ ] 倒计时模式
