"""桌宠动画状态机（纯 Python，不依赖 Win32，便于单元测试）。

建豪 v1.1「闷骚模式」：
- 表面淡定、慢半拍，默认只用小幅挥手和半垂的眼神回应；
- 连续被关注（连戳三下 / 很快再顺一次毛）会“破防”，露出藏不住的笑和爱心；
- 破防后会软一段时间（WARM_DURATION），然后又重新端起一点架子。
"""

from __future__ import annotations

import random
from typing import Any


# 每种互动随机说的一句话；都控制在单行气泡内，不超过 12 个字符。
# 语气基调：嘴硬心软，关心和喜欢常藏在后半句；被戳穿时会害羞地转移话题。
LINES: dict[str, tuple[str, ...]] = {
    "greet": (
        "……你来啦。嗯，我在。",
        "不是特意等你。刚好在。",
        "先忙你的。我看着就好。",
        "嗯。来了就行。",
    ),
    "wave": (
        "嗯？有事就说。",
        "……我只是刚好闲着。",
        "别盯着我看，忙你的。",
        "嗯。看到你了。",
        "别总戳我，会分心。",
    ),
    "wave_warm": (
        "……再点，我可要当真了。",
        "也没说……不喜欢你点。",
        "嘴角压不住，别看了。",
        "行吧，陪你一会儿。",
        "今天可以多待一会儿。",
    ),
    "pat_shy": (
        "……摸够了没有。",
        "头发都被你弄乱了。",
        "我没脸红，是热的。",
        "……就一下。",
    ),
    "pat_warm": (
        "……再摸一会儿也行。",
        "别停，就这样。",
        "哼，算你识相。",
        "其实……挺舒服的。",
        "再待一会儿，就一会儿。",
    ),
    "drag": (
        "……不慌。一点都不慌。",
        "喂，别拎后领……",
        "放我下来……我自己走。",
        "……失重了。这不算怕。",
    ),
    "land": (
        "站稳了。刚才不算。",
        "……就当无事发生。",
        "还行，没摔。",
        "早说了，不用扶。",
    ),
    "hop": (
        "……就跳一下。",
        "别笑，只是活动一下。",
        "幼稚？……那你别看。",
        "就这一次，下不为例。",
    ),
    "return": (
        "……我只是回原位。",
        "别误会，这里比较舒服。",
        "回来了。嗯。",
    ),
}

# 循环动作持续多久后回到待机（秒）。air 由拖拽 / 下落逻辑控制，不在此列。
LOOP_DURATIONS: dict[str, float] = {
    "wave": 2.25,
    "wave_warm": 2.25,
    "pat_shy": 1.9,
    "pat": 1.9,
}

# 闷骚性格参数：表面淡定，连续被关注才会“破防”。
TAP_STREAK_WINDOW = 4.0    # 单击间隔不超过 4 秒才算连续戳
TAP_MELT_COUNT = 3         # 连续戳到第 3 下，嘴角压不住了
PAT_WARM_WINDOW = 7.0      # 7 秒内再顺一次毛就彻底破防
WARM_DURATION = 16.0       # 破防后会软一会儿，然后重新端起架子


class PetController:
    """管理当前动作、逐帧索引、眨眼、气泡时间，以及闷骚的情绪温度。"""

    def __init__(self, manifest: dict[str, Any], *, now: float = 0.0, rng: random.Random | None = None):
        self.manifest = manifest
        self.actions: dict[str, dict[str, Any]] = manifest["actions"]
        self.blink: dict[str, Any] = manifest["blink"]
        self.hearts: dict[str, Any] = manifest["hearts"]
        self.rng = rng or random.Random()
        self.action = "idle"
        self.action_started = float(now)
        self.bubble_text: str | None = None
        self.bubble_started = 0.0
        self.bubble_duration = 0.0
        self.next_blink = now + self._blink_delay()
        self.blink_started: float | None = None
        self._last_line: dict[str, str] = {}
        # ---- 闷骚情绪状态 ----
        self.warm_until = -1.0e9     # 在此之前处于“没藏住、愿意黏一会儿”的状态
        self.tap_streak = 0          # 连续被戳次数
        self.last_tap_at: float | None = None
        self.last_pat_at: float | None = None

    # ------------------------------------------------------------------ 基础
    def _blink_delay(self) -> float:
        return self.rng.uniform(2.3, 5.4)

    def _meta(self) -> dict[str, Any]:
        return self.actions[self.action]

    def elapsed(self, now: float) -> float:
        return max(0.0, now - self.action_started)

    def set_action(self, action: str, now: float) -> None:
        if action not in self.actions:
            raise KeyError(f"未知动作：{action}")
        self.action = action
        self.action_started = now
        self.blink_started = None
        if action == "idle":
            self.next_blink = now + self._blink_delay()

    def back_to_idle(self, now: float) -> None:
        self.set_action("idle", now)

    # ------------------------------------------------------------------ 闷骚反应
    def is_warm(self, now: float) -> bool:
        """是否已经破防：外表的淡定还没缓过来，但态度明显软了。"""
        return now < self.warm_until

    def react_tap(self, now: float) -> tuple[str, str]:
        """单击（戳一下）的分级反应，返回 (动作名, 台词分类)。

        前两下：半垂眼、视线飘开，小幅挥手，装作只是礼貌回应。
        连续第三下：彻底破防，换上藏不住的大笑挥手，进入一段“软乎乎”的时间。
        在软乎乎的时间里再戳，也会继续用诚实的大笑回应。
        """
        if self.is_warm(now):
            return "wave_warm", "wave_warm"
        if self.last_tap_at is not None and now - self.last_tap_at <= TAP_STREAK_WINDOW:
            self.tap_streak += 1
        else:
            self.tap_streak = 1
        self.last_tap_at = now
        if self.tap_streak >= TAP_MELT_COUNT:
            self.warm_until = now + WARM_DURATION
            self.tap_streak = 0
            self.last_tap_at = None
            return "wave_warm", "wave_warm"
        return "wave", "wave"

    def react_pat(self, now: float) -> tuple[str, str]:
        """双击顺毛的分级反应，返回 (动作名, 台词分类)。

        第一次：闭眼抿嘴、脸更红，只有一两颗小爱心泄露心思。
        在已经软乎乎时，或 7 秒内再顺一次：破防成月牙笑，爱心一股脑飘出来。
        """
        already_warm = self.is_warm(now)
        again_soon = self.last_pat_at is not None and now - self.last_pat_at <= PAT_WARM_WINDOW
        self.tap_streak = 0
        self.last_tap_at = None
        self.last_pat_at = now
        if already_warm or again_soon:
            self.warm_until = now + WARM_DURATION
            return "pat", "pat_warm"
        return "pat_shy", "pat_shy"

    # ------------------------------------------------------------------ 台词
    def choose_line(self, kind: str) -> str:
        options = LINES[kind]
        if len(options) == 1:
            return options[0]
        previous = self._last_line.get(kind)
        choices = [line for line in options if line != previous] or list(options)
        line = self.rng.choice(choices)
        self._last_line[kind] = line
        return line

    def show_bubble(self, text: str, duration: float, now: float) -> None:
        self.bubble_text = text
        self.bubble_started = now
        self.bubble_duration = duration

    def clear_bubble(self) -> None:
        self.bubble_text = None

    def bubble_opacity(self, now: float) -> float:
        if self.bubble_text is None:
            return 0.0
        age = now - self.bubble_started
        if age < 0 or age >= self.bubble_duration:
            return 0.0
        fade_in = min(1.0, age / 0.12)
        fade_out = min(1.0, (self.bubble_duration - age) / 0.24)
        return max(0.0, min(1.0, fade_in * fade_out))

    # ------------------------------------------------------------------ 每帧推进
    def update(self, now: float) -> None:
        elapsed = self.elapsed(now)
        if self.action in LOOP_DURATIONS and elapsed >= LOOP_DURATIONS[self.action]:
            self.back_to_idle(now)
        elif self.action in ("land", "hop"):
            meta = self.actions[self.action]
            duration = len(meta["frames"]) / meta["fps"]
            if elapsed >= duration:
                self.back_to_idle(now)

        if self.bubble_text is not None and now - self.bubble_started >= self.bubble_duration:
            self.bubble_text = None

        if self.action == "idle":
            blink_total = sum(self.blink["durations"])
            if self.blink_started is not None and now - self.blink_started >= blink_total:
                self.blink_started = None
                self.next_blink = now + self._blink_delay()
            elif self.blink_started is None and now >= self.next_blink:
                self.blink_started = now

    # ------------------------------------------------------------------ 当前帧
    def frame_name(self, now: float) -> str:
        if self.action == "idle" and self.blink_started is not None:
            elapsed = now - self.blink_started
            cursor = 0.0
            for frame, duration in zip(self.blink["frames"], self.blink["durations"]):
                cursor += duration
                if elapsed < cursor:
                    return frame
        meta = self._meta()
        frames = meta["frames"]
        fps = meta["fps"]
        index = int(self.elapsed(now) * fps)
        if meta.get("loop"):
            index %= len(frames)
        else:
            index = min(index, len(frames) - 1)
        return frames[index]

    def hearts_frame(self, now: float) -> str | None:
        if self.action == "pat":
            frames = self.hearts["frames"]
        elif self.action == "pat_shy":
            frames = self.hearts.get("shy_frames", [])
        else:
            return None
        meta = self.hearts
        index = int(self.elapsed(now) * meta["fps"])
        if 0 <= index < len(frames):
            return frames[index]
        return None

    def one_shot_duration(self, action: str) -> float:
        meta = self.actions[action]
        return len(meta["frames"]) / meta["fps"]
