"""
Pro Video Editing Engine (CapCut-Style FFmpeg Pipeline)
-------------------------------------------------------
Cross-platform (Linux, macOS & Windows) programmatic video editing helpers
used by vps-coding-mcp: probing, frame previewing, trim/speed-ramp, xfade
transitions, cinematic color grading, styled subtitles/text, multi-track
audio mixing with loudnorm, social-platform reframing with blurred canvas,
and Picture-in-Picture / logo overlays.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

IS_WINDOWS = os.name == "nt"

PLATFORM_PRESETS: dict[str, tuple[int, int]] = {
    "shorts": (1080, 1920),
    "reels": (1080, 1920),
    "tiktok": (1080, 1920),
    "youtube": (1920, 1080),
    "landscape": (1920, 1080),
    "square": (1080, 1080),
    "portrait": (1080, 1350),
}

COLOR_PRESETS: dict[str, str] = {
    "none": "",
    "cinematic": "eq=contrast=1.12:brightness=-0.02:saturation=1.18,curves=r='0/0 0.5/0.52 1/1':b='0/0.04 0.5/0.48 1/0.95'",
    "warm": "eq=contrast=1.06:saturation=1.15,colorbalance=rs=0.06:gs=0.02:bs=-0.06",
    "cool": "eq=contrast=1.08:saturation=1.08,colorbalance=rs=-0.05:gs=0.01:bs=0.07",
    "teal_orange": "eq=contrast=1.14:saturation=1.22,colorbalance=rs=0.08:gs=-0.02:bs=-0.08:rh=0.06:bh=-0.06:bs=0.06",
    "vintage": "eq=contrast=0.95:brightness=0.03:saturation=0.78,colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131",
    "bw_dramatic": "hue=s=0,eq=contrast=1.28:brightness=-0.03",
    "vibrant": "eq=contrast=1.1:saturation=1.35:brightness=0.02",
}

XFADE_TRANSITIONS = {
    "fade",
    "fadeblack",
    "fadewhite",
    "wipeleft",
    "wiperight",
    "wipeup",
    "wipedown",
    "slideleft",
    "slideright",
    "slideup",
    "slidedown",
    "smoothleft",
    "smoothright",
    "circleopen",
    "circleclose",
    "dissolve",
    "pixelize",
    "zoomin",
    "radial",
}


def require_ffmpeg() -> str:
    bin_path = shutil.which("ffmpeg")
    if not bin_path:
        hint = (
            "winget install Gyan.FFmpeg"
            if IS_WINDOWS
            else "sudo apt-get update && sudo apt-get install -y ffmpeg"
        )
        raise RuntimeError(f"ffmpeg is not installed. Install it first: {hint}")
    return bin_path


def require_ffprobe() -> str:
    bin_path = shutil.which("ffprobe")
    if not bin_path:
        hint = (
            "winget install Gyan.FFmpeg"
            if IS_WINDOWS
            else "sudo apt-get update && sudo apt-get install -y ffmpeg"
        )
        raise RuntimeError(f"ffprobe is not installed. Install ffmpeg first: {hint}")
    return bin_path


def _run_ffmpeg(cmd: list[str], timeout: int = 600) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg failed (exit {proc.returncode}):\n{proc.stderr[-3500:]}")
    return proc


def _escape_ffmpeg_path(p: Path) -> str:
    # Escape backslashes and drive-letter colons for FFmpeg filter arguments (Windows + Unix safe)
    s = str(p).replace("\\", "/")
    s = s.replace(":", "\\:")
    s = s.replace("'", "\\'")
    return s


def _escape_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
    )


def _atempo_chain(speed: float) -> str:
    """Build valid FFmpeg atempo filter chain for speeds outside [0.5, 2.0]."""
    factors: list[str] = []
    remaining = speed
    while remaining > 2.0:
        factors.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5:
        factors.append("atempo=0.5")
        remaining /= 0.5
    factors.append(f"atempo={remaining:.4f}")
    return ",".join(factors)


def probe_media(path: Path) -> dict[str, Any]:
    ffprobe = require_ffprobe()
    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {proc.stderr}")

    data = json.loads(proc.stdout)
    fmt = data.get("format", {})
    streams = data.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    fps = None
    if v_stream and v_stream.get("r_frame_rate"):
        num, _, den = v_stream["r_frame_rate"].partition("/")
        try:
            fps = round(float(num) / float(den or 1), 3)
        except Exception:
            fps = None

    return {
        "file": str(path),
        "size_mb": round(path.stat().st_size / (1024 * 1024), 2),
        "duration_sec": round(float(fmt.get("duration", 0.0)), 3),
        "bitrate_kbps": round(int(fmt.get("bit_rate", 0)) / 1000, 1) if fmt.get("bit_rate") else None,
        "has_video": v_stream is not None,
        "width": v_stream.get("width") if v_stream else None,
        "height": v_stream.get("height") if v_stream else None,
        "fps": fps,
        "video_codec": v_stream.get("codec_name") if v_stream else None,
        "has_audio": a_stream is not None,
        "audio_codec": a_stream.get("codec_name") if a_stream else None,
        "sample_rate": int(a_stream["sample_rate"]) if a_stream and a_stream.get("sample_rate") else None,
    }


def extract_frame_png(video_path: Path, time_sec: float) -> bytes:
    ffmpeg = require_ffmpeg()
    time_sec = max(0.0, float(time_sec))
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        _run_ffmpeg(
            [
                ffmpeg,
                "-y",
                "-ss",
                f"{time_sec:.3f}",
                "-i",
                str(video_path),
                "-frames:v",
                "1",
                "-q:v",
                "2",
                str(tmp_path),
            ],
            timeout=60,
        )
        return tmp_path.read_bytes()
    finally:
        tmp_path.unlink(missing_ok=True)


def trim_and_speed(
    input_path: Path,
    output_path: Path,
    start_sec: float = 0.0,
    end_sec: float | None = None,
    speed: float = 1.0,
) -> dict[str, Any]:
    ffmpeg = require_ffmpeg()
    info = probe_media(input_path)
    start_sec = max(0.0, float(start_sec))
    speed = max(0.25, min(float(speed), 4.0))
    output_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [ffmpeg, "-y", "-ss", f"{start_sec:.3f}", "-i", str(input_path)]
    if end_sec is not None and end_sec > start_sec:
        cmd.extend(["-t", f"{end_sec - start_sec:.3f}"])

    if abs(speed - 1.0) > 1e-3:
        v_filter = f"setpts={1.0 / speed:.5f}*PTS"
        cmd.extend(["-vf", v_filter])
        if info["has_audio"]:
            cmd.extend(["-af", _atempo_chain(speed)])

    cmd.extend(
        [
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "18",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )
    t0 = time.time()
    _run_ffmpeg(cmd)
    out_info = probe_media(output_path)
    return {"status": "ok", "render_time_sec": round(time.time() - t0, 2), **out_info}


def concat_with_transitions(
    clip_paths: list[Path],
    output_path: Path,
    transition: str = "fade",
    transition_duration: float = 0.5,
    width: int | None = None,
    height: int | None = None,
    fps: int = 30,
) -> dict[str, Any]:
    if len(clip_paths) < 2:
        raise ValueError("Provide at least 2 clips to concatenate.")

    ffmpeg = require_ffmpeg()
    transition = transition.lower().strip()
    if transition not in XFADE_TRANSITIONS:
        transition = "fade"

    infos = [probe_media(p) for p in clip_paths]
    target_w = width or (infos[0]["width"] or 1280)
    target_h = height or (infos[0]["height"] or 720)
    target_w -= target_w % 2
    target_h -= target_h % 2
    fps = max(15, min(int(fps), 60))
    td = max(0.0, min(float(transition_duration), 2.5))

    all_have_audio = all(i["has_audio"] for i in infos)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [ffmpeg, "-y"]
    for p in clip_paths:
        cmd.extend(["-i", str(p)])

    filter_parts: list[str] = []
    for idx in range(len(clip_paths)):
        filter_parts.append(
            f"[{idx}:v]scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,"
            f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2:black,"
            f"setsar=1,fps={fps},format=yuv420p[v{idx}]"
        )
        if all_have_audio:
            filter_parts.append(
                f"[{idx}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[a{idx}]"
            )

    if td <= 0.01:
        v_inputs = "".join(f"[v{i}]" for i in range(len(clip_paths)))
        if all_have_audio:
            a_inputs = "".join(f"[a{i}]" for i in range(len(clip_paths)))
            filter_parts.append(
                f"{v_inputs}concat=n={len(clip_paths)}:v=1:a=0[vout];"
                f"{a_inputs}concat=n={len(clip_paths)}:v=0:a=1[aout]"
            )
        else:
            filter_parts.append(f"{v_inputs}concat=n={len(clip_paths)}:v=1:a=0[vout]")
    else:
        prev_v = "v0"
        prev_a = "a0"
        cumulative_dur = infos[0]["duration_sec"]
        for i in range(1, len(clip_paths)):
            eff_td = min(td, max(0.1, cumulative_dur * 0.4), max(0.1, infos[i]["duration_sec"] * 0.4))
            offset = max(0.0, cumulative_dur - eff_td)
            out_v = "vout" if i == len(clip_paths) - 1 else f"vx{i}"
            filter_parts.append(
                f"[{prev_v}][v{i}]xfade=transition={transition}:duration={eff_td:.3f}:offset={offset:.3f}[{out_v}]"
            )
            prev_v = out_v
            if all_have_audio:
                out_a = "aout" if i == len(clip_paths) - 1 else f"ax{i}"
                filter_parts.append(
                    f"[{prev_a}][a{i}]acrossfade=d={eff_td:.3f}[{out_a}]"
                )
                prev_a = out_a
            cumulative_dur = offset + infos[i]["duration_sec"]

    cmd.extend(["-filter_complex", ";".join(filter_parts), "-map", "[vout]"])
    if all_have_audio:
        cmd.extend(["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"])
    cmd.extend(
        [
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "18",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )

    t0 = time.time()
    _run_ffmpeg(cmd)
    out_info = probe_media(output_path)
    return {
        "status": "ok",
        "clips_joined": len(clip_paths),
        "transition": transition,
        "render_time_sec": round(time.time() - t0, 2),
        **out_info,
    }


def color_grade_and_effects(
    input_path: Path,
    output_path: Path,
    preset: str = "cinematic",
    brightness: float = 0.0,
    contrast: float = 1.0,
    saturation: float = 1.0,
    vignette: bool = False,
    sharpen: bool = False,
    fade_in_sec: float = 0.0,
    fade_out_sec: float = 0.0,
) -> dict[str, Any]:
    ffmpeg = require_ffmpeg()
    info = probe_media(input_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    filters: list[str] = []
    preset_key = preset.lower().strip()
    if preset_key in COLOR_PRESETS and COLOR_PRESETS[preset_key]:
        filters.append(COLOR_PRESETS[preset_key])

    if abs(brightness) > 1e-3 or abs(contrast - 1.0) > 1e-3 or abs(saturation - 1.0) > 1e-3:
        b = max(-0.5, min(float(brightness), 0.5))
        c = max(0.3, min(float(contrast), 2.5))
        s = max(0.0, min(float(saturation), 3.0))
        filters.append(f"eq=brightness={b:.3f}:contrast={c:.3f}:saturation={s:.3f}")

    if sharpen:
        filters.append("unsharp=5:5:0.8:5:5:0.0")
    if vignette:
        filters.append("vignette=PI/4")
    if fade_in_sec > 0:
        filters.append(f"fade=t=in:st=0:d={fade_in_sec:.3f}")
    if fade_out_sec > 0 and info["duration_sec"] > fade_out_sec:
        st = max(0.0, info["duration_sec"] - fade_out_sec)
        filters.append(f"fade=t=out:st={st:.3f}:d={fade_out_sec:.3f}")

    vf = ",".join(filters) if filters else "null"

    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(input_path),
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "18",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    t0 = time.time()
    _run_ffmpeg(cmd)
    out_info = probe_media(output_path)
    return {"status": "ok", "preset": preset_key, "render_time_sec": round(time.time() - t0, 2), **out_info}


def add_subtitles_and_text(
    input_path: Path,
    output_path: Path,
    srt_path: Path | None = None,
    title_text: str | None = None,
    title_start_sec: float = 0.0,
    title_end_sec: float = 3.5,
    font_size: int = 48,
    text_color: str = "white",
    position: str = "bottom",
    subtitle_style: str = "capcut_bold",
) -> dict[str, Any]:
    ffmpeg = require_ffmpeg()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    filters: list[str] = []

    if srt_path is not None:
        escaped_srt = _escape_ffmpeg_path(srt_path)
        if subtitle_style == "capcut_bold":
            force_style = (
                "FontName=Arial,FontSize=20,Bold=1,PrimaryColour=&H00FFFFFF,"
                "OutlineColour=&H00000000,BorderStyle=1,Outline=2.5,Shadow=1,Alignment=2,MarginV=45"
            )
        elif subtitle_style == "yellow_pop":
            force_style = (
                "FontName=Arial,FontSize=22,Bold=1,PrimaryColour=&H0000E5FF,"
                "OutlineColour=&H00000000,BorderStyle=1,Outline=3,Shadow=1,Alignment=2,MarginV=55"
            )
        else:
            force_style = (
                "FontName=Arial,FontSize=18,PrimaryColour=&H00FFFFFF,"
                "BackColour=&H80000000,BorderStyle=3,Outline=1,Alignment=2,MarginV=35"
            )
        filters.append(f"subtitles='{escaped_srt}':force_style='{force_style}'")

    if title_text:
        escaped_txt = _escape_drawtext(title_text)
        pos_map = {
            "top": "x=(w-text_w)/2:y=h*0.10",
            "center": "x=(w-text_w)/2:y=(h-text_h)/2",
            "bottom": "x=(w-text_w)/2:y=h*0.80",
        }
        xy = pos_map.get(position.lower(), pos_map["bottom"])
        enable = f"between(t,{max(0.0, title_start_sec):.2f},{max(title_start_sec + 0.1, title_end_sec):.2f})"
        filters.append(
            f"drawtext=text='{escaped_txt}':fontsize={int(font_size)}:fontcolor={text_color}:"
            f"borderw=4:bordercolor=black@0.85:shadowx=2:shadowy=2:shadowcolor=black@0.6:"
            f"{xy}:enable='{enable}'"
        )

    if not filters:
        raise ValueError("Provide srt_path and/or title_text.")

    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(input_path),
        "-vf",
        ",".join(filters),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "18",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    t0 = time.time()
    _run_ffmpeg(cmd)
    out_info = probe_media(output_path)
    return {"status": "ok", "render_time_sec": round(time.time() - t0, 2), **out_info}


def mix_audio_tracks(
    video_path: Path,
    output_path: Path,
    voiceover_path: Path | None = None,
    bgm_path: Path | None = None,
    original_volume: float = 1.0,
    voiceover_volume: float = 1.0,
    bgm_volume: float = 0.18,
    normalize_loudness: bool = True,
    fade_out_audio_sec: float = 1.0,
) -> dict[str, Any]:
    ffmpeg = require_ffmpeg()
    v_info = probe_media(video_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [ffmpeg, "-y", "-i", str(video_path)]
    audio_labels: list[str] = []
    filter_parts: list[str] = []
    next_idx = 1

    if v_info["has_audio"] and original_volume > 0:
        filter_parts.append(f"[0:a]volume={original_volume:.3f}[a_orig]")
        audio_labels.append("[a_orig]")

    if voiceover_path is not None:
        cmd.extend(["-i", str(voiceover_path)])
        filter_parts.append(f"[{next_idx}:a]volume={voiceover_volume:.3f}[a_vo]")
        audio_labels.append("[a_vo]")
        next_idx += 1

    if bgm_path is not None:
        cmd.extend(["-stream_loop", "-1", "-i", str(bgm_path)])
        filter_parts.append(f"[{next_idx}:a]volume={bgm_volume:.3f}[a_bgm]")
        audio_labels.append("[a_bgm]")
        next_idx += 1

    if not audio_labels:
        raise ValueError("No audio streams selected to mix.")

    if len(audio_labels) == 1:
        mixed = audio_labels[0]
    else:
        filter_parts.append(
            f"{''.join(audio_labels)}amix=inputs={len(audio_labels)}:duration=first:dropout_transition=2[a_mix]"
        )
        mixed = "[a_mix]"

    post_filters: list[str] = []
    if normalize_loudness:
        post_filters.append("loudnorm=I=-14:TP=-1.5:LRA=11")
    if fade_out_audio_sec > 0 and v_info["duration_sec"] > fade_out_audio_sec:
        st = max(0.0, v_info["duration_sec"] - fade_out_audio_sec)
        post_filters.append(f"afade=t=out:st={st:.3f}:d={fade_out_audio_sec:.3f}")

    if post_filters:
        filter_parts.append(f"{mixed}{','.join(post_filters)}[aout]")
        final_audio = "[aout]"
    else:
        final_audio = mixed

    cmd.extend(
        [
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            "0:v",
            "-map",
            final_audio,
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )
    t0 = time.time()
    _run_ffmpeg(cmd)
    out_info = probe_media(output_path)
    return {"status": "ok", "render_time_sec": round(time.time() - t0, 2), **out_info}


def resize_for_platform(
    input_path: Path,
    output_path: Path,
    platform_preset: str = "shorts",
    blur_background: bool = True,
) -> dict[str, Any]:
    ffmpeg = require_ffmpeg()
    w, h = PLATFORM_PRESETS.get(platform_preset.lower().strip(), (1080, 1920))
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if blur_background:
        fc = (
            f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=24:4[bg];"
            f"[0:v]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,format=yuv420p[vout]"
        )
        cmd = [
            ffmpeg,
            "-y",
            "-i",
            str(input_path),
            "-filter_complex",
            fc,
            "-map",
            "[vout]",
            "-map",
            "0:a?",
            "-c:v",
            "libx264",
            "-crf",
            "18",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    else:
        vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},format=yuv420p"
        cmd = [
            ffmpeg,
            "-y",
            "-i",
            str(input_path),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-crf",
            "18",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(output_path),
        ]

    t0 = time.time()
    _run_ffmpeg(cmd)
    out_info = probe_media(output_path)
    return {
        "status": "ok",
        "preset": platform_preset,
        "blur_background": blur_background,
        "render_time_sec": round(time.time() - t0, 2),
        **out_info,
    }


def overlay_pip_or_watermark(
    base_video_path: Path,
    overlay_path: Path,
    output_path: Path,
    position: str = "top_right",
    scale_width: int = 320,
    opacity: float = 1.0,
    start_sec: float = 0.0,
    end_sec: float | None = None,
) -> dict[str, Any]:
    ffmpeg = require_ffmpeg()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    opacity = max(0.05, min(float(opacity), 1.0))
    scale_width = max(32, min(int(scale_width), 1920))

    pos_map = {
        "top_left": "32:32",
        "top_right": "W-w-32:32",
        "bottom_left": "32:H-h-32",
        "bottom_right": "W-w-32:H-h-32",
        "center": "(W-w)/2:(H-h)/2",
    }
    xy = pos_map.get(position.lower().strip(), pos_map["top_right"])

    ov_chain = f"[1:v]scale={scale_width}:-1,format=rgba"
    if opacity < 0.999:
        ov_chain += f",colorchannelmixer=aa={opacity:.3f}"
    ov_chain += "[ov]"

    enable_part = ""
    if end_sec is not None and end_sec > start_sec:
        enable_part = f":enable='between(t,{max(0.0, start_sec):.2f},{end_sec:.2f})'"
    elif start_sec > 0:
        enable_part = f":enable='gte(t,{start_sec:.2f})'"

    fc = f"{ov_chain};[0:v][ov]overlay={xy}:shortest=1{enable_part},format=yuv420p[vout]"

    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(base_video_path),
        "-i",
        str(overlay_path),
        "-filter_complex",
        fc,
        "-map",
        "[vout]",
        "-map",
        "0:a?",
        "-c:v",
        "libx264",
        "-crf",
        "18",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    t0 = time.time()
    _run_ffmpeg(cmd)
    out_info = probe_media(output_path)
    return {"status": "ok", "render_time_sec": round(time.time() - t0, 2), **out_info}
