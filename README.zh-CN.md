# Skydive-CARLA

[English](README.md) · 简体中文

**用 OpenAI Skydive 在 CARLA 中进行零样本驾驶实验**

通用 AI 智能体能否像人一样，只看屏幕、操作键盘，就在城市道路上完成导航？在这项仿真实验中，Skydive 通过浏览器观察六路摄像头画面、导航地图和仪表盘，再按键控制车辆。实验没有针对驾驶任务微调模型，也没有启用车道保持辅助。

## 实验视频

<p align="center"><img src="docs/media/demo.webp" alt="第 45 次实验完整原速录屏。Skydive 在 CARLA 中按地图连续右转两次，在 B 点附近停车。" width="100%"></p>

[下载完整录屏 · 1080p MP4 · 30 FPS · 52 MB · 2 分 33 秒](https://github.com/SimonTao0831/Skydive-CARLA/raw/refs/heads/main/docs/media/two-right-turns.mp4)

在第 45 次实验中，Skydive 根据地图在 Town10 连续两次右转，最终停在距目的地 3 米以内。Skydive 在结束时报告，车辆曾短暂越过道路中心线，随后回到了原车道。

**00:46** 第一次右转 · **01:39** 第二次右转 · **02:27** 终点停车

## 系统架构

![Ubuntu 主机通过 SSH 将 CARLA 的六路画面传给 MacBook。Skydive 观察浏览器并发出按键指令，Ubuntu 端将按键转换为车辆控制量。](docs/media/pipeline.png)

CARLA 1.0 在 Ubuntu 台式机上运行。MacBook 通过 SSH 隧道接收实时画面。Skydive 根据屏幕上的地图和路况决定何时转弯，Ubuntu 端将按键转换为油门、刹车和转向指令。

| 按键 | 作用 |
| --- | --- |
| W / S | 在同一组踏板档位上调节。W 向加速方向调一档，S 向制动方向调一档 |
| A / D | 向左或向右调整一档转向 |
| X | 松开油门和刹车，让车辆滑行 |
| 空格 | 紧急停车 |

松开按键后，踏板和转向仍保持设定值。例如，轻按一次 S 可能只会减小油门，踏板档位越过零位后才会制动。

图中延迟取自第 41 至 45 次实验的中位数。采集画面到浏览器显示约需 70 毫秒，已包含约 14 毫秒的画面准备时间。该估算受两台电脑的时钟同步精度影响。从发出按键到收到确认的往返时间约为 30 毫秒。这两项均不包含 Skydive 的决策时间。

## 快速开始

### AI 辅助配置

将以下提示词复制到你常用的 AI 编程助手（如 Codex 或 Claude Code）中。

```text
Clone https://github.com/SimonTao0831/Skydive-CARLA, read the README, inspect my environment, install the required dependencies, and configure the project for me. Verify the setup and ask me only when additional information or permission is needed.
```

使用独立的 CARLA 1.0 实例和配套的 Python wheel。将 RPC 端口设为 `2570`，加载 `Town10HD_Opt`，确保场景内没有其他车辆。程序会生成一辆 Tesla Model 3，并在视频传输期间临时缩短第一个路口的红灯时长。

### 1. 在 Ubuntu 上启动服务

使用已安装 CARLA wheel 的 Python 3.10 环境。主机需配备支持 H.264 NVENC 的 NVIDIA 显卡，并安装 FFmpeg、C 编译器、pkg-config 以及 libavcodec 和 libavutil 的开发包。请在项目根目录执行以下命令，每次使用新的输出目录名。

```bash
python -m pip install -r requirements-b1.txt
sh demo/b1/build_nvenc.sh
PYTHONPATH="$PWD" python demo/drive.py run01
```

看到 `READY` 后，在 Ubuntu 的另一个终端查看 `demo/run01/link`，获取本次实验的网址。该链接包含模拟车辆的控制权限，请勿分享。

### 2. 从 MacBook 连接

将 `user@ubuntu-host` 替换为你的 SSH 登录目标。实验期间保持该终端开启。

```bash
ssh -N -o ExitOnForwardFailure=yes \
  -L 127.0.0.1:46228:127.0.0.1:46228 \
  -L 127.0.0.1:46229:127.0.0.1:46229 \
  user@ubuntu-host
```

用支持 H.264 WebCodecs 的浏览器打开实验网址。确认六路画面都在刷新，点击前视画面，检查界面是否显示 **Keyboard active**。

### 3. 让 Skydive 试驾

[打开 Trial 45 的完整英文提示词（V12.4 · Lane Identity）](prompts/trial-45.md)，将代码块全文复制到 Skydive。保持驾驶界面可见，让 Skydive 根据地图自行判断转弯方向。

结束时，在 Ubuntu 的项目根目录运行 `touch demo/run01/STOP`，等待终端显示 `END`。录像和事件日志保存在本次实验的输出目录中。

## 控制方式对比

浏览器演示使用 **Hold V4**。Numeric 和 Smooth V5 可用于离线对照实验。

| 模式 | 操作方式 |
| --- | --- |
| [Numeric](experiments/numeric.py) | 输入踏板百分比、转向百分比和持续时间（毫秒） |
| [Smooth V5](experiments/smooth_v5.py) | 长按逐渐增大输入，松开后逐渐归零 |
| [Hold V4](demo/hold_control.py) | 轻按调整一档踏板或转向，松开后保持设定值 |

## 写在最后

之前一直研究VLM/VLA在open-loop上无人驾驶的表现，后来发现，模型对于ego state或者说history trajectory太过于依赖了，即使最终能取得较好结果，但是放到closed-loop的测试上，完成率显然不行。于是便尝试在Carla里面测试，从Zero-shot到SFT的各种VLM/VLA，可能局限于数据量和模型大小，表现和延迟都不算太理想。然后OpenAI新推出了SkyDive，延迟非常低，而且在各种机器人上的Zero-shot表现也很好。那便想着在Carla上测试一下对车辆的实时控制如何。结论就是，Skydive可以控制并完成任务，确实是理解画面再进行决策的。但Skydive更像一个刚学开车的人，有些问题在于：1. 理解映射按键与动作的关系。2. 转弯与车道保持表现不佳。3. Prompt设计。但总而言之，比我测试的很多VLA/VLM模型在Carla里面的表现已经要好了，后续如果能将输出特征送入一个后端可训练的模型，再通过一些学习多半能做到更好。(此段非AI生成)

## 许可证

项目代码采用 [Apache License 2.0](LICENSE)。
