# Skydive-CARLA

English · [简体中文](README.zh-CN.md)

**Zero-shot driving in CARLA with OpenAI Skydive**

Can a computer-use agent navigate a city using the same screen and keyboard as a human driver? In this experiment, Skydive reads six camera views, a map and a dashboard in a browser. It steers, accelerates and brakes through keypresses, without a driving-specific model update or lane-keeping assistance.

## Demo

<p align="center"><img src="docs/media/demo.webp" alt="Trial 45 at 1× speed. Skydive follows the map through two right turns in CARLA and stops near B." width="100%"></p>

[Download the full drive · 1080p MP4 · 30 FPS · 52 MB · 2 min 33 sec](https://github.com/SimonTao0831/Skydive-CARLA/raw/refs/heads/main/docs/media/two-right-turns.mp4)

In Trial 45, Skydive followed the map through two right turns in Town10 and stopped within 3 m of the destination. Its closing message reported a brief crossing of the center line and a recovery.

**00:46** First right turn · **01:39** Second right turn · **02:27** Final stop

## Pipeline

![CARLA streams six camera views from Ubuntu to a MacBook. Skydive reads the browser and sends keypresses back over SSH. The Ubuntu server maps them to vehicle controls.](docs/media/pipeline.png)

CARLA 1.0 runs on an Ubuntu desktop. The MacBook displays the live driving interface over SSH. Skydive sees the route on the map and chooses when to turn. The Ubuntu server converts each keypress into a change in pedal or steering position.

| Keys | Effect |
| --- | --- |
| W / S | Step toward acceleration or braking on a shared pedal scale |
| A / D | Step the steering left or right |
| X | Release both pedals and coast |
| Space | Emergency stop |

Pedal and steering settings persist after key release. A tap changes the current setting by one step.

The diagram shows approximate medians from Trials 41–45. The estimated 70 ms from frame capture to browser display includes 14 ms of frame preparation and depends on clock alignment. The 30 ms key acknowledgment is a round trip. Neither measurement includes Skydive’s decision time.

## Quick start

### AI-Assisted Setup

Copy and paste the following prompt into your preferred AI coding agent (e.g., Codex or Claude Code).

```text
Clone https://github.com/SimonTao0831/Skydive-CARLA, read the README, inspect my environment, install the required dependencies, and configure the project for me. Verify the setup and ask me only when additional information or permission is needed.
```

Use a dedicated CARLA 1.0 instance with the matching Python wheel. Load `Town10HD_Opt` on RPC port `2570` with no vehicles present. The demo spawns a Tesla Model 3 and temporarily shortens the red phase at the first junction while streaming.

### 1. Start the server on Ubuntu

Use Python 3.10 with the CARLA wheel installed, an NVIDIA GPU with H.264 NVENC support, FFmpeg, a C compiler, pkg-config and the development packages for libavcodec and libavutil. From the repository root, run the following commands with a fresh output directory name.

```bash
python -m pip install -r requirements-b1.txt
sh demo/b1/build_nvenc.sh
PYTHONPATH="$PWD" python demo/drive.py run01
```

Wait for `READY`. In another Ubuntu terminal, open `demo/run01/link` to find the session URL. Keep the link confidential because it grants control of the simulated vehicle.

### 2. Connect from the MacBook

Replace `user@ubuntu-host` with your SSH destination. Leave this terminal open.

```bash
ssh -N -o ExitOnForwardFailure=yes \
  -L 127.0.0.1:46228:127.0.0.1:46228 \
  -L 127.0.0.1:46229:127.0.0.1:46229 \
  user@ubuntu-host
```

Open the session URL in a browser with H.264 WebCodecs support. Check that all six views update, then click the front view and confirm **Keyboard active**.

### 3. Try a drive

Open the [full Trial 45 prompt (V12.4 · Lane Identity)](prompts/trial-45.md) and paste the entire block into Skydive with the driving interface visible. Skydive uses the map to decide where to turn.

To end the session, run `touch demo/run01/STOP` from the Ubuntu repository root. Wait for `END`. The run directory contains the video and event logs.

## Compare control modes

The browser demo uses **Hold V4**. Numeric and Smooth V5 are available for offline experiments.

| Mode | How it works |
| --- | --- |
| [Numeric](experiments/numeric.py) | Enter pedal and steering percentages with a duration in milliseconds. |
| [Smooth V5](experiments/smooth_v5.py) | Hold a key to increase input. Release it to gradually return to neutral. |
| [Hold V4](demo/hold_control.py) | Tap a key to change the pedal or steering setting by one step. The setting persists after release. |

## Closing thoughts

I had been studying how VLMs/VLAs perform in open-loop autonomous driving. Later, I found that the models relied too heavily on the ego state or, more specifically, the historical trajectory. Even when they achieved good results in open-loop tests, their completion rates in closed-loop tests were clearly unsatisfactory. So I started testing various VLMs/VLAs in CARLA, from zero-shot to SFT. Perhaps because of the limited amount of data and the size of the models, neither performance nor latency was particularly good. Then OpenAI released Skydive, which has very low latency and also performs very well zero-shot on various robots. That got me wondering how well it could control a vehicle in real time in CARLA. My conclusion is that Skydive can control the vehicle and complete the task, and it really does understand what it sees on the screen before making decisions. But Skydive is more like someone who has just started learning to drive. Some of the issues are: 1. Understanding how keypresses map to vehicle actions. 2. Poor performance when turning and staying in lane. 3. Prompt design. All in all, though, Skydive already performs better in CARLA than many of the VLAs/VLMs I’ve tested. If we could feed its output features into a trainable downstream model, we could probably get even better results with some training. (Human-written, AI-translated.)

## License

The project code is licensed under the [Apache License 2.0](LICENSE).
